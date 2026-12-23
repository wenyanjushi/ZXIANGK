"""无头测试：对测试图渲染全部样式，输出 PNG 供目检。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lightframe import renderer
from lightframe.renderer import FrameConfig

OUT = Path(__file__).resolve().parent / "out"
OUT.mkdir(exist_ok=True)

TEST = str(Path(__file__).resolve().parent / "test_z6iii.jpg")

exif = renderer.read_exif(TEST)
print("EXIF:", exif)

for style in ["classic_white", "classic_black", "polaroid", "cinema", "gradient", "blur", "hairline"]:
    cfg = FrameConfig(
        style=style,
        title="秋色湖岸",
        subtitle="NIKKOR Z 24-120mm f/4 S 实拍",
        signature="—— 丛哥 · 2026",
    )
    img = renderer.render(TEST, cfg, exif=exif, max_edge=1400)
    img.save(OUT / "{}.png".format(style))
    print("rendered", style, img.size)

# 变体测试：无标题、无 logo、手动改参数、自定义分隔符
cfg2 = FrameConfig(style="gradient", separator=" · ", title="", subtitle="",
                   signature="", show_date=False)
img2 = renderer.render(TEST, cfg2, exif=exif, max_edge=1400)
img2.save(OUT / "gradient_min.png")
print("rendered gradient_min")

# 无 EXIF 的图（截图类）不应崩
cfg3 = FrameConfig(style="classic_white", title="无参数图")
img3 = renderer.render(str(Path(__file__).resolve().parent / "pdf_sample_0.jpg"), cfg3, max_edge=1000)
img3.save(OUT / "noexif.png")
print("rendered noexif")

# 全分辨率导出测试（计时）
import time
t0 = time.time()
cfg4 = FrameConfig(style="gradient", title="全尺寸测试")
out = renderer.export(TEST, cfg4, str(OUT), fmt="jpg", quality=95)
print("export full-res:", out, "%.2fs" % (time.time() - t0))
