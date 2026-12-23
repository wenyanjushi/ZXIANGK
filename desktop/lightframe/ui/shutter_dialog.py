# -*- coding: utf-8 -*-
"""「机械快门次数」查看窗口。

显示相机快门组件的累计释放次数，以及这张照片的全部拍摄参数。
支持：查看当前照片 / 选其它照片（NEF、机内 JPG）/ 扫描文件夹取最大值。
"""
from __future__ import annotations

import os

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel,
                             QProgressBar, QTextEdit, QVBoxLayout)
from qfluentwidgets import FluentIcon, PrimaryPushButton, PushButton

from .. import exif_reader, raw_reader, shutter_info


class ScanWorker(QThread):
    """后台扫文件夹，避免大批量 RAW 把界面卡住。"""
    progress = pyqtSignal(int, int)
    done = pyqtSignal(list, int)

    def __init__(self, folder: str, recursive: bool = True, parent=None):
        super().__init__(parent)
        self.folder = folder
        self.recursive = recursive

    def run(self):
        paths = list(shutter_info.scan_paths(self.folder, self.recursive))
        found = []
        for i, p in enumerate(paths, 1):
            try:
                c = exif_reader.read_shutter_count(p)
            except Exception:
                c = None
            if c:
                found.append((c, p))
            if i % 5 == 0 or i == len(paths):
                self.progress.emit(i, len(paths))
        found.sort(key=lambda t: -t[0])
        self.done.emit(found, len(paths))


