"""主窗口：MSFluentWindow 外壳 + 导航。"""
from __future__ import annotations

import os

from PyQt6.QtCore import QThreadPool
from PyQt6.QtWidgets import QApplication
from qfluentwidgets import MSFluentWindow, FluentIcon, NavigationItemPosition, setTheme, Theme

from .. import APP_NAME, APP_NAME_EN, resources
from .editor_page import EditorPage
from .about_page import AboutPage


class MainWindow(MSFluentWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("{} {} - 照片光影边框工具".format(APP_NAME, APP_NAME_EN))
        # 双保险：拖到导航栏等编辑页之外的区域也能接住，转发给编辑页处理
        self.setAcceptDrops(True)

        icon_path = os.path.join(resources.BASE_DIR, "assets", "icon.ico")
        if os.path.exists(icon_path):
            from PyQt6.QtGui import QIcon

            self.setWindowIcon(QIcon(icon_path))

        self.editor = EditorPage(self)
        self.about = AboutPage(self)

        self.addSubInterface(self.editor, FluentIcon.CAMERA, "编辑")
        self.addSubInterface(self.about, FluentIcon.INFO, "关于",
                             position=NavigationItemPosition.BOTTOM)

        self.resize(1180, 800)
        self.setMinimumSize(960, 640)

        # Win11 云母效果（失败不影响使用）
        try:
            self.setMicaEffectEnabled(True)
        except Exception:
            pass

        # 应用已保存的主题
        theme = self.editor.config.get("theme", "auto")
        try:
            setTheme({"auto": Theme.AUTO, "light": Theme.LIGHT, "dark": Theme.DARK}.get(theme, Theme.AUTO))
        except Exception:
            pass

        self.editor.apply_theme(theme)

        # 退出时若还有预览渲染在后台线程里，等它收尾再放解释器拆除。
        # 否则 worker 会被硬杀，Qt/Python 混合拆除时进程退出码会异常（实测 127）。
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._wait_render_tasks)

    @staticmethod
    def _wait_render_tasks():
        QThreadPool.globalInstance().waitForDone(3000)

    # ---------------------------------------------------------------- 拖放转发

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.editor.dropEvent(event)
