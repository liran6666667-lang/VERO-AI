"""Run the actual Qt picker and the shipped helper against a known portrait.

Usage: python macOS/Tests/PortraitPro.py /path/VERO.app image.png /tmp/output
"""
import os
from pathlib import Path
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
bundle, portrait, out = (Path(p).resolve() for p in sys.argv[1:4])
os.environ["VERO_HELPER"] = str(bundle / "Contents/MacOS/VEROEngine")
from PIL import Image, ImageChops
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from app import mac_runtime, ui

out.mkdir(exist_ok=True, parents=True)
# Verify a fresh install: no external downloads or pre-installed user models.
mac_runtime.EXTERNAL = out / "empty"
mac_runtime.FROZEN = True
assert not mac_runtime.EXTERNAL.exists()
app = QApplication([])
app.setStyle("Fusion")
win = ui.MainWindow(mac_runtime.hardware())
win.set_theme("light")
win.resize(1360, 860)
win.show()
QTest.qWait(200)
errors = []
ui._message = lambda _, text: errors.append(text)
win.add_files([str(portrait)])
win.repair.scene.setCurrentIndex(3)
combo = win.repair.model
index = combo.findData("codeformer")
assert index >= 0 and combo.model().item(index).isEnabled()
assert combo.itemText(index) == "VERO 人像修复 Pro"
assert all("未下载" not in combo.itemText(i) for i in range(combo.count()))
combo.setCurrentIndex(index)
win.repair.strength.setValue(2)
win.repair.scale.setCurrentIndex(win.repair.scale.findData(1))
win.repair.fmt.setCurrentIndex(win.repair.fmt.findText("PNG"))
win.repair._out_dir = str(out)
QTest.qWait(900)
QTest.mouseClick(combo, Qt.LeftButton)
QTest.qWait(200)
assert win._combo_overlay.isVisible()
assert win.grab().save(str(out / "picker.png"))
QTest.keyClick(combo, Qt.Key_Escape)
QTest.mouseClick(win.repair.start, Qt.LeftButton)
assert win.worker and win.worker.mode == "codeformer"
deadline = time.monotonic() + 180
while win.worker and time.monotonic() < deadline:
    QTest.qWait(50)
if win.worker:
    win.cancel()
    win.worker.wait()
    raise TimeoutError("CodeFormer did not finish")
assert not errors and win._last_result, errors
with Image.open(portrait) as before, Image.open(win._last_result) as after:
    assert before.size == after.size
    change = ImageChops.difference(before.convert("RGB"), after.convert("RGB")).getbbox()
    assert change and change[0] > 0 and change[1] > 0 and change[2] < after.width and change[3] < after.height
    print("PASS: VERO 1.0 Pro, model enabled, portrait changes within", change, "file", win._last_result)
assert win.grab().save(str(out / "comparison.png"))
win.close()
app.processEvents()
