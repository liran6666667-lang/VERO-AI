"""VERO 1.0 macOS entry point. The window and all its controls are app.ui."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from PySide6.QtCore import QEvent, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog

from app.mac_runtime import hardware, HELPER, RESOURCES
from app.ui import MainWindow, _message


class Vero(QApplication):
    window = None
    pending = None

    def event(self, event):
        if event.type() == QEvent.FileOpen and event.file():
            if self.window:
                self.window.add_files([event.file()])
            else:
                self.pending = event.file()
            return True
        return super().event(event)


def import_model(window):
    if window.worker is not None or window.editing:
        return
    source, _ = QFileDialog.getOpenFileName(window, "导入已授权的人像模型", "", "ONNX (*.onnx)")
    if not source:
        return
    try:
        output = subprocess.run([str(HELPER), "--install-model", source],
                                capture_output=True, text=True, timeout=90)
        event = json.loads(output.stdout.splitlines()[-1])
        if "error" in event:
            raise ValueError(event["error"])
        window.repair._rebuild_model_combo()
        window.repair.model.setCurrentIndex(window.repair.model.findData(event["model"]))
    except Exception as exc:
        _message(window, str(exc))


def check(app, window):
    """Exercise the packaged Qt event loop, native process and resulting file."""
    from app import ui
    from PIL import Image
    errors = []
    combo = window.repair.model
    pro = combo.findData("codeformer")
    if (pro < 0 or not combo.model().item(pro).isEnabled()
            or combo.itemText(pro) != "VERO 人像修复 Pro"):
        raise RuntimeError("CodeFormer missing from the packaged model picker")
    print("VERO 1.0: CodeFormer enabled", flush=True)
    ui._message = lambda _, text: errors.append(text)
    with tempfile.TemporaryDirectory(prefix="VERO-Test-") as folder:
        photo = Path(folder) / "测试 1.0.png"
        Image.new("RGBA", (85,57), (200,150,80,110)).save(photo)
        window.add_files([str(photo)])
        window.repair._out_dir = folder
        window.repair.strength.setValue(2)
        window.start()
        def finish():
            if window.worker:
                QTimer.singleShot(50, finish)
            else:
                app.quit()
        QTimer.singleShot(100, finish)
        app.exec()
        if errors or not window._last_result:
            raise RuntimeError(errors or "no saved result")
        with Image.open(window._last_result) as saved:
            if saved.size != (170,114) or saved.convert("RGBA").getpixel((1,1))[3] != 110:
                raise ValueError("invalid output")
        print("VERO 1.0: Qt → Core ML → PNG OK",flush=True)
    return 0


def main():
    app = Vero(sys.argv[:1])
    app.setApplicationName("VERO")
    app.setApplicationVersion("1.0")
    # Finder and the Dock both use CFBundleIconFile. The square brand mark
    # belongs only inside the original sidebar.
    app.setStyle("Fusion")
    win = MainWindow(hardware())
    app.window = win
    win.set_theme("light")
    menu = win.menuBar().addMenu("文件")
    menu.addAction("打开图片…", win.pick_files)
    menu.addAction("在访达中显示修复结果", lambda: subprocess.Popen(
        ["/usr/bin/open", "-R", win._last_result]) if win._last_result else None)
    menu.addSeparator()
    menu.addAction("导入人像模型…", lambda: import_model(win))
    menu.addAction("开源许可", lambda: QDesktopServices.openUrl(
        QUrl.fromLocalFile(str(RESOURCES / "Licenses"))))
    if sys.argv[1:] == ["--selftest"]:
        return check(app, win)
    win.show()
    if app.pending:
        win.add_files([app.pending])
    elif len(sys.argv)>1 and Path(sys.argv[1]).is_file():
        win.add_files(sys.argv[1:])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
