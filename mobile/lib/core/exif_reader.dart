/// EXIF 读取 —— 对应 Python 版 exif_reader.py。
library;

import 'dart:typed_data';
import 'package:exif/exif.dart';

class ExifData {
  final String make;
  final String model;
  final String lens;
  final String focal;
  final String aperture;
  final String shutter;
  final String iso;
  final String datetime;

  const ExifData({
    this.make = '',
    this.model = '',
    this.lens = '',
    this.focal = '',
    this.aperture = '',
    this.shutter = '',
    this.iso = '',
    this.datetime = '',
  });

  factory ExifData.empty() => const ExifData();
}

/// 从文件字节读取 EXIF。
ExifData readExif(Uint8List bytes) {
  try {
    final data = readExifFromBytes(bytes);
    String get(String tag) {
      final list = data['tags'];
      if (list == null) return '';
      for (final entry in list) {
        if (entry['tag']?.toString().toLowerCase().contains(tag.toLowerCase()) ?? false) {
          final v = entry['printable'];
          if (v != null && v.isNotEmpty) return v;
        }
      }
      return '';
    }

    return ExifData(
      make: _clean(get('make')),
      model: _clean(get('model')),
      lens: _clean(get('lensmodel') ?? get('lens')),
      focal: _fmtFocal(get('focallength')),
      aperture: _fmtAperture(get('fnumber')),
      shutter: _fmtShutter(get('exposuretime')),
      iso: _fmtIso(get('iso') ?? get('isospeed')),
      datetime: _fmtDatetime(get('datetime') ?? get('datetimemodified')),
    );
  } catch (_) {
    return ExifData.empty();
  }
}

String _clean(String s) {
  return s.replaceAll(RegExp(r'[\x00-\x1f]'), '').trim();
}

String _fmtShutter(String v) {
  v = v.trim();
  if (v.isEmpty) return '';
  final f = double.tryParse(v);
  if (f == null) return v;
  if (f < 1.0) {
    return '1/${(1.0 / f).round()}';
  }
  return '${f.toStringAsFixed(1)}"';
}

String _fmtFocal(String v) {
  v = v.trim();
  final f = double.tryParse(v);
  if (f == null || f < 1) return '';
  return f.round().toString();
}

String _fmtAperture(String v) {
  v = v.trim();
  final f = double.tryParse(v);
  if (f == null || f <= 0) return '';
  final s = f.toStringAsFixed(1);
  return s.endsWith('.0') ? s.substring(0, s.length - 2) : s;
}

String _fmtIso(String v) {
  v = v.trim();
  return v.matches(RegExp(r'^\d+$')) ? v : '';
}

String _fmtDatetime(String v) {
  v = v.trim();
  if (v.isEmpty) return '';
  // "2026:10:12 17:42:08" -> "2026-10-12 17:42"
  final parts = v.split(RegExp(r'[ :]'));
  if (parts.length >= 6) {
    return '${parts[0]}-${parts[1]}-${parts[2]} ${parts[3]}:${parts[4]}';
  }
  return v;
}

/// 从 Make/Model 推断品牌。
String brandOf(String make, String model) {
  final text = '$make $model'.toLowerCase();
  const table = {
    'nikon': 'Nikon',
    'canon': 'Canon',
    'sony': 'Sony',
    'fujifilm': 'Fujifilm',
    'fuji': 'Fujifilm',
    'panasonic': 'Panasonic',
    'lumix': 'Panasonic',
    'leica': 'Leica',
    'hasselblad': 'Hasselblad',
    'olympus': 'OM System',
    'pentax': 'Pentax',
    'ricoh': 'Ricoh',
    'dji': 'DJI',
    'gopro': 'GoPro',
    'apple': 'Apple',
    'iphone': 'Apple',
    'google': 'Google',
    'pixel': 'Google',
    'xiaomi': 'Xiaomi',
    'huawei': 'HUAWEI',
    'oppo': 'OPPO',
    'vivo': 'vivo',
    'oneplus': 'OnePlus',
    'samsung': 'Samsung',
    'sigma': 'SIGMA',
    'zeiss': 'ZEISS',
    'kodak': 'Kodak',
    'honor': 'Honor',
    'motorola': 'Motorola',
    'nokia': 'Nokia',
    'realme': 'realme',
  };
  for (final entry in table.entries) {
    if (text.contains(entry.key)) return entry.value;
  }
  final first = make.trim().split(' ').firstOrNull ?? '';
  return first.isNotEmpty ? first[0].toUpperCase() + first.substring(1) : '';
}
