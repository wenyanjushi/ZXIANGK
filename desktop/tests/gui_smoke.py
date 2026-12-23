"""GUI 冒烟测试（offscreen）：启动窗口、导入照片、切换样式、截图。"""
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

app = QApplication(sys.argv)

from lightframe.fontsetup import register_app_fonts

print("font registered:", register_app_fonts(app))

# 测试只写临时配置，不碰用户真实的 %APPDATA%/LightFrame/config.json
import tempfile

from lightframe import appconfig as _cfg

_cfg.CONFIG_PATH = os.path.join(tempfile.gettempdir(), "lightframe_gui_test_config.json")

from lightframe.ui.main_window import MainWindow  # noqa: E402

TEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests", "test_z6iii.jpg")
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests", "out")
os.makedirs(OUT, exist_ok=True)

win = MainWindow()
win.show()
win.editor.add_photos([TEST])

state = {"step": 0}


def step():
    if state["step"] == 0:
        win.grab().save(os.path.join(OUT, "gui_default.png"))
        print("shot 1: default (classic_white)")
        # 模拟用户输入文字
        win.editor.edit_title.setText("湖岸黄昏")
        win.editor.edit_signature.setText("—— 丛哥")
        # 切到光影渐变
        win.editor.style_buttons["gradient"].click()
        state["step"] = 1
        QTimer.singleShot(1600, step)
    elif state["step"] == 1:
        win.grab().save(os.path.join(OUT, "gui_gradient.png"))
        print("shot 2: gradient + title")
        # 切到电影宽幕
        win.editor.style_buttons["cinema"].click()
        state["step"] = 2
        QTimer.singleShot(1600, step)
    elif state["step"] == 2:
        win.grab().save(os.path.join(OUT, "gui_cinema.png"))
        print("shot 3: cinema")
        # 导出当前，验证导出链路
        win.editor.combo_size.setCurrentIndex(2)  # 长边1080
        win.editor._do_export(TEST)
        out_jpg = os.path.join(OUT, "test_z6iii_光影框.jpg")
        print("export exists:", os.path.exists(out_jpg), os.path.getsize(out_jpg) if os.path.exists(out_jpg) else 0)
        state["step"] = 3
        QTimer.singleShot(300, step)
    else:
        app.quit()


QTimer.singleShot(2500, step)
app.exec()
print("smoke done")
