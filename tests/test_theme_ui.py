"""Theme click latency and page-consistency regression checks."""

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import ui  # noqa: E402
from app.hardware import detect  # noqa: E402


def wait_for_theme(app, win, name, timeout=0.5):
    deadline = time.perf_counter() + timeout
    while (win._applied_theme != name or win._pending_theme) and (
        time.perf_counter() < deadline
    ):
        app.processEvents()
        QTest.qWait(1)
    assert win._applied_theme == name
    assert win._pending_theme is None
    assert ui.THEME is ui.THEMES[name]


def main():
    app = QApplication.instance() or QApplication([])
    win = ui.MainWindow(detect())
    win.set_theme("dark")
    win.resize(1360, 860)
    win.show()
    app.processEvents()
    app.processEvents()

    assert not win.styleSheet()
    assert not win.left_panel.styleSheet()
    assert win.repair._vero_theme == "dark"
    assert win.workspace.toolbar._vero_theme == "dark"

    win._show_panel(3)
    app.processEvents()

    win.set_theme("light")
    wait_for_theme(app, win, "light")
    win.nav_fix.click()
    assert win.repair._vero_theme == "light"
    assert win.workspace.toolbar._vero_theme == "light"
    win._show_panel(3)

    start = time.perf_counter()
    win.settings.theme_dark.click()
    click_ms = (time.perf_counter() - start) * 1000
    wait_for_theme(app, win, "dark")
    apply_ms = (time.perf_counter() - start) * 1000

    assert click_ms < 100, click_ms
    assert apply_ms < 300, apply_ms
    assert win.settings._vero_theme == "dark"
    assert win.workspace.toolbar._vero_theme == "dark"
    assert win.repair._vero_theme == "light"  # refreshed when shown

    win.nav_fix.click()
    assert win.repair._vero_theme == "dark"
    win.nav_interpolate.click()
    assert win.interpolate._vero_theme == "dark"
    assert win.video_workspace.toolbar._vero_theme == "dark"
    assert win.video_workspace.drop._vero_theme == "dark"
    assert win.video_workspace.playback._vero_theme == "dark"
    win._show_panel(3)

    win.set_theme("light")
    win.set_theme("dark")
    wait_for_theme(app, win, "dark")
    assert win.settings.theme_dark.isChecked()
    assert not win.settings.theme_light.isChecked()

    win.close()
    app.processEvents()
    print(
        f"theme ui ok: click={click_ms:.2f}ms apply={apply_ms:.2f}ms"
    )


if __name__ == "__main__":
    main()
