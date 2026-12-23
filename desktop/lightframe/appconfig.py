"""应用配置持久化（样式、文字、导出设置等）。

存放位置：%APPDATA%/LightFrame/config.json（打包后同样可用，无需写权限顾虑）。
"""
from __future__ import annotations

import json
import os

CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "LightFrame")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULTS = {
    "style": "classic_white",
    "pad_scale": 1.0,
    "photo_shadow": True,
    "title": "",
    "subtitle": "",
    "signature": "",
    "show_model": True,
    "show_lens": True,
    "show_focal": True,
    "show_aperture": True,
    "show_shutter": True,
    "show_iso": True,
    "show_date": True,
    "separator": "  ",
    "logo_mode": "auto",
    "logo_path": "",
    "logo_tint": "auto",
    "logo_replaces_model": True,   # 有 logo 时隐去机型文字（两者信息重复）
    "logo_position": "right",      # right | replace_model
    "bg_dim": 0.0,
    "text_color_mode": "auto",     # auto | dark | light（按背景亮度自动 / 手动覆盖）
    "export_conflict": "ask",      # ask | overwrite | rename
    "ratio_scope": "frame",        # frame=做成品的比例；photo=只裁中间照片
    "format": "jpg",
    "quality": 95,
    "output_dir": "",
    "theme": "auto",  # auto | light | dark
}


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    # 废弃字段迁移：文字描边功能已移除，旧配置里残留的键直接丢掉，
    # 否则 _persist() 会原样写回，配置里永远留着一个没人读的开关。
    cfg.pop("text_stroke", None)
    return cfg


def save_config(cfg: dict) -> None:
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
