import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:image/image.dart' as img;
import 'package:file_picker/file_picker.dart';
import 'package:path_provider/path_provider.dart';

import 'core/renderer.dart';
import 'core/presets.dart';
import 'core/exif_reader.dart';

void main() {
  runApp(const LightFrameApp());
}

class LightFrameApp extends StatelessWidget {
  const LightFrameApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: '光影框 LightFrame',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorSchemeSeed: const Color(0xFF6C5CE7),
        useMaterial3: true,
        fontFamily: 'NotoSansSC',
      ),
      home: const EditorPage(),
    );
  }
}

class EditorPage extends StatefulWidget {
  const EditorPage({super.key});

  @override
  State<EditorPage> createState() => _EditorPageState();
}

class _EditorPageState extends State<EditorPage> {
  ui.Image? _photo;
  ExifData _exif = ExifData.empty();
  FrameConfig _config = FrameConfig();
  RenderResult? _result;
  bool _loading = false;
  String _statusText = '';

  Future<void> _pickImage() async {
    final result = await FilePicker.platform.pickFiles(
      type: FileType.image,
      allowMultiple: false,
    );
    if (result == null || result.files.isEmpty) return;
    final path = result.files.first.path;
    if (path == null) return;

    setState(() {
      _loading = true;
      _statusText = '读取中...';
    });
    try {
      final bytes = await File(path).readAsBytes();
      _exif = readExif(bytes);
      final codec = ui.instantiateImageCodec(bytes);
      final frame = await codec.getNextFrame();
      _photo = frame.image;
      _statusText = _exif.model.isNotEmpty
          ? '${_exif.make} ${_exif.model}'
          : '已导入';
      _render();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('读取失败: $e')),
        );
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  void _render() {
    if (_photo == null) return;
    final result = render(
      photo: _photo!,
      cfg: _config,
      exif: _exif,
      maxEdge: 800,
    );
    setState(() => _result = result);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('光影框'),
        actions: [
          IconButton(
            icon: const Icon(Icons.photo_library),
            onPressed: _pickImage,
            tooltip: '选择照片',
          ),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _photo == null
              ? _emptyState()
              : _editorBody(),
      floatingActionButton: _photo == null
          ? null
          : FloatingActionButton.extended(
              onPressed: _export,
              icon: const Icon(Icons.download),
              label: const Text('导出'),
            ),
    );
  }

  Widget _emptyState() {
    return Center(
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Icon(Icons.add_photo_alternate_outlined,
              size: 80, color: Theme.of(context).colorScheme.outline),
          const SizedBox(height: 16),
          Text('点击右上角选择一张照片',
              style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 8),
          if (_statusText.isNotEmpty)
            Text(_statusText,
                style: Theme.of(context).textTheme.bodySmall),
          const SizedBox(height: 16),
          ElevatedButton.icon(
            onPressed: _pickImage,
            icon: const Icon(Icons.upload_file),
            label: const Text('选择照片'),
          ),
        ],
      ),
    );
  }

  Widget _editorBody() {
    return Column(
      children: [
        // 预览区
        Expanded(
          child: Container(
            color: Colors.black12,
            child: _result != null
                ? RawImage(
                    image: _result!.image,
                    fit: BoxFit.contain,
                  )
                : const Center(child: CircularProgressIndicator()),
          ),
        ),
        // 控制面板
        _controlPanel(),
      ],
    );
  }

  Widget _controlPanel() {
    return Container(
      constraints: const BoxConstraints(maxHeight: 320),
      child: ListView(
        padding: const EdgeInsets.all(12),
        children: [
          // 样式选择
          const Text('边框样式',
              style: TextStyle(fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          SizedBox(
            height: 44,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              itemCount: presets.length,
              separatorBuilder: (_, __) => const SizedBox(width: 8),
              itemBuilder: (context, i) {
                final p = presets[i];
                final selected = _config.style == p.key;
                return ChoiceChip(
                  label: Text(p.name),
                  selected: selected,
                  onSelected: (_) {
                    setState(() => _config = _config.copyWith(style: p.key));
                    _render();
                  },
                );
              },
            ),
          ),
          const SizedBox(height: 12),
          // 文字输入
          Row(
            children: [
              Expanded(
                child: TextField(
                  decoration: const InputDecoration(
                    labelText: '标题',
                    border: OutlineInputBorder(),
                    isDense: true,
                  ),
                  onChanged: (v) {
                    _config = _config.copyWith(title: v);
                    _render();
                  },
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: TextField(
                  decoration: const InputDecoration(
                    labelText: '署名',
                    border: OutlineInputBorder(),
                    isDense: true,
                  ),
                  onChanged: (v) {
                    _config = _config.copyWith(signature: v);
                    _render();
                  },
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: TextField(
                  decoration: const InputDecoration(
                    labelText: '副标题',
                    border: OutlineInputBorder(),
                    isDense: true,
                  ),
                  onChanged: (v) {
                    _config = _config.copyWith(subtitle: v);
                    _render();
                  },
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          // 参数开关
          Wrap(
            spacing: 0,
            children: [
              FilterChip(
                label: const Text('机型'),
                selected: _config.showModel,
                onSelected: (v) {
                  _config = _config.copyWith(showModel: v);
                  _render();
                },
              ),
              FilterChip(
                label: const Text('镜头'),
                selected: _config.showLens,
                onSelected: (v) {
                  _config = _config.copyWith(showLens: v);
                  _render();
                },
              ),
              FilterChip(
                label: const Text('参数'),
                selected: _config.showFocal,
                onSelected: (v) {
                  setState(() {
                    _config = _config.copyWith(
                      showFocal: v,
                      showAperture: v,
                      showShutter: v,
                      showIso: v,
                    );
                  });
                  _render();
                },
              ),
              FilterChip(
                label: const Text('日期'),
                selected: _config.showDate,
                onSelected: (v) {
                  _config = _config.copyWith(showDate: v);
                  _render();
                },
              ),
            ],
          ),
          const SizedBox(height: 12),
          // 留白缩放
          Row(
            children: [
              const Text('留白', style: TextStyle(fontWeight: FontWeight.bold)),
              Expanded(
                child: Slider(
                  value: _config.padScale,
                  min: 0.6,
                  max: 1.6,
                  divisions: 20,
                  label: '${(_config.padScale * 100).round()}%',
                  onChanged: (v) {
                    _config = _config.copyWith(padScale: v);
                    _render();
                  },
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          // 文字缩放
          Row(
            children: [
              const Text('字号', style: TextStyle(fontWeight: FontWeight.bold)),
              Expanded(
                child: Slider(
                  value: _config.fontScale,
                  min: 0.6,
                  max: 1.6,
                  divisions: 20,
                  label: '${(_config.fontScale * 100).round()}%',
                  onChanged: (v) {
                    _config = _config.copyWith(fontScale: v);
                    _render();
                  },
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Future<void> _export() async {
    if (_photo == null) return;
    setState(() => _loading = true);
    try {
      final result = render(
        photo: _photo!,
        cfg: _config,
        exif: _exif,
      );
      final byteData = await result.image.toByteData(format: ui.ImageByteFormat.png);
      final dir = await getTemporaryDirectory();
      final file = File('${dir.path}/export.jpg');
      await file.writeAsBytes(byteData!.buffer.asUint8List());
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('已导出到 ${file.path}')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('导出失败: $e')),
        );
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }
}
