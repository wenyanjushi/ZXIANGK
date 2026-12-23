"""注册自带中文字体（Noto Sans SC），保证任何 Windows 机器上界面中文不变方框。"""
from __future__ import annotations

import os


def register_app_fonts(app) -> bool:
    """把 assets/fonts 下的 Noto Sans SC 注册为应用字体。返回是否成功。"""
    from PyQt6.QtGui import QFont, QFontDatabase

    from . import resources

    ok = False
    for font_name in ("NotoSansSC-Regular.otf", "NotoSansSC-Bold.otf"):
        font_path = os.path.join(resources.FONTS_DIR, font_name)
        if not os.path.exists(font_path):
            continue
        font_id = QFontDatabase.addApplicationFont(font_path)
        if font_id == -1:
            continue
        families = QFontDatabase.applicationFontFamilies(font_id)
        if families:
            app.setFont(QFont(families[0], 9))
            ok = True
    return ok
