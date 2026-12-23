"""Check the real VERO 1.0 widgets and capture their appearance.

Usage: python macOS/Tests/OriginalUI.py /path/to/screenshots
"""

import hashlib
import inspect
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel

from app.ui import MainWindow, ParticleSlider


HARDWARE = {
    "cpu": {"name": "Apple M4", "cores": 10, "threads": 10},
    "gpus": [{"name": "Apple M4", "vram_gb": 16, "driver": None}],
    "dml_available": True,
    "recommended": "dml",
    "providers": ["CoreMLExecutionProvider", "CPUExecutionProvider"],
}

# The unmodified class from app/ui.py at upstream commit 38b8ded.
SLIDER_SHA256 = "c0c6647c8c59bdfaf28b93ae528851d0766943dce8a5d68c7c0f2f60b550912c"
STOPS = [(0, "原图", 30), (30, "普通", 60), (70, "推荐", 90), (100, "Ultra", 120)]


def wait_for(condition, message):
    deadline = time.monotonic() + 3
    while not condition():
        if time.monotonic() >= deadline:
            raise AssertionError(message)
        QTest.qWait(20)


def capture(widget, out, name):
    QApplication.processEvents()
    frame = widget.grab()
    assert not frame.isNull() and frame.save(str(out / f"{name}.png")), name
    return frame.toImage()


def slider_checks(window, out):
    panel = window.repair
    slider = panel.strength
    assert type(slider) is ParticleSlider
    code = inspect.getsource(ParticleSlider).strip().encode("utf-8")
    assert hashlib.sha256(code).hexdigest() == SLIDER_SHA256, "3.0 energy bar changed"
    assert (slider.minimum(), slider.maximum(), slider.value()) == (0, 3, 1)
    assert slider.SPEED_SCALE == [1.0, 1.0, 1.8, 2.8]
    assert slider._timer.isActive() and slider._timer.interval() == 10
    assert slider._timer.timerType() == Qt.PreciseTimer
    assert len(slider._particles) == 120

    def point(index):
        return QPoint(round(12 + index * (slider.width() - 24) / 3), slider.height() // 2)

    def verify(index):
        percent, title, count = STOPS[index]
        assert slider.value() == index
        assert (slider.percent(), slider.title(), slider.particle_count()) == STOPS[index]
        assert panel.strength_val.text() == f"{percent}%"
        assert panel.strength_tag.text() == title
        assert panel.options()["strength"] == percent / 100
        # Measure a real timer interval, without calling the animation by hand.
        previous = [(p[0], p[4]) for p in slider._particles]
        wait_for(lambda: slider._particles[0][4] != previous[0][1], "no timer animation")
        moved = [(p[0], p[4]) != old for p, old in zip(slider._particles, previous)]
        assert moved == [True] * count + [False] * (120 - count)

    for index, (percent, _, _) in enumerate(STOPS):
        QTest.mouseClick(slider, Qt.LeftButton, pos=point(index))
        verify(index)
        wait_for(lambda: slider._pos == index / 3, f"slider did not settle at {percent}%")
        capture(window, out, f"repair-{percent}")
        frame = capture(slider, out, f"energy-{percent}")
        if percent == 100:
            QTest.qWait(160)
            assert frame != capture(slider, out, "energy-100-next"), "static particles"

    # Supply the held-button mask explicitly even under Qt's offscreen backend.
    QTest.mousePress(slider, Qt.LeftButton, pos=point(3))
    assert slider._dragging
    for index in (2, 1, 0, 1, 2, 3):
        pos = point(index)
        QApplication.sendEvent(slider, QMouseEvent(
            QEvent.MouseMove, QPointF(pos), QPointF(slider.mapToGlobal(pos)),
            Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        verify(index)
    QTest.mouseRelease(slider, Qt.LeftButton, pos=point(3))
    assert not slider._dragging
    print("PASS original ParticleSlider source, clicks, dragging and timed particle motion")


def single_click_checks(window):
    workspace = window.workspace
    drop = workspace.drop
    fixture = ROOT / "tests" / "fixtures" / "demo.png"
    blank = QPoint(20, 20)
    assert drop.rect().contains(blank) and not drop.card.geometry().contains(blank)
    for target, pos in ((drop.card, drop.card.rect().center()), (drop, blank)):
        assert window.current is None and drop.isVisible()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(fixture), "")) as picker:
            QTest.mouseClick(target, Qt.LeftButton, pos=pos)
            wait_for(lambda: workspace.view.isVisible(), "single click did not load photo")
            QApplication.processEvents()
            picker.assert_called_once()
            assert Path(window.current) == fixture and workspace.last_size == (320, 200)
        QTest.mouseClick(workspace.undo_btn, Qt.LeftButton)
        wait_for(lambda: drop.isVisible() and window.current is None, "undo did not clear photo")
    print("PASS one left click opens the picker once and loads the photo on both card and canvas")


def main(out):
    out.mkdir(exist_ok=True, parents=True)
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    win = MainWindow(HARDWARE)
    win.set_theme("light")
    win.resize(1360, 860)
    win.show()
    try:
        QTest.qWait(100)
        assert (win.width(), win.height()) == (1360, 860)
        assert win.left_panel.width() == 340
        assert win.findChild(QLabel, "brandVersion").text() == "1.0"
        assert win.workspace.drop.isVisible()
        wait_for(lambda: win.repair.strength._pos == 1 / 3, "initial strength")
        capture(win, out, "repair-light")
        single_click_checks(win)
        slider_checks(win, out)
        for field in ("scene", "model"):
            combo = getattr(win.repair, field)
            QTest.mouseClick(combo, Qt.LeftButton)
            QTest.qWait(200)
            overlay = win._combo_overlay
            assert overlay.isVisible() and overlay.list.count() == combo.count()
            capture(win, out, f"popup-{field}")
            QTest.keyClick(combo, Qt.Key_Escape)
            assert not overlay.isVisible()

        QTest.mouseClick(win.nav_set, Qt.LeftButton)
        QTest.qWait(220)
        assert win.settings.isVisible() and not win.repair.isVisible()
        capture(win, out, "settings-light")
        QTest.mouseClick(win.settings.theme_dark, Qt.LeftButton)
        assert win.theme == "dark"
        capture(win, out, "settings-dark")
        QTest.mouseClick(win.nav_fix, Qt.LeftButton)
        QTest.qWait(220)
        capture(win, out, "repair-dark")
        capture(win.repair.strength, out, "energy-dark-100")

        win.add_files([str(ROOT / "tests" / "fixtures" / "demo.png")])
        wait_for(lambda: win.workspace.edit_btn.isVisible(), "demo not opened")
        workspace = win.workspace
        original = workspace.last_size
        QTest.mouseClick(workspace.edit_btn, Qt.LeftButton)
        assert win.editing and not win.repair.isEnabled()
        QTest.mouseClick(workspace.rotate_btn, Qt.LeftButton)
        QTest.mouseClick(workspace.mirror_btn, Qt.LeftButton)
        workspace.crop_ratio.setCurrentIndex(workspace.crop_ratio.findData(1.0))
        capture(win, out, "editing")
        QTest.mouseClick(workspace.confirm_edit_btn, Qt.LeftButton)
        assert not win.editing and workspace.last_size == (min(original),) * 2
        QTest.mouseClick(workspace.restore_btn, Qt.LeftButton)
        assert workspace.last_size == original
        print("PASS 1360×860 original layout, dropdowns, settings, themes, edit and restore")
    finally:
        win.close()
        app.processEvents()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
