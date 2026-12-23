"""生成应用图标 assets/icon.ico（圆角渐变方块 + 白框 + 太阳，呼应"光影框"）。"""
import os
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lightframe import palette  # noqa: E402


def make_icon(size: int = 256) -> Image.Image:
    scale = 4  # 超采样抗锯齿
    S = size * scale
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # 圆角方块底：深蓝 -> 紫 渐变
    grad = palette.gradient_image((S, S), [(28, 32, 68), (58, 44, 110), (96, 60, 140)], vertical=True)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([(0, 0), (S - 1, S - 1)], radius=int(S * 0.22), fill=255)
    img.paste(grad, (0, 0), mask)

    draw = ImageDraw.Draw(img)
    # 白色相框（圆角矩形描边）
    m = int(S * 0.16)
    draw.rounded_rectangle([(m, m), (S - m, S - m)], radius=int(S * 0.10),
                           outline=(255, 255, 255, 235), width=int(S * 0.035))
    # 太阳（右上）
    r = int(S * 0.075)
    cx, cy = int(S * 0.68), int(S * 0.33)
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 214, 110, 255))
    # 地平线（左下）
    y0 = int(S * 0.62)
    draw.line([(int(S * 0.26), y0), (int(S * 0.74), y0)], fill=(255, 255, 255, 220),
              width=int(S * 0.028))
    # 山的剪影
    draw.polygon([(int(S * 0.30), y0), (int(S * 0.42), int(S * 0.50)), (int(S * 0.54), y0)],
                 fill=(255, 255, 255, 200))

    return img.resize((size, size), Image.LANCZOS)


def main():
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "icon.ico")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    icon = make_icon(256)
    icon.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("saved", out)
    icon.resize((128, 128), Image.LANCZOS).save(out.replace(".ico", "_preview.png"))


if __name__ == "__main__":
    main()
