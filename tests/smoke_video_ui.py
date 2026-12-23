"""Video navigation, recommendation, preview invalidation and handoff UI checks."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import video_catalog  # noqa: E402
from app.hardware import detect  # noqa: E402
import app.ui as ui_module  # noqa: E402
from app.ui import MainWindow  # noqa: E402
from app.video_media import probe_video  # noqa: E402
from app.video_worker import preview_signature  # noqa: E402


def _sample(path):
    ffmpeg = video_catalog.ffmpeg_tool("ffmpeg")
    subprocess.run(
        [
            str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=24",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
            "-t", "2.2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ac", "2", "-shortest", str(path),
        ],
        check=True,
        timeout=30,
    )


def main():
    app = QApplication.instance() or QApplication([])
    win = MainWindow(detect())
    win.set_theme("light")
    win.resize(1360, 860)
    win.show()
    app.processEvents()
    shots = ROOT / "work" / "out" / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    assert [button.text() for button in win.nav_buttons] == [
        "修图", "补帧", "超分", "设置"
    ]
    assert win.stack.count() == 4
    assert win.right_stack.count() == 2
    assert win.stack.currentWidget() is win.repair
    assert win.right_stack.currentWidget() is win.workspace
    assert not win.repair.mem_on()
    assert win.gpu_enabled and win.settings.gpu_on.isChecked()
    assert not hasattr(win.interpolate, "gpu_box")
    assert not hasattr(win.upscale, "gpu_box")
    play_btn = win.video_workspace.play_btn
    assert play_btn.text() == ""
    assert play_btn.toolTip() == "播放"
    assert not play_btn.is_playing()
    play_before = play_btn.grab().toImage()
    play_btn.set_playing(True)
    assert play_btn.is_playing() and play_btn.toolTip() == "暂停"
    assert play_btn.grab().toImage() != play_before
    play_btn.set_playing(False)
    repair_bottom = win.repair.start.mapTo(
        win, QPoint(0, win.repair.start.height())
    ).y()

    win._show_panel(1)
    app.processEvents()
    assert win.stack.currentWidget() is win.interpolate
    assert win.right_stack.currentWidget() is win.video_workspace
    assert win.right_stack.currentWidget().graphicsEffect() is None
    assert win.video_workspace.module == "interpolate"
    toolbar_layout = win.video_workspace.toolbar.layout()
    assert (
        toolbar_layout.indexOf(win.video_workspace.preview_btn)
        < toolbar_layout.indexOf(win.video_workspace.replace_btn)
        < toolbar_layout.indexOf(win.video_workspace.export_btn)
    )
    assert win.interpolate.factor.currentText() == "2×"
    assert win.interpolate.performance.currentText() == "最强"
    assert [
        win.interpolate.encoding.itemText(index)
        for index in range(win.interpolate.encoding.count())
    ] == ["H.264", "H.265"]
    assert [
        win.interpolate.output_format.itemData(index)
        for index in range(win.interpolate.output_format.count())
    ] == ["mp4", "mkv"]
    win.interpolate.output_format.setCurrentIndex(
        win.interpolate.output_format.findData("mkv")
    )
    win.interpolate.encoding.setCurrentIndex(
        win.interpolate.encoding.findData("h265")
    )
    win.interpolate.bitrate.setCurrentIndex(
        win.interpolate.bitrate.findData(24000)
    )
    export_options = win.interpolate.options(win.gpu_enabled)
    assert (
        export_options["format"], export_options["codec"],
        export_options["bitrate"],
    ) == ("mkv", "h265", 24000)
    win.interpolate.output_format.setCurrentIndex(
        win.interpolate.output_format.findData("mp4")
    )
    win.interpolate.encoding.setCurrentIndex(
        win.interpolate.encoding.findData("h264")
    )
    win.interpolate.bitrate.setCurrentIndex(
        win.interpolate.bitrate.findData(8000)
    )
    assert win.interpolate.target_fps.currentText() == "自动"
    assert not win.interpolate.target_fps.isEnabled()
    assert not hasattr(win.interpolate, "cancel")
    assert win.interpolate.start.width() >= win.interpolate.width() - 2
    assert win.interpolate.start.mapTo(
        win, QPoint(0, win.interpolate.start.height())
    ).y() == repair_bottom
    win.grab().save(str(shots / "interpolate-light.png"))
    assert not win.video_workspace.split_btn.isVisibleTo(win)
    win.interpolate.scene.setCurrentText("2D 动漫")
    assert win.interpolate.model.currentData() == "vero-plus"
    assert win.interpolate.model.toolTip() == ""
    win.interpolate.scene.setCurrentText("游戏")
    assert win.interpolate.model.currentData() == "vero-plus"
    assert win.interpolate.model.toolTip() == ""
    win.interpolate.scene.setCurrentText("3D动漫")
    assert win.interpolate.model.currentData() == "vero-pro"
    assert win.interpolate.model.toolTip() == ""
    guard_changes = []
    win.interpolate.quality_changed.connect(
        lambda: guard_changes.append(True)
    )
    win.interpolate.transition_off.click()
    win.interpolate.duplicate_off.click()
    app.processEvents()
    assert win.interpolate.transition_on.isChecked() is False
    assert win.interpolate.duplicate_on.isChecked() is False
    assert len(guard_changes) == 2
    win.interpolate.transition_on.click()
    win.interpolate.duplicate_on.click()

    win._show_panel(2)
    app.processEvents()
    assert win.stack.currentWidget() is win.upscale
    assert not hasattr(win.upscale, "cancel")
    assert win.upscale.start.width() >= win.upscale.width() - 2
    assert win.upscale.start.mapTo(
        win, QPoint(0, win.upscale.start.height())
    ).y() == repair_bottom
    win.grab().save(str(shots / "upscale-light.png"))
    win.upscale.scene.setCurrentText("2D 动漫")
    assert win.upscale.model.currentData() == "realesr-animevideov3"
    assert win.upscale.model.currentText() == "VERO 轻量"
    assert win.upscale.model.toolTip() == ""
    assert not win.upscale.model.itemIcon(
        win.upscale.model.currentIndex()
    ).isNull()
    assert not win.upscale.denoise_field.isVisibleTo(win)
    realcugan = win.upscale.model.findData("realcugan")
    assert realcugan >= 0
    assert win.upscale.model.itemText(realcugan) == "VERO 2D"
    assert not win.upscale.model.itemIcon(realcugan).isNull()
    win.upscale.scene.setCurrentText("游戏")
    assert win.upscale.model.currentData() == "realesr-animevideov3"
    win.upscale.scene.setCurrentText("2D 动漫")
    win.upscale.model.setCurrentIndex(realcugan)
    app.processEvents()
    assert win.upscale.denoise_field.isVisibleTo(win)
    assert win.upscale.denoise.isEnabled()
    win.upscale.denoise.setCurrentIndex(
        win.upscale.denoise.findData(3)
    )
    assert win.upscale.options()["denoise"] == 3
    light = win.upscale.model.findData("realesr-animevideov3")
    win.upscale.model.setCurrentIndex(light)
    app.processEvents()
    assert not win.upscale.denoise_field.isVisibleTo(win)
    win.upscale.scene.setCurrentText("真人")
    assert win.upscale.model.currentData() == "realesrgan-x4plus"
    assert win.upscale.model.currentText() == "VERO 3D"
    assert win.upscale.model.toolTip() == ""
    assert not win.upscale.model.itemIcon(
        win.upscale.model.currentIndex()
    ).isNull()
    general = win.upscale.model.findData("realesr-general-x4v3")
    assert general >= 0
    assert win.upscale.model.itemText(general) == "VERO 通用增强"
    assert win.upscale.model.toolTip() == ""
    assert not win.upscale.model.itemIcon(general).isNull()
    assert win.video_workspace.split_btn.isVisibleTo(win)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as value:
        source = Path(value) / "sample.mp4"
        _sample(source)
        info = probe_video(source)
        win._show_panel(1)
        win.import_video([str(source)])
        app.processEvents()
        assert win.video_workspace.timeline.value() == 0
        assert win.video_workspace.time_label.text().startswith("00:00")
        assert win.video_session.original.path == str(source.resolve())
        assert win.video_workspace.source_label.text().startswith("原始视频")
        assert win.video_workspace.preview_btn.isEnabled()
        assert win.video_workspace.play_btn.isEnabled()
        assert win.interpolate.start.isEnabled() and win.upscale.start.isEnabled()
        interpolate = win.interpolate
        assert interpolate.factor.currentText() == "2×"
        assert interpolate.target_fps.currentText() == "48 FPS"
        assert not interpolate.target_fps.isEnabled()
        assert interpolate.options()["target_fps"] == 48.0
        interpolate.factor.setCurrentIndex(interpolate.factor.findData(4))
        assert interpolate.target_fps.currentText() == "96 FPS"
        assert interpolate.options()["target_fps"] == 96.0
        interpolate.factor.setCurrentIndex(interpolate.factor.findData(0))
        assert interpolate.target_fps.isEnabled()
        assert [
            interpolate.target_fps.itemText(index)
            for index in range(interpolate.target_fps.count())
        ] == ["30 FPS", "60 FPS", "90 FPS", "120 FPS"]
        interpolate.target_fps.setCurrentIndex(
            interpolate.target_fps.findData(90)
        )
        assert interpolate.options()["target_fps"] == 90
        interpolate.set_source(SimpleNamespace(
            fps=60.0, width=160, height=120, path=str(source)
        ))
        assert interpolate.target_fps.currentText() == "90 FPS"
        assert [
            interpolate.target_fps.itemText(index)
            for index in range(interpolate.target_fps.count())
        ] == ["90 FPS", "120 FPS"]
        interpolate.scene.setCurrentText("2D 动漫")
        assert interpolate.model.currentData() == "vero-plus"
        assert interpolate.factor.currentText() == "2×"
        assert interpolate.target_fps.currentText() == "120 FPS"
        assert not interpolate.target_fps.isEnabled()
        interpolate.scene.setCurrentText("3D动漫")
        assert interpolate.model.currentData() == "vero-pro"
        interpolate.factor.setCurrentIndex(interpolate.factor.findData(0))
        assert interpolate.target_fps.currentData() == 90
        interpolate.set_source(info)
        interpolate.factor.setCurrentIndex(interpolate.factor.findData(4))
        assert interpolate.target_fps.currentText() == "96 FPS"

        win.video_workspace.begin_task("interpolate", "正在处理视频")
        workspace_overlay = win.video_workspace._overlay
        assert workspace_overlay is not None
        assert workspace_overlay.cancel_btn.text() == "取消任务"
        win.video_workspace.set_progress(12, 48, "extract")
        assert workspace_overlay.ring._count_text == "12/48"
        assert workspace_overlay.label.width() == 180
        assert 0.0 < workspace_overlay.ring._target < 0.10
        win.video_workspace.set_progress(48, 48, "extract")
        assert workspace_overlay.ring._target == 0.10
        win.video_workspace.set_progress(0, 96, "interpolate")
        assert workspace_overlay.ring._target == 0.10
        win.video_workspace.set_progress(48, 96, "interpolate")
        assert 0.10 < workspace_overlay.ring._target < 0.80
        win.video_workspace.set_progress(96, 96, "verify")
        assert workspace_overlay.ring._target == 1.0
        win.video_workspace.end_task()
        assert win.video_workspace._overlay is None
        QTest.qWait(240)

        canvas = win.video_workspace.canvas
        timeline = win.video_workspace.timeline
        for _ in range(50):
            app.processEvents()
            if canvas.duration_ms() > 0 and not canvas._raw_image.isNull():
                break
            QTest.qWait(20)
        assert canvas.duration_ms() > 0
        assert not canvas._raw_image.isNull()
        assert win.video_workspace.timeline.value() == 0
        assert win.video_workspace.time_label.text().startswith("00:00")
        canvas._preview = True
        canvas._preview_start = 10.0
        canvas._seek_target_ms = 1500
        assert canvas.position_ms() == 1500
        assert canvas.source_position_ms() == 11500
        canvas._preview = False
        canvas._preview_start = 0.0
        canvas._seek_target_ms = None
        frame_before = canvas._raw_image.copy()
        left = QPointF(timeline.width() * 0.2, timeline.height() / 2)
        right = QPointF(timeline.width() * 0.72, timeline.height() / 2)
        QApplication.sendEvent(timeline, QMouseEvent(
            QEvent.Type.MouseButtonPress, left, left,
            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier,
        ))
        QApplication.sendEvent(timeline, QMouseEvent(
            QEvent.Type.MouseMove, right, right,
            Qt.NoButton, Qt.LeftButton, Qt.NoModifier,
        ))
        target = timeline.value()
        assert target > canvas.duration_ms() * 0.5
        assert canvas._scrubbing
        assert canvas.position_ms() == target
        assert win.video_workspace.time_label.text().startswith(
            f"{target // 60000:02d}:{target // 1000 % 60:02d}"
        )
        canvas._raw_position(0)
        assert timeline.value() == target
        started = time.perf_counter()
        for _ in range(50):
            app.processEvents()
            if canvas._raw_image != frame_before:
                break
            QTest.qWait(10)
        frame_latency = (time.perf_counter() - started) * 1000
        assert canvas._raw_image != frame_before
        assert frame_latency < 500, frame_latency
        assert canvas._scrubbing
        QApplication.sendEvent(timeline, QMouseEvent(
            QEvent.Type.MouseButtonRelease, right, right,
            Qt.LeftButton, Qt.NoButton, Qt.NoModifier,
        ))
        assert not canvas._scrubbing
        assert abs(canvas.position_ms() - target) <= 80

        win.interpolate.factor.setCurrentIndex(
            win.interpolate.factor.findData(4)
        )
        win.upscale.resolution.setCurrentIndex(
            win.upscale.resolution.findData("2x")
        )
        win._show_panel(2)
        win._show_panel(1)
        assert win.interpolate.factor.currentData() == 4
        assert win.upscale.resolution.currentData() == "2x"

        options = win.interpolate.options(win.gpu_enabled)
        signature = preview_signature(
            source, "interpolate", options["model_id"], options
        )
        disabled_signature = preview_signature(
            source, "interpolate", options["model_id"], {**options, "gpu": False}
        )
        assert signature == disabled_signature
        win.video_workspace.show_preview({
            "module": "interpolate",
            "path": str(source.resolve()),
            "preview_start": 0.0,
            "preview_duration": 2.0,
            "source": str(source.resolve()),
            "info": info.public(),
            "signature": signature,
        })
        assert win.video_workspace.canvas.has_processed()
        assert "interpolate" in win.video_workspace.previews
        win.interpolate.factor.setCurrentIndex(
            win.interpolate.factor.findData(2)
        )
        app.processEvents()
        assert "interpolate" not in win.video_workspace.previews
        assert not win.video_workspace.canvas.has_processed()
        assert "mem" not in options

        win._show_panel(2)
        upscale_options = win.upscale.options(win.gpu_enabled)
        upscale_signature = preview_signature(
            source, "upscale", upscale_options["model_id"], upscale_options
        )
        upscale_info = {
            **info.public(), "resolution": "2560×1440"
        }
        win.video_workspace.show_preview({
            "module": "upscale",
            "path": str(source.resolve()),
            "preview_start": 0.0,
            "preview_duration": 2.0,
            "source": str(source.resolve()),
            "info": upscale_info,
            "backend": "DirectML GPU",
            "signature": upscale_signature,
        })
        result_text = win.video_workspace.result_info.text()
        assert result_text == "DirectML GPU · 2560×1440 · 24.00 FPS"
        assert win.video_workspace.result_info.width() >= (
            win.video_workspace.result_info.fontMetrics().horizontalAdvance(
                result_text
            )
        )
        assert (
            win.video_workspace.timeline.geometry().right()
            < win.video_workspace.result_info.geometry().left()
        )
        assert (
            win.video_workspace.result_info.geometry().right()
            < win.video_workspace.time_label.geometry().left()
        )
        win.video_workspace.split_btn.click()
        app.processEvents()
        assert canvas.mode() == "split"
        target = canvas._fit_rect()
        old_split = canvas._split
        start = QPointF(target.left() + target.width() * old_split, target.center().y())
        end = QPointF(target.left() + target.width() * 0.72, target.center().y())
        canvas.mousePressEvent(QMouseEvent(
            QEvent.Type.MouseButtonPress, start, start,
            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier,
        ))
        canvas.mouseMoveEvent(QMouseEvent(
            QEvent.Type.MouseMove, end, end,
            Qt.NoButton, Qt.LeftButton, Qt.NoModifier,
        ))
        canvas.mouseReleaseEvent(QMouseEvent(
            QEvent.Type.MouseButtonRelease, end, end,
            Qt.LeftButton, Qt.NoButton, Qt.NoModifier,
        ))
        assert abs(canvas._split - 0.72) < 0.02
        win.video_workspace.invalidate_preview("upscale")
        assert [
            button.isChecked()
            for button in (
                win.video_workspace.before_btn,
                win.video_workspace.split_btn,
                win.video_workspace.after_btn,
            )
        ] == [True, False, False]
        assert canvas.mode() == "before"
        win._show_panel(1)
        app.processEvents()

        payload = {
            "module": "interpolate",
            "path": str((Path(value) / "processed.mp4").resolve()),
            "source": str(source.resolve()),
            "info": info.public(),
            "complete": True,
        }
        shutil.copyfile(source, payload["path"])
        current_options = win.interpolate.options(win.gpu_enabled)
        payload["signature"] = preview_signature(
            source, "interpolate", current_options["model_id"],
            current_options,
        )
        win._video_worker = QObject()
        win._video_worker_module = "interpolate"
        win.interpolate.set_busy(True)
        win.video_workspace.begin_task("interpolate", "正在处理视频")
        win._video_result_ready(payload)
        assert win.video_workspace._busy == "interpolate"
        assert not win.video_workspace.export_btn.isEnabled()
        win._video_finished()
        app.processEvents()
        assert "interpolate" in win.video_workspace.results
        assert win.video_workspace.export_btn.isEnabled()
        assert not win.interpolate.start.isEnabled()
        assert win.upscale.start.isEnabled()
        win.start_video("interpolate")
        assert win._video_worker is None

        for _ in range(100):
            app.processEvents()
            if (
                not canvas._raw_image.isNull()
                and not canvas._processed_image.isNull()
            ):
                break
            QTest.qWait(20)
        assert not canvas._processed_image.isNull()
        canvas.set_mode("after")
        canvas.seek(100)
        canvas.play()
        QTest.qWait(180)
        assert canvas._processed_player.isPlaying()
        assert not canvas._raw_player.isPlaying()
        after_position = canvas.position_ms()
        assert after_position > 100
        started = time.perf_counter()
        win.video_workspace.before_btn.click()
        switch_ms = (time.perf_counter() - started) * 1000
        assert switch_ms < 300, switch_ms
        assert win.video_workspace.before_btn.isChecked()
        assert not win.video_workspace.after_btn.isChecked()
        assert canvas.mode() == "before"
        QTest.qWait(180)
        assert canvas._raw_player.isPlaying()
        assert not canvas._processed_player.isPlaying()
        assert canvas.position_ms() >= after_position - 80
        canvas.pause()

        win.video_workspace.after_btn.click()
        assert win.video_workspace.after_btn.isChecked()
        assert not win.video_workspace.before_btn.isChecked()
        canvas.seek(canvas.duration_ms())
        assert canvas._at_end()
        started = time.perf_counter()
        win.video_workspace.before_btn.click()
        switch_ms = (time.perf_counter() - started) * 1000
        assert switch_ms < 300, switch_ms
        assert win.video_workspace.before_btn.isChecked()
        assert not win.video_workspace.after_btn.isChecked()
        assert canvas.mode() == "before"
        assert not canvas._user_playing
        canvas.play()
        QTest.qWait(250)
        assert canvas._raw_player.isPlaying()
        assert 0 < canvas.position_ms() < canvas.duration_ms() / 2
        canvas.pause()

        exported = Path(value) / "ui-export.mp4"
        original_save = ui_module.QFileDialog.getSaveFileName
        original_message = ui_module._message
        messages = []
        ui_module.QFileDialog.getSaveFileName = staticmethod(
            lambda *args, **kwargs: (str(exported), "MP4 (*.mp4)")
        )
        ui_module._message = (
            lambda _parent, message: messages.append(message) or 0
        )
        try:
            canvas.play()
            win.export_video()
            assert not canvas._user_playing
            deadline = time.monotonic() + 20
            while win._video_busy() and time.monotonic() < deadline:
                app.processEvents()
                QTest.qWait(20)
            assert not win._video_busy()
            assert exported.is_file() and exported.stat().st_size > 0
            assert any("已导出" in message for message in messages)
            assert not win.interpolate.start.isEnabled()
        finally:
            ui_module.QFileDialog.getSaveFileName = original_save
            ui_module._message = original_message

        win._show_panel(2)
        app.processEvents()
        assert win.video_workspace.source_label.text().startswith("已补帧视频")
        assert win.video_session.input_for("upscale").label == "已补帧视频"
        assert win.upscale.start.isEnabled()
        assert [
            button.isChecked()
            for button in (
                win.video_workspace.before_btn,
                win.video_workspace.split_btn,
                win.video_workspace.after_btn,
            )
        ] == [True, False, False]
        assert canvas.mode() == "before"

        win._show_panel(1)
        win.interpolate.factor.setCurrentIndex(
            win.interpolate.factor.findData(4)
        )
        app.processEvents()
        assert "interpolate" not in win.video_workspace.results
        assert not win.video_workspace.export_btn.isEnabled()
        assert win.video_session.input_for("upscale").label == "原始视频"
        assert win.interpolate.start.isEnabled()

    assert abs(win.left_panel.width() / win.width() - 0.25) < 0.01
    buttons = (
        win.video_workspace.before_btn, win.video_workspace.split_btn,
        win.video_workspace.after_btn, win.video_workspace.preview_btn,
        win.video_workspace.export_btn, win.video_workspace.replace_btn,
    )
    assert all(button.height() == win.video_workspace.play_btn.height()
               for button in buttons), [
                   (button.text(), button.height()) for button in buttons
               ]
    win.close()
    app.processEvents()
    print(f"video ui ok: scrub frame {frame_latency:.1f}ms")


if __name__ == "__main__":
    main()
