"""主色提取与渐变生成。

用 Pillow 自带 quantize（MEDIANCUT）提主色，不引入 scikit-learn/numpy，
打包体积和依赖都更小（思路借鉴 Caismis/SimpleFrameMaker 的和谐色条）。
"""
from __future__ import annotations

from PIL import Image


def luminance(color) -> float:
    """感知亮度 0-255。"""
    return 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]


def dominant_colors(image: Image.Image, n: int = 5, min_dist: float = 16.0) -> list:
    """提取 n 个主色，按亮度从暗到亮排序，相近色去重。"""
    small = image.convert("RGB").resize((120, 120), Image.BILINEAR)
    try:
        quantized = small.quantize(colors=max(n * 2, 6), method=Image.MEDIANCUT)
    except Exception:
        return [(64, 64, 64)] * n
    palette = quantized.getpalette() or []
    counts = sorted(quantized.getcolors() or [], reverse=True)

    colors = []
    for _count, idx in counts:
        if idx * 3 + 2 >= len(palette):
            continue
        color = tuple(palette[idx * 3: idx * 3 + 3])
        if all(_dist(color, kept) >= min_dist for kept in colors):
            colors.append(color)
        if len(colors) >= n:
            break
    while len(colors) < n:  # 纯色图兜底
        colors.append(colors[-1] if colors else (110, 110, 110))
    colors.sort(key=luminance)
    return colors


def _dist(a, b) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def gradient_image(size: tuple, colors: list, vertical: bool = True) -> Image.Image:
    """主色 -> 平滑渐变图。1×N 细线插值后缩放，无需 numpy。"""
    width, height = size
    stops = sorted(colors, key=luminance)  # 暗 -> 亮
    count = len(stops)
    if vertical:
        line = Image.new("RGB", (1, count))
        for i, color in enumerate(stops):
            line.putpixel((0, i), color)
        return line.resize((width, height), Image.BICUBIC)
    line = Image.new("RGB", (count, 1))
    for i, color in enumerate(stops):
        line.putpixel((i, 0), color)
    return line.resize((width, height), Image.BICUBIC)


# ---------------------------------------------------------------- 文字配色方案
# 浅底黑字、深底白字。亮度按整条文字带的平均感知值判定，
# 局部明暗不均的地方用样式卡片里的「背景压暗」滑块调，不给文字加描边。
TEXT_DARK = (24, 24, 26)
TEXT_LIGHT = (245, 245, 247)
AUTO_THRESHOLD = 128.0


def text_scheme(bg_luminance: float) -> dict:
    """按背景亮度给出整套文字配色。

    返回：light_text / text / muted / label。
    light_text=True 表示深底用白字；False 表示浅底用黑字。
    """
    light_text = bg_luminance <= AUTO_THRESHOLD
    text = TEXT_LIGHT if light_text else TEXT_DARK
    return {
        "light_text": light_text,
        "text": text,
        "muted": mix(text, (128, 128, 128), 0.42),
        "label": "深色背景 · 白字" if light_text else "浅色背景 · 黑字",
    }


def contrast_text_color(bg_luminance: float):
    """根据背景亮度选深色/浅色文字，保证可读（保留给旧调用方）。"""
    return text_scheme(bg_luminance)["text"]


def mix(color_a, color_b, t: float):
    """颜色插值，t=0 返回 a，t=1 返回 b。"""
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(color_a, color_b))
