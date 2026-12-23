import 'dart:io';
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
  img.Image? _photo;
  ExifData _exif = ExifData.empty();
  FrameConfig _config = FrameConfig();
  RenderResult? _result;
  bool _loading = false;

  Future<void> _pickImage() async {
    final result = await FilePicker.platform.pickFiles(
      type: FileType.image,
      allowMultiple: false,
    );
    if (result == null || result.files.isEmpty) return;
    final path = result.files.first.path;
    if (path == null) return;

    setState(() => _loading = true);
    try {
      final bytes = await File(path).readAsBytes();
      _photo = img.decodeImage(bytes);
      _exif = readExif(bytes);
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
                ? Image.memory(
                    imageToBytes(_result!.image),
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
      constraints: const BoxConstraints(maxHeight: 280),
      child: ListView(
        padding: const EdgeInsets.all(12),
        children: [
          // 样式选择
          const Text('边框样式', style: TextStyle(fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          SizedBox(
            height: 40,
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
          // 文字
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
              FilterChip(label: const Text('机型'), selected: _config.showModel,
                onSelected: (v) { _config = _config.copyWith(showModel: v); _render(); }),
              FilterChip(label: const Text('镜头'), selected: _config.showLens,
                onSelected: (v) { _config = _config.copyWith(showLens: v); _render(); }),
              FilterChip(label: const Text('参数'), selected: _config.showFocal,
                onSelected: (v) { setState(() { _config = _config.copyWith(showFocal: v, showAperture: v, showShutter: v, showIso: v); }); _render(); }),
              FilterChip(label: const Text('日期'), selected: _config.showDate,
                onSelected: (v) { _config = _config.copyWith(showDate: v); _render(); }),
            ],
          ),
        ],
      ),
    );
  }

  Future<void> _export() async {
    if (_photo == null) return;
    final result = render(
      photo: _photo!,
      cfg: _config,
      exif: _exif,
    );
    final bytes = encodeJpg(result.image, quality: 95);
    final dir = await getTemporaryDirectory();
    final file = File('${dir.path}/export.jpg');
    await file.writeAsBytes(bytes);
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('已导出到 ${file.path}')),
      );
    }
  }
}

// 辅助函数
Uint8List encodeJpg(img.Image image, {int quality = 95}) {
  return img.encodeJpg(image, quality: quality);
}
