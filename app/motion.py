"""Small Apple-style motion toolkit for PySide6 widgets."""

import ctypes
import os

from PySide6.QtCore import QEasingCurve, QPropertyAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect


def reduced_motion() -> bool:
    if os.environ.get("VERO_REDUCED_MOTION") == "1":
        return True
    try:
        value = ctypes.c_int(0)
        ok = ctypes.windll.user32.SystemParametersInfoW(
            0x1026, 0, ctypes.byref(value), 0)  # SPI_GETCLIENTAREAANIMATION
        return bool(ok) and not bool(value.value)
    except (AttributeError, OSError):
        return False


def _effect(widget, effect_cls, property_name, start, end, duration, curve):
    effect = effect_cls(widget)
    widget.setGraphicsEffect(effect)
    animation = QPropertyAnimation(effect, property_name, effect)
    animation.setDuration(0 if reduced_motion() else duration)
    animation.setStartValue(start)
    animation.setEndValue(end)
    animation.setEasingCurve(curve)
    animation.start()
    return effect, animation


def fade_in(widget, duration=170, start=0.0, end=1.0):
    effect, animation = _effect(
        widget, QGraphicsOpacityEffect, b"opacity", start, end,
        duration, QEasingCurve.OutCubic)
    animation.finished.connect(lambda: widget.setGraphicsEffect(None))
    return animation
