# -*- coding: utf-8 -*-
"""机械快门次数（相机累计快门释放数）与拍摄参数读取。

注意：这里说的「快门」是 **相机快门组件的累计动作次数**，不是照片的快门速度。
数据藏在厂商 MakerNote 里，尼康在 0x00A7（Z6III 的 NEF / 机内 JPG 实测可读），
沿用 exif_reader.read_shutter_count()。

Lightroom / Photoshop / 其它软件导出 JPEG 时通常会丢弃 MakerNote，
这类文件读不到是数据被剥掉了，不是程序出错 —— read_info() 会给出具体原因。
"""
from __future__ import annotations

import io
import os
import re

from PIL import Image, ExifTags

from . import exif_reader, raw_reader

try:
    import piexif
    PIEXIF_OK = True
except Exception:
    PIEXIF_OK = False

EXPORT_WORDS = ("lightroom", "photoshop", "capture one", "acdsee",
                "affinity", "dxo", "gimp", "xnview", "faststone")

METERING = {0: "未知", 1: "平均", 2: "中央重点", 3: "点测", 4: "多点",
            5: "评价/矩阵", 6: "局部", 255: "其他"}
PROGRAM = {0: "未定义", 1: "手动 M", 2: "程序自动 P", 3: "光圈优先 A",
           4: "快门优先 S", 5: "创意", 6: "运动", 7: "人像", 8: "风景"}
WB = {0: "自动", 1: "手动"}


def _clean(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bytes):
        v = v.split(b"\x00")[0].decode("utf-8", "ignore")
    return "".join(c for c in str(v).replace("\x00", "").strip() if c.isprintable())


def _num(v, default=0.0) -> float:
    if hasattr(v, "numerator"):
        try:
            return float(v)
        except Exception:
            return default
    if isinstance(v, (tuple, list)):
        if len(v) == 2:
            try:
                return float(v[0]) / float(v[1])
            except Exception:
                return default
        return _num(v[0], default) if v else default
    try:
        return float(v)
    except Exception:
        return default


def _extra_tags(path: str) -> dict:
    """补充 exif_reader.FIELDS 之外的参数：EV / 白平衡 / 测光 / 程序 / 软件 / 序列号 / 尺寸。"""
    out = {}
    try:
        if raw_reader.is_raw(path):
            if not PIEXIF_OK:
                return out
            d = piexif.load(path)
            z, e = d.get("0th", {}), d.get("Exif", {})
            inv_e = {v: k for k, v in vars(piexif.ExifIFD).items() if isinstance(v, int)}
            inv_0 = {v: k for k, v in vars(piexif.ImageIFD).items() if isinstance(v, int)}
            t = {}
            for k, v in e.items():
                t[inv_e.get(k, k)] = v
            for k, v in z.items():
                t[inv_0.get(k, k)] = v
            # RAW 的标准 EXIF 不一定写 PixelXDimension，尺寸改从内嵌 JPEG 预览取
            size = None
            blob = raw_reader.embedded_jpeg(path)
            if blob:
                with Image.open(io.BytesIO(blob)) as _im:
                    size = _im.size
                if raw_reader.read_orientation(path) in (5, 6, 7, 8):
                    size = (size[1], size[0])
        else:
            with Image.open(path) as im:
                t = {ExifTags.TAGS.get(k, k): v for k, v in im.getexif().items()}
                try:
                    for k, v in im.getexif().get_ifd(0x8769).items():
                        t[ExifTags.TAGS.get(k, k)] = v
                except Exception:
                    pass
                size = im.size
        out["ev"] = _num(t.get("ExposureBiasValue")) if t.get("ExposureBiasValue") is not None else None
        out["wb"] = WB.get(int(_num(t.get("WhiteBalance"), -1)), "—") if t.get("WhiteBalance") is not None else "—"
        out["metering"] = METERING.get(int(_num(t.get("MeteringMode"), -1)), "—")
        out["program"] = PROGRAM.get(int(_num(t.get("ExposureProgram"), -1)), "—")
        out["software"] = _clean(t.get("Software"))
        out["serial"] = _clean(t.get("BodySerialNumber"))
        out["size"] = "{}×{}".format(*size) if size else "—"
    except Exception:
        pass
    return out


