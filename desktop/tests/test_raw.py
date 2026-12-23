"""RAW 支持端到端验证（用真实 Z6III NEF，不造假数据）。

覆盖：扩展名判定 -> EXIF 读取 -> 图像打开(方向) -> 7 样式渲染 -> 导出 -> 缓存命中。
"""
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lightframe import raw_reader, renderer  # noqa: E402
from lightframe.renderer import FrameConfig  # noqa: E402

# 样本目录：默认用尼康 Z6III 的实拍 NEF；换机器时改这里
DIR = os.environ.get("LIGHTFRAME_RAW_SAMPLES") or r"H:\Users\pzrmw\Pictures\2026\2026-10-13"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_out")
os.makedirs(OUT, exist_ok=True)

nefs = sorted(f for f in os.listdir(DIR) if f.upper().endswith(".NEF"))
jpgs = sorted(f for f in os.listdir(DIR) if f.upper().endswith(".JPG"))
if not nefs:
    print("没有 NEF 样本，跳过")
    sys.exit(0)

portrait = None   # 竖拍
landscape = None  # 横拍
for n in nefs:
    p = os.path.join(DIR, n)
    o = raw_reader.read_orientation(p)
    if o == 8 and portrait is None:
        portrait = p
    elif o == 1 and landscape is None:
        landscape = p
portrait = portrait or os.path.join(DIR, nefs[0])

fail = 0


def check(label, cond, detail=""):
    global fail
    mark = "OK  " if cond else "FAIL"
    if not cond:
        fail += 1
    print("  [{}] {} {}".format(mark, label, detail))


print("=" * 66)
print("① 扩展名 / 支持判定")
check("NEF 识别为 RAW", raw_reader.is_raw(portrait))
check("JPG 不识别为 RAW", not raw_reader.is_raw(os.path.join(DIR, jpgs[0])))
check("NEF 是受支持图片", raw_reader.is_supported_image(portrait))
check("过滤器含 *.nef", "*.nef" in raw_reader.IMAGE_FILTER, raw_reader.IMAGE_FILTER[:60] + "…")

print("\n② EXIF 读取（从 NEF 主 IFD）")
t = time.time()
exif = renderer.read_exif(portrait)
dt = (time.time() - t) * 1000
for k in ("make", "model", "lens", "focal", "aperture", "shutter", "iso", "datetime"):
    print("    {:9s} = {!r}".format(k, exif.get(k)))
print("    耗时 {:.0f}ms".format(dt))
check("机型读到", exif.get("model") == "NIKON Z6_3", exif.get("model"))
check("镜头读到", bool(exif.get("lens")))
check("光圈读到", bool(exif.get("aperture")))
check("快门读到", bool(exif.get("shutter")))
check("ISO 读到", bool(exif.get("iso")))
ok_fields = sum(bool(exif.get(k)) for k in ("make", "model", "lens", "focal",
                                            "aperture", "shutter", "iso", "datetime"))
check("8 个字段齐全", ok_fields == 8, "{}/8".format(ok_fields))

print("\n③ 图像打开与方向（关键）")
t = time.time()
img = renderer.open_image(portrait)
dt1 = (time.time() - t) * 1000
check("竖拍 NEF 打开后为竖幅", img.height > img.width,
      "{}x{}  耗时{:.0f}ms".format(img.width, img.height, dt1))
check("模式为 RGBA", img.mode == "RGBA", img.mode)
check("方向标记为 8", raw_reader.read_orientation(portrait) == 8)

t = time.time()
img2 = renderer.open_image(portrait)
dt2 = (time.time() - t) * 1000
print("    第二次打开（应命中内嵌 JPEG 缓存）: {:.0f}ms".format(dt2))
check("缓存生效（第二次更快）", dt2 < dt1, "{:.0f}ms -> {:.0f}ms".format(dt1, dt2))

if landscape:
    limg = renderer.open_image(landscape)
    check("横拍 NEF 仍为横幅", limg.width > limg.height,
          "{}x{}".format(limg.width, limg.height))

print("\n③b 降分辨率解码（draft）与缩放精度")
t = time.time()
pimg = renderer.open_image(portrait, max_edge=1200)
dt_p = (time.time() - t) * 1000
check("预览尺寸不小于 1200", max(pimg.size) >= 1200,
      "{}x{}  {:.0f}ms".format(pimg.width, pimg.height, dt_p))
check("预览比全尺寸快", dt_p < dt1, "{:.0f}ms vs 全尺寸 {:.0f}ms".format(dt_p, dt1))
t = time.time()
timg = renderer.open_image(portrait, max_edge=320)
dt_t = (time.time() - t) * 1000
check("缩略图解码更快", dt_t < dt_p, "{:.0f}ms".format(dt_t))
# 关键：降分辨率解码不能改变最终成品尺寸（应与 ④ 中同样式结果完全一致）
prev = renderer.render(portrait, FrameConfig(style="classic_white"), exif=exif, max_edge=1200)
check("draft 不影响成品尺寸", prev.size == (880, 1408),
      "{}x{}（期望 880x1408，与 ④ 一致）".format(*prev.size))

print("\n④ 7 种样式渲染（NEF，预览 1200）")
for style in ("classic_white", "classic_black", "polaroid", "cinema",
              "gradient", "blur", "hairline"):
    t = time.time()
    try:
        out = renderer.render(portrait, FrameConfig(style=style, title="花田"),
                              exif=exif, max_edge=1200)
        dt = (time.time() - t) * 1000
        check(style, out.size[0] > 0, "{}x{} {:.0f}ms".format(out.size[0], out.size[1], dt))
    except Exception as exc:  # noqa: BLE001
        check(style, False, str(exc))

print("\n⑤ 全尺寸导出（NEF）")
t = time.time()
try:
    path = renderer.export(portrait, FrameConfig(style="classic_white", title="NEF 导出测试"),
                           OUT, fmt="jpg", quality=92)
    dt = (time.time() - t) * 1000
    size_mb = os.path.getsize(path) / 1024 / 1024
    check("导出成功", os.path.exists(path), "{}  {:.2f}MB  {:.0f}ms".format(
        os.path.basename(path), size_mb, dt))
except Exception as exc:  # noqa: BLE001
    check("导出成功", False, str(exc))

print("\n⑥ 普通 JPG 回归（确认没被改坏）")
jpath = os.path.join(DIR, jpgs[0])
jexif = renderer.read_exif(jpath)
jimg = renderer.open_image(jpath)
check("JPG EXIF 仍可读", bool(jexif.get("model")), jexif.get("model"))
check("JPG 渲染仍正常",
      renderer.render(jpath, FrameConfig(style="classic_white"), exif=jexif,
                      max_edge=900).size[0] > 0)

print("\n" + "=" * 66)
print("结论: {}".format("全部通过" if fail == 0 else "{} 项失败".format(fail)))
sys.exit(1 if fail else 0)
