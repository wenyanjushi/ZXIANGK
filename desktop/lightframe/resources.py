"""资源定位：兼容开发运行与 PyInstaller 打包后的路径。

frozen 时资源在 sys._MEIPASS 下；开发时在项目根目录。
"""
from __future__ import annotations

import os
import sys


def _base_dir() -> str:
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    # lightframe/resources.py -> 项目根（LightFrame/）
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


BASE_DIR = _base_dir()

FONTS_DIR = os.path.join(BASE_DIR, "assets", "fonts")
LOGOS_DIR = os.path.join(BASE_DIR, "assets", "logos")

FONT_REGULAR = os.path.join(FONTS_DIR, "NotoSansSC-Regular.otf")
FONT_BOLD = os.path.join(FONTS_DIR, "NotoSansSC-Bold.otf")

# 系统字体兜底顺序（打包机/用户机可能缺 assets 字体时）
SYSTEM_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",      # 微软雅黑
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\segoeui.ttf",   # Segoe UI（西文）
    r"C:\Windows\Fonts\arial.ttf",
]
