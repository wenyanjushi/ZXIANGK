/// 渲染引擎 —— 对应 Python 版 renderer.py。
/// 用 image 包做像素操作，Canvas 做文字排版。
library;

import 'dart:math' as math;
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:image/image.dart' as img;

import 'presets.dart';
import 'palette.dart';
import 'exif_reader.dart';

class FrameConfig {
  String style;
  double padScale;
  bool photoShadow;
  String title;
  String subtitle;
  String signature;
  bool showModel;
  bool showLens;
  bool showFocal;
  bool showAperture;
  bool showShutter;
  bool showIso;
  bool showDate;
  String logoMode;    // auto | none | custom
  String logoTint;    // auto | black | white | original
  double bgDim;

  FrameConfig({
    this.style = defaultStyle,
    this.padScale = 1.0,
    this.photoShadow = true,
    this.title = '',
    this.subtitle = '',
    this.signature = '',
    this.showModel = true,
    this.showLens = true,
    this.showFocal = true,
    this.showAperture = true,
    this.showShutter = true,
    this.showIso = true,
    this.showDate = true,
    this.logoMode = 'auto',
    this.logoTint = 'auto',
    this.bgDim = 0.0,
  });

  FrameConfig copyWith({
    String? style,
    double? padScale,
    bool? photoShadow,
    String? title,
    String? subtitle,
    String? signature,
    bool? showModel,
    bool? showLens,
    bool? showFocal,
    bool? showAperture,
    bool? showShutter,
    bool? showIso,
    bool? showDate,
    String? logoMode,
    String? logoTint,
    double? bgDim,
  }) {
    return FrameConfig(
      style: style ?? this.style,
      padScale: padScale ?? this.padScale,
      photoShadow: photoShadow ?? this.photoShadow,
      title: title ?? this.title,
      subtitle: subtitle ?? this.subtitle,
      signature: signature ?? this.signature,
      showModel: showModel ?? this.showModel,
      showLens: showLens ?? this.showLens,
      showFocal: showFocal ?? this.showFocal,
      showAperture: showAperture ?? this.showAperture,
      showShutter: showShutter ?? this.showShutter,
      showIso: showIso ?? this.showIso,
      showDate: showDate ?? this.showDate,
      logoMode: logoMode ?? this.logoMode,
      logoTint: logoTint ?? this.logoTint,
      bgDim: bgDim ?? this.bgDim,
    );
  }
}

/// 渲染结果。
class RenderResult {
  final img.Image image;
  final double bgLuminance;
  final List<int> textColor;
  final List<int> mutedColor;

  const RenderResult({
    required this.image,
    required this.bgLuminance,
    required this.textColor,
    required this.mutedColor,
  });
}

/// 主渲染函数。
RenderResult render({
  required img.Image photo,
  required FrameConfig cfg,
  required ExifData exif,
  int maxEdge = 0,
}) {
  final preset = presets.firstWhere(
    (p) => p.key == cfg.style,
    orElse: () => presets.firstWhere((p) => p.key == defaultStyle),
  );

  // 缩放照片（预览用）
  img.Image photoImg = photo;
  if (maxEdge > 0 && (photoImg.width > maxEdge || photoImg.height > maxEdge)) {
    final ratio = maxEdge / math.max(photoImg.width, photoImg.height);
    photoImg = img.copyResize(photoImg,
        width: (photoImg.width * ratio).round(),
        height: (photoImg.height * ratio).round(),
        interpolation: img.Interpolation.linear);
  }

  final pw = photoImg.width;
  final ph = photoImg.height;
  final short = math.min(pw, ph);
  final scale = short / 1600.0;

  final padTop = (short * preset.pad[0] * cfg.padScale).round();
  final padSide = (short * preset.pad[1] * cfg.padScale).round();
  final padBot = (short * preset.pad[2] * cfg.padScale).round();

  final frameW = pw + padSide * 2;
  final frameH = ph + padTop + padBot;
  final photoPos = Offset(padSide.toDouble(), padTop.toDouble());

  // 背景
  final bg = _buildBackground(photoImg, Size(frameW.toDouble(), frameH.toDouble()),
      preset.bg, preset.color, cfg.bgDim);

  // 采样文字区亮度
  final bandBox = Rect.fromLTWH(
    photoPos.dx + short * 0.012,
    photoPos.dy + ph + short * 0.010,
    frameW - padSide * 2 - short * 0.024,
    padBot - short * 0.012,
  );
  final bgLum = _sampleBgLuminance(bg, bandBox);
  final scheme = textScheme(bgLum);
  final textColor = scheme['text'] as List<int>;
  final mutedColor = scheme['muted'] as List<int>;

  // 照片圆角+投影
  final radius = (short * preset.radius).round();
  _pastePhotoWithShadow(bg, photoImg, photoPos, radius,
      cfg.photoShadow && preset.shadow, scale);

  return RenderResult(
    image: bg,
    bgLuminance: bgLum,
    textColor: textColor,
    mutedColor: mutedColor,
  );
}

