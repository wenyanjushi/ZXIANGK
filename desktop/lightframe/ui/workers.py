"""后台预览渲染线程。

QRunnable + 信号对象模式：worker 线程里渲染，完成后发信号回主线程更新界面，
避免大图渲染卡 UI。generation 序号用于丢弃过期结果。
"""
from __future__ import annotations

from PyQt6.QtCore import QObject, QRunnable, pyqtSignal


class _RenderSignals(QObject):
    done = pyqtSignal(int, bytes, int, int)    # gen, RGB bytes, width, height
    failed = pyqtSignal(int, str)              # gen, error message


class PreviewRenderTask(QRunnable):
    def __init__(self, gen: int, image_path: str, cfg, exif: dict, max_edge: int = 1200):
        super().__init__()
        self.gen = gen
        self.image_path = image_path
        self.cfg = cfg
        self.exif = exif
        self.max_edge = max_edge
        # 渲染时回填的配色判定（dict 由调用方在派发时就持有引用，
        # done 信号到达主线程后再读，避免为展示一行提示多挂一条跨线程信号）
        self.info: dict = {}
        self.signals = _RenderSignals()

    def run(self):
        try:
            from lightframe import renderer

            img = renderer.render(self.image_path, self.cfg, exif=self.exif,
                                  max_edge=self.max_edge, info=self.info)
            data = img.convert("RGB").tobytes()
            self.signals.done.emit(self.gen, data, img.width, img.height)
        except Exception as exc:  # noqa: BLE001
            self.signals.failed.emit(self.gen, str(exc))
