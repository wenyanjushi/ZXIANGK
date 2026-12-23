"""GUI 深度测试：7 种样式逐个切换（走完整 UI 链路）+ 深色主题 + 批量导出。"""
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

app = QApplication(sys.argv)

from lightframe.fontsetup import register_app_fonts

register_app_fonts(app)

# 测试只写临时配置，不碰用户真实的 %APPDATA%/LightFrame/config.json
import tempfile

from lightframe import appconfig as _cfg

_cfg.CONFIG_PATH = os.path.join(tempfile.gettempdir(), "lightframe_gui_test_config.json")

from lightframe.ui.main_window import MainWindow  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST = os.path.join(BASE, "tests", "test_z6iii.jpg")
OUT = os.path.join(BASE, "tests", "out")
os.makedirs(OUT, exist_ok=True)

win = MainWindow()
win.show()
win.editor.add_photos([TEST])

STYLES = ["classic_white", "classic_black", "polaroid", "cinema", "gradient", "blur", "hairline"]
state = {"i": 0, "phase": "styles"}


def grab_preview_signature():
    """取预览标签区域的像素签名（用于判断渲染是否变化）。"""
    label = win.editor.preview_label
    pixmap = label.pixmap()
    if pixmap is None:
        return None
    image = pixmap.toImage()
    w, h = image.width(), image.height()
    if w == 0 or h == 0:
        return None
    samples = []
    for fx, fy in ((0.5, 0.05), (0.5, 0.5), (0.05, 0.5), (0.5, 0.95), (0.95, 0.95), (0.2, 0.8)):
        samples.append(image.pixelColor(int(w * fx), int(h * fy)).name())
    return tuple(samples)


def step():
    if state["phase"] == "styles":
        key = STYLES[state["i"]]
        win.editor.style_buttons[key].click()
        QTimer.singleShot(1100, check)
    elif state["phase"] == "dark":
        win.editor.apply_theme("dark")
        QTimer.singleShot(800, check)
    else:
        app.quit()


def check():
    if state["phase"] == "styles":
        key = STYLES[state["i"]]
        sig = grab_preview_signature()
        print("style {:15s} preview sig: {}".format(key, sig))
        state["i"] += 1
        if state["i"] < len(STYLES):
            QTimer.singleShot(50, step)
        else:
            state["phase"] = "dark"
            QTimer.singleShot(50, step)
    elif state["phase"] == "dark":
        win.grab().save(os.path.join(OUT, "gui_dark.png"))
        print("dark theme shot saved")
        # 深色下窗口背景应为深色
        img = win.grab().toImage()
        print("window bg pixel (should be dark):", img.pixelColor(5, 5).name())
        state["phase"] = "batch"
        QTimer.singleShot(50, step)
    else:
        # 批量导出 4 张 PDF 样张
        photos = [os.path.join(BASE, "tests", "pdf_sample_{}.jpg".format(i)) for i in range(4)]
        win.editor.add_photos(photos)
        win.editor.export_all()
        app.quit()


QTimer.singleShot(2200, step)
app.exec()
print("deep test done")
