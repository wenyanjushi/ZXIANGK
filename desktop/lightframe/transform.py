"""照片的方向校正与裁切（跑在滤镜与边框之前）。

处理顺序：90 度步进旋转 -> 微调角度摆正（自动去黑边）-> 按比例裁切。

关于「去黑边」
------------
微调角度用 `rotate(expand=True)` 会让画布变大、四角露出黑三角。本模块用
「与原图同比例的最大居中内接矩形」把它裁掉：对候选尺寸做四角逆旋转判定，
再二分收敛。这样摆正后画面完整、比例不变，只是边缘少了几个像素。
（预设的裁切比例若与原始比例一致，这一步和后面的裁切会自然合并。）
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Tuple

from PIL import Image

# (key, 显示名, 宽高比 w/h)；None = 不裁切
RATIOS: List[Tuple[str, str, Optional[float]]] = [
    ("orig", "原图", None),
    ("1:1", "1 : 1", 1.0),
    ("4:5", "4 : 5", 4 / 5),
    # 6 寸照片冲印尺寸 152×102mm，就是 3:2，直接标出来省得换算
    ("2:3", "6寸竖 (2:3)", 2 / 3),
    ("3:2", "6寸 (3:2)", 3 / 2),
    ("5:4", "5 : 4", 5 / 4),
    ("16:9", "16 : 9", 16 / 9),
    ("2.35:1", "2.35 : 1", 2.35),
]

RATIO_MAP = {k: v for k, _name, v in RATIOS}

MAX_ANGLE = 10.0          # 微调角度上限（度），两个方向
DEFAULT_RATIO = "orig"


@dataclass
class Transform:
    """单张照片的几何调整。全部为默认值时不做任何处理。"""

    quarter: int = 0          # 90 度步进次数 0~3（顺时针）
    angle: float = 0.0        # 微调角度（度），正值逆时针
    ratio: str = DEFAULT_RATIO
    # >0 时直接用它当裁切比例（由渲染层迭代求出，用于「让整个成品符合目标比例」）
    target_ratio: float = 0.0
    offset_x: float = 0.5     # 裁切窗中心，0=靠左 1=靠右
    offset_y: float = 0.5     # 0=靠上 1=靠下

    def is_identity(self) -> bool:
        return (self.quarter % 4 == 0 and abs(self.angle) < 0.01
                and self.ratio == DEFAULT_RATIO and self.target_ratio <= 0)


def _fits(kw: float, kh: float, w: float, h: float, angle_rad: float) -> bool:
    """kw×kh 的居中矩形（相对已旋转画布）四角逆旋转后是否都落在原图内。"""
    ca, sa = math.cos(-angle_rad), math.sin(-angle_rad)
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            x, y = sx * kw / 2.0, sy * kh / 2.0
            u = x * ca - y * sa
            v = x * sa + y * ca
            if abs(u) > w / 2.0 + 1e-6 or abs(v) > h / 2.0 + 1e-6:
                return False
    return True


def largest_inner_rect(w: int, h: int, angle_deg: float) -> Tuple[int, int]:
    """旋转 angle_deg 后，与原图同比例的最大居中内接矩形尺寸。"""
    if abs(angle_deg) < 0.01 or w <= 0 or h <= 0:
        return w, h
    a = math.radians(abs(angle_deg))
    lo, hi = 0.0, 1.0
    for _ in range(24):                        # 二分足够收敛到亚像素
        mid = (lo + hi) / 2.0
        if _fits(w * mid, h * mid, w, h, a):
            lo = mid
        else:
            hi = mid
    return max(1, int(w * lo)), max(1, int(h * lo))


def apply(img: Image.Image, tf: Optional[Transform] = None) -> Image.Image:
    """对照片应用几何调整，返回新图。"""
    if tf is None or tf.is_identity():
        return img

    out = img

    # 1) 90 度步进
    turns = tf.quarter % 4
    if turns == 1:
        out = out.transpose(Image.Transpose.ROTATE_270)   # 顺时针 90
    elif turns == 2:
        out = out.transpose(Image.Transpose.ROTATE_180)
    elif turns == 3:
        out = out.transpose(Image.Transpose.ROTATE_90)

    # 2) 微调角度（正向 angle 为逆时针，与 rotate() 的语义一致）
    if abs(tf.angle) >= 0.01:
        rotated = out.rotate(tf.angle, resample=Image.Resampling.BICUBIC, expand=True)
        w, h = out.size
        iw, ih = largest_inner_rect(w, h, tf.angle)
        left = (rotated.width - iw) // 2
        top = (rotated.height - ih) // 2
        out = rotated.crop((left, top, left + iw, top + ih))
        out = _drop_alpha_if_needed(rotated, out)

    # 3) 按比例裁切（数值比例优先于预设 key）
    ratio = tf.target_ratio if tf.target_ratio > 0 else RATIO_MAP.get(tf.ratio)
    if ratio:
        out = crop_to_ratio(out, ratio, tf.offset_x, tf.offset_y)

    return out


def _drop_alpha_if_needed(rotated: Image.Image, cropped: Image.Image) -> Image.Image:
    """rotate(expand=True) 在非 alpha 图上也可能带出填充色，这里统一成原模式。"""
    if cropped.mode != rotated.mode:
        return cropped.convert(rotated.mode)
    return cropped


def crop_to_ratio(img: Image.Image, ratio: float, offset_x: float = 0.5,
                  offset_y: float = 0.5) -> Image.Image:
    """按目标宽高比取最大居中矩形，offset 控制窗口位置（0~1）。"""
    w, h = img.size
    if w <= 0 or h <= 0:
        return img
    current = w / h
    if abs(current - ratio) < 1e-4:
        return img
    if current > ratio:                        # 太宽 -> 左右裁
        new_w, new_h = int(round(h * ratio)), h
    else:                                      # 太高 -> 上下裁
        new_w, new_h = w, int(round(w / ratio))
    new_w = max(1, min(new_w, w))
    new_h = max(1, min(new_h, h))
    ox = min(max(offset_x, 0.0), 1.0)
    oy = min(max(offset_y, 0.0), 1.0)
    left = int(round((w - new_w) * ox))
    top = int(round((h - new_h) * oy))
    return img.crop((left, top, left + new_w, top + new_h))


def ratio_label(key: str) -> str:
    for k, name, _v in RATIOS:
        if k == key:
            return name
    return "原图"
