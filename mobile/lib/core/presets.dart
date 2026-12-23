/// 边框样式预设 —— 与 Python 版 presets.py 一一对应。
library;

class FramePreset {
  final String key;
  final String name;
  final String bg;       // solid | gradient | blur
  final List<double> pad; // [top, side, bottom] 相对短片边比例
  final double radius;   // 圆角比例
  final bool shadow;
  final String layout;   // band | polaroid | cinema | minimal
  final String logo;     // auto | none
  final int? color;     // 纯色背景 RGB

  const FramePreset({
    required this.key,
    required this.name,
    required this.bg,
    required this.pad,
    required this.radius,
    required this.shadow,
    required this.layout,
    required this.logo,
    this.color,
  });
}

const List<FramePreset> presets = [
  FramePreset(
    key: 'classic_white',
    name: '经典白边',
    bg: 'solid',
    pad: [0.060, 0.050, 0.200],
    radius: 0.010,
    shadow: true,
    layout: 'band',
    logo: 'auto',
    color: 0xFFFFFF,
  ),
  FramePreset(
    key: 'classic_black',
    name: '经典黑边',
    bg: 'solid',
    pad: [0.060, 0.050, 0.200],
    radius: 0.010,
    shadow: false,
    layout: 'band',
    logo: 'auto',
    color: 0x121214,
  ),
  FramePreset(
    key: 'polaroid',
    name: '拍立得',
    bg: 'solid',
    pad: [0.070, 0.080, 0.240],
    radius: 0.0,
    shadow: true,
    layout: 'polaroid',
    logo: 'none',
    color: 0xFAF8F4,
  ),
  FramePreset(
    key: 'cinema',
    name: '电影宽幕',
    bg: 'solid',
    pad: [0.150, 0.0, 0.260],
    radius: 0.0,
    shadow: false,
    layout: 'cinema',
    logo: 'auto',
    color: 0x000000,
  ),
  FramePreset(
    key: 'gradient',
    name: '光影渐变',
    bg: 'gradient',
    pad: [0.060, 0.060, 0.200],
    radius: 0.014,
    shadow: true,
    layout: 'band',
    logo: 'auto',
  ),
  FramePreset(
    key: 'blur',
    name: '毛玻璃',
    bg: 'blur',
    pad: [0.060, 0.060, 0.200],
    radius: 0.014,
    shadow: true,
    layout: 'band',
    logo: 'auto',
  ),
  FramePreset(
    key: 'hairline',
    name: '纯净细边',
    bg: 'solid',
    pad: [0.028, 0.028, 0.110],
    radius: 0.018,
    shadow: true,
    layout: 'minimal',
    logo: 'auto',
    color: 0xF5F5F7,
  ),
];

const String defaultStyle = 'classic_white';
