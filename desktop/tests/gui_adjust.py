"""界面层验证：调整卡片（旋转/裁切）、滤镜卡片、状态栏信息。

offscreen 平台跑完整 UI 链路，尽量模拟真实点击顺序。
"""
import faulthandler
import os
import sys

faulthandler.enable()

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

app = QApplication(sys.argv)

from lightframe.fontsetup import register_app_fonts  # noqa: E402

register_app_fonts(app)

# 测试只写临时配置，不碰用户真实的 %APPDATA%/LightFrame/config.json
import tempfile  # noqa: E402

from lightframe import appconfig as _cfg  # noqa: E402

_cfg.CONFIG_PATH = os.path.join(tempfile.gettempdir(), "lightframe_gui_test_config.json")

from lightframe import filters  # noqa: E402
from lightframe.ui.main_window import MainWindow  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST = os.path.join(BASE, "tests", "test_z6iii.jpg")
OUT = os.path.join(BASE, "tests", "out")
os.makedirs(OUT, exist_ok=True)

win = MainWindow()
win.show()
win.editor.add_photos([TEST])
E = win.editor

fail = 0


def check(label, cond, detail=""):
    global fail
    if not cond:
        fail += 1
    print("  [{}] {} {}".format("OK  " if cond else "FAIL", label, detail), flush=True)


def preview_signature():
    px = E.preview_label.pixmap()
    if px is None:
        return None
    img = px.toImage()
    w, h = img.width(), img.height()
    if w == 0 or h == 0:
        return None
    return tuple(img.pixelColor(int(w * fx), int(h * fy)).name()
                 for fx, fy in ((0.5, 0.5), (0.15, 0.15), (0.85, 0.8)))


sig = {"start": None}
state = {"step": 0}


def adj():
    return E.adjusts.get(TEST, {})


