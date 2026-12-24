# 光影框 LightFrame

给照片加上带 EXIF 参数的精致边框 —— 自动提取拍摄参数、自动取色生成渐变边框、自定义文字与 Logo。原图分辨率导出，预览与导出同一条渲染管线。

## 平台

| 平台 | 目录 | 技术栈 | 状态 |
|------|------|--------|------|
| Windows | `desktop/` | Python 3.13 + Pillow + PyQt6-Fluent-Widgets | ✅ 可用 |
| Android | `mobile/` | Flutter (Dart) | 🔧 **开发中** — 核心功能已完成，功能对齐 Windows 版中 |

## 功能

- **7 种边框样式**：经典白边 / 经典黑边 / 拍立得 / 电影宽幕 / 光影渐变 / 毛玻璃 / 纯净细边
- **EXIF 自动提取**：机型 / 镜头 / 焦距 / 光圈 / 快门 / ISO / 时间，每个字段可手改可隐藏
- **光影渐变**：从照片提取 5 个主色生成渐变边框（招牌功能）
- **毛玻璃**：背景用照片放大模糊延伸
- **品牌 Logo**：按相机品牌自动匹配（放入 `assets/logos/` 即可），支持原色 / 白 / 黑三版
- **自定义文字**：主标题 / 副标题 / 署名
- **16 款滤镜**：清透 / 胶片 / 暖阳 / 冷调 / 浓郁 / 柔光 / 黑白 / 哈苏 / 徕卡 / 秋日 / 春天 / 盛夏 / 寒冬 / 夕阳 / 朝霞 / 原片
- **裁切与旋转**：6 寸 / 3:2 / 16:9 等比例裁切，自由旋转
- **批量导出**：JPG / PNG，原图 / 2048 / 1080 尺寸
- **竖拍自动转正**：EXIF Orientation 自动处理
- **HEIC 兼容**：iPhone 照片直接导入

## Windows 版

### 运行

```bash
cd desktop
pip install -r requirements.txt
python main.py
```

### 打包 exe

```bash
cd desktop
build_exe.bat
# 产物在 dist/LightFrame.exe
```

### 添加品牌 Logo

把你的品牌 Logo 放入 `desktop/assets/logos/`，命名规则：

```
Nikon.png          # 主版本（黑），也是变体缺失时的兜底
Nikon white.png    # 白色版（深底用）
Nikon color.png    # 原色版（品牌主色）
```

支持的品牌：Nikon、Canon、Sony、Fujifilm、Panasonic、Leica、Hasselblad、OM System、Pentax、Ricoh、DJI、GoPro、Apple、Google、Xiaomi、HUAWEI、OPPO、vivo、OnePlus、Samsung、SIGMA、ZEISS、Kodak、Honor、Motorola、Nokia、realme。

没有图片 Logo 的品牌自动用加粗品牌名作为文字 Logo。

> ⚠️ 本仓库不附带任何品牌商标 Logo。请自行获取并放入 `assets/logos/`，仅限个人作品展示使用。

## Android 版

### 环境要求

- Flutter SDK 3.27+
- Android SDK (API 21+)
- Java JDK 17+

### 构建 APK

```bash
cd mobile
bash setup.sh
# 或手动：
flutter create --org com.wenyanjushi --project-name lightframe --platforms android,ios .
flutter pub get
flutter build apk --release
# 产物在 build/app/outputs/flutter-apk/app-release.apk
```

### 开发运行

```bash
cd mobile
flutter pub get
flutter run
```

### 添加品牌 Logo

把你的品牌 Logo 放入 `mobile/assets/logos/`，命名规则同桌面版。

> ⚠️ 本仓库不附带任何品牌商标 Logo。请自行获取并放入 `assets/logos/`，仅限个人作品展示使用。

## 渲染管线

```
照片 → EXIF 方向转正 → 裁切/旋转 → 滤镜调色 → 画布背景
  → 照片圆角+投影 → 底部文字区（参数条/拍立得/电影/极简）→ Logo → 成品
```

预览与导出共用同一条管线，只差分辨率。24MP 全尺寸导出约 1.8 秒。

## 第三方许可证

- **Noto Sans SC**: SIL OFL 1.1（字体可自由使用）
- **PyQt6**: GPL v3
- **qfluentwidgets**: GPL v3
- **Pillow**: HPND
- **piexif**: MIT
- **pillow-heif**: BSD-2-Clause

本项目整体采用 **GPL-3.0**，详见 [LICENSE](LICENSE)。

## 已知限制

- 尼康 NEF RAW 通过提取内嵌 JPEG 支持预览，全分辨率需导出 JPG
- 佳能快门数因 MakerNote 加密暂不支持
- 品牌 Logo 仅限个人作品展示，不可商用
