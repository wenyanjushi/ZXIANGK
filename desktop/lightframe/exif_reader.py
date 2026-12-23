"""EXIF 读取模块。

策略：Pillow 为主（getexif + get_ifd），piexif 兜底。
兼容 HEIC（pillow-heif）、清理 Make/Model 的 \\x00 填充与不可打印垃圾字节
（尼康等机型常见，借鉴 ppl42/exif-frame 的处理思路）。
"""
from __future__ import annotations

import re
import struct

from PIL import Image, ExifTags
from PIL.ExifTags import TAGS

from . import raw_reader

try:  # HEIC 支持（iPhone / 部分微信导出图）
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_SUPPORT = True
except Exception:  # pragma: no cover
    HEIF_SUPPORT = False

try:
    import piexif

    PIEXIF_OK = True
except Exception:  # pragma: no cover
    PIEXIF_OK = False

# 标准化字段
FIELDS = ("make", "model", "lens", "focal", "aperture", "shutter", "iso", "datetime")


def _clean_str(value) -> str:
    """清理 EXIF 字符串：去 \\x00 填充、去不可打印字符、去首尾空白。"""
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.split(b"\x00")[0].decode("utf-8", "ignore")
    s = str(value).replace("\x00", "").strip()
    return "".join(ch for ch in s if ch.isprintable())


def _rational_to_float(value) -> float:
    try:
        if isinstance(value, (tuple, list)) and len(value) == 2:
            denom = value[1]
            return float(value[0]) / float(denom) if denom else 0.0
        return float(value)
    except Exception:
        return 0.0


def _fmt_shutter(value) -> str:
    """1/250s -> 1/250；0.5s -> 0.5"；兼容 IFDRational 对象。"""
    f = _rational_to_float(value)
    if f <= 0:
        return ""
    if f < 1.0:
        return "1/{}".format(round(1.0 / f))
    return '{:g}"'.format(f)


def _fmt_focal(value) -> str:
    f = _rational_to_float(value)
    return "{:.0f}".format(f) if f >= 1 else ""


def _fmt_fnumber(value) -> str:
    f = _rational_to_float(value)
    if f <= 0:
        return ""
    return "{:.1f}".format(f).rstrip("0").rstrip(".")


def _fmt_iso(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (tuple, list)) and value:
        value = value[0]
    s = str(value).strip()
    return s if s.isdigit() else ""


def _fmt_datetime(value) -> str:
    """'2026:10:12 17:42:08' -> '2026-10-12 17:42'"""
    s = _clean_str(value)
    if not s:
        return ""
    date_part, _, time_part = s.partition(" ")
    date_part = date_part.replace(":", "-", 2)
    time_part = time_part[:5]
    return (date_part + " " + time_part).strip()


def _read_with_pillow(path: str) -> dict:
    out = {k: "" for k in FIELDS}
    try:
        with Image.open(path) as img:
            exif = img.getexif()
            if not exif:
                return out
            base = {}
            for tag, value in exif.items():
                base[TAGS.get(tag, tag)] = value
            out["make"] = _clean_str(base.get("Make"))
            out["model"] = _clean_str(base.get("Model"))
            out["datetime"] = _fmt_datetime(base.get("DateTime"))
            # Exif 子 IFD（0x8769）
            try:
                sub = exif.get_ifd(0x8769)
                sub = {ExifTags.TAGS.get(k, k): v for k, v in sub.items()}
            except Exception:
                sub = {}
            # 旧接口 _getexif() 作为补充来源（部分文件子 IFD 只有它能取到）
            try:
                flat = img._getexif() or {}
                flat = {TAGS.get(k, k): v for k, v in flat.items()}
            except Exception:
                flat = {}
            merged = {**flat, **sub, **base}

            out["lens"] = _clean_str(merged.get("LensModel"))
            out["focal"] = _fmt_focal(merged.get("FocalLength"))
            out["aperture"] = _fmt_fnumber(merged.get("FNumber"))
            out["shutter"] = _fmt_shutter(merged.get("ExposureTime"))
            out["iso"] = _fmt_iso(merged.get("ISOSpeedRatings") or merged.get("PhotographicSensitivity"))
            if not out["datetime"]:
                out["datetime"] = _fmt_datetime(merged.get("DateTimeOriginal"))
    except Exception:
        return out
    return out


