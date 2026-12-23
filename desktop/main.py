"""光影框 LightFrame 入口。

用法：
    python main.py              # 开发运行
    python main.py 照片.jpg     # 启动时直接导入指定照片
    LightFrame.exe --selftest   # 自检：验证资源/字体/渲染管线，结果写入同目录 selftest_report.txt
"""
from __future__ import annotations

import os
import sys
import time

# 保证源码目录在路径最前（开发运行 & 打包都生效）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PyQt6.QtWidgets import QApplication  # noqa: E402


def _write_report(lines: list) -> None:
    """把自检结果写到本程序所在目录（--windowed 模式没有控制台，只能写文件）。"""
    base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else \
        os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(base, "selftest_report.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


def selftest(raw_path: str | None = None) -> int:
    """自检：资源路径、字体注册、RAW 模块、7 种样式渲染。返回 0 通过 / 1 失败。

    可选用例：`LightFrame.exe --selftest 某张照片.NEF`
             额外验证真实 RAW 的 EXIF / 解码 / 渲染全链路。
    """
    lines = ["光影框 LightFrame 自检报告", "=" * 40]
    ok = True

    try:
        from lightframe import resources

        lines.append("BASE_DIR: {}".format(resources.BASE_DIR))
        for label, path in (("中文字体-常规", resources.FONT_REGULAR),
                            ("中文字体-粗体", resources.FONT_BOLD)):
            exists = os.path.exists(path)
            lines.append("{}: {} ({})".format(label, "OK" if exists else "缺失", path))
            ok = ok and exists
        logos = sorted(f for f in os.listdir(resources.LOGOS_DIR)
                       if f.lower().endswith(".png")) if os.path.isdir(resources.LOGOS_DIR) else []
        lines.append("Logo 素材: {} 个（{}）".format(
            len(logos), " / ".join(f[:-4] for f in logos[:6]) + (" …" if len(logos) > 6 else "")))
        missing = [f for f in ("Nikon.png", "Nikon Z6III.png") if f not in logos]
        if missing:
            lines.append("  缺关键素材: {}".format(missing))
        ok = ok and bool(logos) and not missing
    except Exception as exc:  # noqa: BLE001
        lines.append("资源检查失败: {}".format(exc))
        ok = False

    # RAW 支持模块（NEF/CR2/ARW/DNG…：提取内嵌 JPEG + piexif 读 EXIF）
    try:
        from lightframe import raw_reader

        lines.append("RAW 支持: {}（{} 种扩展名，piexif {}）".format(
            "已启用" if raw_reader.PIEXIF_OK else "受限",
            len(raw_reader.RAW_EXTS),
            "可用" if raw_reader.PIEXIF_OK else "缺失"))
        ok = ok and raw_reader.PIEXIF_OK
    except Exception as exc:  # noqa: BLE001
        lines.append("RAW 模块加载失败: {}".format(exc))
        ok = False

    # 机械快门次数（MakerNote 0x00A7）：确认读取模块与查看窗口都被打进包里
    try:
        from lightframe import shutter_info
        from lightframe.ui import shutter_dialog

        needed = ("read_info", "scan_paths", "count_photos")
        ready = (all(hasattr(shutter_info, n) for n in needed)
                 and hasattr(shutter_dialog, "ShutterDialog")
                 and hasattr(shutter_dialog, "ScanWorker"))
        lines.append("机械快门次数: {}（读取模块 / 查看窗口 / 后台扫描）".format(
            "已打包" if ready else "不完整"))
        ok = ok and ready
    except Exception as exc:  # noqa: BLE001
        lines.append("机械快门次数模块加载失败: {}".format(exc))
        ok = False

    # 滤镜与几何调整（用 120x80 小图快跑一遍，确认模块与算法都在）
    try:
        from PIL import Image as _ProbeImage

        from lightframe import filters, transform

        probe = _ProbeImage.new("RGB", (120, 80), (120, 140, 90))
        filtered = filters.apply(probe, "film", 1.0)
        adjusted = transform.apply(probe, transform.Transform(quarter=1, angle=2.0, ratio="1:1"))
        lines.append("滤镜: {} 个预设（{}）".format(
            len(filters.ORDER), " / ".join(filters.name_of(k) for k in filters.ORDER)))
        lines.append("调整: 旋转+微调+1:1 裁切 -> {}x{}".format(*adjusted.size))
        ok = ok and filtered.size == probe.size and adjusted.size[0] == adjusted.size[1]
    except Exception as exc:  # noqa: BLE001
        lines.append("滤镜/调整自检失败: {}".format(exc))
        ok = False

    app = QApplication.instance() or QApplication(sys.argv)
    lines.append("Qt 版本: {}".format(app.applicationVersion() or "已加载"))
    try:
        from lightframe.fontsetup import register_app_fonts

        registered = register_app_fonts(app)
        lines.append("界面中文字体注册: {}".format("OK" if registered else "失败"))
        ok = ok and registered
    except Exception as exc:  # noqa: BLE001
        lines.append("字体注册失败: {}".format(exc))
        ok = False

    # 造一张带 EXIF 的测试图，跑通 7 种样式
    try:
        from PIL import Image, ImageDraw
        import piexif

        from lightframe import renderer
        from lightframe.renderer import FrameConfig

        tmp = Image.new("RGB", (1600, 1067), (40, 60, 110))
        ImageDraw.Draw(tmp).ellipse([100, 100, 500, 500], fill=(240, 190, 90))
        exif_bytes = piexif.dump({
            "0th": {piexif.ImageIFD.Make: b"NIKON CORPORATION",
                    piexif.ImageIFD.Model: b"NIKON Z6III"},
            "Exif": {piexif.ExifIFD.LensModel: b"NIKKOR Z 24-120mm f/4 S",
                     piexif.ExifIFD.FocalLength: (50, 1),
                     piexif.ExifIFD.FNumber: (40, 10),
                     piexif.ExifIFD.ExposureTime: (1, 250),
                     piexif.ExifIFD.ISOSpeedRatings: (200, 1),
                     piexif.ExifIFD.DateTimeOriginal: b"2026:10:12 17:42:08"},
            "GPS": {}, "1st": {}, "thumbnail": None,
        })
        base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else \
            os.path.dirname(os.path.abspath(__file__))
        tmp_path = os.path.join(base, "_selftest_input.jpg")
        tmp.save(tmp_path, "JPEG", quality=90, exif=exif_bytes)

        exif = renderer.read_exif(tmp_path)
        lines.append("EXIF 读取: {} / {}".format(exif.get("model"), exif.get("lens")))
        ok = ok and exif.get("model") == "NIKON Z6III"

        for style in ("classic_white", "classic_black", "polaroid", "cinema",
                      "gradient", "blur", "hairline"):
            img = renderer.render(tmp_path, FrameConfig(style=style, title="自检"),
                                  exif=exif, max_edge=900)
            lines.append("样式 {}: OK {}x{}".format(style, *img.size))

        # 文字配色自动识别：浅底黑字 / 深底白字（不加描边）
        from lightframe import palette
        for tag, color, expect_light in (("浅底", (230, 210, 130), False),
                                         ("深底", (24, 28, 36), True)):
            probe = os.path.join(base, "_selftest_{}.jpg".format(tag))
            Image.new("RGB", (1200, 800), color).save(probe, "JPEG", quality=90)
            info = {}
            renderer.render(probe, FrameConfig(style="blur", title="自检"),
                            exif={}, max_edge=900, info=info)
            want_text = palette.TEXT_LIGHT if expect_light else palette.TEXT_DARK
            hit = (info.get("light_text") is expect_light
                   and info.get("text_color") == want_text
                   and "stroke_color" not in info)
            lines.append("文字配色 {}: {}（背景亮度 {:.1f}）{}".format(
                tag, info.get("label"), info.get("bg_luminance", 0),
                "OK" if hit else "FAIL"))
            ok = ok and hit
            os.remove(probe)
        # 手动覆盖：强制浅色文字时，浅底也要用白字
        info = {}
        renderer.render(tmp_path, FrameConfig(style="classic_white", title="自检",
                                              text_color_mode="light"),
                        exif={}, max_edge=900, info=info)
        hit = (info.get("light_text") is True
               and info.get("text_color") == palette.TEXT_LIGHT)
        lines.append("文字配色 手动覆盖: {} {}".format(info.get("label"), "OK" if hit else "FAIL"))
        ok = ok and hit
        os.remove(tmp_path)
    except Exception as exc:  # noqa: BLE001
        import traceback

        lines.append("渲染自检失败: {}".format(exc))
        lines.append(traceback.format_exc())
        ok = False

    # 可选：命令行指定真实 RAW 时，跑一遍 EXIF / 解码 / 渲染全链路
    if raw_path and os.path.isfile(raw_path):
        lines.append("-" * 40)
        lines.append("RAW 端到端: {}".format(os.path.basename(raw_path)))
        try:
            from lightframe import raw_reader, renderer
            from lightframe.renderer import FrameConfig

            t0 = time.time()
            rx = renderer.read_exif(raw_path)
            lines.append("  EXIF: {} / {} / f{} / {} / ISO{} / {}（{:.0f}ms）".format(
                rx.get("model") or "-", rx.get("lens") or "-", rx.get("aperture") or "-",
                rx.get("shutter") or "-", rx.get("iso") or "-", rx.get("datetime") or "-",
                (time.time() - t0) * 1000))

            t0 = time.time()
            img = renderer.open_image(raw_path, max_edge=1200)
            lines.append("  解码: {}x{}  方向标记={}  {:.0f}ms".format(
                img.width, img.height, raw_reader.read_orientation(raw_path),
                (time.time() - t0) * 1000))
            lines.append("  快门数: {}".format(
                "{} 次".format(rx["shutter_count"]) if rx.get("shutter_count") is not None
                else "未读到（该机型不支持或字段缺失）"))

            out = renderer.render(raw_path, FrameConfig(style="classic_white", title="RAW 自检"),
                                  exif=rx, max_edge=900)
            lines.append("  渲染: OK {}x{}".format(*out.size))
            lines.append("  结果: {}".format(
                "通过" if (rx.get("model") and img.width > 0) else "数据不完整"))
            ok = ok and bool(rx.get("model")) and img.width > 0
        except Exception as exc:  # noqa: BLE001
            import traceback

            lines.append("  RAW 端到端失败: {}".format(exc))
            lines.append(traceback.format_exc())
            ok = False

    lines.append("=" * 40)
    lines.append("结论: {}".format("全部通过" if ok else "存在失败项"))
    _write_report(lines)
    return 0 if ok else 1


def main():
    if "--selftest" in sys.argv:
        # --selftest 之后可以再跟一个照片路径（含 RAW），额外验证该文件的读取链路
        extras = [a for a in sys.argv[1:] if not a.startswith("-")]
        sys.exit(selftest(extras[0] if extras else None))

    app = QApplication(sys.argv)
    app.setApplicationName("LightFrame")
    app.setOrganizationName("LightFrame")

    # 注册自带中文字体，保证任何机器上界面中文都不变方框
    from lightframe.fontsetup import register_app_fonts

    register_app_fonts(app)

    from lightframe.ui.main_window import MainWindow

    window = MainWindow()
    window.show()

    # 命令行传入的照片直接导入
    for arg in sys.argv[1:]:
        if os.path.isfile(arg):
            window.editor.add_photos([arg])
            break

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
