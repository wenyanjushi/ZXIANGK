#!/bin/bash
# Flutter 项目初始化脚本
# 用法：cd mobile && bash setup.sh
set -e

echo "=== 1. 生成平台脚手架（不会覆盖已有 lib/ 和 pubspec.yaml）==="
flutter create --org com.wenyanjushi --project-name lightframe --platforms android,ios .

echo "=== 2. 安装依赖 ==="
flutter pub get

echo "=== 3. 静态检查 ==="
flutter analyze

echo "=== 4. 构建 APK ==="
flutter build apk --release

echo "=== 完成！APK 在 build/app/outputs/flutter-apk/app-release.apk ==="
