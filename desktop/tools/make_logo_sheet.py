"""生成 logo 素材总览图（黑 / 白 / 原色 三列对比），用于肉眼验收。

背景用中灰，黑 logo 和白 logo 都能看清；原色列直接展示品牌主色效果。
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from lightframe import resources  # noqa: E402

LOGOS = os.path.join(BASE, "assets", "logos")
OUT = os.path.join(BASE, "examples", "logo素材总览_黑白原色.png")

ROW_H = 92
PAD = 14
NAME_W = 160
COL_W = 430
HEAD_H = 54
BG = (150, 150, 154)          # 中灰：黑/白都能看清
LINE = (118, 118, 124)

SUFFIXES = (" white", " black", " color")


def base_name(filename: str) -> str:
    stem = filename[:-4]
    for suffix in SUFFIXES:
        if stem.endswith(suffix):
            return stem[: -len(suffix)]
    return stem


def load(filename: str, max_h: int, max_w: int):
    """按高度缩放后再收进列宽（FUJIFILM / Panasonic 这类超宽字标会撑破列）。"""
    path = os.path.join(LOGOS, filename)
    if not os.path.exists(path):
        return None
    img = Image.open(path).convert("RGBA")
    if img.height > max_h:
        ratio = max_h / img.height
        img = img.resize((max(1, int(img.width * ratio)), max_h), Image.LANCZOS)
    if img.width > max_w:
        ratio = max_w / img.width
        img = img.resize((max_w, max(1, int(img.height * ratio))), Image.LANCZOS)
    return img


bases = sorted({base_name(f) for f in os.listdir(LOGOS) if f.lower().endswith(".png")})
print("素材条目:", len(bases))

W = PAD + NAME_W + COL_W * 3 + PAD
H = HEAD_H + len(bases) * ROW_H + PAD
board = Image.new("RGB", (W, H), BG)
draw = ImageDraw.Draw(board)
font = None
for cand in (getattr(resources, "FONT_REGULAR", None), getattr(resources, "FONT_BOLD", None)):
    try:
        if cand:
            font = ImageFont.truetype(cand, 20)
            break
    except Exception:
        continue
if font is None:
    font = ImageFont.load_default()

# 表头
for i, title in enumerate(("黑色版", "白色版", "原色版")):
    x = PAD + NAME_W + i * COL_W + (COL_W // 2) - 36
    draw.text((x, PAD + 6), title, font=font, fill=(20, 20, 24))
draw.line([(0, HEAD_H - 6), (W, HEAD_H - 6)], fill=LINE)

max_img_h = ROW_H - 16
for r, base in enumerate(bases):
    top = HEAD_H + r * ROW_H
    y = top + (ROW_H - max_img_h) // 2
    draw.text((PAD, top + ROW_H // 2 - 12), base, font=font, fill=(26, 26, 30))
    for c, suffix in enumerate(("", " white", " color")):
        img = load(base + suffix + ".png", max_img_h, COL_W - 30)
        x = PAD + NAME_W + c * COL_W
        if img is None:
            draw.text((x + COL_W // 2 - 10, top + ROW_H // 2 - 12), "—", font=font,
                      fill=(90, 90, 94))
            continue
        board.paste(img, (x + (COL_W - img.width) // 2, y + (max_img_h - img.height) // 2), img)
    draw.line([(0, top + ROW_H), (W, top + ROW_H)], fill=LINE)

board.save(OUT)
print("总览图:", OUT, "{}x{}".format(*board.size))
