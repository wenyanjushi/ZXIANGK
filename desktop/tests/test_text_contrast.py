"""文字配色自动识别（浅底黑字 / 深底白字）与「无描边」验证。

覆盖：背景亮度采样、浅底/深底配色、手动覆盖、确认渲染结果里没有描边像素、
界面控件与配置往返、后台渲染线程的配色回传。
"""
import inspect
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image, ImageDraw  # noqa: E402

from lightframe import palette, renderer  # noqa: E402
from lightframe.renderer import FrameConfig  # noqa: E402

fail = 0


def check(label, cond, detail=""):
    global fail
    if not cond:
        fail += 1
    print("  [{}] {} {}".format("OK  " if cond else "FAIL", label, detail))


def make_photo(path, color, size=(1200, 800)):
    """造一张纯色照片，左半略暗，模拟毛玻璃背景的明暗不均。"""
    img = Image.new("RGB", size, color)
    ImageDraw.Draw(img).rectangle(
        (0, 0, size[0] // 2, size[1]),
        fill=tuple(max(0, c - 22) for c in color))
    img.save(path, "JPEG", quality=92)
    return path


def count_pixels(img, box, pred):
    return sum(1 for px in img.crop(box).getdata() if pred(px))


TMP = tempfile.gettempdir()
LIGHT = make_photo(os.path.join(TMP, "lf_tc_light.jpg"), (225, 205, 120))
DARK = make_photo(os.path.join(TMP, "lf_tc_dark.jpg"), (24, 30, 40))
BASE = dict(title="同一片花田", subtitle="Soft Focus", signature="丛哥 · 光影框")

NEAR_WHITE = lambda p: p[0] > 246 and p[1] > 246 and p[2] > 246
IS_GOLD = lambda p: p[0] > 150 and 110 < p[1] < 215 and p[2] < 130 and p[0] > p[2] + 60
IS_DARK_INK = lambda p: p[0] < 70 and p[1] < 70 and p[2] < 75
IS_LIGHT_INK = lambda p: p[0] > 205 and p[1] > 205 and p[2] > 205

print("=" * 66)
print("① palette 配色方案与阈值")
light_scheme = palette.text_scheme(200)
dark_scheme = palette.text_scheme(40)
check("浅底 -> 黑字", light_scheme["text"] == palette.TEXT_DARK, str(light_scheme["text"]))
check("浅底 -> light_text=False", light_scheme["light_text"] is False)
check("浅底 label 不提描边", "描边" not in light_scheme["label"], light_scheme["label"])
check("深底 -> 白字", dark_scheme["text"] == palette.TEXT_LIGHT, str(dark_scheme["text"]))
check("深底 -> light_text=True", dark_scheme["light_text"] is True)
check("配色方案里不再有 stroke 键", "stroke" not in light_scheme and "stroke" not in dark_scheme)
check("阈值 128 属于深底", palette.text_scheme(128)["light_text"] is True)
check("阈值 129 属于浅底", palette.text_scheme(129)["light_text"] is False)
check("旧接口 contrast_text_color 仍可用",
      palette.contrast_text_color(200) == palette.TEXT_DARK)

print("② 背景亮度采样只看纯背景区域")
for color, expect in [((255, 255, 255), 255.0), ((0, 0, 0), 0.0), ((225, 205, 120), 201.3)]:
    bg = Image.new("RGBA", (400, 200), color + (255,))
    got = renderer._sample_bg_luminance(bg, (0, 100, 400, 200))
    check("纯色 {} 亮度".format(color), abs(got - expect) < 1.0,
          "实测 {:.1f} / 预期 {:.1f}".format(got, expect))
# 上半亮、下半暗：只采下半时应读到暗
split = Image.new("RGBA", (400, 200), (255, 255, 255, 255))
ImageDraw.Draw(split).rectangle((0, 100, 400, 200), fill=(0, 0, 0, 255))
check("采样框只覆盖下半暗区",
      renderer._sample_bg_luminance(split, (0, 100, 400, 200)) < 2)
check("采样框换成全图则变亮",
      renderer._sample_bg_luminance(split, (0, 0, 400, 200)) > 100)

print("③ 七种样式：自动识别结果与旧写死值一致")
expect = {
    "classic_white": False, "classic_black": True, "polaroid": False,
    "cinema": True, "hairline": False,
}
for style, want in expect.items():
    info = {}
    renderer.render(LIGHT, FrameConfig(style=style, **BASE), exif={}, max_edge=900, info=info)
    check("{:15s} 固定底色判定".format(style), info["light_text"] is want,
          info["label"])
for style in ("gradient", "blur"):
    a, b = {}, {}
    renderer.render(LIGHT, FrameConfig(style=style, **BASE), exif={}, max_edge=900, info=a)
    renderer.render(DARK, FrameConfig(style=style, **BASE), exif={}, max_edge=900, info=b)
    check("{:15s} 随照片明暗切换".format(style),
          a["light_text"] is False and b["light_text"] is True,
          "浅 {:.1f} / 深 {:.1f}".format(a["bg_luminance"], b["bg_luminance"]))
# 纯色样式不该被照片亮度带偏（背景是纯色，与照片无关）
info = {}
renderer.render(LIGHT, FrameConfig(style="classic_black", **BASE), exif={}, max_edge=900, info=info)
check("经典黑边不被亮照片带偏", info["bg_luminance"] < 25,
      "亮度 {:.1f}".format(info["bg_luminance"]))

print("④ 手动覆盖")
for mode, want_light in [("dark", False), ("light", True)]:
    info = {}
    renderer.render(DARK, FrameConfig(style="classic_black", text_color_mode=mode, **BASE),
                    exif={}, max_edge=900, info=info)
    check("强制 {} 生效".format(mode), info["light_text"] is want_light, info["label"])
info = {}
renderer.render(LIGHT, FrameConfig(style="classic_white", **BASE),
                exif={}, max_edge=900, info=info)
check("info 不再输出描边字段", "stroke_color" not in info and "text_stroke" not in info)

print("⑤ 成品上确实没有描边，只有纯色文字")
for path, style, ink_pred, stroke_pred, tag in [
    (LIGHT, "blur", IS_DARK_INK, NEAR_WHITE, "浅底"),
    (DARK, "classic_black", IS_LIGHT_INK, IS_GOLD, "深底"),
]:
    img = renderer.render(path, FrameConfig(style=style, **BASE),
                          exif={}, max_edge=1000)
    box = (30, int(img.height * 0.80), int(img.width * 0.45), img.height)
    n_ink, n_stroke = count_pixels(img, box, ink_pred), count_pixels(img, box, stroke_pred)
    check(tag + "：文字主色像素在", n_ink > 20, "{} 个".format(n_ink))
    check(tag + "：无描边色像素", n_stroke == 0, "{} 个".format(n_stroke))

print("⑥ 描边代码与配置已彻底移除")
check("_draw_text 无 stroke 参数",
      "stroke" not in inspect.signature(renderer._draw_text).parameters)
check("_stroke_width 已删除", not hasattr(renderer, "_stroke_width"))
check("_outline_logo 已删除", not hasattr(renderer, "_outline_logo"))
check("FrameConfig 无 text_stroke 字段", "text_stroke" not in FrameConfig.__dataclass_fields__)
check("palette 无描边色常量",
      not hasattr(palette, "STROKE_WHITE") and not hasattr(palette, "STROKE_GOLD"))
check("纯红单色 Logo 判定为 True",
      renderer._is_monochrome(Image.new("RGBA", (20, 20), (200, 30, 30, 255))) is True)
tri = Image.new("RGBA", (30, 30), (200, 30, 30, 255))
ImageDraw.Draw(tri).rectangle((0, 0, 15, 30), fill=(30, 30, 200, 255))
check("真正多色 Logo 判定为 False", renderer._is_monochrome(tri) is False)

print("⑦ 界面控件 / 配置往返 / 线程信号")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
from lightframe import appconfig as _cfg  # noqa: E402
from lightframe.fontsetup import register_app_fonts  # noqa: E402

register_app_fonts(app)
_cfg.CONFIG_PATH = os.path.join(TMP, "lightframe_text_contrast_config.json")
if os.path.exists(_cfg.CONFIG_PATH):     # 干净环境，别让上轮残留干扰断言
    os.remove(_cfg.CONFIG_PATH)
from lightframe.ui.main_window import MainWindow  # noqa: E402

win = MainWindow()
page = win.editor
check("文字配色下拉存在且默认自动", page.combo_text_mode.currentIndex() == 0)
check("文字描边开关已移除", not hasattr(page, "switch_text_stroke"))
# 判定并进预览下方状态栏（只保留原有那一次 setText）
page.photos = [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "tests", "test_z6iii.jpg")]
page.current = 0
page._pending_info = {"label": "浅色背景 · 黑字"}
page._update_info_label(preview_size=(800, 600))
check("状态栏显示本次配色判定", "黑字" in page.preview_info.text() and
      "描边" not in page.preview_info.text(), page.preview_info.text()[-30:])
