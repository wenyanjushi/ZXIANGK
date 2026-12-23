"""logo 素材库与匹配逻辑验证。"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lightframe import exif_reader, renderer, resources  # noqa: E402
from lightframe.renderer import FrameConfig  # noqa: E402

fail = 0


def check(label, cond, detail=""):
    global fail
    if not cond:
        fail += 1
    print("  [{}] {} {}".format("OK  " if cond else "FAIL", label, detail))


print("=" * 66)
print("① 机型短名归一（决定机型 logo 能否命中）")
for make, model, expect in [
    ("NIKON CORPORATION", "NIKON Z6_3", "Z6III"),
    ("NIKON CORPORATION", "NIKON Z 6_3", "Z6III"),
    ("NIKON CORPORATION", "NIKON Z6_2", "Z6II"),
    ("NIKON CORPORATION", "NIKON Z 7_2", "Z7II"),
    ("NIKON CORPORATION", "NIKON Z9", "Z9"),
    ("NIKON CORPORATION", "NIKON Z 50", "Z50"),
    ("NIKON CORPORATION", "NIKON D850", "D850"),
    ("Canon", "Canon EOS R5", "EOSR5"),
    ("SONY", "ILCE-7M4", "ILCE-7M4"),
]:
    got = exif_reader.model_short_name(make, model)
    check("{:22s} -> {:10s}".format(model, got), got == expect, "期望 " + expect)

print("\n② logo 候选名（机型优先）")
names = renderer._logo_names({"make": "NIKON CORPORATION", "model": "NIKON Z6_3"})
check("尼康 Z6III 候选", names == ["Nikon Z6III", "Nikon"], str(names))
names2 = renderer._logo_names({"make": "Canon", "model": "Canon EOS R5"})
check("佳能候选（无机型素材时退品牌）", names2 == ["Canon EOSR5", "Canon"], str(names2))
names3 = renderer._logo_names({"make": "Apple", "model": "iPhone 15 Pro"})
check("苹果候选", names3 == ["Apple iPhone15Pro", "Apple"], str(names3))  # 保留机型原大小写

print("\n③ 深浅底变体的文件查找顺序")
check("white 优先找白字版",
      renderer._logo_file_candidates("Nikon Z6III", "white")[0] == "Nikon Z6III white.png")
check("black 优先找黑字版",
      renderer._logo_file_candidates("Nikon Z6III", "black")[0] == "Nikon Z6III black.png")
check("original 优先找原色版",
      renderer._logo_file_candidates("Nikon", "original") == ["Nikon color.png", "Nikon.png"])
check("机型标没有 color 版时退回主文件",
      renderer._logo_file_candidates("Nikon Z6III", "original") == ["Nikon Z6III color.png",
                                                                   "Nikon Z6III.png"])

print("\n④ 素材文件就位情况")
logos_dir = resources.LOGOS_DIR
present = sorted(f for f in os.listdir(logos_dir) if f.lower().endswith(".png"))
must = ["Nikon.png", "Nikon Z6III.png", "Nikon Z6III white.png", "Sony.png", "Fujifilm.png",
        "Panasonic.png", "Leica.png", "Kodak.png", "DJI.png", "Apple.png", "Samsung.png",
        "HUAWEI.png", "Xiaomi.png", "OPPO.png", "vivo.png", "OnePlus.png", "Google.png",
        "Honor.png", "Motorola.png", "Nokia.png"]
missing = [f for f in must if f not in present]
check("共 {} 个 logo 文件".format(len(present)), not missing, "缺: " + str(missing))

# 全部素材必须是带 alpha 的 PNG（旧的 Nikon.png 曾是无透明通道的 RGB，会变白块）
bad_alpha = []
from PIL import Image  # noqa: E402

for f in present:
    with Image.open(os.path.join(logos_dir, f)) as im:
        if im.mode != "RGBA":
            bad_alpha.append("{}:{}".format(f, im.mode))
check("全部带透明通道", not bad_alpha, str(bad_alpha))

print("\n⑤ 加载与染色")
img = renderer._load_logo_image(["Nikon Z6III"], "black", 100)
check("加载机型 logo 并按高度缩放", img is not None and img.height == 100,
      "{}x{}".format(img.width, img.height) if img else "None")
img_w = renderer._load_logo_image(["Nikon Z6III"], "white", 100)
check("白字变体可加载", img_w is not None and img_w.height == 100)
if img_w:
    raw = img_w.convert("RGBA").tobytes()
    px = [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 4) if raw[i + 3] > 200]
    avg = tuple(sum(c[i] for c in px) // max(1, len(px)) for i in range(3)) if px else (0, 0, 0)
    check("白色变体确实被染白", all(v > 200 for v in avg), str(avg))

print("\n⑥ 单色判断与配色策略")
# 主文件是原始素材（未染色），才能正确判断单色/多色
raw_sony = renderer._load_logo_image(["Sony"], "original", 100)
check("Simple Icons 的 Sony 判为单色", renderer._is_monochrome(raw_sony))
raw_nikon = renderer._load_logo_image(["Nikon Z6III"], "original", 100)
check("带红点的自制机型标判为多色", not renderer._is_monochrome(raw_nikon))


def has_color(img, pred, min_ratio=0.0005):
    """统计满足 pred 的像素占比。"""
    raw = img.convert("RGBA").tobytes()
    hit = total = 0
    for i in range(0, len(raw), 4):
        if raw[i + 3] < 128:
            continue
        total += 1
        if pred(raw[i], raw[i + 1], raw[i + 2]):
            hit += 1
    return total > 0 and hit / total >= min_ratio


# 单色 logo 随底色反相
s_black = renderer._load_logo_image(["Sony"], "black", 100)
s_white = renderer._load_logo_image(["Sony"], "white", 100)
check("单色 logo 染黑后偏暗", has_color(s_black, lambda r, g, b: max(r, g, b) < 80))
check("单色 logo 染白后偏亮", has_color(s_white, lambda r, g, b: min(r, g, b) > 200))

# 多色机型标：浅底保留原色（红点还在），深底用白字变体
n_black = renderer._load_logo_image(["Nikon Z6III"], "black", 100)
n_white = renderer._load_logo_image(["Nikon Z6III"], "white", 100)
check("浅底时保留原色（红点仍在）",
      has_color(n_black, lambda r, g, b: r > 150 and g < 90 and b < 90, 0.002))
check("深底时用白字变体（主体变亮）",
      has_color(n_white, lambda r, g, b: min(r, g, b) > 180, 0.01))

# 三套素材：黑 / 白 / 原色都要能命中
print("\n⑥b 三套素材（黑 / 白 / 原色）是否都在")
for brand, want_hex, pred in [
    ("Nikon", "FFE100", lambda r, g, b: r > 200 and g > 180 and b < 120),
    ("Fujifilm", "FB0020", lambda r, g, b: r > 180 and g < 90 and b < 90),
    ("Samsung", "1428A0", lambda r, g, b: b > 120 and r < 90),
]:
    logo = renderer._load_logo_image([brand], "original", 100)
    check("{} 原色版 (#{})".format(brand, want_hex),
          has_color(logo, pred, 0.30), "命中率需 ≥30%")
    w = renderer._load_logo_image([brand], "white", 100)
    check("{} 白色版".format(brand), has_color(w, lambda r, g, b: min(r, g, b) > 200, 0.30))
    k = renderer._load_logo_image([brand], "black", 100)
    check("{} 黑色版/主文件".format(brand), has_color(k, lambda r, g, b: max(r, g, b) < 80, 0.30))

print("\n⑦ tint=auto 的解析")
check("深底(浅字) -> white", renderer._resolve_logo_tint("auto", (245, 245, 247)) == "white")
check("浅底(深字) -> black", renderer._resolve_logo_tint("auto", (30, 30, 32)) == "black")
check("显式 original 保持", renderer._resolve_logo_tint("original", (30, 30, 32)) == "original")

print("\n⑧ 端到端渲染（真实 NEF，验证机型 logo 上线）")
DIR = os.environ.get("LIGHTFRAME_RAW_SAMPLES") or r"H:\Users\pzrmw\Pictures\2026\2026-10-13"
nefs = sorted(f for f in os.listdir(DIR) if f.upper().endswith(".NEF"))
if nefs:
    nef = os.path.join(DIR, nefs[0])
    exif = renderer.read_exif(nef)
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_out")
    os.makedirs(out_dir, exist_ok=True)
    check("EXIF 机型", exif.get("model") == "NIKON Z6_3", str(exif.get("model")))
    for style, tag in (("classic_white", "浅底"), ("classic_black", "深底")):
        img = renderer.render(nef, FrameConfig(style=style, title="Logo 验证"),
                              exif=exif, max_edge=1100)
        img.save(os.path.join(out_dir, "logo_{}.jpg".format(style)), quality=92)
        check("{} 渲染 ({})".format(style, tag), img.size[0] > 0,
              "{}x{}".format(*img.size))

print("\n⑨ Logo 与机型文字的联动 / 自定义模式的回退行为")
if nefs:
    import hashlib

    def sign(cfg):
        out = renderer.render(nef, cfg, exif=exif, max_edge=700)
        return hashlib.md5(out.tobytes()).hexdigest()

    on = sign(FrameConfig(style="classic_white", logo_replaces_model=True))
    off = sign(FrameConfig(style="classic_white", logo_replaces_model=False))
    check("开关能改变输出（有 Logo 时是否隐去机型文字）", on != off)

    none_sig = sign(FrameConfig(style="classic_white", logo_mode="none"))
    empty_sig = sign(FrameConfig(style="classic_white", logo_mode="custom", logo_path=""))
    check("自定义但未选文件 == 不使用（不再回退到自动识别）", none_sig == empty_sig)
    check("自定义但未选文件 != 自动识别", empty_sig != on)

    with_sig = sign(FrameConfig(style="classic_white", logo_mode="custom",
                                logo_path=os.path.join(resources.LOGOS_DIR, "Sony.png"),
                                logo_tint="original"))
    check("自定义(选了文件) != 自动识别（确实是替换）", with_sig != on)

    # logo 位置：右侧 vs 占据机型文字的位置
    _pos = os.path.join(resources.LOGOS_DIR, "Fujifilm.png")
    right_sig = sign(FrameConfig(style="classic_white", logo_mode="custom",
                                 logo_path=_pos, logo_position="right"))
    inline_sig = sign(FrameConfig(style="classic_white", logo_mode="custom",
                                  logo_path=_pos, logo_position="replace_model"))
    check("Logo 位置选项能改变输出", right_sig != inline_sig)
    check("替换位置模式 != 隐藏机型文字模式",
          inline_sig != sign(FrameConfig(style="classic_white", logo_mode="custom",
                                         logo_path=_pos, logo_replaces_model=True)))

print("\n⑨b 界面「当前 Logo」提示（避免只盯下拉框搞不清生效的是哪个）")
try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import tempfile

    from lightframe import appconfig as _appconfig

    # 关键：把配置指向临时文件，测试绝不能覆盖用户真实的 config.json
    _appconfig.CONFIG_PATH = os.path.join(tempfile.gettempdir(),
                                          "lightframe_selftest_config.json")

    from PyQt6.QtWidgets import QApplication
    from lightframe.fontsetup import register_app_fonts
    from lightframe.ui.main_window import MainWindow

    _app = QApplication.instance() or QApplication(sys.argv)
    register_app_fonts(_app)
    _win = MainWindow()
    _e = _win.editor
    check("有「当前」提示控件", hasattr(_e, "lbl_logo_current"))
    # 测试起点固定，不受本机已有配置影响
    _e.combo_logo_mode.setCurrentIndex(0)
    _e.edit_logo_path.setText("")
    _e.combo_logo_mode.setCurrentIndex(1)      # 不使用
    check("模式=不使用", "不使用" in _e.lbl_logo_current.text(), _e.lbl_logo_current.text())
    _e.combo_logo_mode.setCurrentIndex(2)      # 自定义（未选文件）
    check("自定义未选文件被点明", "不会出现" in _e.lbl_logo_current.text(),
          _e.lbl_logo_current.text())
    _e.edit_logo_path.setText(os.path.join(resources.LOGOS_DIR, "Sony.png"))
    _e._on_control_changed()
    check("自定义有文件显示文件名", "Sony.png" in _e.lbl_logo_current.text(),
          _e.lbl_logo_current.text())
    _e.combo_logo_mode.setCurrentIndex(0)      # 自动
    _e.current = -1
    _e._update_logo_status()
    check("自动识别未导入照片时说明清楚", "导入照片" in _e.lbl_logo_current.text(),
          _e.lbl_logo_current.text())

    # 素材库下拉：直接从内置素材里挑，不必翻本地文件
    lib = _e.combo_logo_lib
    check("素材库下拉项数 = {}".format(lib.count()), lib.count() >= 19)
    _e.combo_logo_mode.setCurrentIndex(0)
    lib.setCurrentIndex(1)
    check("选素材库项后自动切到「自定义图片」", _e.combo_logo_mode.currentIndex() == 2,
          _e.combo_logo_mode.currentText())
    check("路径已指向该素材", _e.edit_logo_path.text().endswith(".png"),
          os.path.basename(_e.edit_logo_path.text()))
    _win.close()
except Exception as exc:  # noqa: BLE001
    check("界面提示检查", False, "{}: {}".format(type(exc).__name__, exc))

print("\n⑨c 侧栏布局不能溢出（固定 420px 宽 + 关闭横向滚动条）")
try:
    from qfluentwidgets import CardWidget

    _win.resize(1180, 800)
    _win.show()
    _app.processEvents()

    cards = _e.findChildren(CardWidget)
    bad = []
    for _c in cards:
        need = _c.minimumSizeHint().width()      # 内容的最小需求
        avail = _c.width()                       # 实际拿到手的宽度
        if need > avail + 1:                     # 需求 > 可用 = 右侧会被裁掉
            bad.append("需要{}px 只有{}px".format(need, avail))
    check("共 {} 张卡片都能放下（无横向裁剪）".format(len(cards)), not bad,
          "被裁: " + str(bad[:3]))
    # 关键控件确实在可视区内（溢出的直接受害者就是它们）
    for _attr, _label in (("btn_logo_browse", "浏览…按钮"),
                          ("switch_logo_replace", "机型文字开关")):
        _wgt = getattr(_e, _attr, None)
        check("{} 存在且在卡片内".format(_label),
              _wgt is not None and _wgt.width() > 0,
              "宽度 {}px".format(_wgt.width() if _wgt else 0))
except Exception as exc:  # noqa: BLE001
    check("布局溢出检查", False, "{}: {}".format(type(exc).__name__, exc))

print("\n⑩ 裁切比例与滤镜清单")
from lightframe import filters, transform  # noqa: E402

ratio_labels = [name for _k, name, _v in transform.RATIOS]
check("含 6 寸选项", any("6寸" in n for n in ratio_labels), str(ratio_labels))
check("滤镜数量 = {}".format(len(filters.ORDER)), len(filters.ORDER) >= 16)
for want in ("哈苏", "徕卡", "秋日", "春天", "盛夏", "寒冬", "夕阳", "朝霞"):
    check("滤镜含「{}」".format(want), any(filters.name_of(k) == want for k in filters.ORDER))

print("\n" + "=" * 66)
print("结论: {}".format("全部通过" if fail == 0 else "{} 项失败".format(fail)))
sys.exit(1 if fail else 0)
