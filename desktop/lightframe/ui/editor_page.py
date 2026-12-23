"""编辑页：左侧控制面板 + 中间实时预览 + 底部胶片条。

交互约定：
- 任何控件改动 -> 180ms 防抖后后台渲染预览（大图不卡 UI）
- 切换照片时，参数框自动填入该照片的 EXIF；手改后按照片记忆覆盖值
- 勾选框控制"是否显示该项"，文字框留空 = 用自动识别的值
"""
from __future__ import annotations

import io
import os

from PyQt6.QtCore import Qt, QThreadPool, QTimer, QSize
from PyQt6.QtGui import QIcon, QImage, QPixmap
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFileDialog, QProgressDialog,
    QLabel, QSizePolicy, QScrollArea, QToolButton, QFrame,
)

from qfluentwidgets import (
    ScrollArea, CardWidget, BodyLabel, StrongBodyLabel, CaptionLabel,
    LineEdit, ComboBox, CheckBox, SwitchButton, Slider, ToolButton,
    PrimaryPushButton, PushButton, TransparentToolButton, InfoBar, InfoBarPosition,
    FluentIcon, setTheme, Theme, MessageBox,
)

from pathlib import Path

from PIL import Image

from .. import appconfig, filters, presets, raw_reader, renderer, resources, transform
from ..renderer import FrameConfig, open_image
from ..exif_reader import brand_of, read_exif, read_shutter_count
from ..raw_reader import IMAGE_FILTER, is_supported_image
from .workers import PreviewRenderTask

STYLE_ORDER = ["classic_white", "classic_black", "polaroid", "cinema", "gradient", "blur", "hairline"]

EXIF_ROWS = [
    ("model", "机型", "show_model"),
    ("lens", "镜头", "show_lens"),
    ("focal", "焦距", "show_focal"),
    ("aperture", "光圈", "show_aperture"),
    ("shutter", "快门", "show_shutter"),
    ("iso", "ISO", "show_iso"),
    ("datetime", "时间", "show_date"),
]

SEPARATOR_LABELS = [("两个空格", "  "), ("· 圆点", " · "), ("| 竖线", " | "),
                    ("/ 斜杠", " / "), ("，逗号", "，")]

# IMAGE_FILTER 由 raw_reader 统一提供（含 RAW 扩展名），避免与拖拽白名单不一致

SIZE_OPTIONS = [("原图尺寸", 0), ("长边 2048", 2048), ("长边 1080", 1080)]

PREVIEW_MAX_EDGE = 1200

# 每张照片的调整初值（旋转/裁切/滤镜）
DEFAULT_ADJUST = {
    "quarter": 0, "angle": 0.0, "ratio": "orig",
    "offset_x": 0.5, "offset_y": 0.5,
    "filter": "none", "strength": 1.0,
}


class PreviewLabel(QLabel):
    """预览图：按住左键拖动可平移裁切窗（比来回拖两个滑块直观）。

    只有在确实存在裁切空间时才响应（选「原图」时没有可裁的余量）。
    """

    def __init__(self, page, text=""):
        super().__init__(text)
        self._page = page
        self._last = None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._page.can_drag_crop():
            self._last = (event.position().x(), event.position().y())
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._last is None:
            super().mouseMoveEvent(event)
            return
        x, y = event.position().x(), event.position().y()
        self._page.drag_crop(x - self._last[0], y - self._last[1])
        self._last = (x, y)
        event.accept()

    def mouseReleaseEvent(self, event):
        self._last = None
        self._page.update_crop_cursor()
        super().mouseReleaseEvent(event)


