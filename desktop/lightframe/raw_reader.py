"""RAW 文件读取（尼康 NEF 等）。

背景
----
Pillow 不能解码 NEF 像素（直接 `Image.open` 抛 UnidentifiedImageError），
所以拖入 NEF 会整条链路失败。但实测发现：**NEF 内部自带一张全分辨率 JPEG 预览**
（尼康 Z6III：6048×4032，与传感器输出同尺寸）。

因此本方不需要 libraw / rawpy，也不增加任何二进制依赖，策略是：

    图像像素 -> 提取内嵌 JPEG
    拍摄参数 -> piexif 读主 TIFF IFD（内嵌 JPEG 自己不带 EXIF）
    画面方向 -> 内嵌 JPEG 无水印方向信息，必须读主 IFD 的 Orientation 手动转正

实测数据（2026-10-14，Z6III 30 张 NEF 全量）
--------------------------------------------
- 内嵌 JPEG 提取：99~415ms/张，30 张全部拿到 6048×4032
- piexif 读 EXIF：12~15ms/张，机型/镜头/光圈/快门/ISO/焦段/时间字段齐全
- 方向：22/30 是竖拍（Orientation=8），不转正会整张躺倒 —— 这是必须处理的一步
- 内嵌 JPEG 的 EXIF 条目数为 0，故不能靠 `ImageOps.exif_transpose`

局限（已知）
------------
内嵌 JPEG 是相机内置预览，压缩率较高（24MP 约 0.7~2.8MB，相当于"基础"画质）。
做 1080/2048 长边输出完全够用；若要以 6048 原始尺寸出片，画质上限受这张
预览图限制。需要真 RAW 解码质量时应先用其它软件转出 JPEG/TIFF。
"""
from __future__ import annotations

import io
import os
from functools import lru_cache

from PIL import Image

try:
    import piexif

    PIEXIF_OK = True
except Exception:  # pragma: no cover
    PIEXIF_OK = False

# ---------------------------------------------------------------- 扩展名

# RAW 扩展名。TIFF-based 的 RAW 都靠"内嵌 JPEG"这条路走通（尼康/佳能/索尼/富士…）；
# CR3 虽为 ISO-BMFF 容器，同样内嵌 JPEG，机制一致。
RAW_EXTS = {
    ".nef", ".nrw",                        # 尼康
    ".cr2", ".cr3", ".crw",                # 佳能
    ".arw", ".srf", ".sr2",                # 索尼
    ".dng",                                # Adobe / 通用
    ".raf",                                # 富士
    ".rw2", ".raw",                        # 松下 / 通用
    ".orf",                                # 奥林巴斯
    ".pef",                                # 宾得
    ".srw",                                # 三星
    ".3fr", ".fff",                        # 哈苏
    ".iiq",                                # 飞思
}

_PLAIN_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif"}

ALL_IMAGE_EXTS = _PLAIN_EXTS | RAW_EXTS

# 供 QFileDialog 使用的过滤器字符串（与 drag&drop 白名单保持同一来源，避免两处不一致）
IMAGE_FILTER = "图片 ({}) ;;所有文件 (*.*)".format(" ".join("*" + e for e in sorted(ALL_IMAGE_EXTS)))


def is_raw(path: str) -> bool:
    """是否为 RAW 文件（按扩展名）。"""
    return os.path.splitext(path)[1].lower() in RAW_EXTS


def is_supported_image(path: str) -> bool:
    """是否为本程序支持的图片（普通格式 + RAW）。"""
    return os.path.splitext(path)[1].lower() in ALL_IMAGE_EXTS


# ---------------------------------------------------------------- JPEG 段定位