page.current = -1
page.combo_text_mode.setCurrentIndex(2)
cfg = page._collect_cfg()
check("_collect_cfg 写入 text_color_mode", cfg.text_color_mode == "light")
page._persist()
saved = _cfg.load_config()
check("配置持久化且不写 text_stroke",
      saved.get("text_color_mode") == "light" and "text_stroke" not in saved)
page.combo_text_mode.setCurrentIndex(0)
from qfluentwidgets import CardWidget  # noqa: E402

win.resize(1180, 800)
win.show()
app.processEvents()
cards = page.findChildren(CardWidget)
bad = ["需要{}px 只有{}px".format(c.minimumSizeHint().width(), c.width())
       for c in cards if c.minimumSizeHint().width() > c.width() + 1]
check("改后 {} 张卡片仍不横向溢出".format(len(cards)), not bad, str(bad[:3]))

from lightframe.ui.workers import PreviewRenderTask  # noqa: E402

task = PreviewRenderTask(1, LIGHT, FrameConfig(style="blur", **BASE), {}, 900)
done = {}
task.signals.done.connect(lambda gen, data, w, h: done.update(gen=gen, w=w, h=h))
task.run()
check("后台线程发出 done", done.get("gen") == 1 and done.get("w", 0) > 0, str(done))
check("后台线程把配色判定写进 task.info",
      "黑字" in task.info.get("label", "") and task.info.get("bg_luminance", 0) > 128,
      str(task.info.get("label")))

print("=" * 66)
print("结论: {}".format("全部通过" if fail == 0 else "{} 项失败".format(fail)))
sys.exit(0 if fail == 0 else 1)
