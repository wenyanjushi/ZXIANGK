"""滤镜：只作用在「照片本身」上的轻量调色（边框渲染之前）。

设计原则
--------
1. **纯 PIL，不引入 numpy** —— 全部走 `Image.point()` 查表（C 实现），
   所以打包体积一点不增；900px 预览 30~45ms，24MP 全尺寸也在数百毫秒量级。
2. 沿用 2026-10-14 花田批量调色总结出的方法论：
   - 饱和度**先整体降、再定向提**。反过来（先提饱和再 boost 色带）
     会让皮肤和绿叶跟着一起艳，产生塑料感。
   - 用胶片 S 曲线给中间调质感，而不是一味拉对比度。
   - 阴影/高光分离色调拉开冷暖层次。
3. 强度可调（`strength` 0~1）。预设给的是 100% 的幅度，往回收即可，
   这样"太浓 / 太淡"不用改代码。

应用顺序：
    灰度(按强度部分去色) -> 饱和度 -> 对比度 -> 亮度
    -> [S 曲线 + 分离色调 + 褪色]（合并成一条 LUT，一次 point 完成）
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

from PIL import Image, ImageEnhance


@dataclass
class FilterSpec:
    name: str = "原片"
    saturation: float = 1.0                  # 饱和度倍率
    contrast: float = 1.0                    # 对比度倍率
    brightness: float = 1.0                  # 亮度倍率
    s_curve: float = 0.0                     # 胶片 S 曲线强度 0 ~ 0.4
    shadow_tint: Tuple[float, float, float] = (0.0, 0.0, 0.0)     # 暗部各通道增益
    highlight_tint: Tuple[float, float, float] = (0.0, 0.0, 0.0)  # 亮部各通道增益
    fade: float = 0.0                        # 提黑位（胶片褪色感）0 ~ 0.12
    grayscale: bool = False

    def is_identity(self) -> bool:
        return (self.saturation == 1.0 and self.contrast == 1.0 and self.brightness == 1.0
                and self.s_curve == 0.0 and self.fade == 0.0 and not self.grayscale
                and not any(self.shadow_tint) and not any(self.highlight_tint))


# 顺序即界面显示顺序。这几个值是 100% 强度下的幅度。
PRESETS: Dict[str, FilterSpec] = {
    "none": FilterSpec("原片"),

    "clean": FilterSpec("清透", saturation=1.05, contrast=1.08, brightness=1.02,
                        s_curve=0.12, shadow_tint=(0, 1, 3), highlight_tint=(3, 1, 0)),

    "film": FilterSpec("胶片", saturation=0.88, contrast=1.06, brightness=1.00,
                       s_curve=0.28, shadow_tint=(-3, 1, 9), highlight_tint=(8, 3, -5),
                       fade=0.06),

    "warm": FilterSpec("暖阳", saturation=1.03, contrast=1.05, brightness=1.01,
                       s_curve=0.16, shadow_tint=(2, 0, -4), highlight_tint=(10, 4, -6)),

    "cool": FilterSpec("冷调", saturation=0.92, contrast=1.08, brightness=0.99,
                       s_curve=0.18, shadow_tint=(-5, 1, 11), highlight_tint=(-3, 1, 6)),

    "punch": FilterSpec("浓郁", saturation=1.15, contrast=1.16, brightness=1.00,
                        s_curve=0.20),

    "soft": FilterSpec("柔光", saturation=0.92, contrast=0.88, brightness=1.06,
                       s_curve=0.10, fade=0.045, highlight_tint=(4, 2, 0)),

    "bw": FilterSpec("黑白", contrast=1.12, brightness=1.01, s_curve=0.22, grayscale=True),

    # —— 机身风格化：模拟两种中画幅 / 德味的观感，不做真伪鉴别，只做色调取向 ——
    "hasselblad": FilterSpec("哈苏", saturation=0.94, contrast=1.03, brightness=1.02,
                             s_curve=0.10, shadow_tint=(-1, 0, 3), highlight_tint=(2, 1, -1)),

    "leica": FilterSpec("徕卡", saturation=1.02, contrast=1.18, brightness=0.98,
                        s_curve=0.26, shadow_tint=(-5, 3, 8), highlight_tint=(4, 2, -3)),

    # —— 季节 ——
    "autumn": FilterSpec("秋日", saturation=1.06, contrast=1.06, brightness=1.00,
                         s_curve=0.16, shadow_tint=(2, 0, -3), highlight_tint=(10, 4, -6)),

    "spring": FilterSpec("春天", saturation=1.04, contrast=0.96, brightness=1.06,
                         s_curve=0.06, shadow_tint=(1, 2, 1), highlight_tint=(3, 1, 2)),

    "summer": FilterSpec("盛夏", saturation=1.14, contrast=1.12, brightness=1.01,
                         s_curve=0.18, shadow_tint=(-3, 1, 5), highlight_tint=(2, 2, -2)),

    "winter": FilterSpec("寒冬", saturation=0.88, contrast=1.06, brightness=1.04,
                         s_curve=0.14, shadow_tint=(-5, 0, 10), highlight_tint=(-2, 1, 6),
                         fade=0.03),

    # —— 天光 ——
    "sunset": FilterSpec("夕阳", saturation=1.10, contrast=1.14, brightness=0.99,
                         s_curve=0.22, shadow_tint=(3, 0, -5), highlight_tint=(14, 4, -8)),

    "dawn": FilterSpec("朝霞", saturation=1.02, contrast=0.94, brightness=1.07,
                       s_curve=0.08, shadow_tint=(2, 0, 4), highlight_tint=(6, 2, 4)),
}

# 界面上按这个顺序显示：基础档 -> 机身风格 -> 季节 -> 天光 -> 强烈风格
_ORDER = ["none", "clean", "film", "hasselblad", "leica",
          "autumn", "spring", "summer", "winter", "sunset", "dawn",
          "warm", "cool", "punch", "soft", "bw"]

ORDER: List[str] = _ORDER

DEFAULT_KEY = "none"


def _curve_lut(spec: FilterSpec, channel: int, strength: float) -> List[int]:
    """把 S 曲线 / 分离色调 / 褪色按强度合并成单通道 256 项查表。"""
    lut = []
    for v in range(256):
        t = v / 255.0
        amount = spec.s_curve * strength
        if amount:
            # 三次 S 曲线：两端压缩、中间拉伸，端点固定 0/1
            t = 0.5 + (t - 0.5) * (1 + amount) - amount * (2 * t - 1) ** 3 / 2
        val = t * 255.0
        val += spec.shadow_tint[channel] * strength * (1 - t) ** 2
        val += spec.highlight_tint[channel] * strength * t ** 2
        fade = spec.fade * strength
        if fade:
            val = val * (1 - fade) + 255.0 * fade
        lut.append(max(0, min(255, int(round(val)))))
    return lut


def apply(img: Image.Image, key: str, strength: float = 1.0) -> Image.Image:
    """对照片应用滤镜，返回新图（不改原图）。

    key 无效时按「原片」处理；strength 0 等价于原片，1 为预设完整幅度。
    """
    spec = PRESETS.get(key) or PRESETS[DEFAULT_KEY]
    strength = max(0.0, min(1.0, strength))
    if strength <= 0.0 or spec.is_identity():
        return img

    out = img

    if spec.grayscale:
        # 按强度部分去色：strength=1 全灰，0.5 一半
        out = ImageEnhance.Color(out).enhance(1.0 - strength)

    sat = 1.0 + (spec.saturation - 1.0) * strength
    con = 1.0 + (spec.contrast - 1.0) * strength
    bri = 1.0 + (spec.brightness - 1.0) * strength
    if abs(sat - 1.0) > 1e-3:
        out = ImageEnhance.Color(out).enhance(sat)
    if abs(con - 1.0) > 1e-3:
        out = ImageEnhance.Contrast(out).enhance(con)
    if abs(bri - 1.0) > 1e-3:
        out = ImageEnhance.Brightness(out).enhance(bri)

    if (spec.s_curve or spec.fade
            or any(spec.shadow_tint) or any(spec.highlight_tint)):
        rgb = out.convert("RGB")
        lut = (_curve_lut(spec, 0, strength) + _curve_lut(spec, 1, strength)
               + _curve_lut(spec, 2, strength))
        rgb = rgb.point(lut)
        out = rgb if out.mode == "RGB" else rgb.convert(out.mode)

    return out


def name_of(key: str) -> str:
    return (PRESETS.get(key) or PRESETS[DEFAULT_KEY]).name