class ShutterDialog(QDialog):
    def __init__(self, parent=None, current_path: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("机械快门次数 · 光影框")
        self.resize(700, 660)
        self.setMinimumSize(560, 520)
        self.current_path = current_path
        self.worker = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)

        cap = QLabel("相机机械快门累计释放次数")
        cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cap.setStyleSheet("color:#7d8798;font-size:13px;")
        lay.addWidget(cap)

        self.big = QLabel("—")
        self.big.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.big.setStyleSheet("font-size:48px;font-weight:700;color:#4a9bff;")
        lay.addWidget(self.big)

        self.sub = QLabel("还没选择照片")
        self.sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub.setWordWrap(True)
        self.sub.setStyleSheet("font-size:12px;color:#7d8798;")
        lay.addWidget(self.sub)

        self.hint = QLabel("")
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(
            "background:rgba(220,150,40,0.12);border:1px solid rgba(220,150,40,0.45);"
            "border-radius:6px;padding:9px 11px;font-size:12px;line-height:150%;")
        self.hint.hide()
        lay.addWidget(self.hint)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_current = PushButton(FluentIcon.PHOTO, "当前照片")
        self.btn_pick = PrimaryPushButton(FluentIcon.FOLDER, "选择其它照片…")
        self.btn_scan = PushButton(FluentIcon.SEARCH, "扫描文件夹…")
        self.btn_close = PushButton("关闭")
        for b in (self.btn_current, self.btn_pick, self.btn_scan, self.btn_close):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        self.progress = QProgressBar()
        self.progress.hide()
        lay.addWidget(self.progress)

        title = QLabel("拍摄参数")
        title.setStyleSheet("font-weight:600;font-size:13px;margin-top:4px;")
        lay.addWidget(title)
        self.params = QTextEdit()
        self.params.setReadOnly(True)
        self.params.setMinimumHeight(230)
        lay.addWidget(self.params, 1)

        note = QLabel(
            "机械快门次数 ≠ 照片的快门速度。使用电子快门拍摄时这个数不会增加；"
            "Lightroom / Photoshop 导出的 JPEG 会丢掉 MakerNote，须用机内原片 JPG 或 NEF 才能读到。")
        note.setWordWrap(True)
        note.setStyleSheet("color:#7d8798;font-size:11px;line-height:150%;")
        lay.addWidget(note)

        self.btn_current.clicked.connect(self._on_current)
        self.btn_pick.clicked.connect(self._on_pick)
        self.btn_scan.clicked.connect(self._on_scan)
        self.btn_close.clicked.connect(self.accept)
        self.btn_current.setEnabled(bool(current_path))

        if current_path:
            self.show_info(current_path)
        else:
            self._set_head(None, "还没选择照片")
            self.hint.setText("点「选择其它照片」挑一张相机直出的 JPG 或原始 NEF；"
                              "或者点「扫描文件夹」，会自动找出快门次数最大的那张。")
            self.hint.show()
            self.params.setHtml(self._table([]))

    # ------------------------------------------------------------ 显示
    def _set_head(self, count, sub: str):
        self.big.setText("{:,} 次".format(count) if count else "读不到")
        self.big.setStyleSheet("font-size:48px;font-weight:700;color:{};".format(
            "#4a9bff" if count else "#d08a3a"))
        self.sub.setText(sub)

    def _table(self, rows) -> str:
        if not rows:
            return "<p style='color:#888'>暂无参数</p>"
        tr = "".join(
            "<tr><td style='padding:2px 16px 2px 0;color:#7d8798;white-space:nowrap;'>{}</td>"
            "<td style='padding:2px 0;'>{}</td></tr>".format(k, v) for k, v in rows)
        return "<table cellpadding='2'>" + tr + "</table>"

    def show_info(self, path: str):
        self.current_path = path
        d = shutter_info.read_info(path)
        cnt = d["shutter_count"]
        self._set_head(cnt, "{}  ·  {}  ·  {}".format(
            d["file"], d["camera"], d["datetime"]))
        if cnt:
            self.hint.hide()
        else:
            self.hint.setText(d["reason"] or "读不到机械快门次数。")
            self.hint.show()

        ev = d.get("ev")
        rows = [
            ("机械快门次数", "{:,} 次".format(cnt) if cnt else "读不到"),
            ("机身", d["camera"]),
            ("机身序列号", d["serial"] or "—"),
            ("镜头", d["lens"]),
            ("快门速度", d["shutter"]),
            ("光圈", "f/" + d["aperture"] if d["aperture"] not in ("—", "") else "—"),
            ("ISO", d["iso"]),
            ("焦距", d["focal"]),
            ("曝光补偿", ("{:+.1f} EV".format(ev)) if ev is not None else "—"),
            ("曝光程序", d["program"]),
            ("测光模式", d["metering"]),
            ("白平衡", d["wb"]),
            ("拍摄时间", d["datetime"]),
            ("像素尺寸", d["size"]),
            ("文件大小", "{:.1f} MB".format(d["mb"]) if d["mb"] else "—"),
            ("处理 / 导出软件", d["software"] or "—"),
            ("MakerNote", "有" if d["has_maker"] else "无（已被剥离）"),
            ("文件路径", path),
        ]
        self.params.setHtml(self._table(rows))

    # ------------------------------------------------------------ 动作
    def _on_current(self):
        if self.current_path:
            self.show_info(self.current_path)

    def _on_pick(self):
        p, _ = QFileDialog.getOpenFileName(
            self, "选择相机直出的照片或 RAW", "", raw_reader.IMAGE_FILTER)
        if p:
            self.show_info(p)
            self.btn_current.setEnabled(True)

    def _on_scan(self):
        folder = QFileDialog.getExistingDirectory(self, "选择照片文件夹")
        if not folder:
            return
        total = shutter_info.count_photos(folder, True)
        if not total:
            self.hint.setText("这个文件夹（含子文件夹）里没找到支持的照片。")
            self.hint.show()
            return
        self.progress.setRange(0, total)
        self.progress.setValue(0)
        self.progress.show()
        self.btn_scan.setEnabled(False)
        self.btn_pick.setEnabled(False)
        self.sub.setText("正在扫描 {} 张照片…".format(total))
        self.worker = ScanWorker(folder, True, self)
        self.worker.progress.connect(lambda i, n: self.progress.setValue(i))
        self.worker.done.connect(self._on_scan_done)
        self.worker.start()

    def _on_scan_done(self, found: list, scanned: int):
        self.progress.hide()
        self.btn_scan.setEnabled(True)
        self.btn_pick.setEnabled(True)
        if not found:
            self._set_head(None, "扫描了 {} 张，没有一张能读到机械快门次数".format(scanned))
            self.hint.setText("这个文件夹里的图大概率都是 Lightroom / Photoshop 导出的 JPEG，"
                              "MakerNote 已被剥离。请换一个放相机原片或 NEF 的文件夹。")
            self.hint.show()
            self.params.setHtml(self._table([]))
            return
        count, path = found[0]
        self._set_head(count, "扫描 {} 张  ·  最大值来自 {}".format(scanned, os.path.basename(path)))
        self.hint.hide()
        self.show_info(path)
        self.big.setText("{:,} 次".format(count))
        self.sub.setText("扫描 {} 张  ·  最大值来自 {}".format(scanned, os.path.basename(path)))
        rows = [("扫描张数", str(scanned)),
                ("能读到快门数的", "{} 张".format(len(found))),
                ("当前相机快门数", "{:,} 次".format(count)),
                ("依据文件", path)]
        for c, p in found[1:8]:
            rows.append(("同目录其它", "{:,} 次  ·  {}".format(c, os.path.basename(p))))
        self.params.setHtml(self._table(rows))