def step():
    s = state["step"]
    if s == 0:
        print("\n① 新控件是否就位")
        for name in ("btn_rot_left", "btn_rot_right", "btn_reset_adjust", "slider_angle",
                     "combo_ratio", "slider_offx", "slider_offy", "combo_filter",
                     "slider_fstrength", "lbl_quarter", "lbl_angle"):
            check("控件 {}".format(name), hasattr(E, name))
        print("    -- 项数检查前", flush=True)
        n_ratio = E.combo_ratio.count()
        print("    ratio count =", n_ratio, flush=True)
        n_filter = E.combo_filter.count()
        print("    filter count =", n_filter, flush=True)
        check("裁切比例项数", n_ratio == 8, str(n_ratio))
        check("滤镜预设项数", n_filter == len(filters.ORDER), str(n_filter))
        check("默认无调整", adj().get("quarter") == 0 and adj().get("ratio") == "orig"
              and adj().get("filter") == "none")
        sig["start"] = preview_signature()
        state["step"] = 1
        QTimer.singleShot(1500, step)

    elif s == 1:
        print("\n② 90 度旋转")
        E.btn_rot_right.click()
        check("右转一次 -> quarter=1", adj().get("quarter") == 1, str(adj().get("quarter")))
        check("标签同步", "90" in E.lbl_quarter.text(), E.lbl_quarter.text())
        E.btn_rot_left.click()
        check("左转回正 -> quarter=0", adj().get("quarter") == 0)
        E.btn_rot_right.click()
        state["step"] = 2
        QTimer.singleShot(1400, step)

    elif s == 2:
        after = preview_signature()
        check("旋转后预览发生变化",
              sig["start"] is not None and after is not None and after != sig["start"],
              "{} -> {}".format(sig["start"], after))
        sig["rot"] = after
        state["step"] = 3
        QTimer.singleShot(100, step)

    elif s == 3:
        print("\n③ 裁切比例与位置")
        E.combo_ratio.setCurrentIndex(0)          # 原图
        check("「原图」时位置滑块置灰（没有裁切就无处可调）",
              not E.slider_offx.isEnabled() and not E.slider_offy.isEnabled())
        E.combo_ratio.setCurrentIndex(1)          # 1:1
        check("选了比例后位置滑块恢复可用",
              E.slider_offx.isEnabled() and E.slider_offy.isEnabled())
        check("裁切 1:1 记录", adj().get("ratio") == "1:1", str(adj().get("ratio")))
        E.slider_offy.setValue(30)
        check("垂直偏移记录", abs(adj().get("offset_y", 0.5) - 0.30) < 1e-6,
              str(adj().get("offset_y")))
        check("偏移标签", E.lbl_offy.text() == "30%", E.lbl_offy.text())
        state["step"] = 4
        QTimer.singleShot(1400, step)

    elif s == 4:
        after = preview_signature()
        check("裁切后预览发生变化",
              after is not None and after != sig.get("rot"),
              "{} -> {}".format(sig.get("rot"), after))
        print("\n④ 滤镜")
        idx = filters.ORDER.index("film")
        E.combo_filter.setCurrentIndex(idx)
        check("滤镜胶片记录", adj().get("filter") == "film", str(adj().get("filter")))
        E.slider_fstrength.setValue(50)
        check("强度 50% 记录", abs(adj().get("strength", 1.0) - 0.5) < 1e-6,
              str(adj().get("strength")))
        check("强度标签", E.lbl_fstrength.text() == "50%", E.lbl_fstrength.text())
        state["step"] = 5
        QTimer.singleShot(1400, step)

    elif s == 5:
        print("\n⑤ 状态栏信息")
        text = E.preview_info.text()
        print("    文本:", text)
        check("含文件名", os.path.basename(TEST) in text)
        check("含原图尺寸（×）", "×" in text)
        check("含体积 MB", "MB" in text)
        check("含快门数", "快门" in text)
        E._photo_info(TEST)
        state["step"] = 6
        QTimer.singleShot(100, step)

    elif s == 6:
        info = E.info_cache.get(TEST, {})
        print("    缓存信息:", info)
        check("尺寸已解析", info.get("w", 0) > 0, "{}x{}".format(info.get("w"), info.get("h")))
        check("体积已解析", info.get("mb", 0) > 0)
        win.grab().save(os.path.join(OUT, "gui_adjust.png"))
        print("\n⑥ 重置")
        E.btn_reset_adjust.click()
        check("重置 quarter", adj().get("quarter") == 0)
        check("重置 ratio", adj().get("ratio") == "orig")
        check("重置 filter", adj().get("filter") == "none")
        check("重置强度", adj().get("strength") == 1.0)
        check("角度滑块归零", E.slider_angle.value() == 0)
        print("\n⑦ 拖动预览平移裁切窗")
        E.combo_ratio.setCurrentIndex(0)                 # 原图：不可拖
        check("「原图」时不能拖动", not E.can_drag_crop())
        E.combo_ratio.setCurrentIndex(1)                 # 1:1：可拖
        check("选了比例后可以拖动", E.can_drag_crop())
        before = (adj().get("offset_x"), adj().get("offset_y"))
        E.drag_crop(60, 40)
        after = (adj().get("offset_x"), adj().get("offset_y"))
        check("向右下拖动改变了裁切窗位置", after != before,
              "{} -> {}".format(before, after))
        check("水平位置确实变小（画面右移=看更靠左）",
              after[0] < before[0], "{:.3f} -> {:.3f}".format(before[0], after[0]))
        check("拖动范围被夹在 0~1", 0.0 <= after[0] <= 1.0 and 0.0 <= after[1] <= 1.0)
        check("滑块同步更新", abs(E.slider_offx.value() / 100.0 - after[0]) < 0.011,
              str(E.slider_offx.value()))

        state["step"] = 7
        QTimer.singleShot(300, step)

    else:
        print("\n" + "=" * 56)
        print("结论: {}".format("全部通过" if fail == 0 else "{} 项失败".format(fail)))
        app.quit()


QTimer.singleShot(2000, step)
app.exec()
sys.exit(1 if fail else 0)