def _jpeg_end(data: bytes, start: int) -> int:
    """从 SOI 起严格遍历 JPEG 段头，返回 EOI 之后的下标；解析失败返回 -1。

    比直接 `find(b"\\xff\\xd9")` 可靠：先按 marker 逐个跳过 APP/COM 等段，
    只有进入 SOS 后的熵编码流才用查找定位 EOI，避免把段内数据当成图像结尾。
    """
    i = start + 2
    n = len(data)
    while i < n - 1:
        if data[i] != 0xFF:
            return -1
        marker = data[i + 1]
        if marker == 0xFF:                       # 填充字节
            i += 1
            continue
        if marker == 0xD8:                       # 意外的嵌套 SOI
            return -1
        if marker == 0xD9:                       # EOI
            return i + 2
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:   # RSTn / TEM 无长度字段
            i += 2
            continue
        if i + 3 >= n:
            return -1
        seg_len = (data[i + 2] << 8) | data[i + 3]
        if seg_len < 2:
            return -1
        if marker == 0xDA:                       # SOS：其后为熵编码数据
            end = data.find(b"\xff\xd9", i + 2 + seg_len)
            return end + 2 if end >= 0 else -1
        i += 2 + seg_len
    return -1


def _scan_best_jpeg(data: bytes):
    """扫描整个文件，返回可解码且像素最多的内嵌 JPEG 字节；没有则 None。"""
    cands = []
    pos = 0
    while True:
        start = data.find(b"\xff\xd8\xff", pos)
        if start < 0:
            break
        end = _jpeg_end(data, start)
        if end < 0:                              # 严格解析失败 -> 退到朴素查找
            naive = data.find(b"\xff\xd9", start + 3)
            end = naive + 2 if naive >= 0 else -1
        if end > start:
            cands.append((start, end))
        pos = start + 3

    if not cands:
        return None

    # 段长降序：全尺寸预览必然是最大的那几段，只验前若干个即可（省时）
    cands.sort(key=lambda t: t[1] - t[0], reverse=True)
    best_blob, best_px = None, 0
    for start, end in cands[:6]:
        blob = data[start:end]
        try:
            with Image.open(io.BytesIO(blob)) as im:
                im.load()
                px = im.size[0] * im.size[1]
        except Exception:
            continue
        if px > best_px:
            best_blob, best_px = blob, px
    return best_blob


# ---------------------------------------------------------------- 对外接口

@lru_cache(maxsize=8)
def _embedded_bytes_cached(path: str, mtime_ns: int, size: int):
    """按 (路径, mtime, 大小) 缓存提取结果，避免预览反复触发时重复扫 28MB 文件。"""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    return _scan_best_jpeg(data)


def embedded_jpeg(path: str):
    """提取 RAW 内嵌的 JPEG 字节（带缓存）。取不到返回 None。"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return _embedded_bytes_cached(path, st.st_mtime_ns, st.st_size)


@lru_cache(maxsize=32)
def _orientation_cached(path: str, mtime_ns: int, size: int) -> int:
    if not PIEXIF_OK:
        return 1
    try:
        data = piexif.load(path)
        return int(data["0th"].get(piexif.ImageIFD.Orientation, 1) or 1)
    except Exception:
        return 1


def read_orientation(path: str) -> int:
    """读取主 IFD 的 Orientation（1~8）。取不到按 1（不旋转）处理。"""
    try:
        st = os.stat(path)
    except OSError:
        return 1
    return _orientation_cached(path, st.st_mtime_ns, st.st_size)


# 与 PIL.ImageOps.exif_transpose 保持一致的映射
_ORIENT_METHOD = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


def open_raw(path: str, max_edge: int = 0) -> Image.Image:
    """打开 RAW -> 已按主 IFD 方向转正的 RGBA 图。失败抛 OSError。

    max_edge > 0 时借助 JPEG 的 draft 机制按 1/2、1/4… 降分辨率解码
    （预览/缩略图只需小图，省掉大部分解码与旋转开销）；解码结果保证不小于
    max_edge，其后由调用方缩放到精确尺寸。
    """
    blob = embedded_jpeg(path)
    if not blob:
        raise OSError("未能从 RAW 中提取到内嵌预览图（{}）".format(os.path.basename(path)))

    img = Image.open(io.BytesIO(blob))
    if max_edge and max(img.size) > max_edge:
        try:
            img.draft("RGB", (max_edge, max_edge))
        except Exception:
            pass
    img.load()

    method = _ORIENT_METHOD.get(read_orientation(path))
    if method is not None:
        img = img.transpose(method)

    if img.mode != "RGBA":
        img = img.convert("RGBA")
    return img