def _read_with_piexif(path: str) -> dict:
    out = {k: "" for k in FIELDS}
    if not PIEXIF_OK:
        return out
    try:
        data = piexif.load(path)
    except Exception:
        return out
    zeroth = data.get("0th", {}) or {}
    exif_ifd = data.get("Exif", {}) or {}
    out["make"] = _clean_str(zeroth.get(piexif.ImageIFD.Make, b""))
    out["model"] = _clean_str(zeroth.get(piexif.ImageIFD.Model, b""))
    out["lens"] = _clean_str(exif_ifd.get(piexif.ExifIFD.LensModel, b""))
    out["focal"] = _fmt_focal(exif_ifd.get(piexif.ExifIFD.FocalLength))
    out["aperture"] = _fmt_fnumber(exif_ifd.get(piexif.ExifIFD.FNumber))
    out["shutter"] = _fmt_shutter(exif_ifd.get(piexif.ExifIFD.ExposureTime))
    out["iso"] = _fmt_iso(exif_ifd.get(piexif.ExifIFD.ISOSpeedRatings))
    out["datetime"] = _fmt_datetime(
        exif_ifd.get(piexif.ExifIFD.DateTimeOriginal) or zeroth.get(piexif.ImageIFD.DateTime)
    )
    return out


def _merge(primary: dict, fallback: dict) -> dict:
    """primary 优先，空字段用 fallback 补。"""
    return {k: (primary.get(k) or fallback.get(k) or "") for k in FIELDS}


def read_exif(path: str) -> dict:
    """读取并标准化 EXIF。任何失败都返回全空字典而不是抛异常。

    RAW（NEF 等）Pillow 无法识别，直接走 piexif 读主 TIFF IFD
    （实测 Z6III NEF 的机型/镜头/光圈/快门/ISO/焦段/时间字段完整）。

    返回值额外带 "shutter_count"（相机累计快门次数，读不到为 None）。
    """
    if raw_reader.is_raw(path):
        data = _read_with_piexif(path)
    else:
        data = _read_with_pillow(path)
        if not data.get("model"):
            data = _merge(data, _read_with_piexif(path))
    data["shutter_count"] = read_shutter_count(path)
    return data


def brand_of(make: str, model: str) -> str:
    """从 Make/Model 推断品牌显示名（用于 logo 匹配 / 文字 logo）。"""
    text = "{} {}".format(make or "", model or "").lower()
    table = [
        ("nikon", "Nikon"), ("canon", "Canon"), ("sony", "Sony"), ("fujifilm", "Fujifilm"),
        ("fuji", "Fujifilm"), ("panasonic", "Panasonic"), ("lumix", "Panasonic"),
        ("leica", "Leica"), ("hasselblad", "Hasselblad"), ("olympus", "OM System"),
        ("om system", "OM System"), ("omdigital", "OM System"), ("pentax", "Pentax"),
        ("ricoh", "Ricoh"), ("dji", "DJI"), ("gopro", "GoPro"), ("apple", "Apple"),
        ("iphone", "Apple"), ("google", "Google"), ("pixel", "Google"), ("xiaomi", "Xiaomi"),
        ("huawei", "HUAWEI"), ("oppo", "OPPO"), ("vivo", "vivo"), ("oneplus", "OnePlus"),
        ("samsung", "Samsung"), ("sigma", "SIGMA"), ("zeiss", "ZEISS"), ("kodak", "Kodak"),
        ("honor", "Honor"), ("motorola", "Motorola"), ("nokia", "Nokia"), ("realme", "realme"),
    ]
    for key, brand in table:
        if key in text:
            return brand
    # 兜底：取 Make 第一个词
    first = (make or "").strip().split(" ")[0]
    return first.title() if first else ""


_NIKON_ROMAN = {"1": "I", "2": "II", "3": "III", "4": "IV", "5": "V"}

_MANUFACTURER_WORDS = (
    "CORPORATION", "NIKON", "CANON", "SONY", "FUJIFILM", "PANASONIC", "OLYMPUS",
    "OM DIGITAL SOLUTIONS", "PENTAX", "RICOH", "SIGMA", "LEICA", "HASSELBLAD",
    "SAMSUNG", "APPLE", "HUAWEI", "XIAOMI", "OPPO", "VIVO", "GOOGLE", "MOTOROLA",
    "NOKIA", "HONOR", "REALME",
)


