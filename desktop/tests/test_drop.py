"""拖拽导入验证。

这条链路此前完全没有测试覆盖，导致 setAcceptDrops(True) 缺失的 bug 长期存在
（定义了 dragEnterEvent / dropEvent 但控件没开启接收，事件根本送不到）。
"""
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PyQt6.QtGui import QDropEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)

from lightframe.fontsetup import register_app_fonts  # noqa: E402

register_app_fonts(app)

# 测试只写临时配置，不碰用户真实的 %APPDATA%/LightFrame/config.json
import tempfile  # noqa: E402

from lightframe import appconfig as _cfg  # noqa: E402

_cfg.CONFIG_PATH = os.path.join(tempfile.gettempdir(), "lightframe_gui_test_config.json")

from lightframe.ui.main_window import MainWindow  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS_DIR = os.path.join(BASE, "tests")
SAMPLE = os.path.join(TESTS_DIR, "test_z6iii.jpg")

win = MainWindow()
win.show()
E = win.editor

fail = 0


def check(label, cond, detail=""):
    global fail
    if not cond:
        fail += 1
    print("  [{}] {} {}".format("OK  " if cond else "FAIL", label, detail))


_KEEPALIVE = []   # QDropEvent 不持有 QMimeData 的所有权，必须自己保活，
                  # 否则 mime 被 GC 后会变成悬空指针，进程静默崩溃（踩过）


def make_drop(paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
    _KEEPALIVE.append(mime)
    return QDropEvent(QPointF(60, 60), Qt.DropAction.CopyAction, mime,
                      Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)


print("=" * 62)
print("① 拖放是否已开启（这是之前失效的根因）")
check("编辑页 acceptDrops", E.acceptDrops())
check("主窗口 acceptDrops", win.acceptDrops())

print("\n② 拖入单张图片")
E.clear_photos()
E.dropEvent(make_drop([SAMPLE]))
check("导入 1 张", len(E.photos) == 1, "{} 张".format(len(E.photos)))

print("\n③ 拖入多张图片")
E.clear_photos()
E.dropEvent(make_drop([SAMPLE, SAMPLE]))
check("重复路径只收一次", len(E.photos) == 1, "{} 张".format(len(E.photos)))

print("\n④ 拖入文件夹")
E.clear_photos()
E.dropEvent(make_drop([TESTS_DIR]))
check("文件夹里的图片被扫出来", len(E.photos) >= 2, "{} 张".format(len(E.photos)))

print("\n⑤ 拖入非图片（应被忽略）")
E.clear_photos()
txt = os.path.join(BASE, "requirements.txt")
E.dropEvent(make_drop([txt]))
check("非图片不导入", len(E.photos) == 0, "{} 张".format(len(E.photos)))

print("\n⑥ 主窗口转发（拖到导航栏等区域）")
E.clear_photos()
win.dropEvent(make_drop([SAMPLE]))
check("转发到编辑页生效", len(E.photos) == 1, "{} 张".format(len(E.photos)))

print("\n⑦ 拖放后能正常渲染（不是只把路径塞进列表）")
E.clear_photos()
E.dropEvent(make_drop([SAMPLE]))
from lightframe import renderer  # noqa: E402
from lightframe.renderer import FrameConfig  # noqa: E402

img = renderer.render(E.photos[0], FrameConfig(style="classic_white"), max_edge=700)
check("拖入的照片能渲染", img.size[0] > 0, "{}x{}".format(*img.size))

E.clear_photos()
print("\n" + "=" * 62)
print("结论: {}".format("全部通过" if fail == 0 else "{} 项失败".format(fail)))
sys.exit(1 if fail else 0)
