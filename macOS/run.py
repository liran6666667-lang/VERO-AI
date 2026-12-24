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
from app.video_media import is_video


def _open_paths(window, paths):
    files = [str(p) for p in paths if p and Path(p).is_file()]
    if not files:
        return
    videos = [p for p in files if is_video(p)]
    if videos:
        if window.current_section not in (1, 2):
            window._show_panel(1)
        window.import_video(videos)
        return
    if window.current_section != 0:
        window._show_panel(0)
    window.add_files(files)


class Vero(QApplication):
    window = None
    pending = None

    def event(self, event):
        if event.type() == QEvent.FileOpen and event.file():
            if self.window:
                _open_paths(self.window, [event.file()])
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
    from PIL import ImageDraw
    from app import video_catalog, video_engines
    for name in ("ffmpeg", "ffprobe"):
        if video_catalog.ffmpeg_tool(name) is None:
            raise RuntimeError(f"{name} missing from packaged bundle")
    expected_interp = {"vero-pro", "vero-plus"}
    expected_upscale = {
        "realesrgan-x4plus", "realesr-general-x4v3",
        "realesr-animevideov3", "realcugan",
    }
    ready_interp = {m["id"] for m in video_catalog.models_for("interpolate")}
    ready_upscale = {m["id"] for m in video_catalog.models_for("upscale")}
    if ready_interp != expected_interp or ready_upscale != expected_upscale:
        raise RuntimeError(
            f"Video models incomplete: interp={ready_interp}, upscale={ready_upscale}"
        )
    with tempfile.TemporaryDirectory(prefix="VERO-VideoTest-") as vdir:
        vroot = Path(vdir)
        vsrc = vroot / "src"
        vsrc.mkdir()
        for idx in range(2):
            im = Image.new("RGB", (64, 48), (24, 32, 48))
            ImageDraw.Draw(im).rectangle(
                (8 + idx * 16, 10, 24 + idx * 16, 30), fill=(232, 205, 72)
            )
            im.save(vsrc / f"frame_{idx + 1:08d}.png")
        vinfo = type("Info", (), {"fps": 24.0, "width": 64, "height": 48})()
        rife_model = video_catalog.by_id("vero-pro", "interpolate")
        rife_out = video_engines.run_rife(
            vsrc, vroot / "rife", vinfo, rife_model,
            {"factor": 2, "transition_protection": False,
             "duplicate_detection": False, "performance": "稳定"},
            gpu=True,
        )
        if rife_out.frame_count != 4:
            raise RuntimeError(f"RIFE selftest failed: {rife_out}")
        print(f"VERO 1.0: Video RIFE ({rife_out.backend}) + FFmpeg OK", flush=True)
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
    menu.addAction("打开视频…", win.pick_video)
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
        _open_paths(win, [app.pending])
    elif len(sys.argv) > 1 and any(Path(a).is_file() for a in sys.argv[1:]):
        _open_paths(win, sys.argv[1:])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
