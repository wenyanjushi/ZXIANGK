/// 渲染引擎 —— 对应 Python 版 renderer.py。
///
/// 混合方案：
/// - image 包：解码、缩放、滤镜、取色、渐变生成（像素级操作）
/// - Flutter Canvas：背景绘制、照片贴图、圆角、投影、文字排版（矢量级操作）
/// 最终合成一张 ui.Image，导出时编码为 JPG/PNG。
library;

import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' as ui;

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
  String logoMode;
  String logoTint;
  double bgDim;
  double fontScale;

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
    this.fontScale = 1.0,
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
    double? fontScale,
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
      fontScale: fontScale ?? this.fontScale,
    );
  }
}

class RenderResult {
  final ui.Image image;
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

/// 主渲染函数：照片 -> 带边框的 ui.Image。
RenderResult render({
  required ui.Image photo,
  required FrameConfig cfg,
  required ExifData exif,
  int maxEdge = 0,
}) {
  final preset = presets.firstWhere(
    (p) => p.key == cfg.style,
    orElse: () => presets.firstWhere((p) => p.key == defaultStyle),
  );

  final pw = photo.width;
  final ph = photo.height;
  final short = math.min(pw, ph);
  final scale = short / 1600.0;

  final padTop = (short * preset.pad[0] * cfg.padScale).round();
  final padSide = (short * preset.pad[1] * cfg.padScale).round();
  final padBot = (short * preset.pad[2] * cfg.padScale).round();

  final frameW = pw + padSide * 2;
  final frameH = ph + padTop + padBot;

  // 1. 用 image 包处理照片（滤镜等）
  final photoBytes = _imageToBytes(photo);
  img.Image photoImg = img.decodeImage(photoBytes)!;
  // TODO: 滤镜
  if (maxEdge > 0 && (photoImg.width > maxEdge || photoImg.height > maxEdge)) {
    final ratio = maxEdge / math.max(photoImg.width, photoImg.height);
    photoImg = img.copyResize(photoImg,
        width: (photoImg.width * ratio).round(),
        height: (photoImg.height * ratio).round(),
        interpolation: img.Interpolation.linear);
  }

  // 2. 生成背景
  final bgImg = _buildBackground(photoImg, frameW, frameH, preset, cfg);
  final bgBytes = _imageToBytes(bgImg);
  final bgUiImage = _bytesToUiImage(bgBytes);

  // 3. 采样文字区亮度
  final bandY0 = padTop + ph + (short * 0.010).round();
  final bandY1 = frameH - (short * 0.012).round();
  final bgLum = _sampleBgLuminance(bgImg, padSide, bandY0, frameW - padSide, bandY1);
  final scheme = textScheme(bgLum);
  final textColor = scheme['text'] as List<int>;
  final mutedColor = scheme['muted'] as List<int>;

  // 4. 用 Canvas 合成最终图
  final recorder = ui.PictureRecorder();
  final canvas = ui.Canvas(recorder);
  final paint = ui.Paint();

  // 画背景
  canvas.drawImage(bgUiImage, Offset.zero, paint);

  // 照片圆角 + 投影
  final radius = (short * preset.radius).round();
  final photoRect = Rect.fromLTWH(padSide.toDouble(), padTop.toDouble(),
      pw.toDouble(), ph.toDouble());
  if (cfg.photoShadow && preset.shadow) {
    _drawShadow(canvas, photoRect, radius, scale);
  }
  _drawRoundedPhoto(canvas, photo, photoRect, radius);

  // 文字区
  final baseSize = (short * 0.021 * cfg.fontScale).round();
  _drawTextArea(canvas, preset.layout, exif, cfg,
      Rect.fromLTWH(padSide.toDouble(), bandY0.toDouble(),
          (frameW - padSide * 2).toDouble(), (bandY1 - bandY0).toDouble()),
      baseSize, textColor, mutedColor);

  final picture = recorder.endRecording();
  final finalImage = picture.toImageSync(frameW, frameH);

  return RenderResult(
    image: finalImage,
    bgLuminance: bgLum,
    textColor: textColor,
    mutedColor: mutedColor,
  );
}

// ---------------------------------------------------------------- helpers

ui.Image _bytesToUiImage(Uint8List bytes) {
  final codec = ui.instantiateImageCodec(bytes);
  final frame = codec.getNextFrame();
  return frame.image;
}

Uint8List _imageToBytes(ui.Image image) {
  final byteData = image.toByteData(format: ui.ImageByteFormat.png);
  return byteData!.buffer.asUint8List();
}

img.Image _buildBackground(img.Image photo, int w, int h, FramePreset preset,
    FrameConfig cfg) {
  if (preset.bg == 'solid') {
    final c = preset.color ?? 0xFFFFFF;
    return img.Image(width: w, height: h, color: Color(c));
  }
  if (preset.bg == 'gradient') {
    final colors = dominantColors(photo, n: 5);
    return gradientImage(w, h, colors, vertical: h >= w);
  }
  if (preset.bg == 'blur') {
    final scale = math.max(w / photo.width, h / photo.height);
    final resized = img.copyResize(photo,
        width: (photo.width * scale).round(),
        height: (photo.height * scale).round(),
        interpolation: img.Interpolation.cubic);
    final left = ((resized.width - w) / 2).round();
    final top = ((resized.height - h) / 2).round();
    return img.copyCrop(resized, x: left, y: top, width: w, height: h);
  }
  return img.Image(width: w, height: h, color: const Color(0xFFFFFFFF));
}

double _sampleBgLuminance(img.Image bg, int x0, int y0, int x1, int y1) {
  x0 = x0.clamp(0, bg.width - 1);
  y0 = y0.clamp(0, bg.height - 1);
  x1 = x1.clamp(0, bg.width);
  y1 = y1.clamp(0, bg.height);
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

void _drawShadow(ui.Canvas canvas, Rect rect, int radius, double scale) {
  final blurR = math.max(8.0, 30 * scale);
  final offset = math.max(2.0, 8 * scale);
  final shadowRect = rect.translate(offset, offset);
  final paint = ui.Paint()
    ..color = const Color(0x34000000)
    ..maskFilter = ui.MaskFilter.blur(ui.BlurStyle.normal, blurR);
  canvas.drawRRect(
    ui.RRect.fromRectAndRadius(shadowRect, Radius.circular(radius.toDouble())),
    paint,
  );
}

void _drawRoundedPhoto(ui.Canvas canvas, ui.Image photo, Rect rect, int radius) {
  final rrect = ui.RRect.fromRectAndRadius(rect, Radius.circular(radius.toDouble()));
  final paint = ui.Paint()..isAntiAlias = true;
  canvas.save();
  canvas.clipRRect(rrect);
  canvas.drawImageRect(photo, Rect.fromLTWH(0, 0, photo.width.toDouble(), photo.height.toDouble()), rect, paint);
  canvas.restore();
}

void _drawTextArea(
  ui.Canvas canvas,
  String layout,
  ExifData exif,
  FrameConfig cfg,
  Rect box,
  int baseSize,
  List<int> textColor,
  List<int> mutedColor,
) {
  if (layout == 'band') {
    _drawBand(canvas, box, exif, cfg, baseSize, textColor, mutedColor);
  } else if (layout == 'polaroid') {
    _drawPolaroid(canvas, box, exif, cfg, baseSize, textColor, mutedColor);
  } else if (layout == 'cinema') {
    _drawCinema(canvas, box, exif, cfg, baseSize, textColor, mutedColor);
  } else if (layout == 'minimal') {
    _drawMinimal(canvas, box, cfg, baseSize, textColor);
  }
}

void _drawBand(ui.Canvas canvas, Rect box, ExifData exif, FrameConfig cfg,
    int baseSize, List<int> textColor, List<int> mutedColor) {
  final midY = box.center.dy;
  final params = _paramsLine(exif, cfg);
  final date = cfg.showDate ? exif.datetime : '';
  final model = cfg.showModel ? exif.model : '';
  final lens = cfg.showLens ? exif.lens : '';

  // 右组
  final modelSpan = TextSpan(
    text: model,
    style: TextStyle(
      color: Color.fromARGB(255, textColor[0], textColor[1], textColor[2]),
      fontSize: baseSize.toDouble(),
      fontWeight: FontWeight.bold,
    ),
  );
  final lensSpan = TextSpan(
    text: lens,
    style: TextStyle(
      color: Color.fromARGB(255, mutedColor[0], mutedColor[1], mutedColor[2]),
      fontSize: baseSize * 0.78,
    ),
  );
  final paramsSpan = TextSpan(
    text: params,
    style: TextStyle(
      color: Color.fromARGB(255, mutedColor[0], mutedColor[1], mutedColor[2]),
      fontSize: baseSize * 0.80,
    ),
  );

  final tpModel = TextPainter(text: modelSpan, textDirection: ui.TextDirection.ltr)..layout();
  final tpLens = TextPainter(text: lensSpan, textDirection: ui.TextDirection.ltr)..layout();
  final tpParams = TextPainter(text: paramsSpan, textDirection: ui.TextDirection.ltr)..layout();

  // 右组宽度
  final rightW = math.max(tpModel.width, tpParams.width);
  final rightX = box.right - rightW - baseSize * 0.4;

  // 机型
  if (model.isNotEmpty) {
    tpModel.paint(canvas, Offset(rightX, midY - tpModel.height / 2 - baseSize * 0.1));
  }
  // 竖线
  if (model.isNotEmpty && lens.isNotEmpty) {
    final divX = rightX + tpModel.width + baseSize * 0.3;
    final paint = ui.Paint()
      ..color = Color.fromARGB(255, mutedColor[0], mutedColor[1], mutedColor[2])
      ..strokeWidth = math.max(2, baseSize / 12);
    canvas.drawLine(Offset(divX, midY - baseSize * 0.4), Offset(divX, midY + baseSize * 0.4), paint);
    if (lens.isNotEmpty) {
      tpLens.paint(canvas, Offset(divX + baseSize * 0.3, midY - tpLens.height / 2 + baseSize * 0.1));
    }
  }
  // 参数行
  if (params.isNotEmpty) {
    tpParams.paint(canvas, Offset(rightX, midY + baseSize * 0.3));
  }

  // 左组：标题/副标题/署名
  final titleSpan = TextSpan(
    text: cfg.title,
    style: TextStyle(
      color: Color.fromARGB(255, textColor[0], textColor[1], textColor[2]),
      fontSize: baseSize.toDouble(),
      fontWeight: FontWeight.bold,
    ),
  );
  final subtitleSpan = TextSpan(
    text: cfg.subtitle,
    style: TextStyle(
      color: Color.fromARGB(255, mutedColor[0], mutedColor[1], mutedColor[2]),
      fontSize: baseSize * 0.76,
    ),
  );
  final signatureSpan = TextSpan(
    text: cfg.signature,
    style: TextStyle(
      color: Color.fromARGB(255, mutedColor[0], mutedColor[1], mutedColor[2]),
      fontSize: baseSize * 0.72,
    ),
  );

  final tpTitle = TextPainter(text: titleSpan, textDirection: ui.TextDirection.ltr)..layout();
  final tpSub = TextPainter(text: subtitleSpan, textDirection: ui.TextDirection.ltr)..layout();
  final tpSig = TextPainter(text: signatureSpan, textDirection: ui.TextDirection.ltr)..layout();

  double y = midY - (tpTitle.height + (cfg.subtitle.isNotEmpty ? tpSub.height : 0) + (cfg.signature.isNotEmpty ? tpSig.height : 0)) / 2;
  if (cfg.title.isNotEmpty) {
    tpTitle.paint(canvas, Offset(box.left, y));
    y += tpTitle.height;
  }
  if (cfg.subtitle.isNotEmpty) {
    tpSub.paint(canvas, Offset(box.left, y));
    y += tpSub.height;
  }
  if (cfg.signature.isNotEmpty) {
    tpSig.paint(canvas, Offset(box.left, y));
  }
}

void _drawPolaroid(ui.Canvas canvas, Rect box, ExifData exif, FrameConfig cfg,
    int baseSize, List<int> textColor, List<int> mutedColor) {
  final midY = box.center.dy;
  final cx = box.center.dx;

  final spans = <TextSpan>[];
  if (cfg.title.isNotEmpty) {
    spans.add(TextSpan(text: cfg.title, style: TextStyle(
      color: Color.fromARGB(255, textColor[0], textColor[1], textColor[2]),
      fontSize: baseSize.toDouble(), fontWeight: FontWeight.bold)));
  }
  if (cfg.subtitle.isNotEmpty) {
    spans.add(TextSpan(text: cfg.subtitle, style: TextStyle(
      color: Color.fromARGB(255, mutedColor[0], mutedColor[1], mutedColor[2]),
      fontSize: baseSize * 0.78)));
  }
  if (cfg.showDate && exif.datetime.isNotEmpty) {
    spans.add(TextSpan(text: exif.datetime, style: TextStyle(
      color: Color.fromARGB(255, mutedColor[0], mutedColor[1], mutedColor[2]),
      fontSize: baseSize * 0.72)));
  }

  double totalH = 0;
  final tps = spans.map((s) {
    final tp = TextPainter(text: s, textDirection: ui.TextDirection.ltr)..layout();
    totalH += tp.height;
    return tp;
  }).toList();

  double y = midY - totalH / 2;
  for (final tp in tps) {
    tp.paint(canvas, Offset(cx - tp.width / 2, y));
    y += tp.height;
  }
}

void _drawCinema(ui.Canvas canvas, Rect box, ExifData exif, FrameConfig cfg,
    int baseSize, List<int> textColor, List<int> mutedColor) {
  final params = _paramsLine(exif, cfg);
  final date = cfg.showDate ? exif.datetime : '';
  final model = cfg.showModel ? exif.model : '';
  final tpParams = TextPainter(
    text: TextSpan(text: params, style: TextStyle(
      color: Color.fromARGB(255, mutedColor[0], mutedColor[1], mutedColor[2]),
      fontSize: baseSize * 0.82)),
    textDirection: ui.TextDirection.ltr)..layout();
  final tpModel = TextPainter(
    text: TextSpan(text: model, style: TextStyle(
      color: Color.fromARGB(255, textColor[0], textColor[1], textColor[2]),
      fontSize: baseSize * 0.9, fontWeight: FontWeight.bold)),
    textDirection: ui.TextDirection.ltr)..layout();

  double y = box.center.dy - (tpParams.height + tpModel.height) * 0.5;
  if (params.isNotEmpty) {
    tpParams.paint(canvas, Offset(box.left, y));
    y += tpParams.height;
  }
  if (model.isNotEmpty) {
    tpModel.paint(canvas, Offset(box.left, y));
  }
}

void _drawMinimal(ui.Canvas canvas, Rect box, FrameConfig cfg, int baseSize,
    List<int> textColor) {
  final text = cfg.title.isNotEmpty ? cfg.title : (cfg.signature.isNotEmpty ? cfg.signature : cfg.subtitle);
  if (text.isEmpty) return;
  final tp = TextPainter(
    text: TextSpan(text: text, style: TextStyle(
      color: Color.fromARGB(255, textColor[0], textColor[1], textColor[2]),
      fontSize: baseSize * 0.85)),
    textDirection: ui.TextDirection.ltr)..layout();
  tp.paint(canvas, Offset(box.center.dx - tp.width / 2, box.center.dy - tp.height / 2));
}

String _paramsLine(ExifData exif, FrameConfig cfg) {
  final parts = <String>[];
  if (cfg.showFocal && exif.focal.isNotEmpty) parts.add('${exif.focal}mm');
  if (cfg.showAperture && exif.aperture.isNotEmpty) parts.add('f/${exif.aperture}');
  if (cfg.showShutter && exif.shutter.isNotEmpty) parts.add('${exif.shutter}s');
  if (cfg.showIso && exif.iso.isNotEmpty) parts.add('ISO ${exif.iso}');
  return parts.join('  ');
}
