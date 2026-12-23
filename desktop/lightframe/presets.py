"""边框样式预设。

每种预设定义：背景类型、三边留白比例（相对短片边）、照片圆角、阴影、
版式、logo 策略。所有比例随图片分辨率等比缩放，预览与导出一致。

注：`text` 字段是早期「按样式写死文字明暗」的遗留，现已由 renderer 采样
纯背景亮度自动判定（浅底黑字 / 深底白字，不加描边），并可由界面手动覆盖。
字段保留只为兼容旧配置，渲染时不再读取。

版式 layout：
- band     底部参数条（经典）：左 = 标题/署名块，右 = 机型|镜头 + 参数行，logo 最右
- polaroid 拍立得：底部居中标题 + 日期
- cinema   电影宽幕：照片全宽 + 上下黑边，文字在下边条内左对齐
- minimal  纯净：底部居中一行自定义文字
"""
from __future__ import annotations

# pad = (top, side, bottom)，单位 = 短片边比例
PRESETS = {
    "classic_white": dict(
        name="经典白边", bg="solid", color=(255, 255, 255),
        pad=(0.060, 0.050, 0.200), radius=0.010, shadow=True,
        text="dark", layout="band", logo="auto",
    ),
    "classic_black": dict(
        name="经典黑边", bg="solid", color=(18, 18, 20),
        pad=(0.060, 0.050, 0.200), radius=0.010, shadow=False,
        text="light", layout="band", logo="auto",
    ),
    "polaroid": dict(
        name="拍立得", bg="solid", color=(250, 248, 244),
        pad=(0.070, 0.080, 0.240), radius=0.0, shadow=True,
        text="dark", layout="polaroid", logo="none",
    ),
    "cinema": dict(
        name="电影宽幕", bg="solid", color=(0, 0, 0),
        pad=(0.150, 0.0, 0.260), radius=0.0, shadow=False,
        text="light", layout="cinema", logo="auto",
    ),
    "gradient": dict(
        name="光影渐变", bg="gradient",
        pad=(0.060, 0.060, 0.200), radius=0.014, shadow=True,
        text="auto", layout="band", logo="auto",
    ),
    "blur": dict(
        name="毛玻璃", bg="blur",
        pad=(0.060, 0.060, 0.200), radius=0.014, shadow=True,
        text="auto", layout="band", logo="auto",
    ),
    "hairline": dict(
        name="纯净细边", bg="solid", color=(245, 245, 247),
        pad=(0.028, 0.028, 0.110), radius=0.018, shadow=True,
        text="dark", layout="minimal", logo="auto",
    ),
}

DEFAULT_STYLE = "classic_white"

# 参数行分隔符选项
SEPARATORS = ["  ", " · ", " | ", " / ", "，"]
