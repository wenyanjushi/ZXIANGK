/// 主色提取与渐变生成 —— 对应 Python 版 palette.py。
library;

import 'dart:math' as math;
import 'package:image/image.dart' as img;

/// 感知亮度 0-255。
double luminance(List<int> color) {
  return 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2];
}

/// 提取 n 个主色，按亮度从暗到亮排序，相近色去重。
List<List<int>> dominantColors(img.Image image, {int n = 5, double minDist = 16.0}) {
  final small = img.copyResize(image, width: 120, height: 120,
      interpolation: img.Interpolation.linear);
  final colors = <List<int>>[];

  // 用 image 包的 quantize 提取主色
  final palette = img.quantize(small, numColors: math.max(n * 2, 6),
      method: img.QuantizeMethod.medianCut);

  for (final c in palette.palette) {
    final color = [c.r, c.g, c.b];
    if (colors.every((kept) => _dist(color, kept) >= minDist)) {
      colors.add(color);
    }
    if (colors.length >= n) break;
  }

  // 纯色图兜底
  while (colors.length < n) {
    colors.add(colors.isNotEmpty ? List.from(colors.last) : [110, 110, 110]);
  }

  colors.sort((a, b) => luminance(a).compareTo(luminance(b)));
  return colors;
}

double _dist(List<int> a, List<int> b) {
  return math.sqrt(
    (a[0] - b[0]) * (a[0] - b[0]) +
    (a[1] - b[1]) * (a[1] - b[1]) +
    (a[2] - b[2]) * (a[2] - b[2]),
  );
}

/// 生成渐变图。
img.Image gradientImage(int width, int height, List<List<int>> colors,
    {bool vertical = true}) {
  final stops = List.from(colors)
    ..sort((a, b) => luminance(a).compareTo(luminance(b)));

  final out = img.Image(width: width, height: height);
  for (int y = 0; y < height; y++) {
    for (int x = 0; x < width; x++) {
      double t;
      if (vertical) {
        t = y / (height - 1);
      } else {
        t = x / (width - 1);
      }
      final idx = t * (stops.length - 1);
      final i0 = idx.floor();
      final i1 = math.min(i0 + 1, stops.length - 1);
      final f = idx - i0;
      final r = (stops[i0][0] * (1 - f) + stops[i1][0] * f).round();
      final g = (stops[i0][1] * (1 - f) + stops[i1][1] * f).round();
      final b = (stops[i0][2] * (1 - f) + stops[i1][2] * f).round();
      out.setPixelRgba(x, y, r, g, b, 255);
    }
  }
  return out;
}

/// 文字配色方案。
Map<String, dynamic> textScheme(double bgLuminance) {
  final lightText = bgLuminance <= 128.0;
  final text = lightText ? [245, 245, 247] : [24, 24, 26];
  final muted = _mix(text, [128, 128, 128], 0.42);
  return {
    'lightText': lightText,
    'text': text,
    'muted': muted,
    'label': lightText ? '深色背景 · 白字' : '浅色背景 · 黑字',
  };
}

List<int> _mix(List<int> a, List<int> b, double t) {
  return [
    (a[0] + (b[0] - a[0]) * t).round(),
    (a[1] + (b[1] - a[1]) * t).round(),
    (a[2] + (b[2] - a[2]) * t).round(),
  ];
}
