"""关于页：软件说明 + 借鉴致谢 + 已知限制。"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QWidget, QVBoxLayout

from qfluentwidgets import ScrollArea, CardWidget, BodyLabel, StrongBodyLabel, CaptionLabel, HyperlinkButton

from .. import APP_NAME, APP_NAME_EN, __version__


class AboutPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("aboutPage")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = ScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("ScrollArea { border: none; background: transparent; }")
        container = QWidget()
        scroll.setWidget(container)
        lay = QVBoxLayout(container)
        lay.setContentsMargins(24, 16, 24, 24)
        lay.setSpacing(14)

        lay.addWidget(StrongBodyLabel("{} {} v{}".format(APP_NAME, APP_NAME_EN, __version__)))
        lay.addWidget(BodyLabel(
            "给照片加光影边框的 Windows 小工具：自动读取相机 EXIF 参数，"
            "配 7 种边框样式、自定义文字与品牌 Logo，原图分辨率导出。\n"
            "所有处理都在本机完成，不联网、不上传照片。"))

        lay.addWidget(self._card("怎么用", [
            "1. 左上角「导入照片」（或直接把图片拖进窗口），自动识别机型/镜头/焦距/光圈/快门/ISO/时间；",
            "2. 左侧选边框样式，改留白、投影；",
            "3. 参数区可以手改任何字段，也可以取消勾选隐藏；文字区填标题/副标题/署名；",
            "4. 「导出当前」或「导出全部」，默认存到照片所在目录，文件名为「原名_光影框.jpg」。",
        ]))

        lay.addWidget(self._card("致谢（开源借鉴）", [
            "版式思路与脏字节处理借鉴 ppl42/exif-frame（MPL-2.0）；",
            "圆角相框 / 照片投影 / 模糊延伸背景的渲染机制借鉴 HuangNO1/stellar-neo（MIT）；",
            "主色提取生成和谐渐变的思路借鉴 Caismis/SimpleFrameMaker；",
            "界面使用 PyQt6-Fluent-Widgets；内置字体为 Noto Sans SC（SIL OFL）。",
            "另：GitHub 上的 stellar-neo 本身就是一个功能更全的同类 Windows 软件，可作备选。",
        ]))

        lay.addWidget(self._card("已知限制", [
            "尼康 RAW（NEF）等 RAW 格式暂不支持，请先用相机附送软件或 Lightroom 导出 JPG；",
            "内置 Logo 目前只有 Nikon 一张，其他品牌自动用加粗品牌名代替，"
            "也可以在 Logo 卡片里选「自定义图片」导入自己的；",
            "品牌 Logo 仅限个人作品展示使用，请勿商用。",
        ]))

        lay.addStretch(1)
        outer.addWidget(scroll)

    def _card(self, title: str, lines: list[str]) -> QWidget:
        card = CardWidget()
        card.setLayout(QVBoxLayout())
        lay = card.layout()
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(6)
        lay.addWidget(StrongBodyLabel(title))
        for line in lines:
            label = CaptionLabel(line)
            label.setWordWrap(True)
            lay.addWidget(label)
        return card
