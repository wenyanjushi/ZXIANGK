"""旋转 / 裁切 / 滤镜 的能力验证（用真实 NEF）。"""
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lightframe import filters, renderer, transform  # noqa: E402
from lightframe.renderer import FrameConfig  # noqa: E402

DIR = os.environ.get("LIGHTFRAME_RAW_SAMPLES") or r"H:\Users\pzrmw\Pictures\2026\2026-10-13"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_out")
os.makedirs(OUT, exist_ok=True)

fail = 0


def check(label, cond, detail=""):
    global fail
    if not cond:
        fail += 1
    print("  [{}] {} {}".format("OK  " if cond else "FAIL", label, detail))


nefs = (sorted(f for f in os.listdir(DIR) if f.upper().endswith(".NEF"))
        if os.path.isdir(DIR) else [])
if not nefs:
    # 与 test_raw.py 一致：没有真实 RAW 样片就明确跳过，而不是抛 IndexError
    print("没有 NEF 样片（{}），跳过；可用 LIGHTFRAME_RAW_SAMPLES 指定目录".format(DIR))
    sys.exit(0)
nef = os.path.join(DIR, nefs[0])              # 竖拍（Orientation=8）
exif = renderer.read_exif(nef)

print("=" * 66)
print("① 几何：90 度步进旋转")
src = renderer.open_image(nef)
print("    原图（已按 EXIF 转正）: {}x{}".format(*src.size))
for q in (0, 1, 2, 3):
    out = transform.apply(src, transform.Transform(quarter=q))
    expect_swap = q % 2 == 1
    swapped = (out.size[0] == src.size[1] and out.size[1] == src.size[0])
    check("quarter={} -> {}x{}".format(q, *out.size), swapped == expect_swap)

print("\n② 几何：微调角度去黑边")
for ang in (-6.0, -2.5, 2.5, 6.0):
    out = transform.apply(src, transform.Transform(angle=ang))
    in_ratio = src.size[0] / src.size[1]
    out_ratio = out.size[0] / out.size[1]
    check("angle={:+.1f} -> {}x{}（比例保持）".format(ang, *out.size),
          abs(in_ratio - out_ratio) < 0.02 and out.size[0] < src.size[0],
          "ratio {:.4f} -> {:.4f}".format(in_ratio, out_ratio))

print("\n③ 几何：按比例裁切")
for key in ("1:1", "4:5", "16:9", "2.35:1"):
    out = transform.apply(src, transform.Transform(ratio=key))
    target = transform.RATIO_MAP[key]
    got = out.size[0] / out.size[1]
    check("{} -> {}x{}".format(key, *out.size), abs(got - target) < 0.02,
          "期望 {:.4f} 实得 {:.4f}".format(target, got))

# 裁切位置：偏移应产生不同结果，且居中时上下留白相等
c_top = transform.apply(src, transform.Transform(ratio="1:1", offset_y=0.0))
c_mid = transform.apply(src, transform.Transform(ratio="1:1", offset_y=0.5))
c_bot = transform.apply(src, transform.Transform(ratio="1:1", offset_y=1.0))
check("裁切位置偏移影响输出",
      c_top.tobytes() != c_mid.tobytes() and c_bot.tobytes() != c_mid.tobytes())

print("\n④ 滤镜：全部预设可跑且「原片」不改动")
base = transform.apply(src.copy(), transform.Transform())   # 缩到合适大小前先裁个小图
small = src.resize((900, int(900 * src.size[1] / src.size[0])), renderer.Image.LANCZOS)
check("原片滤镜不改变图像",
      filters.apply(small.copy(), "none").tobytes() == small.tobytes())
for key in filters.ORDER:
    t = time.time()
    out = filters.apply(small.copy(), key)
    dt = (time.time() - t) * 1000
    check("{:8s} {} -> {}x{} {:.0f}ms".format(key, filters.name_of(key), *out.size, dt),
          out.size == small.size)
    out.convert("RGB").save(os.path.join(OUT, "filter_{}.jpg".format(key)), quality=90)

print("\n⑤ 管线整合：旋转 + 裁切 + 滤镜 + 边框")
tf = transform.Transform(quarter=1, angle=-2.0, ratio="4:5", offset_y=0.42)
for key in ("none", "film", "warm", "bw"):
    t = time.time()
    img = renderer.render(nef, FrameConfig(style="classic_white", transform=tf, filter_key=key),
                          exif=exif, max_edge=1200)
    dt = (time.time() - t) * 1000
    check("渲染 {} -> {}x{} {:.0f}ms".format(key, *img.size, dt), img.size[0] > 0)
    img.save(os.path.join(OUT, "pipeline_{}.jpg".format(key)), quality=90)

print("\n⑥ 全尺寸导出（含调整）性能")
t = time.time()
out_path = renderer.export(nef, FrameConfig(style="cinema", transform=tf, filter_key="film"),
                           OUT, fmt="jpg", quality=92)
dt = (time.time() - t) * 1000
check("全尺寸导出", os.path.exists(out_path),
      "{}  {:.0f}ms".format(os.path.basename(out_path), dt))

print("\n" + "=" * 66)
print("结论: {}".format("全部通过" if fail == 0 else "{} 项失败".format(fail)))
print("输出目录:", OUT)
sys.exit(1 if fail else 0)
