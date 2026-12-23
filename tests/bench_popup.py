"""Measure dropdown open latency (cold and warm)."""

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.hardware import detect  # noqa: E402
from app.ui import MainWindow  # noqa: E402


def main():
    app = QApplication.instance() or QApplication([])
    win = MainWindow(detect())
    win.set_theme("dark")
    win.show()
    app.processEvents()
    combo = win.repair.scene

    t0 = time.perf_counter()
    combo.showPopup()
    app.processEvents()
    cold = (time.perf_counter() - t0) * 1000
    win._combo_overlay.close_popup()

    samples = []
    for _ in range(30):
        t0 = time.perf_counter()
        combo.showPopup()
        app.processEvents()
        samples.append((time.perf_counter() - t0) * 1000)
        win._combo_overlay.close_popup()

    samples.sort()
    print(f"cold open: {cold:.1f} ms")
    print(f"warm open: min {samples[0]:.1f} / median {samples[15]:.1f} / "
          f"p95 {samples[28]:.1f} ms")


if __name__ == "__main__":
    main()