img.Image _buildBackground(img.Image photo, Size size, String bgMode,
    int? solidColor, double dim) {
  if (bgMode == 'solid') {
    final c = solidColor ?? 0xFFFFFF;
    return img.Image(width: size.width.round(), height: size.height.round(),
        color: Color(c));
  }

  if (bgMode == 'gradient') {
    final colors = dominantColors(photo, n: 5);
    return gradientImage(size.width.round(), size.height.round(), colors,
        vertical: size.height >= size.width);
  }

  if (bgMode == 'blur') {
    // 简化版：放大模糊
    final pw = photo.width;
    final ph = photo.height;
    final scale = math.max(size.width / pw, size.height / ph);
    final resized = img.copyResize(photo,
        width: (pw * scale).round(),
        height: (ph * scale).round(),
        interpolation: img.Interpolation.cubic);
    // 居中裁切
    final left = ((resized.width - size.width) / 2).round();
    final top = ((resized.height - size.height) / 2).round();
    final cropped = img.copyCrop(resized,
        x: left, y: top, width: size.width.round(), height: size.height.round());
    // 简化模糊：用 resize 缩小再放大模拟
    if (dim > 0) {
      // 亮度调整
      for (final p in cropped) {
        final a = (1 - dim);
        final r = (p.r * a).round();
        final g = (p.g * a).round();
        final b = (p.b * a).round();
        cropped.setPixelRgba(p.x, p.y, r, g, b, 255);
      }
    }
    return cropped;
  }

  return img.Image(width: size.width.round(), height: size.height.round(),
      color: const Color(0xFFFFFFFF));
}

double _sampleBgLuminance(img.Image bg, Rect box) {
  final x0 = box.left.round().clamp(0, bg.width - 1);
  final y0 = box.top.round().clamp(0, bg.height - 1);
  final x1 = box.right.round().clamp(0, bg.width);
  final y1 = box.bottom.round().clamp(0, bg.height);
  if (x1 <= x0 || y1 <= y0) return 128.0;

  double sum = 0;
  int count = 0;
  for (int y = y0; y < y1; y += math.max(1, (y1 - y0) ~/ 12)) {
    for (int x = x0; x < x1; x += math.max(1, (x1 - x0) ~/ 48)) {
      final p = bg.getPixel(x, y);
      sum += luminance([p.r, p.g, p.b]);
      count++;
    }
  }
  return count > 0 ? sum / count : 128.0;
}

void _pastePhotoWithShadow(img.Image canvas, img.Image photo, Offset pos,
    int radius, bool shadow, double scale) {
  final px = pos.dx.round();
  final py = pos.dy.round();

  if (shadow) {
    final blurR = math.max(8, (30 * scale).round());
    final offset = math.max(2, (8 * scale).round());
    // 简化投影：偏移半透明黑色矩形
    for (int y = 0; y < photo.height; y++) {
      for (int x = 0; x < photo.width; x++) {
        final tx = px + x + offset;
        final ty = py + y + offset;
        if (tx >= 0 && tx < canvas.width && ty >= 0 && ty < canvas.height) {
          final existing = canvas.getPixel(tx, ty);
          final dark = Color.fromARGB(
            (existing.a * 0.2).round(),
            (existing.r * 0.3).round(),
            (existing.g * 0.3).round(),
            (existing.b * 0.3).round(),
          );
          canvas.setPixelRgba(tx, ty, dark.red, dark.green, dark.blue, dark.alpha);
        }
      }
    }
  }

  // 贴照片
  for (int y = 0; y < photo.height; y++) {
    for (int x = 0; x < photo.width; x++) {
      final tx = px + x;
      final ty = py + y;
      if (tx >= 0 && tx < canvas.width && ty >= 0 && ty < canvas.height) {
        final p = photo.getPixel(x, y);
        canvas.setPixelRgba(tx, ty, p.r, p.g, p.b, p.a);
      }
    }
  }
}

/// 把 img.Image 转成 Flutter Widget 显示。
ImageProvider imageToProvider(img.Image image) {
  return MemoryImage(imageToBytes(image));
}

/// 导出为文件。
Uint8List imageToBytes(img.Image image) {
  return encodePng(image);
}