def _pil_to_pixmap(pil_image) -> QPixmap:
    data = pil_image.convert("RGB").tobytes()
    width, height = pil_image.size
    image = QImage(data, width, height, width * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(image.copy())


class EditorPage(QWidget):
    """主编辑界面。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("editorPage")
        # 关键：不开启 acceptDrops，dragEnterEvent / dropEvent 根本收不到事件
        self.setAcceptDrops(True)
        self.config = appconfig.load_config()

        self.photos: list[str] = []
        self.exif_cache: dict[str, dict] = {}
        self.overrides: dict[str, dict] = {}
        # 旋转/裁切/滤镜是「每张照片独立」的，按路径记在这里（与 EXIF 手改同一思路）
        self.adjusts: dict[str, dict] = {}
        self.info_cache: dict[str, dict] = {}
        self.current = -1

        self.render_gen = 0
        self._preview_pixmap: QPixmap | None = None
        self._tasks: list = []
        self._pending_info: dict = {}   # 当前这代预览任务的配色判定（worker 回填）

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(180)
        self._debounce.timeout.connect(self._dispatch_preview)

        self._build_ui()
        self._bind_events()
        self._apply_config_to_ui()

    # ================================================================ UI 构建

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(12)

        left = ScrollArea()
        left.setFixedWidth(420)
        left.setWidgetResizable(True)
        left.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left.setStyleSheet("ScrollArea { border: none; background: transparent; }")
        container = QWidget()
        left.setWidget(container)
        left_layout = QVBoxLayout(container)
        left_layout.setContentsMargins(0, 0, 4, 0)
        left_layout.setSpacing(10)

        left_layout.addWidget(self._build_style_card())
        left_layout.addWidget(self._build_adjust_card())
        left_layout.addWidget(self._build_filter_card())
        left_layout.addWidget(self._build_exif_card())
        left_layout.addWidget(self._build_text_card())
        left_layout.addWidget(self._build_logo_card())
        left_layout.addWidget(self._build_export_card())
        left_layout.addStretch(1)

        right = QVBoxLayout()
        right.setSpacing(8)
        right.addLayout(self._build_top_bar())
        right.addWidget(self._build_preview_area(), 1)
        right.addWidget(self._build_filmstrip())
        root.addWidget(left)
        root.addLayout(right, 1)

    # ---------------- 顶栏 ----------------

    def _build_top_bar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(8)

        self.btn_import = PrimaryPushButton(FluentIcon.ADD, "导入照片")
        self.btn_export_one = PushButton(FluentIcon.SAVE, "导出当前")
        self.btn_export_all = PushButton(FluentIcon.ALBUM, "导出全部")
        self.btn_clear = TransparentToolButton(FluentIcon.DELETE, "清空列表")
        self.btn_theme = TransparentToolButton(FluentIcon.BRUSH, "切换主题")
        self.btn_shutter = PushButton(FluentIcon.INFO, "快门次数")
        self.btn_shutter.setToolTip("查看相机累计机械快门释放次数与全部拍摄参数")

        bar.addWidget(self.btn_import)
        bar.addWidget(self.btn_export_one)
        bar.addWidget(self.btn_export_all)
        bar.addWidget(self.btn_shutter)
        bar.addWidget(self.btn_clear)
        bar.addStretch(1)
        bar.addWidget(self.btn_theme)
        return bar

    # ---------------- 样式卡片 ----------------

    def _build_style_card(self) -> QWidget:
        card = CardWidget()
        card.setLayout(QVBoxLayout())
        lay = card.layout()
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        lay.addWidget(StrongBodyLabel("边框样式"))

        grid = QGridLayout()
        grid.setSpacing(6)
        self.style_buttons: dict[str, ToolButton] = {}
        for i, key in enumerate(STYLE_ORDER):
            btn = ToolButton()
            btn.setText(presets.PRESETS[key]["name"])
            btn.setCheckable(True)
            btn.setMinimumHeight(36)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setStyleSheet(
                "ToolButton { border: 1px solid transparent; border-radius: 6px; }"
                "ToolButton:hover { border: 1px solid rgba(128,128,128,0.45); }"
                "ToolButton:checked { border: 1px solid #0078d4; background: rgba(0,120,212,0.14); }"
            )
            self.style_buttons[key] = btn
            grid.addWidget(btn, i // 2, i % 2)
        lay.addLayout(grid)

        # 边距缩放
        row = QHBoxLayout()
        row.addWidget(BodyLabel("留白大小"))
        self.slider_pad = Slider(Qt.Orientation.Horizontal)
        self.slider_pad.setRange(60, 160)
        self.slider_pad.setFixedWidth(180)
        self.lbl_pad = CaptionLabel("100%")
        self.lbl_pad.setFixedWidth(44)
        row.addWidget(self.slider_pad)
        row.addWidget(self.lbl_pad)
        lay.addLayout(row)

        # 照片投影
        row2 = QHBoxLayout()
        row2.addWidget(BodyLabel("照片投影"))
        row2.addStretch(1)
        self.switch_shadow = SwitchButton()
        row2.addWidget(self.switch_shadow)
        lay.addLayout(row2)

        # 背景压暗（渐变/毛玻璃时提高文字对比度）
        row3 = QHBoxLayout()
        row3.addWidget(BodyLabel("背景压暗"))
        self.slider_dim = Slider(Qt.Orientation.Horizontal)
        self.slider_dim.setRange(0, 50)
        self.slider_dim.setFixedWidth(180)
        self.lbl_dim = CaptionLabel("0%")
        self.lbl_dim.setFixedWidth(44)
        row3.addWidget(self.slider_dim)
        row3.addWidget(self.lbl_dim)
        lay.addLayout(row3)
        return card

    # ---------------- 通用行构件 ----------------

    def _caption(self, text: str) -> QLabel:
        """说明文字的统一样式：自动换行 + 不撑宽父容器。

        左侧栏是固定 420px、且关掉了横向滚动条。不换行的长标签会把卡片顶宽，
        右侧的开关 / 按钮就被挤出可视区看不见了（踩过一次，别再犯）。
        """
        label = CaptionLabel(text)
        label.setWordWrap(True)
        label.setMinimumWidth(0)
        return label

    def _slider_row(self, layout, text: str, lo: int, hi: int, initial: str):
        row = QHBoxLayout()
        lab = BodyLabel(text)
        lab.setFixedWidth(64)
        slider = Slider(Qt.Orientation.Horizontal)
        slider.setRange(lo, hi)
        slider.setFixedWidth(160)
        value = CaptionLabel(initial)
        value.setFixedWidth(46)
        row.addWidget(lab)
        row.addWidget(slider)
        row.addWidget(value)
        row.addStretch(1)
        layout.addLayout(row)
        return slider, value

    def _combo_row(self, layout, text: str, items):
        row = QHBoxLayout()
        lab = BodyLabel(text)
        lab.setFixedWidth(64)
        combo = ComboBox()
        combo.addItems(list(items))
        combo.setFixedWidth(140)
        row.addWidget(lab)
        row.addWidget(combo)
        row.addStretch(1)
        layout.addLayout(row)
        return combo

    # ---------------- 调整卡片（旋转 / 裁切） ----------------

    def _build_adjust_card(self) -> QWidget:
        card = CardWidget()
        card.setLayout(QVBoxLayout())
        lay = card.layout()
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        head.addWidget(StrongBodyLabel("调整（旋转 / 裁切）"))
        head.addStretch(1)
        self.btn_reset_adjust = TransparentToolButton(FluentIcon.CANCEL, "重置本张调整")
        head.addWidget(self.btn_reset_adjust)
        lay.addLayout(head)

        row = QHBoxLayout()
        self.btn_rot_left = PushButton("↺ 左转 90°")
        self.btn_rot_right = PushButton("↻ 右转 90°")
        self.lbl_quarter = CaptionLabel("已转 0°")
        for btn in (self.btn_rot_left, self.btn_rot_right):
            btn.setMinimumHeight(32)
        row.addWidget(self.btn_rot_left)
        row.addWidget(self.btn_rot_right)
        row.addWidget(self.lbl_quarter)
        row.addStretch(1)
        lay.addLayout(row)

        self.slider_angle, self.lbl_angle = self._slider_row(lay, "微调角度", -100, 100, "0.0°")
        self.combo_ratio = self._combo_row(lay, "裁切比例",
                                           [name for _k, name, _v in transform.RATIOS])
        self.combo_scope = self._combo_row(lay, "作用于", ["整个成品", "仅照片"])
        self.slider_offx, self.lbl_offx = self._slider_row(lay, "水平位置", 0, 100, "50%")
        self.slider_offy, self.lbl_offy = self._slider_row(lay, "垂直位置", 0, 100, "50%")
        lay.addWidget(self._caption(
            "选好比例后，可直接在预览图上拖动来选保留哪一块；「原图」不裁切，"
            "位置滑块会置灰"))
        return card

    # ---------------- 滤镜卡片 ----------------

    def _build_filter_card(self) -> QWidget:
        card = CardWidget()
        card.setLayout(QVBoxLayout())
        lay = card.layout()
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        lay.addWidget(StrongBodyLabel("滤镜"))
        self.combo_filter = self._combo_row(lay, "预  设",
                                            [filters.name_of(k) for k in filters.ORDER])
        self.slider_fstrength, self.lbl_fstrength = self._slider_row(lay, "强  度", 0, 100, "100%")
        lay.addWidget(self._caption("轻量调色，只动整体观感；直出满意就留在「原片」"))
        return card

    # ---------------- 参数卡片 ----------------

    def _build_exif_card(self) -> QWidget:
        card = CardWidget()
        card.setLayout(QVBoxLayout())
        lay = card.layout()
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)

        head = QHBoxLayout()
        head.addWidget(StrongBodyLabel("拍摄参数（自动识别，可手改）"))
        head.addStretch(1)
        lay.addLayout(head)
        lay.addWidget(self._caption("勾选 = 显示在成品上；文字框留空 = 用自动识别的值"))

        self.exif_edits: dict[str, LineEdit] = {}
        self.exif_checks: dict[str, CheckBox] = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        for i, (field, label, show_key) in enumerate(EXIF_ROWS):
            check = CheckBox()
            check.setChecked(True)
            check.setFixedWidth(20)
            lab = BodyLabel(label)
            lab.setFixedWidth(52)
            edit = LineEdit()
            edit.setClearButtonEnabled(True)
            grid.addWidget(check, i, 0)
            grid.addWidget(lab, i, 1)
            grid.addWidget(edit, i, 2)
            self.exif_edits[field] = edit
            self.exif_checks[field] = check
        lay.addLayout(grid)

        row = QHBoxLayout()
        row.addWidget(BodyLabel("参数分隔符"))
        self.combo_sep = ComboBox()
        for label, _value in SEPARATOR_LABELS:
            self.combo_sep.addItem(label)
        self.combo_sep.setFixedWidth(140)
        row.addWidget(self.combo_sep)
        row.addStretch(1)
        lay.addLayout(row)
        return card

    # ---------------- 文字卡片 ----------------

    def _build_text_card(self) -> QWidget:
        card = CardWidget()
        card.setLayout(QVBoxLayout())
        lay = card.layout()
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        lay.addWidget(StrongBodyLabel("自定义文字"))

        self.edit_title = self._text_row(lay, "主标题", "如：秋色湖岸")
        self.edit_subtitle = self._text_row(lay, "副标题", "如：2026 秋 · 青海湖")
        self.edit_signature = self._text_row(lay, "署  名", "如：—— 丛哥")

        # 文字配色：自动识别底部背景明暗，只切黑字 / 白字，不加描边
        self.combo_text_mode = self._combo_row(
            lay, "文字配色", ["自动识别背景", "强制深色文字", "强制浅色文字"])
        lay.addWidget(self._caption(
            "自动识别底部背景明暗：浅底用黑字，深底用白字，文字不加描边。"
            "毛玻璃 / 渐变背景若局部明暗不均，用「背景压暗」滑块调整。"
            "本次实际判定显示在预览图下方的状态栏里"))
        return card

    def _text_row(self, layout, label: str, placeholder: str) -> LineEdit:
        row = QHBoxLayout()
        lab = BodyLabel(label)
        lab.setFixedWidth(52)
        edit = LineEdit()
        edit.setPlaceholderText(placeholder)
        edit.setClearButtonEnabled(True)
        row.addWidget(lab)
        row.addWidget(edit)
        layout.addLayout(row)
        return edit

    # ---------------- Logo 卡片 ----------------

    def _build_logo_card(self) -> QWidget:
        card = CardWidget()
        card.setLayout(QVBoxLayout())
        lay = card.layout()
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        lay.addWidget(StrongBodyLabel("Logo"))

        row = QHBoxLayout()
        row.addWidget(BodyLabel("来  源"))
        self.combo_logo_mode = ComboBox()
        self.combo_logo_mode.addItems(["自动识别（机型优先）", "不使用", "自定义图片"])
        self.combo_logo_mode.setFixedWidth(160)
        row.addWidget(self.combo_logo_mode)
        row.addStretch(1)
        lay.addLayout(row)

        row2 = QHBoxLayout()
        row2.addWidget(BodyLabel("自定义"))
        self.edit_logo_path = LineEdit()
        self.edit_logo_path.setReadOnly(True)
        self.edit_logo_path.setMinimumWidth(0)      # 允许被压缩，别把「浏览…」挤出去
        self.edit_logo_path.setPlaceholderText("未选择")
        self.btn_logo_browse = PushButton(FluentIcon.FOLDER, "浏览…")
        self.btn_logo_browse.setFixedWidth(90)
        row2.addWidget(self.edit_logo_path)
        row2.addWidget(self.btn_logo_browse)
        lay.addLayout(row2)

        # 也可以直接从内置素材库里挑一个（不必去翻本地文件）
        row2b = QHBoxLayout()
        row2b.addWidget(BodyLabel("素材库"))
        self.combo_logo_lib = ComboBox()
        self.combo_logo_lib.addItem("从素材库选…")
        for _name in renderer.available_logo_names():
            self.combo_logo_lib.addItem(_name)
        self.combo_logo_lib.setFixedWidth(160)
        row2b.addWidget(self.combo_logo_lib)
        row2b.addStretch(1)
        lay.addLayout(row2b)

        row3 = QHBoxLayout()
        row3.addWidget(BodyLabel("颜  色"))
        self.combo_logo_tint = ComboBox()
        self.combo_logo_tint.addItems(["自动", "纯黑", "纯白", "原色"])
        self.combo_logo_tint.setFixedWidth(140)
        row3.addWidget(self.combo_logo_tint)
        row3.addStretch(1)
        lay.addLayout(row3)

        row_pos = QHBoxLayout()
        row_pos.addWidget(BodyLabel("位  置"))
        self.combo_logo_pos = ComboBox()
        self.combo_logo_pos.addItems(["右侧", "替换机型文字"])
        self.combo_logo_pos.setFixedWidth(160)
        row_pos.addWidget(self.combo_logo_pos)
        row_pos.addStretch(1)
        lay.addLayout(row_pos)

        row4 = QHBoxLayout()
        row4.addWidget(BodyLabel("机型文字"))
        self.switch_logo_replace = SwitchButton()
        self.switch_logo_replace.setChecked(True)
        row4.addStretch(1)
        row4.addWidget(self.switch_logo_replace)
        lay.addLayout(row4)

        # 当前实际生效的 Logo —— 光看下拉框容易搞不清到底用了哪个
        self.lbl_logo_current = CaptionLabel("当前：—")
        self.lbl_logo_current.setWordWrap(True)
        self.lbl_logo_current.setMinimumWidth(0)
        lay.addWidget(self.lbl_logo_current)

        lay.addWidget(self._caption(
            "「来源」决定用哪张图；「机型文字」只决定参数行要不要写机型名"))
        return card

    # ---------------- 导出卡片 ----------------

    def _build_export_card(self) -> QWidget:
        card = CardWidget()
        card.setLayout(QVBoxLayout())
        lay = card.layout()
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        lay.addWidget(StrongBodyLabel("导出"))

        row = QHBoxLayout()
        row.addWidget(BodyLabel("格  式"))
        self.combo_format = ComboBox()
        self.combo_format.addItems(["JPG（体积小）", "PNG（无损）"])
        self.combo_format.setFixedWidth(140)
        row.addWidget(self.combo_format)
        row.addWidget(BodyLabel("质量"))
        self.slider_quality = Slider(Qt.Orientation.Horizontal)
        self.slider_quality.setRange(80, 100)
        self.slider_quality.setFixedWidth(120)
        self.lbl_quality = CaptionLabel("95")
        self.lbl_quality.setFixedWidth(30)
        row.addWidget(self.slider_quality)
        row.addWidget(self.lbl_quality)
        row.addStretch(1)
        lay.addLayout(row)

        row2 = QHBoxLayout()
        row2.addWidget(BodyLabel("尺  寸"))
        self.combo_size = ComboBox()
        for label, _value in SIZE_OPTIONS:
            self.combo_size.addItem(label)
        self.combo_size.setFixedWidth(140)
        row2.addWidget(self.combo_size)
        row2.addStretch(1)
        lay.addLayout(row2)

        row2b = QHBoxLayout()
        row2b.addWidget(BodyLabel("重名时"))
        self.combo_conflict = ComboBox()
        self.combo_conflict.addItems(["询问我", "直接覆盖", "自动重命名"])
        self.combo_conflict.setFixedWidth(140)
        row2b.addWidget(self.combo_conflict)
        row2b.addStretch(1)
        lay.addLayout(row2b)

        row3 = QHBoxLayout()
        row3.addWidget(BodyLabel("输出目录"))
        self.edit_outdir = LineEdit()
        self.edit_outdir.setReadOnly(True)
        self.edit_outdir.setPlaceholderText("默认：照片所在目录")
        self.btn_outdir = PushButton(FluentIcon.FOLDER, "浏览…")
        self.btn_outdir.setFixedWidth(90)
        row3.addWidget(self.edit_outdir)
        row3.addWidget(self.btn_outdir)
        lay.addLayout(row3)
        return card

    # ---------------- 预览区 ----------------

    def _build_preview_area(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        self.preview_label = PreviewLabel(self, "拖入照片，或点左上角「导入照片」")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumSize(420, 300)
        self.preview_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.preview_label.setStyleSheet(
            "QLabel { border: 1px solid rgba(128,128,128,0.35); border-radius: 8px; }"
        )
        self.preview_info = CaptionLabel("")
        self.preview_info.setWordWrap(True)
        self.preview_info.setMinimumWidth(0)
        self.preview_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.preview_label, 1)
        lay.addWidget(self.preview_info)
        return box

    # ---------------- 胶片条 ----------------

    def _build_filmstrip(self) -> QWidget:
        box = QWidget()
        box.setFixedHeight(132)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)

        strip = QScrollArea()
        strip.setFixedHeight(116)
        strip.setWidgetResizable(True)
        strip.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        strip.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        self.strip_container = QWidget()
        self.strip_layout = QHBoxLayout(self.strip_container)
        self.strip_layout.setContentsMargins(2, 2, 2, 2)
        self.strip_layout.setSpacing(8)
        self.strip_layout.addStretch(1)
        strip.setWidget(self.strip_container)
        lay.addWidget(strip)

        self.strip_hint = CaptionLabel("")
        lay.addWidget(self.strip_hint)
        return box

    # ================================================================ 事件绑定

    def _bind_events(self):
        self.btn_import.clicked.connect(self.import_photos)
        self.btn_export_one.clicked.connect(self.export_current)
        self.btn_export_all.clicked.connect(self.export_all)
        self.btn_shutter.clicked.connect(self.show_shutter_dialog)
        self.btn_clear.clicked.connect(self.clear_photos)
        self.btn_theme.clicked.connect(self.cycle_theme)
        self.btn_logo_browse.clicked.connect(self.browse_logo)
        self.btn_outdir.clicked.connect(self.browse_outdir)

        # 调整（旋转 / 裁切）—— 只影响本张照片，不需要写全局配置
        self.btn_rot_left.clicked.connect(lambda: self._rotate_step(-1))
        self.btn_rot_right.clicked.connect(lambda: self._rotate_step(1))
        self.btn_reset_adjust.clicked.connect(self._reset_adjust)
        self.slider_angle.valueChanged.connect(self._on_angle_changed)
        self.combo_ratio.currentIndexChanged.connect(self._on_ratio_changed)
        self.slider_offx.valueChanged.connect(self._on_offset_changed)
        self.slider_offy.valueChanged.connect(self._on_offset_changed)
        # 滤镜
        self.combo_filter.currentIndexChanged.connect(self._on_filter_changed)
        self.slider_fstrength.valueChanged.connect(self._on_fstrength_changed)

        for key, btn in self.style_buttons.items():
            btn.clicked.connect(lambda _checked, k=key: self._on_style_clicked(k))
        self.slider_pad.valueChanged.connect(self._on_pad_changed)
        self.slider_dim.valueChanged.connect(self._on_dim_changed)
        self.switch_shadow.checkedChanged.connect(self._on_control_changed)
        self.slider_quality.valueChanged.connect(self._on_quality_changed)

        for field, edit in self.exif_edits.items():
            edit.textEdited.connect(lambda _t, f=field: self._on_exif_edited(f))
            edit.textChanged.connect(self._on_control_changed)
        for field, check in self.exif_checks.items():
            check.clicked.connect(self._on_control_changed)

        self.edit_title.textChanged.connect(self._on_control_changed)
        self.edit_subtitle.textChanged.connect(self._on_control_changed)
        self.edit_signature.textChanged.connect(self._on_control_changed)
        self.combo_text_mode.currentIndexChanged.connect(self._on_control_changed)
        self.combo_sep.currentIndexChanged.connect(self._on_control_changed)
        self.combo_logo_mode.currentIndexChanged.connect(self._on_control_changed)
        self.combo_logo_tint.currentIndexChanged.connect(self._on_control_changed)
        self.switch_logo_replace.checkedChanged.connect(self._on_control_changed)
        self.combo_logo_lib.currentIndexChanged.connect(self._on_logo_lib_changed)
        self.combo_logo_pos.currentIndexChanged.connect(self._on_control_changed)
        self.combo_scope.currentIndexChanged.connect(self._on_control_changed)
        self.combo_format.currentIndexChanged.connect(self._persist)
        self.combo_size.currentIndexChanged.connect(self._persist)

    # ================================================================ 配置 <-> UI

    def _apply_config_to_ui(self):
        cfg = self.config
        style = cfg.get("style", presets.DEFAULT_STYLE)
        self._set_style(style)

        self.slider_pad.setValue(int(cfg.get("pad_scale", 1.0) * 100))
        self.lbl_pad.setText("{}%".format(self.slider_pad.value()))
        self.switch_shadow.setChecked(bool(cfg.get("photo_shadow", True)))
        self.slider_dim.setValue(int(cfg.get("bg_dim", 0.0) * 100))
        self.lbl_dim.setText("{}%".format(self.slider_dim.value()))

        for field, _label, show_key in EXIF_ROWS:
            self.exif_checks[field].setChecked(bool(cfg.get(show_key, True)))
        sep_value = cfg.get("separator", "  ")
        for i, (_label, value) in enumerate(SEPARATOR_LABELS):
            if value == sep_value:
                self.combo_sep.setCurrentIndex(i)
                break

        self.edit_title.setText(cfg.get("title", ""))
        self.edit_subtitle.setText(cfg.get("subtitle", ""))
        self.edit_signature.setText(cfg.get("signature", ""))
        self.combo_text_mode.setCurrentIndex(
            {"auto": 0, "dark": 1, "light": 2}.get(cfg.get("text_color_mode", "auto"), 0))

        logo_mode = cfg.get("logo_mode", "auto")
        self.combo_logo_mode.setCurrentIndex({"auto": 0, "none": 1, "custom": 2}.get(logo_mode, 0))
        self.edit_logo_path.setText(cfg.get("logo_path", ""))
        tint = cfg.get("logo_tint", "auto")
        self.combo_logo_tint.setCurrentIndex({"auto": 0, "black": 1, "white": 2, "original": 3}.get(tint, 0))
        self.switch_logo_replace.setChecked(bool(cfg.get("logo_replaces_model", True)))
        self.combo_logo_pos.setCurrentIndex(
            {"right": 0, "replace_model": 1}.get(cfg.get("logo_position", "right"), 0))
        self.combo_conflict.setCurrentIndex(
            {"ask": 0, "overwrite": 1, "rename": 2}.get(cfg.get("export_conflict", "ask"), 0))
        self.combo_scope.setCurrentIndex(
            {"frame": 0, "photo": 1}.get(cfg.get("ratio_scope", "frame"), 0))

        self.combo_format.setCurrentIndex(0 if cfg.get("format", "jpg") == "jpg" else 1)
        self.slider_quality.setValue(int(cfg.get("quality", 95)))
        self.lbl_quality.setText(str(self.slider_quality.value()))
        size_value = cfg.get("export_size", 0)
        for i, (_label, value) in enumerate(SIZE_OPTIONS):
            if value == size_value:
                self.combo_size.setCurrentIndex(i)
                break
        self.edit_outdir.setText(cfg.get("output_dir", ""))

        self.apply_theme(cfg.get("theme", "auto"))
        self._update_logo_status()

    def _set_style(self, key: str):
        if key not in self.style_buttons:
            key = presets.DEFAULT_STYLE
        for k, btn in self.style_buttons.items():
            btn.setChecked(k == key)

    def _collect_cfg(self) -> FrameConfig:
        sep_value = SEPARATOR_LABELS[self.combo_sep.currentIndex()][1]
        manual = {}
        if self.current >= 0:
            manual = self.overrides.get(self.photos[self.current], {})
        adj = self._current_adjust()
        tf = transform.Transform(
            quarter=int(adj.get("quarter", 0)),
            angle=float(adj.get("angle", 0.0)),
            ratio=str(adj.get("ratio", "orig")),
            offset_x=float(adj.get("offset_x", 0.5)),
            offset_y=float(adj.get("offset_y", 0.5)),
        )
        return FrameConfig(
            style=self._current_style(),
            pad_scale=self.slider_pad.value() / 100.0,
            photo_shadow=self.switch_shadow.isChecked(),
            title=self.edit_title.text().strip(),
            subtitle=self.edit_subtitle.text().strip(),
            signature=self.edit_signature.text().strip(),
            show_model=self.exif_checks["model"].isChecked(),
            show_lens=self.exif_checks["lens"].isChecked(),
            show_focal=self.exif_checks["focal"].isChecked(),
            show_aperture=self.exif_checks["aperture"].isChecked(),
            show_shutter=self.exif_checks["shutter"].isChecked(),
            show_iso=self.exif_checks["iso"].isChecked(),
            show_date=self.exif_checks["datetime"].isChecked(),
            separator=sep_value,
            logo_mode=["auto", "none", "custom"][self.combo_logo_mode.currentIndex()],
            logo_path=self.edit_logo_path.text().strip(),
            logo_tint=["auto", "black", "white", "original"][self.combo_logo_tint.currentIndex()],
            logo_replaces_model=self.switch_logo_replace.isChecked(),
            logo_position=["right", "replace_model"][self.combo_logo_pos.currentIndex()],
            ratio_scope=["frame", "photo"][self.combo_scope.currentIndex()],
            text_color_mode=["auto", "dark", "light"][self.combo_text_mode.currentIndex()],
            manual_exif=manual,
            bg_dim=self.slider_dim.value() / 100.0,
            transform=tf,
            filter_key=str(adj.get("filter", "none")),
            filter_strength=float(adj.get("strength", 1.0)),
        )

    def _current_style(self) -> str:
        for key, btn in self.style_buttons.items():
            if btn.isChecked():
                return key
        return presets.DEFAULT_STYLE

    def _persist(self, *_args):
        cfg = dict(self.config)
        cfg.update({
            "style": self._current_style(),
            "pad_scale": self.slider_pad.value() / 100.0,
            "photo_shadow": self.switch_shadow.isChecked(),
            "bg_dim": self.slider_dim.value() / 100.0,
            "title": self.edit_title.text().strip(),
            "subtitle": self.edit_subtitle.text().strip(),
            "signature": self.edit_signature.text().strip(),
            "show_model": self.exif_checks["model"].isChecked(),
            "show_lens": self.exif_checks["lens"].isChecked(),
            "show_focal": self.exif_checks["focal"].isChecked(),
            "show_aperture": self.exif_checks["aperture"].isChecked(),
            "show_shutter": self.exif_checks["shutter"].isChecked(),
            "show_iso": self.exif_checks["iso"].isChecked(),
            "show_date": self.exif_checks["datetime"].isChecked(),
            "separator": SEPARATOR_LABELS[self.combo_sep.currentIndex()][1],
            "logo_mode": ["auto", "none", "custom"][self.combo_logo_mode.currentIndex()],
            "logo_path": self.edit_logo_path.text().strip(),
            "logo_tint": ["auto", "black", "white", "original"][self.combo_logo_tint.currentIndex()],
            "logo_replaces_model": self.switch_logo_replace.isChecked(),
            "logo_position": ["right", "replace_model"][self.combo_logo_pos.currentIndex()],
            "export_conflict": ["ask", "overwrite", "rename"][self.combo_conflict.currentIndex()],
            "ratio_scope": ["frame", "photo"][self.combo_scope.currentIndex()],
            "text_color_mode": ["auto", "dark", "light"][self.combo_text_mode.currentIndex()],
            "format": "png" if self.combo_format.currentIndex() == 1 else "jpg",
            "quality": self.slider_quality.value(),
            "export_size": SIZE_OPTIONS[self.combo_size.currentIndex()][1],
            "output_dir": self.edit_outdir.text().strip(),
        })
        self.config = cfg
        appconfig.save_config(cfg)

    # ================================================================ 当前 Logo 反馈

    def _on_logo_lib_changed(self, index: int):
        """从内置素材库里挑一个 Logo —— 直接当成自定义图片用。"""
        if index <= 0:
            return
        name = self.combo_logo_lib.itemText(index)
        path = str(Path(resources.LOGOS_DIR) / "{}.png".format(name))
        if not os.path.exists(path):
            return
        self.edit_logo_path.setText(path)
        if self.combo_logo_mode.currentIndex() != 2:
            self.combo_logo_mode.setCurrentIndex(2)     # 信号会触发刷新
        else:
            self._on_control_changed()

    def _update_logo_status(self, *_args):
        """刷新「当前实际用的 Logo」提示。

        只盯下拉框很难确认到底生效的是哪个（自动识别还会分机型/品牌/文字三层兜底），
        直接把结论写出来，省得猜。
        """
        if not hasattr(self, "lbl_logo_current"):
            return

        mode = ["auto", "none", "custom"][self.combo_logo_mode.currentIndex()]
        if mode == "none":
            self.lbl_logo_current.setText("当前：不使用 Logo")
            return

        if mode == "custom":
            path = self.edit_logo_path.text().strip()
            if not path:
                self.lbl_logo_current.setText("当前：自定义 —— 还没选文件，成品上不会出现 Logo")
            elif not os.path.exists(path):
                self.lbl_logo_current.setText(
                    "当前：自定义 —— 文件不存在（{}）".format(os.path.basename(path)))
            else:
                self.lbl_logo_current.setText(
                    "当前：自定义 —— {}".format(os.path.basename(path)))
            return

        if self.current < 0:
            self.lbl_logo_current.setText("当前：自动识别（导入照片后才能确定用哪个）")
            return
        exif = self._current_exif()
        names = renderer._logo_names(exif)
        for name in names:
            if (Path(resources.LOGOS_DIR) / (name + ".png")).exists():
                kind = "机型" if " " in name else "品牌"
                self.lbl_logo_current.setText(
                    "当前：自动识别 —— 命中{}素材「{}」".format(kind, name))
                return
        brand = brand_of(exif.get("make", ""), exif.get("model", ""))
        self.lbl_logo_current.setText(
            "当前：自动识别 —— 素材库里没有「{}」，成品上用文字「{}」代替".format(
                names[0] if names else "该品牌", brand or "—"))

    # ================================================================ 每张照片的调整

    def _current_adjust(self) -> dict:
        """取当前照片的调整参数（没有就建一份默认值）。"""
        if self.current < 0:
            return dict(DEFAULT_ADJUST)
        return self.adjusts.setdefault(self.photos[self.current], dict(DEFAULT_ADJUST))

    def _load_adjust_to_ui(self, adj: dict):
        """把某张照片的调整回填到控件（屏蔽信号，避免触发连锁刷新）。"""
        widgets = (self.slider_angle, self.combo_ratio, self.slider_offx,
                   self.slider_offy, self.combo_filter, self.slider_fstrength)
        for w in widgets:
            w.blockSignals(True)
        try:
            angle = float(adj.get("angle", 0.0))
            self.slider_angle.setValue(int(round(angle * 10)))
            self.lbl_angle.setText("{:.1f}°".format(angle))

            ratio = adj.get("ratio", "orig")
            self.combo_ratio.setCurrentIndex(
                next((i for i, (k, _n, _v) in enumerate(transform.RATIOS) if k == ratio), 0))

            self.slider_offx.setValue(int(round(float(adj.get("offset_x", 0.5)) * 100)))
            self.slider_offy.setValue(int(round(float(adj.get("offset_y", 0.5)) * 100)))
            self.lbl_offx.setText("{}%".format(self.slider_offx.value()))
            self.lbl_offy.setText("{}%".format(self.slider_offy.value()))
            self._update_offset_enabled()

            fkey = adj.get("filter", "none")
            self.combo_filter.setCurrentIndex(
                filters.ORDER.index(fkey) if fkey in filters.ORDER else 0)
            self.slider_fstrength.setValue(int(round(float(adj.get("strength", 1.0)) * 100)))
            self.lbl_fstrength.setText("{}%".format(self.slider_fstrength.value()))

            self.lbl_quarter.setText("已转 {}°".format((int(adj.get("quarter", 0)) % 4) * 90))
        finally:
            for w in widgets:
                w.blockSignals(False)

    def _rotate_step(self, delta: int):
        if self.current < 0:
            return
        adj = self._current_adjust()
        adj["quarter"] = (int(adj.get("quarter", 0)) + delta) % 4
        self._load_adjust_to_ui(adj)
        self._schedule_preview()

    def _reset_adjust(self):
        if self.current < 0:
            return
        self.adjusts[self.photos[self.current]] = dict(DEFAULT_ADJUST)
        self._load_adjust_to_ui(DEFAULT_ADJUST)
        self._schedule_preview()

    def _on_angle_changed(self, value: int):
        if self.current < 0:
            return
        self._current_adjust()["angle"] = round(value / 10.0, 1)
        self.lbl_angle.setText("{:.1f}°".format(value / 10.0))
        self._schedule_preview()

    def _update_offset_enabled(self):
        """「原图」比例下没有裁切动作，位置滑块拖了也没效果 —— 直接置灰说明白。

        否则用户会以为滑块坏了（实测确认：ratio=orig 时不同 offset 输出完全一致）。
        """
        usable = self.combo_ratio.currentIndex() != 0        # 索引 0 = 原图
        for widget in (self.slider_offx, self.slider_offy, self.lbl_offx, self.lbl_offy):
            widget.setEnabled(usable)
        self.update_crop_cursor()

    # ---- 拖动预览平移裁切窗（公开给 PreviewLabel 调用）----

    def can_drag_crop(self) -> bool:
        return (self.current >= 0
                and self.combo_ratio.currentIndex() != 0
                and self.preview_label.pixmap() is not None)

    def update_crop_cursor(self):
        if not hasattr(self, "preview_label"):
            return
        self.preview_label.setCursor(Qt.CursorShape.OpenHandCursor
                                     if self.can_drag_crop() else Qt.CursorShape.ArrowCursor)

    def drag_crop(self, dx: float, dy: float):
        """把拖动像素量换算成裁切窗位移：拖过整幅宽度 ≈ 走完整个可选范围。"""
        if self.current < 0:
            return
        adj = self._current_adjust()
        width = max(1.0, float(self.preview_label.width()))
        height = max(1.0, float(self.preview_label.height()))
        # 画面往右拖 = 想看到更靠左的部分，所以 offset 反向
        adj["offset_x"] = min(1.0, max(0.0, float(adj.get("offset_x", 0.5)) - dx / width))
        adj["offset_y"] = min(1.0, max(0.0, float(adj.get("offset_y", 0.5)) - dy / height))
        self._load_adjust_to_ui(adj)
        self._schedule_preview()

    def _on_ratio_changed(self, index: int):
        if self.current < 0 or not (0 <= index < len(transform.RATIOS)):
            return
        self._current_adjust()["ratio"] = transform.RATIOS[index][0]
        self._update_offset_enabled()
        self._schedule_preview()

    def _on_offset_changed(self, *_args):
        if self.current < 0:
            return
        adj = self._current_adjust()
        adj["offset_x"] = self.slider_offx.value() / 100.0
        adj["offset_y"] = self.slider_offy.value() / 100.0
        self.lbl_offx.setText("{}%".format(self.slider_offx.value()))
        self.lbl_offy.setText("{}%".format(self.slider_offy.value()))
        self._schedule_preview()

    def _on_filter_changed(self, index: int):
        if self.current < 0 or not (0 <= index < len(filters.ORDER)):
            return
        self._current_adjust()["filter"] = filters.ORDER[index]
        self._schedule_preview()

    def _on_fstrength_changed(self, value: int):
        if self.current < 0:
            return
        self._current_adjust()["strength"] = value / 100.0
        self.lbl_fstrength.setText("{}%".format(value))
        self._schedule_preview()

    # ================================================================ 照片信息（状态栏）

    def _photo_info(self, path: str) -> dict:
        """原图尺寸 / 文件体积 / 快门数（带缓存，只在第一次读盘）。"""
        cached = self.info_cache.get(path)
        if cached is not None:
            return cached

        info = {"w": 0, "h": 0, "mb": 0.0, "shutter": None}
        try:
            info["mb"] = os.path.getsize(path) / 1048576.0
        except OSError:
            pass

        w = h = 0
        try:
            if raw_reader.is_raw(path):
                blob = raw_reader.embedded_jpeg(path)
                if blob:
                    with Image.open(io.BytesIO(blob)) as im:
                        w, h = im.size
                if raw_reader.read_orientation(path) in (5, 6, 7, 8):
                    w, h = h, w
            else:
                with Image.open(path) as im:
                    w, h = im.size
                    if im.getexif().get(0x0112) in (5, 6, 7, 8):
                        w, h = h, w
        except Exception:  # noqa: BLE001
            pass
        info["w"], info["h"] = w, h

        try:
            info["shutter"] = read_shutter_count(path)
        except Exception:  # noqa: BLE001
            info["shutter"] = None

        self.info_cache[path] = info
        return info

    def _update_info_label(self, preview_size=None):
        """状态栏：文件名 · 原图尺寸 · 体积 · 快门数（· 预览尺寸）"""
        if self.current < 0:
            self.preview_info.setText("")
            return
        path = self.photos[self.current]
        info = self._photo_info(path)
        parts = [os.path.basename(path)]
        if info["w"]:
            parts.append("{}×{}".format(info["w"], info["h"]))
        if info["mb"]:
            parts.append("{:.1f} MB".format(info["mb"]))
        parts.append("快门 {} 次".format(info["shutter"])
                     if info["shutter"] is not None else "快门 —")
        if preview_size:
            parts.append("预览 {}×{}".format(*preview_size))
        # 文字配色判定并进这唯一一次 setText —— 不额外触发界面刷新
        # （offscreen Qt 下，渲染回调里多一次 setText 会导致进程退出码异常）
        if preview_size and self._pending_info.get("label"):
            parts.append(self._pending_info["label"])
        self.preview_info.setText(" · ".join(parts))

    # ================================================================ 机械快门次数

    def show_shutter_dialog(self):
        """顶栏「快门次数」按钮：相机累计机械快门释放次数 + 全部拍摄参数。"""
        from .shutter_dialog import ShutterDialog

        path = self.photos[self.current] if 0 <= self.current < len(self.photos) else None
        ShutterDialog(self, path).exec()

    # ================================================================ 照片管理

    def import_photos(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "选择照片", "", IMAGE_FILTER)
        if paths:
            self.add_photos(paths)

    def add_photos(self, paths: list[str]):
        added = False
        for path in paths:
            if not os.path.isfile(path):
                continue
            if path not in self.photos:
                self.photos.append(path)
                self._add_thumb(path)
                added = True
        if added:
            self._update_strip_hint()
            # 自动选中第一张新导入的
            if self.current < 0:
                self.select_photo(0)
            else:
                self.select_photo(self.current)

    def _add_thumb(self, path: str):
        try:
            # 缩略图只要 200×150，给 max_edge 提示让 RAW 走降分辨率解码
            thumb_img = open_image(path, max_edge=320)
            thumb_img.thumbnail((200, 150))
            icon = QIcon(_pil_to_pixmap(thumb_img))
        except Exception:
            icon = QIcon()

        item = QWidget()
        item.setFixedSize(140, 104)
        row = QHBoxLayout(item)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        btn = ToolButton()
        btn.setObjectName("thumbBtn")
        btn.setIcon(icon)
        btn.setIconSize(QSize(128, 88))
        btn.setText(os.path.basename(path))
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setCheckable(True)
        btn.setFixedSize(140, 104)
        btn.setStyleSheet(
            "ToolButton { border: 2px solid transparent; border-radius: 6px; }"
            "ToolButton:checked { border: 2px solid #0078d4; }"
        )
        btn.clicked.connect(lambda _c, p=path: self.select_photo(self.photos.index(p)))
        row.addWidget(btn)

        close = TransparentToolButton(FluentIcon.CANCEL)
        close.setFixedSize(22, 22)
        close.setToolTip("移除这张")
        close.clicked.connect(lambda _c, p=path: self.remove_photo(p))
        row.addWidget(close, alignment=Qt.AlignmentFlag.AlignTop)

        count = self.strip_layout.count()
        self.strip_layout.insertWidget(count - 1, item)

    def _update_strip_hint(self):
        self.strip_hint.setText("共 {} 张 · 点缩略图切换编辑对象".format(len(self.photos)))

    def remove_photo(self, path: str):
        if path not in self.photos:
            return
        idx = self.photos.index(path)
        self.photos.pop(idx)
        # 重建胶片条（简单可靠）
        for i in reversed(range(self.strip_layout.count() - 1)):
            widget = self.strip_layout.itemAt(i).widget()
            if widget is not None:
                widget.deleteLater()
        for p in self.photos:
            self._add_thumb(p)
        if not self.photos:
            self.current = -1
            self._preview_pixmap = None
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText("拖入照片，或点左上角「导入照片」")
            self.preview_info.setText("")
        elif idx < self.current or self.current >= len(self.photos):
            self.select_photo(min(idx, len(self.photos) - 1))
        else:
            self.select_photo(self.current)
        self._update_strip_hint()

    def clear_photos(self):
        self.photos.clear()
        self.exif_cache.clear()
        self.overrides.clear()
        self.adjusts.clear()
        self.info_cache.clear()
        for i in reversed(range(self.strip_layout.count() - 1)):
            widget = self.strip_layout.itemAt(i).widget()
            if widget is not None:
                widget.deleteLater()
        self.current = -1
        self._preview_pixmap = None
        self.preview_label.setPixmap(QPixmap())
        self.preview_label.setText("拖入照片，或点左上角「导入照片」")
        self.preview_info.setText("")
        self._update_strip_hint()

    def select_photo(self, index: int):
        if not (0 <= index < len(self.photos)):
            return
        self.current = index
        path = self.photos[index]

        # 高亮胶片条
        for i in range(self.strip_layout.count() - 1):
            widget = self.strip_layout.itemAt(i).widget()
            if widget is None:
                continue
            btn = widget.findChild(ToolButton, "thumbBtn")
            if btn is not None:
                btn.setChecked(i == index)

        # 填充 EXIF 字段
        if path not in self.exif_cache:
            self.exif_cache[path] = read_exif(path)
        exif = self.exif_cache[path]
        overrides = self.overrides.get(path, {})
        for field, _label, _show in EXIF_ROWS:
            value = overrides.get(field) or exif.get(field, "")
            self.exif_edits[field].setText(value)

        # 回填该张照片的旋转 / 裁切 / 滤镜，并刷新状态栏（尺寸 / 体积 / 快门数）
        self._load_adjust_to_ui(self.adjusts.setdefault(path, dict(DEFAULT_ADJUST)))
        self._update_info_label()
        self._update_logo_status()

        self.preview_label.setText("")
        self._schedule_preview()

    # ================================================================ 预览渲染

    def _current_exif(self) -> dict:
        if self.current < 0:
            return {}
        path = self.photos[self.current]
        if path not in self.exif_cache:
            self.exif_cache[path] = read_exif(path)
        return self.exif_cache[path]

    def _schedule_preview(self):
        if self.current >= 0:
            self._debounce.start()

    def _dispatch_preview(self):
        if self.current < 0:
            return
        self.render_gen += 1
        gen = self.render_gen
        cfg = self._collect_cfg()
        task = PreviewRenderTask(gen, self.photos[self.current], cfg,
                                 self._current_exif(), PREVIEW_MAX_EDGE)
        task.signals.done.connect(self._on_render_done)
        task.signals.failed.connect(self._on_render_failed)
        self._pending_info = task.info   # 同一个 dict，worker 渲染完会写进去
        self._tasks.append(task)
        if len(self._tasks) > 8:
            self._tasks = self._tasks[-8:]
        QThreadPool.globalInstance().start(task)

    def _on_render_done(self, gen: int, data: bytes, width: int, height: int):
        if gen != self.render_gen:
            return  # 过期结果，丢弃
        image = QImage(data, width, height, width * 3, QImage.Format.Format_RGB888)
        self._preview_pixmap = QPixmap.fromImage(image.copy())
        self._update_preview_pixmap()
        if self.current >= 0:
            self._update_info_label(preview_size=(width, height))
            self.update_crop_cursor()

    def _on_render_failed(self, gen: int, message: str):
        if gen != self.render_gen:
            return
        self.preview_label.setText("渲染失败：{}".format(message))

    def _update_preview_pixmap(self):
        if self._preview_pixmap is None:
            return
        available = self.preview_label.size() - QSize(4, 4)
        if available.width() <= 0 or available.height() <= 0:
            return
        scaled = self._preview_pixmap.scaled(
            available, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.preview_label.setPixmap(scaled)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_preview_pixmap()

    # ================================================================ 控件回调

    def _on_style_clicked(self, key: str):
        self._set_style(key)
        self._on_control_changed()

    def _on_pad_changed(self, value: int):
        self.lbl_pad.setText("{}%".format(value))
        self._on_control_changed()

    def _on_dim_changed(self, value: int):
        self.lbl_dim.setText("{}%".format(value))
        self._on_control_changed()

    def _on_quality_changed(self, value: int):
        self.lbl_quality.setText(str(value))
        self._persist()

    def _on_exif_edited(self, field: str):
        if self.current < 0:
            return
        path = self.photos[self.current]
        self.overrides.setdefault(path, {})[field] = self.exif_edits[field].text().strip()

    def _on_control_changed(self, *_args):
        self._persist()
        self._update_logo_status()
        self._schedule_preview()

    # ================================================================ 主题

    def cycle_theme(self):
        order = ["auto", "light", "dark"]
        current = self.config.get("theme", "auto")
        nxt = order[(order.index(current) + 1) % len(order)]
        self.config["theme"] = nxt
        self.apply_theme(nxt)
        appconfig.save_config(self.config)

    def apply_theme(self, mode: str):
        try:
            setTheme({"auto": Theme.AUTO, "light": Theme.LIGHT, "dark": Theme.DARK}.get(mode, Theme.AUTO))
        except Exception:
            pass
        self.config["theme"] = mode

    # ================================================================ 导出

    def _output_dir(self, photo_path: str) -> str:
        out = self.edit_outdir.text().strip()
        return out if out else os.path.dirname(photo_path)

    def export_current(self):
        if self.current < 0:
            InfoBar.warning("还没有导入照片", "先导入一张照片再导出", parent=self,
                            position=InfoBarPosition.TOP_RIGHT, duration=2500)
            return
        photo = self.photos[self.current]
        conflict = self._decide_conflict([photo])
        if conflict is None:
            return
        try:
            out = self._do_export(photo, conflict)
            InfoBar.success("导出成功", os.path.basename(out), parent=self,
                            position=InfoBarPosition.TOP_RIGHT, duration=2500)
        except Exception as exc:  # noqa: BLE001
            InfoBar.error("导出失败", str(exc), parent=self,
                          position=InfoBarPosition.TOP_RIGHT, duration=4000)

    def _decide_conflict(self, photos: list):
        """导出前统一决定重名策略，返回 overwrite / rename；None 表示放弃导出。

        批量导出只问一次，避免每个文件弹一遍。
        """
        mode = ["ask", "overwrite", "rename"][self.combo_conflict.currentIndex()]
        if mode != "ask":
            return mode

        fmt = "png" if self.combo_format.currentIndex() == 1 else "jpg"
        existing = []
        for photo in photos:
            target = renderer.export_target(photo, self._output_dir(photo), fmt)
            if os.path.exists(target):
                existing.append(target)
        if not existing:
            return "overwrite"

        box = MessageBox(
            "文件已存在",
            "有 {} 个同名文件会被写入，例如：\n{}\n\n"
            "「覆盖」替换旧文件；「自动重命名」保留旧文件、新图另存为 _2。".format(
                len(existing), os.path.basename(existing[0])), self)
        box.yesButton.setText("覆盖")
        box.cancelButton.setText("自动重命名")
        return "overwrite" if box.exec() else "rename"

    def _do_export(self, photo: str, conflict: str = "overwrite") -> str:
        from ..renderer import export

        cfg = self._collect_cfg()
        fmt = "png" if self.combo_format.currentIndex() == 1 else "jpg"
        quality = self.slider_quality.value()
        max_edge = SIZE_OPTIONS[self.combo_size.currentIndex()][1]
        return export(photo, cfg, self._output_dir(photo), fmt=fmt, quality=quality,
                      max_edge=max_edge, conflict=conflict)

    def export_all(self):
        if not self.photos:
            InfoBar.warning("还没有导入照片", "先导入照片再导出", parent=self,
                            position=InfoBarPosition.TOP_RIGHT, duration=2500)
            return
        conflict = self._decide_conflict(self.photos)
        if conflict is None:
            return
        progress = QProgressDialog("正在批量导出…", "取消", 0, len(self.photos), self)
        progress.setWindowTitle("光影框")
        progress.setMinimumDuration(0)
        done, failed = 0, 0
        try:
            for i, photo in enumerate(self.photos):
                if progress.wasCanceled():
                    break
                progress.setValue(i)
                progress.setLabelText("正在导出：{}".format(os.path.basename(photo)))
                try:
                    self._do_export(photo, conflict)
                    done += 1
                except Exception:  # noqa: BLE001
                    failed += 1
            progress.setValue(len(self.photos))
        finally:
            progress.close()
        message = "成功 {} 张".format(done) + ("，失败 {} 张".format(failed) if failed else "")
        if failed:
            InfoBar.error("批量导出完成", message, parent=self,
                          position=InfoBarPosition.TOP_RIGHT, duration=4000)
        else:
            InfoBar.success("批量导出完成", message, parent=self,
                            position=InfoBarPosition.TOP_RIGHT, duration=3000)

    # ================================================================ 浏览目录

    def browse_logo(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择 Logo 图片", "",
                                              "图片 (*.png *.jpg *.jpeg *.webp *.svg)")
        if not path:
            return
        self.edit_logo_path.setText(path)
        # 选完文件必须把「来源」切到自定义 —— 否则用户以为选了就生效，
        # 实际仍在用自动识别的 Logo。这是最容易踩的一步。
        if self.combo_logo_mode.currentIndex() != 2:
            self.combo_logo_mode.setCurrentIndex(2)   # 信号会触发刷新
        else:
            self._on_control_changed()

    def browse_outdir(self):
        path = QFileDialog.getExistingDirectory(self, "选择输出目录", "")
        if path:
            self.edit_outdir.setText(path)
            self._persist()

    # ================================================================ 拖拽

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        # 不实现 dragMoveEvent 时，部分平台拖到一半会显示"禁止"光标
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        images = []
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if os.path.isdir(path):
                # 支持直接拖文件夹：取它以及下一级目录里的图片
                for entry in sorted(os.listdir(path)):
                    full = os.path.join(path, entry)
                    if os.path.isfile(full) and is_supported_image(full):
                        images.append(full)
                for entry in sorted(os.listdir(path)):
                    sub = os.path.join(path, entry)
                    if os.path.isdir(sub):
                        for name in sorted(os.listdir(sub)):
                            full = os.path.join(sub, name)
                            if os.path.isfile(full) and is_supported_image(full):
                                images.append(full)
            elif is_supported_image(path):
                images.append(path)
        if images:
            self.add_photos(images)
            event.acceptProposedAction()
