"""PySide6 video controls, playback and synchronized comparison workspace."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QLayout, QPushButton, QSizePolicy, QSlider, QStackedWidget,
    QVBoxLayout, QWidget,
)

from . import motion, video_catalog
from .video_media import VideoInfo


def _base():
    from . import ui

    return ui


def _label(text, obj=None, parent=None):
    label = QLabel(text, parent)
    if obj:
        label.setObjectName(obj)
    return label


def _field(title, body):
    layout = QVBoxLayout()
    layout.setSpacing(6)
    layout.addWidget(_label(title, "fieldLabel"))
    if isinstance(body, QWidget):
        layout.addWidget(body)
    else:
        layout.addLayout(body)
    return layout


def _segment_box(on_text="开启", off_text="关闭"):
    base = _base()
    box = base.RoundedPanel("surface2", "border")
    on_button = base.NavButton(on_text)
    off_button = base.NavButton(off_text)
    for button in (on_button, off_button):
        button.setObjectName("nav")
        button.setFixedHeight(32)
        button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    base._bind_segment_group((on_button, off_button))
    return box, on_button, off_button


def _divider():
    base = _base()
    return base._section_divider()


class VideoTimeline(QSlider):
    scrub_started = Signal(int)
    scrub_finished = Signal()

    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.setFixedHeight(28)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAccessibleName("视频时间轴")
        self.setMouseTracking(True)
        self._dragging = False
        self._hover = False

    def _value_at(self, x):
        margin = 9
        fraction = (x - margin) / max(1, self.width() - 2 * margin)
        fraction = max(0.0, min(1.0, fraction))
        return round(self.minimum() + fraction * (self.maximum() - self.minimum()))

    def _seek(self, x):
        self.setValue(self._value_at(x))

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.isEnabled():
            self._dragging = True
            target = self._value_at(event.position().x())
            self.scrub_started.emit(target)
            self.setValue(target)
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton and self.isEnabled():
            self._seek(event.position().x())
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._dragging and event.button() == Qt.LeftButton:
            self._seek(event.position().x())
            self._dragging = False
            self.scrub_finished.emit()
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.isEnabled():
            self._dragging = True
            target = self._value_at(event.position().x())
            self.scrub_started.emit(target)
            self.setValue(target)
            self.update()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def paintEvent(self, _event):
        theme = _base().THEME
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        left, right = 9.0, self.width() - 9.0
        cy = self.height() / 2
        span = max(1, self.maximum() - self.minimum())
        fraction = (self.value() - self.minimum()) / span
        handle = left + (right - left) * fraction
        track = QRectF(left, cy - 3, right - left, 6)
        painter.setPen(QPen(QColor(theme["border"]), 1))
        painter.setBrush(QColor(theme["surface2"]))
        painter.drawRoundedRect(track, 3, 3)
        if handle > left:
            filled = QRectF(left, cy - 3, handle - left, 6)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme["nav_idle"]))
            painter.drawRoundedRect(filled, 3, 3)
        active = self._hover or self._dragging or self.hasFocus()
        radius = 7.5 if active and self.isEnabled() else 6.5
        painter.setPen(QPen(QColor(theme["surface"]), 1.75))
        painter.setBrush(QColor(theme["fg"]))
        painter.drawEllipse(QRectF(
            handle - radius, cy - radius, radius * 2, radius * 2
        ))


class PlayPauseButton(QPushButton):
    def __init__(self):
        super().__init__()
        self.setObjectName("playPause")
        self.setFixedSize(44, _base().PREVIEW_CONTROL_HEIGHT)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self._playing = False
        self._hover = False
        self._set_accessible_state()

    def set_playing(self, playing):
        playing = bool(playing)
        if playing == self._playing:
            return
        self._playing = playing
        self._set_accessible_state()
        self.update()

    def is_playing(self):
        return self._playing

    def _set_accessible_state(self):
        text = "暂停" if self._playing else "播放"
        self.setToolTip(text)
        self.setAccessibleName(text)

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        base = _base()
        theme = base.THEME
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        focused = base._keyboard_focus_visible(self)
        if not self.isEnabled():
            fill = QColor(theme["surface2"])
        elif self.isDown():
            fill = QColor(theme["hover"])
        elif self._hover or focused:
            fill = QColor(theme["button_hover"])
        else:
            fill = QColor(theme["button"])
        painter.setPen(QPen(QColor(theme["border"]), 1))
        painter.setBrush(fill)
        radius = min(float(base.UI_RADIUS), rect.height() / 2)
        painter.drawRoundedRect(rect, radius, radius)
        color = QColor(theme["faint"] if not self.isEnabled() else theme["btn_fg"])
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        cx, cy = self.width() / 2, self.height() / 2
        if self._playing:
            painter.drawRoundedRect(QRectF(cx - 4.5, cy - 4.5, 9, 9), 1.5, 1.5)
        else:
            triangle = QPainterPath()
            triangle.moveTo(cx - 3.0, cy - 5.2)
            triangle.lineTo(cx + 5.4, cy)
            triangle.lineTo(cx - 3.0, cy + 5.2)
            triangle.closeSubpath()
            painter.drawPath(triangle)


class VideoDropZone(QWidget):
    choose_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        base = _base()
        title = _label("导入视频")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 16pt; font-weight: 600;")
        formats = _label("MP4 · MKV · MOV · M4V · AVI · WEBM", "hint")
        formats.setAlignment(Qt.AlignCenter)
        self.button = QPushButton("选择视频")
        self.button.setFixedWidth(180)
        self.button.clicked.connect(self.choose_requested)
        box = base.RoundedPanel("surface", "border", radius=base.PANEL_RADIUS)
        box.setFixedSize(410, 220)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(14)
        layout.addStretch(1)
        layout.addWidget(title)
        layout.addWidget(formats)
        layout.addSpacing(6)
        layout.addWidget(self.button, 0, Qt.AlignHCenter)
        layout.addStretch(1)
        outer = QVBoxLayout(self)
        outer.addWidget(box, 0, Qt.AlignCenter)

    def dragEnterEvent(self, event):
        self.window().dragEnterEvent(event)

    def dropEvent(self, event):
        self.window().dropEvent(event)


class VideoCanvas(QWidget):
    timeline_changed = Signal(int, int)
    playing_changed = Signal(bool)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 250)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._raw_player = QMediaPlayer(self)
        self._processed_player = QMediaPlayer(self)
        self._raw_sink = QVideoSink(self)
        self._processed_sink = QVideoSink(self)
        self._raw_audio = QAudioOutput(self)
        self._processed_audio = QAudioOutput(self)
        self._raw_audio.setVolume(0.65)
        self._processed_audio.setVolume(0.0)
        self._raw_player.setAudioOutput(self._raw_audio)
        self._processed_player.setAudioOutput(self._processed_audio)
        self._raw_player.setVideoSink(self._raw_sink)
        self._processed_player.setVideoSink(self._processed_sink)
        self._raw_sink.videoFrameChanged.connect(self._raw_frame)
        self._processed_sink.videoFrameChanged.connect(self._processed_frame)
        self._raw_player.positionChanged.connect(self._raw_position)
        self._processed_player.positionChanged.connect(
            self._processed_position
        )
        self._raw_player.durationChanged.connect(lambda _value: self._emit_duration())
        self._processed_player.durationChanged.connect(
            lambda _value: self._emit_duration()
        )
        self._raw_player.playbackStateChanged.connect(self._state_changed)
        self._processed_player.playbackStateChanged.connect(self._state_changed)
        self._raw_player.errorOccurred.connect(
            lambda _error, text: self.setToolTip(text)
        )
        self._processed_player.errorOccurred.connect(
            lambda _error, text: self.setToolTip(text)
        )
        self._raw_image = QImage()
        self._processed_image = QImage()
        self._raw_info = None
        self._processed_info = None
        self._processed_path = None
        self._preview = False
        self._preview_start = 0.0
        self._preview_duration = 0.0
        self._mode = "before"
        self._split = 0.5
        self._dragging_split = False
        self._zoom = 1.0
        self._pending_raw_ms = None
        self._pending_processed_ms = None
        self._seek_target_ms = None
        self._pending_seek_ms = None
        self._scrubbing = False
        self._scrub_was_playing = False
        self._scrub_timer = QTimer(self)
        self._scrub_timer.setSingleShot(True)
        self._scrub_timer.setInterval(16)
        self._scrub_timer.setTimerType(Qt.PreciseTimer)
        self._scrub_timer.timeout.connect(self._flush_scrub)
        self._user_playing = False
        self._prime_raw = False
        self._prime_processed = False
        self._audio_targets = None
        self._resume_after_audio = False
        self._audio_timer = QTimer(self)
        self._audio_timer.setSingleShot(True)
        self._audio_timer.setInterval(40)
        self._audio_timer.timeout.connect(self._flush_audio_sync)
        self._raw_player.mediaStatusChanged.connect(self._raw_status)
        self._processed_player.mediaStatusChanged.connect(self._processed_status)

    def load_source(self, path, info: VideoInfo):
        self.pause()
        self._seek_target_ms = None
        self._pending_seek_ms = None
        self._scrub_timer.stop()
        self._processed_player.setSource(QUrl())
        self._processed_path = None
        self._preview = False
        self._preview_start = 0.0
        self._preview_duration = 0.0
        self._processed_image = QImage()
        self._processed_info = None
        self._raw_info = info
        self._raw_image = QImage()
        self._pending_raw_ms = 0
        self._raw_player.setSource(QUrl.fromLocalFile(str(path)))
        self._mode = "before"
        self._zoom = 1.0
        self._split = 0.5
        self._sync_audio()
        self.timeline_changed.emit(0, round(info.duration * 1000))
        self.update()

    def load_processed(self, path, info: VideoInfo, start=0.0, preview=False):
        self.pause()
        self._seek_target_ms = None
        self._pending_seek_ms = None
        self._scrub_timer.stop()
        self._processed_path = str(path)
        self._processed_info = info
        self._processed_image = QImage()
        self._preview = bool(preview)
        self._preview_start = float(start) if preview else 0.0
        self._preview_duration = info.duration if preview else 0.0
        self._pending_processed_ms = 0
        self._pending_raw_ms = round(self._preview_start * 1000)
        self._processed_player.setSource(QUrl.fromLocalFile(str(path)))
        self._raw_player.setPosition(round(self._preview_start * 1000))
        if self._raw_player.mediaStatus() == QMediaPlayer.MediaStatus.LoadedMedia:
            self._prime_raw_player()
        self._mode = "after"
        self._sync_audio()
        self.update()
        self.timeline_changed.emit(0, self.duration_ms())

    def clear_processed(self):
        self.pause()
        self._seek_target_ms = None
        self._pending_seek_ms = None
        self._scrub_timer.stop()
        self._processed_player.setSource(QUrl())
        self._processed_path = None
        self._processed_info = None
        self._processed_image = QImage()
        self._preview = False
        self._mode = "before"
        self._raw_player.setPosition(0)
        self._sync_audio()
        self.update()
        self.timeline_changed.emit(0, self.duration_ms())

    def has_processed(self):
        return bool(self._processed_path)

    def _uses_processed(self):
        return self.has_processed() and self._mode in ("after", "split")

    def _uses_raw(self):
        return (
            self._mode == "before"
            or not self.has_processed()
            or self._mode == "split"
        )

    def _active_players(self):
        players = []
        if self._uses_raw():
            players.append(self._raw_player)
        if self._uses_processed():
            players.append(self._processed_player)
        return players

    def _sync_audio(self, resume=False):
        if self._prime_raw or self._prime_processed:
            raw_volume, processed_volume = 0.0, 0.0
        else:
            processed_only = self._mode == "after" and self.has_processed()
            raw_volume = 0.0 if processed_only else 0.65
            processed_volume = 0.65 if processed_only else 0.0
        self._queue_audio_volumes(
            raw_volume, processed_volume, resume=resume
        )

    def _queue_audio_volumes(self, raw_volume, processed_volume,
                             resume=False):
        self._audio_targets = (raw_volume, processed_volume)
        self._resume_after_audio = bool(resume)
        self._audio_timer.start()

    def _flush_audio_sync(self):
        targets, self._audio_targets = self._audio_targets, None
        if targets is not None:
            self._apply_audio_volumes(*targets)
        resume, self._resume_after_audio = self._resume_after_audio, False
        if resume:
            self.play()

    def _apply_audio_volumes(self, raw_volume, processed_volume):
        if abs(self._raw_audio.volume() - raw_volume) > 1e-6:
            self._raw_audio.setVolume(raw_volume)
        if abs(self._processed_audio.volume() - processed_volume) > 1e-6:
            self._processed_audio.setVolume(processed_volume)

    def _audio_volumes_match(self):
        if self._audio_targets is None:
            return True
        raw_volume, processed_volume = self._audio_targets
        return (
            abs(self._raw_audio.volume() - raw_volume) <= 1e-6
            and abs(self._processed_audio.volume() - processed_volume) <= 1e-6
        )

    def set_mode(self, mode):
        mode = mode if mode in ("before", "after", "split") else "before"
        if mode != "before" and not self.has_processed():
            mode = "before"
        if mode == self._mode:
            self._sync_audio()
            self.update()
            return
        if self._prime_raw or self._prime_processed:
            self._mode = mode
            self._sync_audio()
            self.update()
            return
        relative = self.position_ms()
        was_playing = self._resume_after_audio or any(
            player.isPlaying() for player in self._active_players()
        )
        self._seek_target_ms = relative
        self._raw_player.pause()
        self._processed_player.pause()
        self._mode = mode
        resume = (
            was_playing and relative < max(0, self.duration_ms() - 16)
        )
        self._sync_audio(resume=resume)
        self._apply_seek(relative)
        self.timeline_changed.emit(relative, self.duration_ms())
        self.update()

    def mode(self):
        return self._mode

    def duration_ms(self):
        if self._preview and self._processed_info:
            return round(self._preview_duration * 1000)
        value = self._raw_player.duration()
        return max(0, int(value))

    def position_ms(self):
        if self._seek_target_ms is not None:
            return max(0, int(self._seek_target_ms))
        if self._uses_processed():
            return max(0, int(self._processed_player.position()))
        if self._preview:
            return max(0, int(self._raw_player.position() - self._preview_start * 1000))
        return max(0, int(self._raw_player.position()))

    def source_position_ms(self):
        if self._preview:
            return max(
                0,
                round(self._preview_start * 1000) + self.position_ms(),
            )
        return self.position_ms()

    def _emit_duration(self):
        self.timeline_changed.emit(self.position_ms(), self.duration_ms())

    def _raw_status(self, status):
        if status == QMediaPlayer.MediaStatus.LoadedMedia and self._pending_raw_ms is not None:
            self._raw_player.setPosition(int(self._pending_raw_ms))
            self._pending_raw_ms = None
            self._emit_duration()
            if not self._user_playing:
                self._prime_raw_player()
        self._clear_ended_user_state()

    def _processed_status(self, status):
        if status == QMediaPlayer.MediaStatus.LoadedMedia and self._pending_processed_ms is not None:
            self._processed_player.setPosition(int(self._pending_processed_ms))
            self._pending_processed_ms = None
            if not self._user_playing:
                self._prime_processed_player()
        self._clear_ended_user_state()

    def _prime_raw_player(self):
        self._prime_raw = True
        self._queue_audio_volumes(0.0, 0.0)
        QTimer.singleShot(0, self._start_prime_raw)
        QTimer.singleShot(1200, self._finish_prime_raw)

    def _start_prime_raw(self):
        if self._prime_raw and not self._user_playing:
            self._raw_player.play()

    def _finish_prime_raw(self):
        if self._prime_raw:
            self._prime_raw = False
            self._raw_player.pause()
            self._raw_player.setPosition(round(self._preview_start * 1000))
            self._sync_audio()
            self.timeline_changed.emit(0, self.duration_ms())

    def _prime_processed_player(self):
        self._prime_processed = True
        QTimer.singleShot(0, self._start_prime_processed)
        QTimer.singleShot(1200, self._finish_prime_processed)

    def _start_prime_processed(self):
        if self._prime_processed and not self._user_playing:
            self._processed_player.play()

    def _finish_prime_processed(self):
        if self._prime_processed:
            self._prime_processed = False
            self._processed_player.pause()
            self._processed_player.setPosition(0)
            self._sync_audio()
            self.timeline_changed.emit(0, self.duration_ms())

    def _raw_frame(self, frame):
        if frame.isValid() and (self._uses_raw() or self._prime_raw):
            image = frame.toImage()
            if not image.isNull():
                self._raw_image = image
                if self._prime_raw:
                    self._prime_raw = False
                    self._raw_player.pause()
                    self._raw_player.setPosition(
                        round(self._preview_start * 1000)
                    )
                    self._sync_audio()
                    self.timeline_changed.emit(0, self.duration_ms())
                self.update()

    def _processed_frame(self, frame):
        if frame.isValid() and (self._uses_processed() or self._prime_processed):
            image = frame.toImage()
            if not image.isNull():
                self._processed_image = image
                if self._prime_processed:
                    self._prime_processed = False
                    self._processed_player.pause()
                    self._processed_player.setPosition(0)
                    self._sync_audio()
                    self.timeline_changed.emit(0, self.duration_ms())
                self.update()

    def _raw_position(self, value):
        if (
            self._mode != "before"
            or self._scrubbing
            or self._prime_raw
            or self._prime_processed
        ):
            return
        relative = (
            max(0, value - round(self._preview_start * 1000))
            if self._preview
            else max(0, value)
        )
        if self._seek_target_ms is not None:
            if abs(relative - self._seek_target_ms) > 80:
                return
            self._seek_target_ms = None
        self.timeline_changed.emit(min(relative, self.duration_ms()), self.duration_ms())

    def _processed_position(self, value):
        if (
            not self._uses_processed()
            or self._scrubbing
            or self._prime_raw
            or self._prime_processed
        ):
            return
        relative = max(0, int(value))
        if self._seek_target_ms is not None:
            if abs(relative - self._seek_target_ms) > 80:
                return
            self._seek_target_ms = None
        self.timeline_changed.emit(
            min(relative, self.duration_ms()), self.duration_ms()
        )
        if self._mode == "split" and self._raw_player.isPlaying():
            raw_relative = max(
                0,
                self._raw_player.position()
                - round(self._preview_start * 1000),
            )
            if abs(raw_relative - relative) > 140:
                self._raw_player.setPosition(
                    round(self._preview_start * 1000) + relative
                )

    def _state_changed(self, _state):
        playing = (
            not (self._prime_raw or self._prime_processed)
            and any(player.isPlaying() for player in self._active_players())
        )
        if not playing:
            self._clear_ended_user_state()
        self.playing_changed.emit(playing)

    def _clear_ended_user_state(self):
        active = self._active_players()
        if (
            not (self._prime_raw or self._prime_processed)
            and active
            and not any(player.isPlaying() for player in active)
            and any(
                player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia
                for player in active
            )
        ):
            self._user_playing = False

    def _at_end(self):
        duration = self.duration_ms()
        if (
            self._seek_target_ms is not None
            and duration > 0
            and self._seek_target_ms >= max(0, duration - 16)
        ):
            return True
        for player in self._active_players():
            if player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia:
                return True
            position = player.position()
            if player is self._raw_player and self._preview:
                position -= round(self._preview_start * 1000)
            if duration > 0 and position >= max(0, duration - 16):
                return True
        return False

    def play(self):
        self._user_playing = True
        self._prime_raw = False
        self._prime_processed = False
        self._sync_audio()
        if not self._audio_volumes_match():
            self._resume_after_audio = True
            return
        relative = (
            0 if self._at_end()
            else min(self.position_ms(), max(0, self.duration_ms() - 16))
        )
        self._seek_target_ms = None
        if self._mode == "before" or not self.has_processed():
            self._processed_player.pause()
            self._raw_player.setPosition(
                round(self._preview_start * 1000) + relative
            )
            self._raw_player.play()
        elif self._mode == "after":
            self._raw_player.pause()
            self._processed_player.setPosition(relative)
            self._processed_player.play()
        else:
            self._raw_player.setPosition(
                round(self._preview_start * 1000) + relative
            )
            self._processed_player.setPosition(relative)
            self._raw_player.play()
            self._processed_player.play()

    def pause(self):
        self._user_playing = False
        self._prime_raw = False
        self._prime_processed = False
        self._raw_player.pause()
        self._processed_player.pause()
        self._sync_audio()

    def toggle_play(self):
        if any(player.isPlaying() for player in self._active_players()):
            self.pause()
        else:
            self.play()

    def seek(self, milliseconds):
        relative = max(0, min(int(milliseconds), self.duration_ms()))
        self._seek_target_ms = relative
        self.timeline_changed.emit(relative, self.duration_ms())
        if self._scrubbing:
            self._pending_seek_ms = relative
            if not self._scrub_timer.isActive():
                self._flush_scrub()
                self._scrub_timer.start()
        else:
            self._apply_seek(relative)

    def _apply_seek(self, milliseconds):
        if self._uses_raw():
            self._raw_player.setPosition(
                round(self._preview_start * 1000) + milliseconds
            )
        if self._uses_processed():
            self._processed_player.setPosition(milliseconds)

    def begin_scrub(self, milliseconds):
        if self._scrubbing:
            return
        self._scrubbing = True
        self._scrub_was_playing = any(
            player.isPlaying() for player in self._active_players()
        )
        self._prime_raw = False
        self._prime_processed = False
        self._raw_player.pause()
        self._processed_player.pause()
        self._queue_audio_volumes(0.0, 0.0)
        self.seek(milliseconds)

    def _flush_scrub(self):
        target, self._pending_seek_ms = self._pending_seek_ms, None
        if target is not None and self._scrubbing:
            self._apply_seek(target)

    def end_scrub(self):
        if not self._scrubbing:
            return
        self._scrub_timer.stop()
        self._flush_scrub()
        self._scrubbing = False
        self._sync_audio()
        resume, self._scrub_was_playing = self._scrub_was_playing, False
        if resume and self.position_ms() < max(0, self.duration_ms() - 16):
            self.play()

    def _fit_rect(self):
        image = self._display_reference()
        if image.isNull():
            return QRectF(self.rect().adjusted(16, 16, -16, -16))
        area = QRectF(self.rect().adjusted(18, 18, -18, -18))
        scale = min(area.width() / image.width(), area.height() / image.height()) * self._zoom
        width, height = image.width() * scale, image.height() * scale
        center = area.center()
        return QRectF(center.x() - width / 2, center.y() - height / 2, width, height)

    def _display_reference(self):
        if self._mode in ("after", "split") and not self._processed_image.isNull():
            return self._processed_image
        return self._raw_image

    def paintEvent(self, _event):
        base = _base()
        theme = base.THEME
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        bounds = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(theme["border"]), 1))
        painter.setBrush(QColor(theme["view_bg"]))
        clip = QPainterPath()
        clip.addRoundedRect(bounds, base.PANEL_RADIUS, base.PANEL_RADIUS)
        painter.setClipPath(clip)
        target = self._fit_rect()
        raw = self._raw_image
        processed = self._processed_image if self.has_processed() else QImage()
        mode = self._mode
        if mode == "before" or processed.isNull():
            if not raw.isNull():
                painter.drawImage(target, raw)
        elif mode == "after":
            if not processed.isNull():
                painter.drawImage(target, processed)
        else:
            left = QRectF(target.left(), target.top(), target.width() * self._split, target.height())
            right = QRectF(left.right(), target.top(), target.width() * (1 - self._split), target.height())
            painter.save()
            painter.setClipRect(left.intersected(target))
            if not raw.isNull():
                painter.drawImage(target, raw)
            painter.restore()
            painter.save()
            painter.setClipRect(right.intersected(target))
            if not processed.isNull():
                painter.drawImage(target, processed)
            painter.restore()
            x = target.left() + target.width() * self._split
            painter.setPen(QPen(QColor(theme["div"]), 2))
            painter.drawLine(int(x), int(target.top()), int(x), int(target.bottom()))
            handle = QRectF(x - 8, target.center().y() - 8, 16, 16)
            painter.setPen(QPen(QColor(theme["border"]), 1))
            painter.setBrush(QColor(theme["surface"]))
            painter.drawEllipse(handle)
            painter.setPen(QPen(QColor(theme["fg"]), 1.4))
            painter.drawLine(int(x - 2), int(target.center().y()), int(x + 2), int(target.center().y()))

    def wheelEvent(self, event):
        if self._raw_image.isNull() and self._processed_image.isNull():
            return
        step = 1.12 if event.angleDelta().y() > 0 else 1 / 1.12
        self._zoom = max(1.0, min(4.0, self._zoom * step))
        self.update()
        event.accept()

    def reset_view(self):
        self._zoom = 1.0
        self.update()

    def mousePressEvent(self, event):
        if self._mode != "split" or not self.has_processed() or event.button() != Qt.LeftButton:
            return
        target = self._fit_rect()
        handle_x = target.left() + target.width() * self._split
        if abs(event.position().x() - handle_x) <= 22:
            self._dragging_split = True
            event.accept()

    def mouseMoveEvent(self, event):
        if not self.has_processed():
            self.unsetCursor()
            return
        target = self._fit_rect()
        handle_x = target.left() + target.width() * self._split
        near = abs(event.position().x() - handle_x) <= 22
        self.setCursor(Qt.SizeHorCursor if near or self._dragging_split else Qt.ArrowCursor)
        if self._dragging_split and target.width() > 0:
            self._split = max(0.0, min(1.0, (event.position().x() - target.left()) / target.width()))
            self.update()
            event.accept()

    def mouseReleaseEvent(self, event):
        self._dragging_split = False
        super().mouseReleaseEvent(event)


class VideoWorkspace(QWidget):
    import_requested = Signal()
    preview_requested = Signal(float)
    export_requested = Signal()
    cancel_requested = Signal()
    replace_requested = Signal()
    STAGE_ENDS = {
        "extract": 0.10,
        "interpolate": 0.80,
        "upscale": 0.82,
        "protect": 0.85,
        "normalize": 0.87,
        "encode": 0.98,
        "verify": 1.0,
        "export": 1.0,
    }
    BATCH_STAGE_ENDS = {
        "extract": 0.08,
        "interpolate": 0.65,
        "upscale": 0.68,
        "protect": 0.69,
        "normalize": 0.72,
        "encode": 0.82,
        "verify": 0.85,
        "export": 1.0,
    }
    STAGE_LABELS = {
        "extract": "提取视频帧",
        "interpolate": "AI 补帧",
        "upscale": "AI 超分",
        "protect": "应用转场与重复帧保护",
        "normalize": "合成目标分辨率",
        "encode": "编码与封装",
        "verify": "校验处理结果",
        "export": "编码并导出视频",
    }

    def __init__(self, session):
        super().__init__()
        self.session = session
        self.setAcceptDrops(True)
        base = _base()
        self.module = "interpolate"
        self.previews = {}
        self.results = {}
        self._busy = None
        self._overlay = None
        self._task_started = 0.0
        self._task_stage = ""
        self._progress_stage = None
        self._stage_start = 0.0
        self._stage_local = 0.0
        self._item_progress = 0.0
        self._overall_progress = 0.0
        self._batch_index = None
        self._batch_total = None
        self.source_label = _label("尚未导入视频", "info")
        self.source_label.setFixedHeight(base.PREVIEW_CONTROL_HEIGHT)
        self.source_label.setMinimumWidth(180)
        self.source_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.before_btn = base.NavButton("原视频")
        self.split_btn = base.NavButton("对比")
        self.after_btn = base.NavButton("处理后")
        for button in (self.before_btn, self.split_btn, self.after_btn):
            button.setObjectName("nav")
            button.setFixedHeight(base.PREVIEW_CONTROL_HEIGHT)
            button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            button.setCheckable(True)
            button.setFocusPolicy(Qt.TabFocus)
        compare_box = base.RoundedPanel("surface2", "border")
        compare_layout = QHBoxLayout(compare_box)
        compare_layout.setContentsMargins(3, 3, 3, 3)
        compare_layout.setSpacing(2)
        for button in (self.before_btn, self.split_btn, self.after_btn):
            button.setMinimumWidth(62)
            compare_layout.addWidget(button)
        self.before_btn.clicked.connect(lambda: self._set_view("before"))
        self.split_btn.clicked.connect(lambda: self._set_view("split"))
        self.after_btn.clicked.connect(lambda: self._set_view("after"))
        for button in (self.before_btn, self.split_btn, self.after_btn):
            button.setEnabled(False)
        self.before_btn.setChecked(True)

        self.preview_btn = QPushButton("预览 2 秒")
        self.export_btn = QPushButton("导出")
        self.replace_btn = QPushButton("更换素材")
        for button in (
            self.preview_btn, self.export_btn, self.replace_btn,
            self.before_btn, self.split_btn, self.after_btn,
        ):
            button.setFixedHeight(base.PREVIEW_CONTROL_HEIGHT)
            button.setFocusPolicy(Qt.TabFocus)
        self.preview_btn.clicked.connect(
            lambda: self.preview_requested.emit(
                self.canvas.source_position_ms() / 1000.0
            )
        )
        self.export_btn.clicked.connect(self.export_requested)
        self.replace_btn.clicked.connect(self.replace_requested)
        self.toolbar = base.RoundedPanel("surface", "border")
        self.toolbar.setObjectName("workspaceToolbar")
        self.toolbar.setFixedHeight(base.PREVIEW_CONTROL_HEIGHT + 16)
        row = QHBoxLayout(self.toolbar)
        row.setContentsMargins(8, 5, 8, 5)
        row.setSpacing(base.PREVIEW_CONTROL_SPACING)
        row.addWidget(self.source_label, 1)
        row.addWidget(compare_box)
        row.addWidget(self.preview_btn)
        row.addWidget(self.replace_btn)
        row.addWidget(self.export_btn)

        self.drop = VideoDropZone()
        self.drop.choose_requested.connect(self.import_requested)
        self.canvas = VideoCanvas()
        self.play_btn = PlayPauseButton()
        self.timeline = VideoTimeline()
        self.timeline.setRange(0, 0)
        self.timeline.valueChanged.connect(self.canvas.seek)
        self.timeline.scrub_started.connect(self.canvas.begin_scrub)
        self.timeline.scrub_finished.connect(self.canvas.end_scrub)
        self.time_label = _label("00:00 / 00:00", "hint")
        self.time_label.setAlignment(Qt.AlignCenter)
        self.time_label.setFixedWidth(128)
        self.result_info = _label("", "hint")
        self.result_info.setAlignment(Qt.AlignCenter)
        self.result_info.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.result_info.hide()
        self.play_btn.clicked.connect(self.canvas.toggle_play)
        self.canvas.timeline_changed.connect(self._timeline)
        self.canvas.playing_changed.connect(self.play_btn.set_playing)
        self.playback = base.RoundedPanel("surface", "border")
        self.playback.setFixedHeight(base.PREVIEW_CONTROL_HEIGHT + 16)
        controls = QHBoxLayout(self.playback)
        controls.setContentsMargins(8, 8, 8, 8)
        controls.setSpacing(10)
        controls.addWidget(self.play_btn)
        controls.addWidget(self.timeline, 1)
        controls.addWidget(self.result_info)
        controls.addWidget(self.time_label)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.drop)
        self.stack.addWidget(self.canvas)
        self.canvas_surface = base.RoundedPanel(
            "view_bg", "border", radius=base.PANEL_RADIUS
        )
        canvas_layout = QVBoxLayout(self.canvas_surface)
        canvas_layout.setContentsMargins(4, 4, 4, 4)
        canvas_layout.addWidget(self.stack)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas_surface, 1)
        layout.addWidget(self.playback)
        self.stack.setCurrentWidget(self.drop)
        self._set_controls(False)

    def _set_controls(self, loaded):
        self.preview_btn.setEnabled(loaded and not self._busy)
        self.replace_btn.setEnabled(loaded and not self._busy)
        self.play_btn.setEnabled(loaded and not self._busy)
        self.timeline.setEnabled(loaded and not self._busy)
        self.export_btn.setEnabled(
            not self._busy and self.module in self.results
        )
        selectable = loaded and self.canvas.has_processed()
        self.before_btn.setEnabled(selectable and not self._busy)
        self.after_btn.setEnabled(selectable and not self._busy)
        self.split_btn.setEnabled(
            selectable and self.module == "upscale" and not self._busy
        )

    def set_module(self, module):
        self.module = module
        self.split_btn.setVisible(module == "upscale")
        reference = self.session.input_for(module)
        self.activate(reference)

    def activate(self, reference):
        for saved in (self.previews, self.results):
            item = saved.get(self.module)
            if (
                item
                and (
                    not reference.path
                    or Path(item.get("source") or "").resolve()
                    != Path(reference.path).resolve()
                )
            ):
                saved.pop(self.module, None)
        self.source_label.setText(self.session.input_text(self.module))
        self.source_label.setToolTip(reference.path or "")
        if not reference.path or not reference.info:
            self._set_controls(False)
            self.stack.setCurrentWidget(self.drop)
            return
        current = self.canvas._raw_info
        if current is None or Path(current.path) != Path(reference.info.path):
            self.canvas.load_source(reference.path, reference.info)
        self.stack.setCurrentWidget(self.canvas)
        self._apply_saved_processed(reference)
        self._set_controls(True)

    def _apply_saved_processed(self, reference):
        result = self.results.get(self.module)
        if result and Path(result["source"]) == Path(reference.path):
            self.canvas.load_processed(
                result["path"], self._info(result["info"]), start=0.0, preview=False
            )
            self._set_result_info(result)
            self._mode_default()
            return
        preview = self.previews.get(self.module)
        if preview and Path(preview["source"]) == Path(reference.path):
            self.canvas.load_processed(
                preview["path"], self._info(preview["info"]),
                start=preview["preview_start"], preview=True,
            )
            self._set_result_info(preview)
            self._mode_default()
            return
        self.canvas.clear_processed()
        self.result_info.hide()
        self._set_view("before")

    @staticmethod
    def _info(value):
        return VideoInfo(
            path=value["path"], width=int(value["width"]),
            height=int(value["height"]), fps=float(value["fps"]),
            duration=float(value["duration"]),
            frame_count=int(value["frame_count"]),
            video_codec=value.get("video_codec", ""),
            audio_codec=value.get("audio_codec"),
            bit_rate=value.get("bit_rate"),
            container=value.get("container", ""),
        )

    def _mode_default(self):
        self._set_view("split" if self.module == "upscale" else "after")

    def _set_view(self, mode):
        base = _base()
        buttons = (self.before_btn, self.split_btn, self.after_btn)
        selected = {
            "before": self.before_btn,
            "split": self.split_btn,
            "after": self.after_btn,
        }[mode]
        base._select_segment(buttons, selected)
        self.canvas.set_mode(mode)

    def show_preview(self, payload):
        self.previews[payload["module"]] = payload
        if payload["module"] == self.module:
            self.canvas.load_processed(
                payload["path"], self._info(payload["info"]),
                start=payload["preview_start"], preview=True,
            )
            self._set_result_info(payload)
            self._mode_default()
            self._set_controls(True)

    def show_complete(self, payload):
        self.results[payload["module"]] = payload
        if payload["module"] == self.module:
            self.canvas.load_processed(
                payload["path"], self._info(payload["info"]), start=0.0,
                preview=False,
            )
            self._set_result_info(payload)
            self._mode_default()
            self._set_controls(True)

    def invalidate_preview(self, module, include_result=False):
        self.previews.pop(module, None)
        if include_result:
            self.results.pop(module, None)
        if module == self.module:
            result = self.results.get(module)
            if result:
                self._apply_saved_processed(
                    self.session.input_for(self.module)
                )
            else:
                self.canvas.clear_processed()
                self.result_info.hide()
                self._set_view("before")
                self._set_controls(True)

    def _set_result_info(self, payload):
        info = payload.get("info") or {}
        parts = []
        if payload.get("backend"):
            parts.append(str(payload["backend"]))
        if self.module == "interpolate":
            fps = info.get("fps_label") or info.get("fps")
            if fps is not None:
                parts.append(f"{float(fps):.2f} FPS")
        elif info.get("resolution"):
            parts.append(str(info["resolution"]))
            fps = info.get("fps")
            if fps is not None:
                parts.append(f"{float(fps):.2f} FPS")
        self.result_info.setText(" · ".join(parts))
        self.result_info.setFixedWidth(self.result_info.sizeHint().width() + 4)
        self.result_info.setVisible(bool(parts))

    def reset_results(self):
        self.previews.clear()
        self.results.clear()
        self.canvas.clear_processed()
        self._set_view("before")
        self.result_info.hide()
        self._set_controls(True)

    def protected_cache_paths(self):
        return [
            item["path"]
            for item in (*self.previews.values(), *self.results.values())
            if item and item.get("path")
        ]

    def begin_task(self, module, text):
        self._busy = module
        self._task_started = time.monotonic()
        self._task_stage = text
        self._progress_stage = None
        self._stage_start = 0.0
        self._stage_local = 0.0
        self._item_progress = 0.0
        self._overall_progress = 0.0
        self._batch_index = None
        self._batch_total = None
        self._set_controls(True)
        base = _base()
        self._overlay = base.ProgressPanel(self)
        self._overlay.set_status(text)
        self._overlay.cancel_requested.connect(self.cancel_requested)
        self._overlay.setGeometry(
            (self.width() - 220) // 2, (self.height() - 190) // 2, 220, 190
        )
        self._overlay.show()
        self._overlay.raise_()
        motion.fade_in(self._overlay, 140, 0.35, 1.0)

    @staticmethod
    def _split_batch_stage(stage):
        if stage.startswith("批量 ") and " · " in stage:
            prefix, key = stage.split(" · ", 1)
            try:
                index, count = prefix[3:].split("/", 1)
                return int(index), int(count), key
            except (TypeError, ValueError):
                pass
        return None, None, stage

    def set_progress(self, done, total, stage=""):
        if not self._overlay:
            return
        done = max(0, int(done))
        total = max(1, int(total))
        done = min(done, total)
        batch_index, batch_total, stage_key = self._split_batch_stage(stage)
        if batch_index is not None and batch_index != self._batch_index:
            self._batch_index = batch_index
            self._batch_total = batch_total
            self._progress_stage = None
            self._stage_start = 0.0
            self._stage_local = 0.0
            self._item_progress = 0.0
            self._overall_progress = (batch_index - 1) / max(1, batch_total)

        known_stage = stage_key in self.STAGE_ENDS
        if known_stage:
            if stage_key != self._progress_stage:
                self._progress_stage = stage_key
                self._stage_start = self._item_progress
                self._stage_local = 0.0
            local_ratio = done / total
            self._stage_local = max(self._stage_local, local_ratio)
            ends = (
                self.BATCH_STAGE_ENDS if batch_index is not None
                else self.STAGE_ENDS
            )
            end = max(self._stage_start, ends[stage_key])
            item_target = (
                self._stage_start
                + (end - self._stage_start) * self._stage_local
            )
            self._item_progress = max(
                self._item_progress, min(1.0, item_target)
            )

        if batch_index is not None:
            overall = (
                (batch_index - 1) + self._item_progress
            ) / max(1, batch_total)
            label = (
                f"批量 {batch_index}/{batch_total} · "
                f"{self.STAGE_LABELS.get(stage_key, stage_key)}"
            )
        else:
            overall = self._item_progress if known_stage else done / total
            label = self.STAGE_LABELS.get(stage_key, self._task_stage)
        self._overall_progress = max(self._overall_progress, min(1.0, overall))
        self._task_stage = label
        self._overlay.set_progress(
            done, total, ratio=self._overall_progress
        )
        if 0 < self._overall_progress < 0.999:
            elapsed = max(0.0, time.monotonic() - self._task_started)
            remaining = elapsed * (1.0 - self._overall_progress) / self._overall_progress
            minutes, seconds = divmod(round(remaining), 60)
            self._overlay.set_status(
                f"{label} · 剩余约 {minutes:02d}:{seconds:02d}"
            )
        else:
            self._overlay.set_status(label)

    def set_stage(self, text):
        self._task_stage = text
        if self._overlay:
            self._overlay.set_status(text)

    def end_task(self):
        self._busy = None
        overlay, self._overlay = self._overlay, None
        if overlay is not None:
            if overlay.ring._target >= 1.0:
                overlay.ring.complete()
                QTimer.singleShot(
                    220, lambda: self._dismiss_overlay(overlay)
                )
            else:
                self._dismiss_overlay(overlay)
        self._set_controls(True)

    @staticmethod
    def _dismiss_overlay(overlay):
        overlay.hide()
        overlay.deleteLater()

    def _timeline(self, value, duration):
        self.timeline.blockSignals(True)
        self.timeline.setRange(0, max(0, duration))
        self.timeline.setValue(max(0, value))
        self.timeline.blockSignals(False)
        current = value // 1000
        total = duration // 1000
        self.time_label.setText(
            f"{current // 60:02d}:{current % 60:02d} / {total // 60:02d}:{total % 60:02d}"
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._overlay:
            self._overlay.setGeometry(
                (self.width() - 220) // 2, (self.height() - 190) // 2, 220, 190
            )

    def dragEnterEvent(self, event):
        self.window().dragEnterEvent(event)

    def dropEvent(self, event):
        self.window().dropEvent(event)

    def stop(self):
        self.canvas.pause()


class VideoControlPanel(QWidget):
    start_requested = Signal()
    quality_changed = Signal()

    def __init__(self, operation):
        super().__init__()
        self.operation = operation
        base = _base()
        self.info = None
        self._save_dir = None
        self.scene = base.ThemedCombo()
        self.scene.addItems(["真人", "3D动漫", "2D 动漫", "游戏"])
        self.model = base.ThemedCombo()
        self.model.setIconSize(QSize(20, 20))
        self.model.currentIndexChanged.connect(self._model_changed)
        self.scene.currentIndexChanged.connect(self._scene_changed)
        self.performance = base.ThemedCombo()
        self.performance.addItems(["最强", "稳定", "低显存"])
        self.performance.setCurrentIndex(0)
        self.output_format = base.ThemedCombo()
        for label, value in (("MP4", "mp4"), ("MKV", "mkv")):
            self.output_format.addItem(label, value)
        self.encoding = base.ThemedCombo()
        for label, value in (
            ("H.264", "h264"), ("H.265", "h265")
        ):
            self.encoding.addItem(label, value)
        self.bitrate = base.ThemedCombo()
        for label, value in (
            ("4 Mbps", 4000), ("8 Mbps", 8000), ("16 Mbps", 16000),
            ("24 Mbps", 24000),
        ):
            self.bitrate.addItem(label, value)
        self.bitrate.setCurrentIndex(1)
        self.browse = base.TipButton("选择…")
        self.browse.setObjectName("saveBtn")
        self.browse.set_tip("默认保存到原视频所在目录")
        self.browse.clicked.connect(self._browse)

        self.start = QPushButton("开始处理" if operation == "upscale" else "开始补帧")
        self.start.setObjectName("primary")
        self.start.setFixedHeight(44)
        self.start.clicked.connect(self.start_requested)

        rows = []
        rows.append(_field("视频场景", self.scene))
        rows.append(_field("AI 模型", self.model))
        rows.append(self._operation_fields())
        rows.append(_divider())
        pair = QHBoxLayout()
        pair.setSpacing(10)
        pair.addLayout(_field("性能模式", self.performance), 1)
        pair.addLayout(_field("保存位置", self.browse), 1)
        rows.append(pair)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 1)
        layout.setSpacing(12)
        for row in rows:
            if isinstance(row, QWidget):
                layout.addWidget(row)
            elif isinstance(row, QLayout):
                layout.addLayout(row)
        layout.addStretch(1)
        layout.addWidget(_divider())
        layout.addSpacing(2)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self.start)
        layout.addLayout(actions)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(content, 1)
        self._scene_changed()

    def _operation_fields(self):
        base = _base()
        row = QHBoxLayout()
        row.setSpacing(10)
        if self.operation == "interpolate":
            self.factor = base.ThemedCombo()
            for label, value in (("2×", 2), ("4×", 4), ("自定义", 0)):
                self.factor.addItem(label, value)
            self.target_fps = base.ThemedCombo()
            for fps in (30, 60, 90, 120):
                self.target_fps.addItem(f"{fps} FPS", fps)
            self.target_fps.setCurrentIndex(1)
            self._custom_target_fps = 60
            self._target_display_factor = 0
            self.factor.currentIndexChanged.connect(self._factor_changed)
            self.target_fps.currentIndexChanged.connect(self.quality_changed)
            row.addLayout(_field("补帧倍率", self.factor), 1)
            row.addLayout(_field("目标帧率", self.target_fps), 1)
            box = QVBoxLayout()
            box.setSpacing(8)
            box.addLayout(row)
            guard_row = QHBoxLayout()
            guard_row.setSpacing(10)
            transition_box, self.transition_on, self.transition_off = _segment_box()
            transition_layout = QHBoxLayout(transition_box)
            transition_layout.setContentsMargins(3, 3, 3, 3)
            transition_layout.setSpacing(2)
            transition_layout.addWidget(self.transition_on, 1)
            transition_layout.addWidget(self.transition_off, 1)
            self.transition_on.setChecked(True)
            duplicate_box, self.duplicate_on, self.duplicate_off = _segment_box()
            duplicate_layout = QHBoxLayout(duplicate_box)
            duplicate_layout.setContentsMargins(3, 3, 3, 3)
            duplicate_layout.setSpacing(2)
            duplicate_layout.addWidget(self.duplicate_on, 1)
            duplicate_layout.addWidget(self.duplicate_off, 1)
            self.duplicate_on.setChecked(True)
            for button in (
                self.transition_on, self.transition_off,
                self.duplicate_on, self.duplicate_off,
            ):
                button.clicked.connect(
                    lambda _checked=False: self.quality_changed.emit()
                )
            guard_row.addLayout(_field("转场保护", transition_box), 1)
            guard_row.addLayout(_field("重复帧检测", duplicate_box), 1)
            box.addLayout(guard_row)
            box.addLayout(self._output_fields())
            return box
        self.strength = base.ParticleSlider()
        self.strength.setValue(2)
        self.strength_label = _label(f"{self.strength.percent()}%", "hint")
        self.strength.valueChanged.connect(self._strength_changed)
        self.denoise = base.ThemedCombo()
        for label, value in (
            ("关闭", 0), ("轻度", 1), ("标准", 2), ("强力", 3)
        ):
            self.denoise.addItem(label, value)
        self.denoise.currentIndexChanged.connect(self.quality_changed)
        self.resolution = base.ThemedCombo()
        for label, value in (
            ("原分辨率", "original"), ("2×", "2x"), ("4×", "4x"),
            ("1080P", "1080p"), ("2K", "1440p"), ("4K", "4k"),
            ("自定义", "custom"),
        ):
            self.resolution.addItem(label, value)
        self.resolution.currentIndexChanged.connect(self._resolution_changed)
        self.custom_size = QWidget()
        custom_row = QHBoxLayout(self.custom_size)
        custom_row.setContentsMargins(0, 0, 0, 0)
        custom_row.setSpacing(8)
        self.width_edit = QLineEdit("1920")
        self.height_edit = QLineEdit("1080")
        for edit in (self.width_edit, self.height_edit):
            edit.setObjectName("videoNumber")
            edit.setAlignment(Qt.AlignCenter)
            edit.setFixedHeight(38)
            edit.textChanged.connect(self.quality_changed)
        custom_row.addWidget(self.width_edit)
        custom_row.addWidget(_label("×"))
        custom_row.addWidget(self.height_edit)
        self.custom_size.hide()
        strength_head = QHBoxLayout()
        strength_head.addWidget(_label("修复强度", "fieldLabel"))
        strength_head.addStretch(1)
        strength_head.addWidget(self.strength_label)
        box = QVBoxLayout()
        box.setSpacing(8)
        box.addLayout(strength_head)
        box.addWidget(self.strength)
        self.denoise_field = QWidget()
        denoise_layout = QVBoxLayout(self.denoise_field)
        denoise_layout.setContentsMargins(0, 0, 0, 0)
        denoise_layout.setSpacing(6)
        denoise_layout.addWidget(_label("降噪强度", "fieldLabel"))
        denoise_layout.addWidget(self.denoise)
        pair = QHBoxLayout()
        pair.setSpacing(10)
        pair.addWidget(self.denoise_field, 1)
        pair.addLayout(_field("输出分辨率", self.resolution), 1)
        box.addLayout(pair)
        box.addWidget(self.custom_size)
        box.addLayout(self._output_fields())
        return box

    def _output_fields(self):
        pair = QHBoxLayout()
        pair.setSpacing(10)
        pair.addLayout(_field("输出格式", self.output_format), 1)
        pair.addLayout(_field("编码", self.encoding), 1)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addLayout(_field("码率", self.bitrate), 1)
        row.addLayout(pair, 1)
        return row

    def _scene_changed(self):
        model_id = video_catalog.recommended_model(
            self.operation, self.scene.currentText()
        )
        self._rebuild_models(select_id=model_id)

    def _rebuild_models(self, select_id=None):
        selected = select_id or self.model.currentData()
        self.model.blockSignals(True)
        self.model.clear()
        for model in video_catalog.models_for(self.operation):
            if self.scene.currentText() not in model["scenes"]:
                continue
            icon = video_catalog.icon_path(model)
            self.model.addItem(
                QIcon(str(icon)) if icon and icon.is_file() else QIcon(),
                model["name"],
                model["id"],
            )
        idx = self.model.findData(selected)
        if idx < 0:
            idx = 0
        self.model.setCurrentIndex(idx)
        self.model.blockSignals(False)
        self._update_model_controls()

    def _update_model_controls(self):
        model = video_catalog.by_id(self.model.currentData(), self.operation)
        self.model.setToolTip("")
        if self.operation == "upscale" and hasattr(self, "denoise"):
            self._denoise_supported = bool(model and model.get("denoise"))
            self.denoise_field.setVisible(self._denoise_supported)
            self.denoise.setEnabled(self._denoise_supported)
        elif self.operation == "interpolate" and hasattr(self, "factor"):
            self._configure_factor_combo(
                model.get("factors", (2,)) if model else (2,),
                bool(model and model.get("custom_fps")),
            )
        self.quality_changed.emit()

    def _model_changed(self):
        self._update_model_controls()

    def _configure_factor_combo(self, factors, custom):
        current = self.factor.currentData()
        self.factor.blockSignals(True)
        self.factor.clear()
        for factor in factors:
            self.factor.addItem(f"{factor}×", factor)
        if custom:
            self.factor.addItem("自定义", 0)
        index = self.factor.findData(current)
        if index < 0:
            index = 0
        self.factor.setCurrentIndex(index)
        self.factor.blockSignals(False)
        self._sync_target_fps()

    def _factor_changed(self):
        self._sync_target_fps()
        self.quality_changed.emit()

    @staticmethod
    def _fps_label(value):
        return (
            f"{float(value):.2f}".rstrip("0").rstrip(".")
            + " FPS"
        )

    def _source_fps(self):
        return float(getattr(self.info, "fps", 0) or 0)

    def _target_fps_choices(self):
        source_fps = self._source_fps()
        standard = (30, 60, 90, 120)
        if source_fps <= 0:
            return list(standard)
        choices = [fps for fps in standard if fps > source_fps + 0.01]
        if not choices:
            choices = sorted({
                round(source_fps * 2, 2),
                round(source_fps * 4, 2),
            })
        return choices

    def _sync_target_fps(self):
        previous_factor = getattr(self, "_target_display_factor", 0)
        current = self.target_fps.currentData()
        if previous_factor == 0 and current:
            self._custom_target_fps = current
        factor = int(self.factor.currentData() or 0)
        self.target_fps.blockSignals(True)
        self.target_fps.clear()
        if factor:
            source_fps = self._source_fps()
            if source_fps > 0:
                value = round(source_fps * factor, 6)
                self.target_fps.addItem(self._fps_label(value), value)
            else:
                self.target_fps.addItem("自动", 0)
            self.target_fps.setEnabled(False)
        else:
            choices = self._target_fps_choices()
            for fps in choices:
                self.target_fps.addItem(self._fps_label(fps), fps)
            index = self.target_fps.findData(self._custom_target_fps)
            if index < 0:
                index = 0
            self.target_fps.setCurrentIndex(index)
            self._custom_target_fps = self.target_fps.currentData()
            self.target_fps.setEnabled(True)
        self._target_display_factor = factor
        self.target_fps.blockSignals(False)

    def _strength_changed(self, _value):
        self.strength_label.setText(f"{self.strength.title()} · {self.strength.percent()}%")
        self.quality_changed.emit()

    def _resolution_changed(self):
        self.custom_size.setVisible(self.resolution.currentData() == "custom")
        self.quality_changed.emit()

    def _browse(self):
        directory = QFileDialog.getExistingDirectory(self, "选择保存目录")
        if directory:
            self._save_dir = directory
            self.browse.set_tip(directory)

    def set_source(self, info):
        self.info = info
        if info is None:
            return
        if self.operation == "interpolate":
            model = video_catalog.by_id(
                self.model.currentData(), self.operation
            )
            self._configure_factor_combo(
                model.get("factors", (2,)) if model else (2,),
                bool(model and model.get("custom_fps")),
            )
            self._factor_changed()
        else:
            current = self.resolution.currentData()
            sizes = {
                "original": f"原分辨率 · {info.width}×{info.height}",
                "2x": f"2× · {info.width * 2}×{info.height * 2}",
                "4x": f"4× · {info.width * 4}×{info.height * 4}",
                "1080p": "1080P",
                "1440p": "2K",
                "4k": "4K",
            }
            self.resolution.blockSignals(True)
            for index, key in enumerate(("original", "2x", "4x", "1080p", "1440p", "4k")):
                self.resolution.setItemText(index, sizes[key])
            self.resolution.blockSignals(False)
            idx = self.resolution.findData(current)
            if idx >= 0:
                self.resolution.setCurrentIndex(idx)
            self._resolution_changed()

    def options(self, gpu_enabled=True):
        model_id = self.model.currentData()
        data = {
            "scene": self.scene.currentText(),
            "model_id": model_id,
            "performance": self.performance.currentText(),
            "gpu": bool(gpu_enabled),
            "format": self.output_format.currentData(),
            "codec": self.encoding.currentData(),
            "bitrate": self.bitrate.currentData(),
            "out_dir": self._save_dir or (
                str(Path(self.info.path).parent) if self.info else None
            ),
        }
        if self.operation == "interpolate":
            data.update({
                "factor": self.factor.currentData(),
                "target_fps": self.target_fps.currentData(),
                "transition_protection": self.transition_on.isChecked(),
                "duplicate_detection": self.duplicate_on.isChecked(),
            })
        else:
            data.update({
                "strength": self.strength.percent() / 100.0,
                "denoise": (
                    self.denoise.currentData()
                    if getattr(self, "_denoise_supported", False) else 0
                ),
                "resolution": self.resolution.currentData(),
                "width": self.width_edit.text(),
                "height": self.height_edit.text(),
            })
        return data

    def set_busy(self, busy):
        for widget in self.findChildren(QWidget):
            widget.setEnabled(not busy)
        if not busy:
            self._update_model_controls()
            if self.operation == "upscale":
                self._resolution_changed()
