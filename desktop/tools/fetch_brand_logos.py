"""抓取品牌 logo，生成 assets/logos/*.png（黑 / 白 / 原色 三套）。

为什么做成脚本
--------------
LightFrame 按 EXIF 里的品牌名去找 assets/logos/<品牌>.png。手工收集几十个品牌
logo 既慢又容易漏，做成可重跑的工具：换机器、补品牌、重新生成都跑一次即可。

生成哪三套
----------
对每个品牌生成：
    <品牌>.png        黑色版（主文件，浅底用；也是其他变体缺失时的兜底）
    <品牌> white.png  白色版（深底用）
    <品牌> color.png  原色版（品牌主色，取自 Simple Icons 数据里的 hex 字段）
这样 `_load_logo_image` 在「自动 / 纯黑 / 纯白 / 原色」四种取色下都能直接命中
现成文件，不必再依赖运行时染色（染色只作为兜底保留）。

来源与许可
----------
图标取自 Simple Icons（https://simpleicons.org），**CC0 1.0 通用许可**，可自由使用。
品牌主色同样来自该库的数据文件。品牌 logo 本身的商标权仍归各公司所有，
本项目仅在个人作品展示场景使用，请勿商用。

覆盖范围说明
------------
Simple Icons 出于商标政策未收录部分相机品牌（Canon / Hasselblad / Olympus /
Pentax / Ricoh / Sigma / Zeiss / GoPro 等）。这些品牌在本程序中会自动退化为
「加粗品牌名」显示 —— 见 renderer._text_logo_image。想补齐就把自制 logo
按 <品牌显示名>.png 放进 assets/logos/ 即可，无需改代码。

依赖（只在生成素材时需要，打包后的 exe 不含）：
    pip install pymupdf
"""
from __future__ import annotations

import io
import json
import os
import sys
import urllib.request

from PIL import Image

try:
    import pymupdf as fitz
except ImportError:  # 旧版本用 fitz 顶层模块
    import fitz  # type: ignore

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(os.path.dirname(HERE), "assets", "logos")

ICONIFY = "https://api.iconify.design/{spec}.svg"
SI_DATA = "https://cdn.jsdelivr.net/npm/simple-icons@latest/_data/simple-icons.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"}

TARGET_H = 220          # 成品统一高度（像素）；宽按比例
SUPERSAMPLE = 4         # 渲染超采样倍数，保证边缘干净

# (输出文件名, Iconify 图标标识)  —— 文件名必须与 exif_reader.brand_of() 的返回值一致
BRANDS = [
    # —— 相机 ——
    ("Nikon", "simple-icons:nikon"),
    ("Sony", "simple-icons:sony"),
    ("Fujifilm", "simple-icons:fujifilm"),
    ("Panasonic", "simple-icons:panasonic"),
    ("Leica", "simple-icons:leica"),
    ("Kodak", "simple-icons:kodak"),
    ("DJI", "simple-icons:dji"),
    # —— 手机 ——
    ("Apple", "simple-icons:apple"),
    ("Samsung", "simple-icons:samsung"),
    ("HUAWEI", "simple-icons:huawei"),
    ("Xiaomi", "simple-icons:xiaomi"),
    ("OPPO", "simple-icons:oppo"),
    ("vivo", "simple-icons:vivo"),
    ("OnePlus", "simple-icons:oneplus"),
    ("Google", "simple-icons:google"),
    ("Honor", "simple-icons:honor"),
    ("Motorola", "simple-icons:motorola"),
    ("Nokia", "simple-icons:nokia"),
]


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def load_brand_colors() -> dict:
    """从 Simple Icons 数据里取各品牌主色：{归一化名字: 'RRGGBB'}。

    注意：该数据文件曾经有 slug 字段，现在只有 title / hex / source / aliases，
    所以用 title 归一化后再建索引（两种字段都兼容，免得下次改结构又踩）。
    """
    data = json.loads(_get(SI_DATA).decode("utf-8"))
    if isinstance(data, dict):                 # 万一是 {"icons": [...]}
        data = data.get("icons", [])
    out = {}
    for item in data:
        hexv = item.get("hex")
        if not hexv:
            continue
        for key in (item.get("slug"), item.get("title")):
            if not key:
                continue
            norm = str(key).lower().replace(" ", "").replace(".", "").replace("-", "")
            out.setdefault(norm, hexv)
    return out


def fetch_svg(spec: str, hex_color: str) -> bytes:
    # Iconify 的 URL 路径用斜杠（simple-icons/nikon），冒号形式会被拒（403）
    url = ICONIFY.format(spec=spec.replace(":", "/")) + "?color=%23" + hex_color
    return _get(url)


def render_png(svg_bytes: bytes, target_h: int = TARGET_H) -> Image.Image:
    """SVG -> 透明 PNG，并裁掉四周空白。"""
    doc = fitz.open(stream=svg_bytes, filetype="svg")
    try:
        page = doc[0]
        rect = page.rect
        scale = (target_h * SUPERSAMPLE) / max(1.0, rect.height)
        pix = page.get_pixmap(alpha=True, matrix=fitz.Matrix(scale, scale))
        img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGBA")
    finally:
        doc.close()

    # 裁掉透明边距，否则不同 logo 的留白不一致，缩放后大小会乱
    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)

    if img.height != target_h:
        new_w = max(1, round(img.width * target_h / img.height))
        img = img.resize((new_w, target_h), Image.LANCZOS)
    return img


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)

    try:
        colors = load_brand_colors()
        print("已取到 {} 个品牌主色".format(len(colors)))
    except Exception as exc:  # noqa: BLE001
        colors = {}
        print("品牌主色获取失败（原色版将退回黑色）: {}".format(exc))

    ok, failed = 0, []
    for name, spec in BRANDS:
        slug = spec.split(":", 1)[1]
        brand_hex = colors.get(slug) or "000000"
        variants = [
            ("", "000000", "黑"),
            (" white", "FFFFFF", "白"),
            (" color", brand_hex, "原色"),
        ]
        for suffix, hexv, _label in variants:
            dst = os.path.join(OUT_DIR, "{}{}.png".format(name, suffix))
            try:
                img = render_png(fetch_svg(spec, hexv))
                img.save(dst, "PNG")
                ok += 1
                if suffix in ("", " color"):
                    print("  OK   {}{:6s} #{:<7s} {:>4}x{:<4} {:>6.1f} KB".format(
                        name, suffix, hexv, img.width, img.height,
                        os.path.getsize(dst) / 1024))
            except Exception as exc:  # noqa: BLE001
                failed.append("{}{}".format(name, suffix))
                print("  FAIL {}{:6s} {}".format(name, suffix, exc))

    print("\n共生成 {} 个文件，失败 {} 个".format(ok, len(failed)))
    if failed:
        print("失败清单:", ", ".join(failed))
    print("输出目录:", OUT_DIR)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