def model_short_name(make: str, model: str) -> str:
    """机型短名，用于匹配「机型级」logo，如 'NIKON Z6_3' -> 'Z6III'。

    尼康无反在 EXIF 里写作 "NIKON Z 6_3"（机身刻的是 Z 6III），下划线后的数字
    要转成罗马数字，否则素材文件名对不上。其他品牌去掉厂商前缀与空格即可。
    """
    if not model:
        return ""
    # 厂商词忽略大小写去掉，但保留机型本身的大小写（文件名更自然：iPhone15Pro）
    text = model
    for word in _MANUFACTURER_WORDS:
        text = re.sub(re.escape(word), "", text, flags=re.IGNORECASE)
    text = "".join(text.split())
    match = re.match(r"^(Z\d+)_(\d)$", text, re.IGNORECASE)
    if match:
        return match.group(1).upper() + _NIKON_ROMAN.get(match.group(2), match.group(2))
    return text


# ---------------------------------------------------------------- 快门数（MakerNote）

# 相机的累计快门释放次数不在标准 EXIF 里，厂商塞在 MakerNote（0x927C）内。
# 尼康放在 MakerNote 的 0x00A7，实测 Z6III 的 NEF 与 JPG 都能直接读到，
# 未加密，数值随拍摄单调递增（校验过：108 → 109 → 111 → …）。
#
# 各家情况不同：佳能的快门数在 MakerNote 里且经过加密，需要专门的解密算法；
# 索尼没有统一的该字段。所以这里解析失败一律返回 None，由界面显示为「—」。

_TIFF_MAGICS = ((b"II*\x00", "<"), (b"MM\x00*", ">"))

_NIKON_SHUTTER_COUNT = 0x00A7


def _find_tiff_base(maker: bytes):
    """在 MakerNote 字节里定位 TIFF 头。

    尼康 Type 3 MakerNote 形如 b"Nikon\\x00" + 版本 + TIFF 头，
    所以不能从第 0 字节开始解析，要先找到 II*\\x00 / MM\\x00* 标记。
    """
    for magic, endian in _TIFF_MAGICS:
        idx = maker.find(magic)
        if 0 <= idx <= 64:
            return idx, endian
    return None, None


def _read_ifd_scalars(maker: bytes) -> dict:
    """解析 MakerNote 的首个 IFD，返回 {tag: 整数值}（只取单值整数型）。"""
    base, endian = _find_tiff_base(maker)
    if base is None:
        return {}
    out: dict = {}
    try:
        ifd_off = struct.unpack(endian + "I", maker[base + 4:base + 8])[0]
        pos = base + ifd_off
        if pos + 2 > len(maker):
            return {}
        count = struct.unpack(endian + "H", maker[pos:pos + 2])[0]
        if count > 512:                     # 明显异常（加密后的乱码）直接放弃
            return {}
        p = pos + 2
        for _ in range(count):
            if p + 12 > len(maker):
                break
            tag, typ, cnt = struct.unpack(endian + "HHI", maker[p:p + 8])
            raw = maker[p + 8:p + 12]
            try:
                if typ == 4 and cnt == 1:        # LONG
                    out[tag] = struct.unpack(endian + "I", raw)[0]
                elif typ == 3 and cnt == 1:      # SHORT
                    out[tag] = struct.unpack(endian + "H", raw[:2])[0]
                elif typ == 1 and cnt == 1:      # BYTE
                    out[tag] = raw[0]
            except struct.error:
                pass
            p += 12
    except (struct.error, IndexError):
        return {}
    return out


def read_shutter_count(path: str):
    """相机累计快门次数。目前支持尼康（MakerNote 0x00A7）；读不到返回 None。"""
    if not PIEXIF_OK:
        return None
    try:
        data = piexif.load(path)
        maker = (data.get("Exif") or {}).get(piexif.ExifIFD.MakerNote)
    except Exception:
        return None
    if not maker:
        return None
    value = _read_ifd_scalars(maker).get(_NIKON_SHUTTER_COUNT)
    return value if isinstance(value, int) and value >= 0 else None