def _maker_bytes(path: str) -> bytes:
    if not PIEXIF_OK:
        return b""
    try:
        return (piexif.load(path).get("Exif") or {}).get(piexif.ExifIFD.MakerNote) or b""
    except Exception:
        return b""


def why_missing(path: str, base: dict, maker: bytes) -> str:
    """读不到机械快门次数时，给出能照着做的原因说明。"""
    sw = (base.get("software") or "").lower()
    hit = next((w for w in EXPORT_WORDS if w in sw), "")
    if hit:
        return ("这张是「{}」导出的。导出 JPEG 时厂商 MakerNote 会被丢弃，"
                "机械快门次数已经不在文件里。\n请点「选择其它照片」，挑相机直出的 JPG 或原始 NEF。"
                .format(base.get("software")))
    if not maker:
        return ("文件里没有厂商 MakerNote 私有区，多为网图、截图或二次导出图。\n"
                "请选相机直出的 JPG 或原始 NEF。")
    make = (base.get("make") or "").lower()
    if "nikon" not in make and b"Nikon" not in maker[:16]:
        return ("有 MakerNote，但不是尼康格式（{}）。目前只有尼康的 0x00A7 可解析；"
                "佳能该字段加密、索尼无统一字段。".format(base.get("make") or "未知机身"))
    return ("尼康 MakerNote 存在，但里面没有 0x00A7 快门次数字段，该机型可能不记录。"
            "\n用机身菜单或官方工具核对一下更稳。")


def read_info(path: str) -> dict:
    """一张照片的机械快门次数 + 全部拍摄参数。任何异常都不抛。"""
    d = {
        "path": path, "file": os.path.basename(path), "shutter_count": None,
        "make": "", "model": "", "camera": "—", "lens": "—", "shutter": "—",
        "aperture": "—", "iso": "—", "focal": "—", "datetime": "—",
        "ev": None, "wb": "—", "metering": "—", "program": "—",
        "software": "", "serial": "—", "size": "—", "mb": 0.0,
        "has_maker": False, "reason": "",
    }
    try:
        d["mb"] = os.path.getsize(path) / 1048576.0
    except OSError:
        pass
    try:
        e = exif_reader.read_exif(path)
    except Exception:
        e = {}
    d["make"] = e.get("make", "") or ""
    d["model"] = e.get("model", "") or ""
    d["camera"] = (exif_reader.model_short_name(d["make"], d["model"])
                   or d["model"] or d["make"] or "—")
    d["lens"] = e.get("lens") or "—"
    d["shutter"] = e.get("shutter") or "—"
    d["aperture"] = e.get("aperture") or "—"
    d["iso"] = e.get("iso") or "—"
    d["focal"] = (e.get("focal") + "mm") if e.get("focal") else "—"
    d["datetime"] = e.get("datetime") or "—"
    d.update({k: v for k, v in _extra_tags(path).items() if v not in (None, "")})

    maker = _maker_bytes(path)
    d["has_maker"] = bool(maker)
    try:
        d["shutter_count"] = exif_reader.read_shutter_count(path)
    except Exception:
        d["shutter_count"] = None
    if d["shutter_count"] is None:
        d["reason"] = why_missing(path, d, maker)
    return d


def scan_paths(folder: str, recursive: bool = True):
    """遍历文件夹，产出 (路径, 机械快门次数或 None)。供后台线程逐张消费。"""
    if recursive:
        walker = os.walk(folder)
        for root, _dirs, files in walker:
            for n in sorted(files):
                p = os.path.join(root, n)
                if raw_reader.is_supported_image(p):
                    yield p
    else:
        for n in sorted(os.listdir(folder)):
            p = os.path.join(folder, n)
            if os.path.isfile(p) and raw_reader.is_supported_image(p):
                yield p


def count_photos(folder: str, recursive: bool = True) -> int:
    return sum(1 for _ in scan_paths(folder, recursive))


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        i = read_info(p)
        print(i["file"], "| 机械快门:", i["shutter_count"], "|", i["camera"],
              "|", i["shutter"], i["aperture"], "ISO" + i["iso"],
              "| 处理软件:", i["software"] or "—")
        if i["reason"]:
            print("   原因:", i["reason"].replace("\n", " "))
