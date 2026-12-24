"""PySide6 desktop UI for VERO."""

import io
import math
import random
import time
import sys
import re
from pathlib import Path

from PIL import Image as PILImage, ImageFilter
from PySide6.QtCore import (
    QBuffer, QByteArray, QEvent, QIODevice, QObject, QPoint, QPointF, QRect,
    QRectF, QSize, Qt, QThread, QTimer, Signal,
)
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QIcon, QImage, QKeySequence, QLinearGradient,
    QPainter, QPalette, QPen, QPainterPath, QPixmap, QShortcut, QTransform,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog,
    QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMainWindow, QPushButton,
    QSlider, QStackedWidget, QStyle,
    QSizePolicy, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from . import models, motion, pipeline, video_catalog
from .cache_worker import CacheCleanWorker, CacheScanWorker
from .video_cache import VideoCache, format_bytes
from .video_session import VideoSession
from .video_ui import VideoControlPanel, VideoWorkspace
from .video_worker import (
    VideoBatchWorker, VideoExportWorker, VideoTaskWorker, preview_signature,
)
MAC = sys.platform == "darwin"
if MAC:
    from .mac_runtime import Worker
else:
    from .worker import Worker

ACCELERATOR = "Core ML" if MAC else "DirectML"
IMAGE_FILTER = ("图片 (*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff *.heic *.heif)"
                if MAC else "图片 (*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff)")

ASSETS = Path(__file__).resolve().parent / "assets"
ICON = ASSETS / "vero.ico"
LOGO = ASSETS / "logo.png"


def _pixmap_to_pil(pix):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    pix.save(buffer, "PNG")
    buffer.close()
    return PILImage.open(io.BytesIO(bytes(data))).convert("RGBA")


def _pil_to_pixmap(image):
    data = image.convert("RGBA").tobytes()
    qimg = QImage(data, image.width, image.height, image.width * 4,
                  QImage.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimg)


def _blur_pixmap(pix, radius=3.0):
    image = _pixmap_to_pil(pix).filter(ImageFilter.GaussianBlur(radius))
    return _pil_to_pixmap(image)


THEMES = {
    "dark": {
        "bg": "#0b0b0d", "sidebar": "#141416", "surface": "#1b1b1e",
        "surface2": "#29292c", "hover": "#39393d", "border": "#35353a",
        "button": "#262629", "button_hover": "#323236",
        "segment": "#28282b", "segment_selected": "#55555a",
        "nav_idle": "#9999a0", "tool_fg": "#f4f4f6",
        "tool_hi": "#3c3c40", "tool_lo": "#2c2c2f",
        "fg": "#f4f4f6", "faint": "#9999a0", "accent": "#f4f4f6",
        "accent_text": "#111113", "view_bg": "#08080a", "div": "#f4f4f6",
        "btn_fg": "#f4f4f6", "primary": "#f4f4f6",
        "primary_hover": "#d1d1d6", "primary_text": "#111113",
        "gloss1": "rgba(255,255,255,0.10)", "gloss2": "rgba(255,255,255,0.04)",
        "gloss3": "rgba(255,255,255,0)",
        "dot": "#0b0b0d",
        "shadow_rgb": (255, 255, 255),
    },
    "light": {
        "bg": "#e9e9ed", "sidebar": "#f6f6f8", "surface": "#ffffff",
        "surface2": "#ededf0", "hover": "#e3e3e8", "border": "#d4d4da",
        "button": "#f3f3f6", "button_hover": "#e8e8ed",
        "segment": "#e8e8ec", "segment_selected": "#ffffff",
        "nav_idle": "#636369", "tool_fg": "#18181a",
        "tool_hi": "#ffffff", "tool_lo": "#eeeef1",
        "fg": "#18181a", "faint": "#66666c", "accent": "#18181a",
        "accent_text": "#ffffff", "view_bg": "#e1e1e6", "div": "#18181a",
        "btn_fg": "#18181a", "primary": "#18181a",
        "primary_hover": "#3a3a3c", "primary_text": "#ffffff",
        "gloss1": "rgba(0,0,0,0.06)", "gloss2": "rgba(0,0,0,0.025)",
        "gloss3": "rgba(0,0,0,0)",
        "dot": "#ffffff",
        "shadow_rgb": (0, 0, 0),
    },
}
THEME = THEMES["dark"]
ANIMATION_INTERVAL_MS = 10
PREVIEW_CONTROL_HEIGHT = 38
PREVIEW_CONTROL_SPACING = 8
UI_RADIUS = 10
PANEL_RADIUS = 18


_FOCUS_FILTER = None


def _set_keyboard_focus(widget, active):
    if widget.property("keyboardFocus") == active:
        return
    widget.setProperty("keyboardFocus", active)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _keyboard_focus_visible(widget):
    return (widget.hasFocus() and widget.isEnabled()
            and bool(widget.property("keyboardFocus")))


class _FocusVisibilityFilter(QObject):
    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress:
            focused = QApplication.focusWidget()
            for widget in (focused, obj if isinstance(obj, QWidget) else None):
                if widget is not None:
                    _set_keyboard_focus(widget, False)
        elif isinstance(obj, QWidget):
            if event.type() == QEvent.FocusIn:
                reason = event.reason()
                _set_keyboard_focus(
                    obj, reason in (
                        Qt.TabFocusReason, Qt.BacktabFocusReason,
                        Qt.ShortcutFocusReason,
                    ))
            elif event.type() == QEvent.FocusOut:
                _set_keyboard_focus(obj, False)
        return False


def install_focus_visibility(app):
    global _FOCUS_FILTER
    if _FOCUS_FILTER is None:
        _FOCUS_FILTER = _FocusVisibilityFilter(app)
        app.installEventFilter(_FOCUS_FILTER)


def qss() -> str:
    t = THEME
    sheet = f"""
QMainWindow, QDialog {{ background: {t['bg']}; color: {t['fg']};
  font-family: "Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI";
  font-size: 10pt; }}
QWidget {{ color: {t['fg']}; font-family: "Segoe UI Variable Text", "Segoe UI",
  "Microsoft YaHei UI"; font-size: 10pt; }}
QWidget#sideBar {{ background: {t['sidebar']}; }}
QLabel#brand {{ font-size: 17pt; font-weight: 600; letter-spacing: 1.2px; }}
QLabel#brandVersion {{ color: {t['faint']}; font-size: 10pt; font-weight: 500;
  letter-spacing: 0.2px; padding-bottom: 3px; }}
QLabel#chipText, QLabel#info {{ color: {t['faint']}; }}
QLabel#fieldLabel {{ color: {t['fg']}; font-size: 10pt; font-weight: 500; }}
QWidget#breathDot {{ background: transparent; }}
QLabel#info {{ border-radius: {UI_RADIUS}px; padding: 0 12px;
  background: {t['surface2']}; border: 1px solid transparent; }}
QLabel {{ background: transparent; }}
QLabel#hint {{ color: {t['faint']}; font-size: 10pt; }}
QLabel#strengthTag {{ background: {t['surface2']}; color: {t['fg']};
  border-radius: {UI_RADIUS}px; padding: 2px 9px; font-size: 10pt;
  font-weight: 600; }}
QLabel#hwKey {{ color: {t['faint']}; }}
QWidget#ringProgress {{ background: transparent; }}
QPushButton#nav {{ padding: 3px 0; min-height: 24px; border: 1px solid transparent;
  border-radius: {UI_RADIUS}px;
  background: transparent; color: {t['nav_idle']}; font-weight: 500; outline: none; }}
QPushButton#nav:hover {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
  stop:0 {t['gloss1']}, stop:0.45 {t['gloss2']}, stop:1 {t['gloss3']});
  color: {t['fg']}; }}
QPushButton#nav:checked {{ background: {t['surface']}; color: {t['fg']};
  border: 1px solid {t['border']}; font-weight: 600; }}
QPushButton {{ background: {t['button']}; border: 1px solid {t['border']};
  border-radius: {UI_RADIUS}px;
  padding: 0 14px; min-height: 34px; color: {t['btn_fg']};
  text-align: center; outline: none; font-weight: 500; }}
QPushButton:hover {{ background: {t['button_hover']}; }}
QPushButton:pressed {{ background: {t['hover']}; }}
QPushButton[keyboardFocus="true"]:focus:enabled {{
  background: {t['button_hover']}; outline: none; }}
QPushButton:disabled {{ color: {t['faint']}; background: {t['surface2']};
  border-color: {t['border']}; }}
QPushButton#tool {{ padding: 0 12px; min-height: 30px; border-radius: {UI_RADIUS}px;
  border: 1px solid {t['border']};
  font-size: 10pt; font-weight: 500; background: {t['button']};
  color: {t['tool_fg']}; }}
QPushButton#tool:hover {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
  stop:0 {t['tool_hi']}, stop:0.45 {t['tool_lo']}, stop:1 {t['button']}); }}
QPushButton#tool[keyboardFocus="true"]:focus:enabled {{
  background: {t['tool_lo']}; border-color: {t['border']}; }}
QPushButton#tool:disabled {{ background: transparent; border-color: transparent;
  color: {t['faint']}; }}
QPushButton#confirmTool {{ padding: 0 12px; min-height: 30px;
  border-radius: {UI_RADIUS}px; border: 1px solid {t['accent']};
  background: {t['accent']}; color: {t['accent_text']};
  font-size: 10pt; font-weight: 600; }}
QPushButton#confirmTool:hover {{ background: {t['primary_hover']};
  border-color: {t['primary_hover']}; }}
QPushButton#confirmTool[keyboardFocus="true"]:focus:enabled {{
  background: {t['primary_hover']}; border-color: {t['primary_hover']}; }}
QPushButton#confirmTool:disabled {{ background: {t['surface2']};
  border-color: transparent; color: {t['faint']}; }}
QPushButton#primary {{ background: {t['primary']}; color: {t['primary_text']};
  border: 1px solid {t['primary']}; border-radius: {UI_RADIUS}px;
  padding: 0 16px; min-height: 44px; font-weight: 600; font-size: 11pt; }}
QPushButton#primary:pressed {{ background: {t['primary_hover']}; }}
QPushButton#primary[keyboardFocus="true"]:focus:enabled {{
  background: {t['primary_hover']}; border-color: {t['primary_hover']}; }}
QPushButton#primary:disabled {{ background: {t['surface2']}; color: {t['faint']};
  border-color: transparent; }}
QPushButton#progressCancel {{ background: {t['button']}; border: 1px solid {t['border']};
  min-height: {PREVIEW_CONTROL_HEIGHT - 2}px; max-height: {PREVIEW_CONTROL_HEIGHT - 2}px;
  padding: 0 12px; border-radius: {UI_RADIUS}px; }}
QPushButton#progressCancel:hover {{ background: {t['button_hover']}; }}
QPushButton#saveBtn {{ min-height: 42px; max-height: 42px; padding: 0 14px;
  border-radius: {UI_RADIUS}px; }}
QComboBox {{ background: {t['button']};
  border: 1px solid {t['border']}; border-radius: {UI_RADIUS}px; padding: 0 14px;
  min-height: 42px; max-height: 42px;
  color: {t['fg']}; selection-background-color: {t['primary']}; font-weight: 500; }}
QComboBox#cropRatio {{ padding: 0 12px; min-height: {PREVIEW_CONTROL_HEIGHT - 2}px;
  max-height: {PREVIEW_CONTROL_HEIGHT - 2}px;
  border-radius: {UI_RADIUS}px; }}
QComboBox[keyboardFocus="true"]:focus {{ background: {t['button_hover']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QLineEdit#videoNumber {{ background: {t['button']}; color: {t['fg']};
  border: 1px solid {t['border']}; border-radius: {UI_RADIUS}px;
  padding: 0 8px; font-weight: 500; outline: none; }}
QLineEdit#videoNumber:disabled {{ color: {t['faint']};
  background: {t['surface2']}; }}
QListWidget#comboList {{ background: transparent; border: none;
  outline: none; color: {t['fg']}; }}
QGroupBox {{ border: none; margin-top: 14px; padding-top: 4px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 0; padding: 0;
  color: {t['fg']}; background: transparent; font-weight: 600;
  font-size: 10pt; }}
QGroupBox#hwGroup::title {{ padding-top: 2px; }}
QFrame#divider {{ background: {t['border']}; border: none; }}
QFrame#sectionDivider {{ background: {t['border']}; border: none; min-height: 1px;
  max-height: 1px; }}
QLabel#hoverTip {{ background: transparent; color: {t['fg']}; }}
QDialog#veroDialog {{ background: transparent; border: none; }}
QLabel#dialogTitle {{ font-weight: 600; font-size: 11pt; }}
QPushButton#dialogClose {{ background: transparent; border: none; border-radius: {UI_RADIUS}px;
  color: {t['faint']}; padding: 0; font-size: 11pt; }}
QPushButton#dialogClose:hover {{ background: {t['button']}; color: {t['fg']}; }}
QPushButton#dialogOk {{ background: {t['accent']}; color: {t['accent_text']};
  border: none; border-radius: {UI_RADIUS}px; min-height: 16px; padding: 4px 12px;
  font-size: 10pt; font-weight: 600; }}
"""
    if MAC:
        # Windows Qt measures these point sizes at 96 DPI. Preserve the
        # logical pixel dimensions of the original artwork on Retina.
        sheet = re.sub(r'font-family: [^;]+;', 'font-family: "PingFang SC";', sheet)
        sheet = re.sub(r'(\d+)pt', lambda m: f"{round(int(m[1]) * 4/3)}px", sheet)
    return sheet


def _label(text, obj=None):
    lbl = QLabel(text)
    if obj:
        lbl.setObjectName(obj)
    return lbl


def _field(title, body):
    box = QVBoxLayout()
    box.setSpacing(6)
    box.addWidget(_label(title, "fieldLabel"))
    if isinstance(body, QWidget):
        box.addWidget(body)
    else:
        box.addLayout(body)
    return box


def _section_divider():
    line = QFrame()
    line.setObjectName("sectionDivider")
    line.setFixedHeight(1)
    return line


def _select_segment(buttons, selected):
    for button in buttons:
        button.setChecked(button is selected)
        button.update()


def _bind_segment_group(buttons):
    group = tuple(buttons)
    for button in group:
        button.setCheckable(True)
        button.setFocusPolicy(Qt.TabFocus)
        button.clicked.connect(
            lambda _checked=False, chosen=button, items=group:
            _select_segment(items, chosen))


class RoundedPanel(QWidget):
    """QWidget with a real antialiased rounded background and border."""

    def __init__(self, fill_key="surface", border_key="border", radius=UI_RADIUS,
                 parent=None):
        super().__init__(parent)
        self._fill_key = fill_key
        self._border_key = border_key
        self._radius = radius

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(THEME[self._border_key]), 1))
        p.setBrush(QColor(THEME[self._fill_key]))
        p.drawRoundedRect(rect, self._radius, self._radius)


class _DialogButton(QPushButton):
    def __init__(self, text, kind="normal", parent=None):
        super().__init__(text, parent)
        self.kind = kind
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.kind == "primary":
            fill = QColor(THEME["accent"])
            border = fill
            text = QColor(THEME["accent_text"])
        elif self.kind == "close":
            fill = QColor(THEME["surface2"]) if self.underMouse() else QColor(Qt.transparent)
            border = Qt.transparent
            text = QColor(THEME["fg"] if self.underMouse() else THEME["faint"])
        else:
            fill = QColor(THEME["button_hover"] if self.underMouse() else THEME["button"])
            border = QColor(THEME["border"])
            text = QColor(THEME["btn_fg"])
        if _keyboard_focus_visible(self):
            if self.kind == "primary":
                fill = QColor(THEME["primary_hover"])
                border = fill
            else:
                fill = QColor(THEME["button_hover"])
        if self.isDown():
            fill = fill.lighter(112) if fill.lightness() < 100 else fill.darker(108)
        p.setPen(QPen(border, 1))
        p.setBrush(fill)
        p.drawRoundedRect(rect, UI_RADIUS, UI_RADIUS)
        p.setPen(text)
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold if self.kind == "primary"
                       else QFont.Weight.Medium)
        p.setFont(font)
        p.drawText(self.rect(), Qt.AlignCenter, self.text())


class VeroDialog(QDialog):
    """Frameless themed dialog matching the app design."""

    def __init__(self, parent, text):
        super().__init__(parent)
        self.setObjectName("veroDialog")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedSize(280, 190)

        header = QHBoxLayout()
        header.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(QPixmap(str(LOGO)).scaled(
            16, 16, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        header.addWidget(logo)
        header.addWidget(_label("VERO", "dialogTitle"))
        header.addStretch(1)
        close = _DialogButton("✕", "close")
        close.setObjectName("dialogClose")
        close.setFixedSize(28, 28)
        close.setFocusPolicy(Qt.TabFocus)
        close.clicked.connect(self.reject)
        header.addWidget(close)

        body = QLabel(text)
        body.setWordWrap(True)
        body.setAlignment(Qt.AlignCenter)

        ok = _DialogButton("确定", "primary")
        ok.setObjectName("dialogOk")
        ok.setFixedSize(88, 38)
        ok.setFocusPolicy(Qt.TabFocus)
        ok.setDefault(True)
        ok.clicked.connect(self.accept)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(10)
        lay.addLayout(header)
        lay.addStretch(1)
        lay.addWidget(body)
        lay.addStretch(1)
        footer = QHBoxLayout()
        footer.addStretch(1)
        footer.addWidget(ok)
        lay.addLayout(footer)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(THEME["border"]), 1))
        p.setBrush(QColor(THEME["surface"]))
        p.drawRoundedRect(rect, PANEL_RADIUS, PANEL_RADIUS)

    def showEvent(self, e):
        super().showEvent(e)
        parent = self.parentWidget()
        theme = getattr(parent.window(), "_applied_theme", None) if parent else None
        if theme and getattr(self, "_vero_theme", None) != theme:
            self.setStyleSheet(qss())
            self._vero_theme = theme
        motion.fade_in(self, 180, 0.35, 1.0)
        if parent is not None:
            win = parent.window()
            self.move(win.mapToGlobal(win.rect().center()) - self.rect().center())


def _message(parent, text):
    return VeroDialog(parent, text).exec()


class _ComboItemDelegate(QStyledItemDelegate):
    ROW = 42

    def sizeHint(self, option, index):
        return QSize(0, self.ROW)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(option.rect).adjusted(3, 2, -3, -2)
        state = option.state
        if state & (QStyle.State_Selected | QStyle.State_MouseOver):
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(THEME["surface2"]))
            painter.drawRoundedRect(rect, UI_RADIUS, UI_RADIUS)
        text_rect = rect.adjusted(10, 0, -10, 0)
        icon = index.data(Qt.DecorationRole)
        align = Qt.AlignVCenter | Qt.AlignCenter
        if isinstance(icon, QIcon) and not icon.isNull():
            icon.paint(painter, int(rect.left() + 10),
                       int(rect.center().y() - 10), 20, 20)
            text_rect.setLeft(text_rect.left() + 28)
            align = Qt.AlignVCenter | Qt.AlignLeft
        fm = painter.fontMetrics()
        shown = fm.elidedText(str(index.data(Qt.DisplayRole) or ""),
                              Qt.ElideRight, int(text_rect.width()))
        painter.setPen(QColor(THEME["fg"] if state & QStyle.State_Enabled
                              else THEME["faint"]))
        painter.drawText(text_rect, align, shown)
        painter.restore()


class ComboOverlay(QWidget):
    """In-window dropdown: real rounded corners, no native popup artifacts."""

    ROW = 42
    PAD = 6

    def __init__(self, parent):
        super().__init__(parent)
        self._combo = None
        self.list = QListWidget(self)
        self.list.setObjectName("comboList")
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setUniformItemSizes(True)
        self.list.setItemDelegate(_ComboItemDelegate(self.list))
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.itemClicked.connect(self._pick)
        self.hide()

    def open(self, combo):
        self._combo = combo
        window = self.parentWidget()
        theme = getattr(window, "_applied_theme", None)
        if theme and getattr(self, "_vero_theme", None) != theme:
            self.setStyleSheet(qss())
            self._vero_theme = theme
        self.list.clear()
        for i in range(combo.count()):
            item = QListWidgetItem(combo.itemIcon(i), combo.itemText(i))
            if not combo.model().item(i).isEnabled():
                item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
            self.list.addItem(item)
        self.list.setCurrentRow(combo.currentIndex())
        parent = self.parentWidget()
        count = max(1, combo.count())
        w = combo.width()
        h = min(count * self.ROW + 2 * self.PAD + 4, parent.height() - 12)
        pos = combo.mapTo(parent, QPoint(0, combo.height() + 6))
        if pos.y() + h > parent.height():
            pos.setY(combo.mapTo(parent, QPoint(0, 0)).y() - h - 6)
        pos.setX(max(0, min(pos.x(), parent.width() - w)))
        pos.setY(max(0, min(pos.y(), parent.height() - h)))
        self.setGeometry(pos.x(), pos.y(), w, h)
        self.list.setGeometry(self.PAD, self.PAD, w - 2 * self.PAD, h - 2 * self.PAD)
        self.raise_()
        self.show()
        motion.fade_in(self, 150, 0.35, 1.0)
        QApplication.instance().installEventFilter(self)

    def _pick(self, item):
        if self._combo is not None:
            self._combo.setCurrentIndex(self.list.row(item))
        self.close_popup()

    def close_popup(self):
        QApplication.instance().removeEventFilter(self)
        self._combo = None
        self.hide()

    def eventFilter(self, obj, ev):
        if not self.isVisible():
            return False
        if ev.type() == QEvent.MouseButtonPress:
            gp = ev.globalPosition().toPoint()
            if not self.rect().contains(self.mapFromGlobal(gp)):
                combo = self._combo
                if combo is not None and combo.rect().contains(combo.mapFromGlobal(gp)):
                    return False  # let the combo button toggle itself
                self.close_popup()
        elif ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Escape:
            self.close_popup()
            return True
        return False

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        for inset, alpha in ((4, 8), (2, 14)):
            shadow = QColor(0, 0, 0, alpha)
            p.setPen(Qt.NoPen)
            p.setBrush(shadow)
            p.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset),
                              UI_RADIUS, UI_RADIUS)
        p.setPen(QPen(QColor(THEME["border"]), 1))
        p.setBrush(QColor(THEME["surface"]))
        p.drawRoundedRect(rect, UI_RADIUS, UI_RADIUS)


class ThemedCombo(QComboBox):
    TOGGLE_GUARD_MS = 200

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._opened_at = 0.0
        self._hover = False
        self._fixed_text = None
        self.setFocusPolicy(Qt.TabFocus)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(1)
        self.setMinimumWidth(0)

    def minimumSizeHint(self):
        return QSize(52, super().minimumSizeHint().height())

    def setFixedText(self, text):
        self._fixed_text = text
        self.update()

    def showPopup(self):
        self._opened_at = time.monotonic()
        window = self.window()
        overlay = getattr(window, "_combo_overlay", None)
        if overlay is None:
            overlay = ComboOverlay(window)
            window._combo_overlay = overlay
        overlay.open(self)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            super().mousePressEvent(e)
            return
        window = self.window()
        overlay = getattr(window, "_combo_overlay", None)
        if overlay is not None and overlay.isVisible() and overlay._combo is self:
            if time.monotonic() - self._opened_at < self.TOGGLE_GUARD_MS / 1000:
                e.accept()  # keep open on the second click of a double-click
                return
            overlay.close_popup()
            e.accept()
            return
        self.setFocus()
        self.showPopup()
        e.accept()

    def wheelEvent(self, e):
        e.ignore()  # never change the selected option via mouse wheel

    def keyPressEvent(self, e):
        overlay = getattr(self.window(), "_combo_overlay", None)
        if overlay is not None and overlay.isVisible() and overlay._combo is self:
            row = overlay.list.currentRow()
            if e.key() in (Qt.Key_Up, Qt.Key_Down):
                delta = -1 if e.key() == Qt.Key_Up else 1
                overlay.list.setCurrentRow(
                    max(0, min(overlay.list.count() - 1, row + delta)))
                e.accept()
                return
            if e.key() in (Qt.Key_Return, Qt.Key_Enter) and row >= 0:
                overlay._pick(overlay.list.item(row))
                e.accept()
                return
            if e.key() == Qt.Key_Escape:
                overlay.close_popup()
                e.accept()
                return
        super().keyPressEvent(e)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        focused = _keyboard_focus_visible(self)
        fill = (THEME["surface2"] if not self.isEnabled()
                else THEME["button_hover"] if self._hover or focused
                else THEME["button"])
        p.setPen(QPen(QColor(THEME["border"]), 1))
        p.setBrush(QColor(fill))
        p.drawRoundedRect(r, UI_RADIUS, UI_RADIUS)

        p.setPen(Qt.NoPen)
        p.setBrush(QColor(THEME["nav_idle"]))
        cx, cy = self.width() - 16, self.height() / 2
        p.setPen(QPen(QColor(THEME["nav_idle"]), 1.5, Qt.SolidLine,
                      Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(cx - 3.5, cy - 1.5), QPointF(cx, cy + 2))
        p.drawLine(QPointF(cx, cy + 2), QPointF(cx + 3.5, cy - 1.5))

        fm = QFontMetrics(self.font())
        icon = self.itemIcon(self.currentIndex()) if self.currentIndex() >= 0 else QIcon()
        icon_w = 20 if not icon.isNull() else 0
        gap = 6 if icon_w else 0
        avail = max(10, self.width() - 30 - icon_w - gap)
        shown = fm.elidedText(
            self._fixed_text or self.currentText(), Qt.ElideRight, avail)
        tw = fm.horizontalAdvance(shown)
        total = icon_w + gap + tw
        x = max(8.0, min((self.width() - total) / 2, self.width() - 23 - total))
        if icon_w:
            icon.paint(p, int(x), int((self.height() - 20) / 2), 20, 20)
        p.setPen(QColor(THEME["btn_fg"] if self.isEnabled() else THEME["faint"]))
        p.drawText(QRectF(x + icon_w + gap, 0, tw, self.height()),
                   Qt.AlignCenter | Qt.AlignVCenter, shown)


class RingProgress(QWidget):
    SIZE = 84
    STROKE = 12

    def __init__(self):
        super().__init__()
        self.setObjectName("ringProgress")
        self._value = 0.0
        self._target = 0.0
        self._done = 0
        self._total = 0
        self._count_text = ""
        self._count_font_size = 12
        self._finishing = False
        self._finish_start = 0.0
        self._finish_started = 0.0
        self.setFixedSize(self.SIZE, self.SIZE)
        self._timer = QTimer(self)
        self._timer.setInterval(ANIMATION_INTERVAL_MS)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)

    def begin(self):
        self._value = 0.0
        self._target = 0.0
        self._done = 0
        self._total = 0
        self._count_text = ""
        self._count_font_size = 12
        self._finishing = False
        self._finish_start = 0.0
        self._finish_started = 0.0
        self._timer.stop()
        self.update()

    def set_progress(self, done, total, ratio=None):
        total = max(1, int(total))
        done = max(0, min(total, int(done)))
        self._done = done
        self._total = total
        self._count_text = f"{done}/{total}"
        target = done / total if ratio is None else float(ratio)
        target = max(0.0, min(1.0, target))
        if target >= 1.0 and done < total:
            target = 0.999
        self._target = max(self._target, target)
        if self._target > self._value and not self._timer.isActive():
            self._timer.start()
        self.update()

    def complete(self):
        self._target = 1.0
        self._finishing = True
        self._finish_start = self._value
        self._finish_started = time.monotonic()
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self):
        if self._finishing:
            elapsed = max(0.0, time.monotonic() - self._finish_started)
            phase = min(1.0, elapsed / 0.16)
            eased = 1.0 - (1.0 - phase) ** 3
            self._value = self._finish_start + (1.0 - self._finish_start) * eased
            if phase >= 1.0:
                self._value = 1.0
                self._finishing = False
                self._timer.stop()
            self.update()
            return
        remaining = self._target - self._value
        if remaining <= 0.0:
            self._value = self._target
            self._timer.stop()
            self.update()
            return
        self._value += remaining * 0.40
        if self._target - self._value <= 0.0002:
            self._value = self._target
        if abs(self._target - self._value) <= 1e-9:
            self._timer.stop()
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        inset = 3 + self.STROKE / 2
        rect = QRectF(self.rect()).adjusted(
            inset, inset, -inset, -inset)
        p.setPen(QPen(QColor(THEME["border"]), self.STROKE))
        p.drawArc(rect, 0, 360 * 16)
        if self._value > 0:
            p.setPen(QPen(QColor(THEME["accent"]), self.STROKE,
                          Qt.SolidLine, Qt.RoundCap))
            p.drawArc(rect, 90 * 16, -round(self._value * 360 * 16))
        inner = rect.adjusted(
            self.STROKE / 2, self.STROKE / 2,
            -self.STROKE / 2, -self.STROKE / 2,
        )
        if self._total <= 0:
            return
        text_rect = inner.adjusted(5, 2, -5, -2)
        font = QFont(self.font())
        font.setWeight(QFont.DemiBold)
        probe = f"{self._total}/{self._total}"
        fitted_size = 2
        for size in range(13, 1, -1):
            font.setPixelSize(size)
            fm = QFontMetrics(font)
            digit_width = max(fm.horizontalAdvance(str(digit)) for digit in range(10))
            slash_width = fm.horizontalAdvance("/")
            width = sum(
                slash_width if char == "/" else digit_width for char in probe
            )
            height = fm.height()
            if width <= text_rect.width() and height <= text_rect.height():
                fitted_size = size
                break
        self._count_font_size = min(self._count_font_size, fitted_size)
        font.setPixelSize(self._count_font_size)
        fm = QFontMetrics(font)
        digit_width = max(fm.horizontalAdvance(str(digit)) for digit in range(10))
        slash_width = fm.horizontalAdvance("/")
        widths = [
            slash_width if char == "/" else digit_width
            for char in self._count_text
        ]
        x = text_rect.center().x() - sum(widths) / 2
        p.setFont(font)
        p.setPen(QColor(THEME["fg"]))
        for char, width in zip(self._count_text, widths):
            p.drawText(
                QRectF(x, text_rect.top(), width, text_rect.height()),
                Qt.AlignCenter,
                char,
            )
            x += width


class ProgressPanel(RoundedPanel):
    cancel_requested = Signal()

    def __init__(self, parent):
        super().__init__("surface2", "border", parent=parent)
        self.setObjectName("progressPanel")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.ring = RingProgress()
        self.ring.begin()
        self.label = _label("正在修复")
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setFixedWidth(180)
        self.cancel_btn = QPushButton("取消任务")
        self.cancel_btn.setObjectName("progressCancel")
        self.cancel_btn.setFixedWidth(self.ring.width())
        self.cancel_btn.setFixedHeight(PREVIEW_CONTROL_HEIGHT)
        self.cancel_btn.setFocusPolicy(Qt.TabFocus)
        self.cancel_btn.clicked.connect(self.cancel_requested)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)
        lay.addWidget(self.ring, 0, Qt.AlignHCenter)
        lay.addWidget(self.label, 0, Qt.AlignHCenter)
        lay.addWidget(self.cancel_btn, 0, Qt.AlignHCenter)
        self.hide()

    def set_progress(self, done, total, ratio=None):
        self.ring.set_progress(done, total, ratio)

    def set_status(self, text):
        text = str(text)
        available = max(1, self.label.width())
        fm = QFontMetrics(self.label.font())
        if fm.horizontalAdvance(text) > available:
            if " · " in text:
                stage, suffix = text.rsplit(" · ", 1)
                tail = f" · {suffix}"
                room = max(24, available - fm.horizontalAdvance(tail))
                text = fm.elidedText(stage, Qt.ElideRight, room) + tail
            else:
                text = fm.elidedText(text, Qt.ElideRight, available)
        self.label.setText(text)

    def showEvent(self, event):
        super().showEvent(event)
        parent = self.parentWidget()
        theme = getattr(parent.window(), "_applied_theme", None) if parent else None
        if theme and getattr(self, "_vero_theme", None) != theme:
            self.setStyleSheet(qss())
            self._vero_theme = theme


class HoverTip(QLabel):
    """In-window tooltip; true rounded corners without native window frames."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("hoverTip")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setContentsMargins(10, 5, 10, 5)
        self.hide()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(THEME["surface2"]))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1),
                          UI_RADIUS, UI_RADIUS)
        super().paintEvent(e)

    def show_for(self, widget, text):
        self.setText(text)
        win = widget.window()
        theme = getattr(win, "_applied_theme", None)
        if theme and getattr(self, "_vero_theme", None) != theme:
            self.setStyleSheet(qss())
            self._vero_theme = theme
        self.adjustSize()
        pos = widget.mapTo(win, QPoint(0, widget.height() + 6))
        x = min(max(0, pos.x()), max(0, win.width() - self.width()))
        y = min(pos.y(), max(0, win.height() - self.height() - 4))
        self.move(x, y)
        self.raise_()
        self.show()


class TipButton(QPushButton):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._tip_text = ""

    def set_tip(self, text):
        self._tip_text = text

    def enterEvent(self, e):
        win = self.window()
        tip = getattr(win, "_hover_tip", None)
        if tip is None:
            tip = HoverTip(win)
            win._hover_tip = tip
        if self._tip_text:
            tip.show_for(self, self._tip_text)
        super().enterEvent(e)

    def leaveEvent(self, e):
        tip = getattr(self.window(), "_hover_tip", None)
        if tip is not None:
            tip.hide()
        super().leaveEvent(e)


class NavButton(QPushButton):
    """Segmented button painted directly so selected corners stay perfectly round."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._hover = False

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = min(float(UI_RADIUS), rect.height() / 2)
        focused = _keyboard_focus_visible(self)
        if self.isChecked():
            fill = QColor(THEME["segment_selected"])
            border = QColor(THEME["border"])
        elif (self._hover or focused) and self.isEnabled():
            fill = QColor(THEME["hover"])
            fill.setAlpha(120)
            border = Qt.transparent
        else:
            fill = Qt.transparent
            border = Qt.transparent
        if self.isDown() and self.isEnabled():
            fill = QColor(THEME["hover"])
            border = QColor(THEME["border"])
        p.setPen(QPen(border, 1))
        p.setBrush(fill)
        p.drawRoundedRect(rect, radius, radius)
        color = QColor(
            THEME["fg"] if self.isChecked() or self._hover or focused
            else THEME["nav_idle"])
        if not self.isEnabled():
            color = QColor(THEME["faint"])
        p.setPen(color)
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold if self.isChecked()
                       else QFont.Weight.Medium)
        p.setFont(font)
        p.drawText(self.rect(), Qt.AlignCenter, self.text())


class DropCard(QWidget):
    """Empty-state card drawn with a lightweight border."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = False

    def apply_theme(self):
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.parent()._pick()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        border = QColor(*THEME["shadow_rgb"])
        border.setAlpha(52 if self._hover else 28)
        p.setPen(QPen(border, 1))
        p.setBrush(QColor(THEME["surface"]))
        card_rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.drawRoundedRect(card_rect, PANEL_RADIUS, PANEL_RADIUS)
        if self._hover:
            tint = QColor(THEME["hover"])
            tint.setAlpha(42)
            p.setPen(Qt.NoPen)
            p.setBrush(tint)
            p.drawRoundedRect(card_rect.adjusted(1, 1, -1, -1),
                              PANEL_RADIUS - 1, PANEL_RADIUS - 1)
        p.setPen(Qt.NoPen)
        w, h = self.width(), self.height()
        block_h = 58
        top = (h - block_h) / 2
        p.setPen(QColor(THEME["fg"]))
        f = p.font()
        if MAC:
            f.setPixelSize(18)
        else:
            f.setPointSizeF(13.5)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.drawText(QRectF(0, top, w, 30), Qt.AlignCenter, "打开一张图片")
        p.setPen(QColor(THEME["faint"]))
        if MAC:
            f.setPixelSize(13)
        else:
            f.setPointSizeF(10)
        f.setWeight(QFont.Weight.Normal)
        p.setFont(f)
        p.drawText(QRectF(0, top + 32, w, 22), Qt.AlignCenter,
                   "拖放或点击选择 · JPG PNG WEBP TIFF")


class DropZone(QWidget):
    files_dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setMinimumHeight(240)
        self.setCursor(Qt.PointingHandCursor)
        self.card = DropCard(self)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        cw = min(410, self.width() - 80)
        ch = 172
        self.card.setGeometry((self.width() - cw) // 2,
                              (self.height() - ch) // 2, cw, ch)

    def apply_theme(self):
        self.card.apply_theme()
        self.card.update()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.files_dropped.emit(paths)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._pick()

    def _pick(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择图片", "",
            IMAGE_FILTER)
        if path:
            self.files_dropped.emit([path])

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), QColor(THEME["view_bg"]))


class ComparisonView(QWidget):
    edit_committed = Signal(object)
    original_restored = Signal(object)
    HANDLE_RADIUS = 14
    HANDLE_HIT_RADIUS = 18
    CROP_HANDLE_RADIUS = 8
    CROP_MIN_SIZE = 20

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self._orig = None
        self._result = None
        self._zoom = 1.0
        self._fit_zoom = 0.02
        self._pan = QPointF(0, 0)
        self._div = 0.5
        self._div_y = 0.5
        self._mode = None
        self._last = QPointF()
        self._editing = False
        self._crop = QRectF()
        self._custom_crop = QRectF()
        self._crop_ratio = None
        self._crop_action = None
        self._crop_start = QPointF()
        self._crop_rect_start = QRectF()
        self._crop_blur = None
        self._edit_backup = None
        self._restore_state = None
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)
        self.setMinimumSize(240, 240)

    def set_original(self, pix):
        self._editing = False
        self._crop_blur = None
        self._restore_state = None
        self._orig = pix
        self._result = None
        self._div = 0.5
        self._div_y = 0.5
        self.update()

    def set_result(self, pix):
        self._result = pix
        if (self._restore_state is not None
                and self._restore_state[0].size() == self._orig.size()):
            self._restore_state = (self._restore_state[0], pix)
        self.update()

    def fit(self):
        if not self._orig:
            return
        self._fit_zoom = max(0.02, min((self.width() - 48) / self._orig.width(),
                                       (self.height() - 48) / self._orig.height()))
        self._zoom = self._fit_zoom
        self._center()
        self.update()

    def reset_view(self):
        self._div = 0.5
        self._div_y = 0.5
        self.fit()

    def clear_image(self):
        self._editing = False
        self._crop_blur = None
        self._edit_backup = None
        self._restore_state = None
        self._orig = None
        self._result = None
        self._zoom = 1.0
        self._fit_zoom = 0.02
        self._div = 0.5
        self._div_y = 0.5
        self._pan = QPointF(0, 0)
        self.update()

    def enter_edit(self):
        if self._editing or self._orig is None:
            return False
        self._edit_backup = (
            self._orig, self._result, self._zoom, QPointF(self._pan),
            self._div, self._div_y,
        )
        self._editing = True
        self._crop_ratio = None
        self._crop = QRectF(self._orig.rect())
        self._custom_crop = QRectF(self._crop)
        self._crop_action = None
        self.fit()
        self._refresh_crop_blur()
        self.setCursor(Qt.ArrowCursor)
        self.update()
        return True

    def cancel_edit(self):
        if not self._editing:
            return
        (self._orig, self._result, self._zoom, self._pan,
         self._div, self._div_y) = self._edit_backup
        self._editing = False
        self._crop_blur = None
        self._edit_backup = None
        self._crop_action = None
        self.setCursor(Qt.OpenHandCursor)
        self.update()

    def confirm_edit(self):
        if not self._editing:
            return
        crop = self._crop.toAlignedRect().intersected(self._orig.rect())
        if crop.width() < 1 or crop.height() < 1:
            return
        if self._restore_state is None:
            self._restore_state = self._edit_backup[:2]
        old_w = max(1, self._orig.width())
        old_h = max(1, self._orig.height())
        if self._result is not None:
            sx = self._result.width() / old_w
            sy = self._result.height() / old_h
            result_crop = QRect(
                round(crop.x() * sx), round(crop.y() * sy),
                max(1, round(crop.width() * sx)),
                max(1, round(crop.height() * sy)),
            ).intersected(self._result.rect())
        else:
            result_crop = None
        self._orig = self._orig.copy(crop)
        if result_crop is not None:
            self._result = self._result.copy(result_crop)
        self._editing = False
        self._crop_blur = None
        self._edit_backup = None
        self._crop_action = None
        self._crop_ratio = None
        self.setCursor(Qt.OpenHandCursor)
        self.fit()
        self.edit_committed.emit(_pixmap_to_pil(self._orig))

    def has_restore_state(self):
        return self._restore_state is not None

    def restore_original(self):
        if self._restore_state is None:
            return False
        self._orig, self._result = self._restore_state
        self._restore_state = None
        self._editing = False
        self._crop_blur = None
        self._edit_backup = None
        self._crop_action = None
        self._crop_ratio = None
        self.setCursor(Qt.OpenHandCursor)
        self.fit()
        self.original_restored.emit(_pixmap_to_pil(self._orig))
        return True

    def set_crop_aspect(self, ratio):
        if not self._editing:
            return
        self._crop_ratio = ratio
        if ratio:
            self._fit_crop_ratio(ratio)
        else:
            self._crop = QRectF(self._custom_crop)
        self.update()

    def rotate_edit(self):
        if not self._editing:
            return
        transform = QTransform().rotate(90)
        self._orig = self._orig.transformed(transform, Qt.SmoothTransformation)
        if self._result is not None:
            self._result = self._result.transformed(
                transform, Qt.SmoothTransformation)
        self._crop = QRectF(self._orig.rect())
        self._custom_crop = QRectF(self._crop)
        if self._crop_ratio:
            self._fit_crop_ratio(self._crop_ratio)
        self.fit()
        self._refresh_crop_blur()
        self.update()

    def mirror_edit(self):
        if not self._editing:
            return
        transform = QTransform().scale(-1, 1)
        self._orig = self._orig.transformed(transform)
        if self._result is not None:
            self._result = self._result.transformed(transform)
        self._refresh_crop_blur()
        self.update()

    def _fit_crop_ratio(self, ratio):
        iw, ih = self._orig.width(), self._orig.height()
        center = self._crop.center()
        width = min(iw, ih * ratio)
        height = width / ratio
        x = min(max(0.0, center.x() - width / 2), iw - width)
        y = min(max(0.0, center.y() - height / 2), ih - height)
        self._crop = QRectF(x, y, width, height)

    def _crop_widget_rect(self):
        return QRectF(
            self._pan.x() + self._crop.x() * self._zoom,
            self._pan.y() + self._crop.y() * self._zoom,
            self._crop.width() * self._zoom,
            self._crop.height() * self._zoom,
        )

    def _crop_handles(self):
        rect = self._crop_widget_rect()
        handles = {
            "nw": rect.topLeft(), "ne": rect.topRight(),
            "se": rect.bottomRight(), "sw": rect.bottomLeft(),
        }
        if self._crop_ratio is None:
            handles.update({
                "n": QPointF(rect.center().x(), rect.top()),
                "e": QPointF(rect.right(), rect.center().y()),
                "s": QPointF(rect.center().x(), rect.bottom()),
                "w": QPointF(rect.left(), rect.center().y()),
            })
        return handles

    @staticmethod
    def _crop_cursor(action):
        return {
            "nw": Qt.SizeFDiagCursor, "se": Qt.SizeFDiagCursor,
            "ne": Qt.SizeBDiagCursor, "sw": Qt.SizeBDiagCursor,
            "n": Qt.SizeVerCursor, "s": Qt.SizeVerCursor,
            "e": Qt.SizeHorCursor, "w": Qt.SizeHorCursor,
        }.get(action, Qt.ArrowCursor)

    def _hit_crop(self, pos):
        for name, point in self._crop_handles().items():
            if (pos.x() - point.x()) ** 2 + (pos.y() - point.y()) ** 2 <= (
                    self.CROP_HANDLE_RADIUS + 1) ** 2:
                return name
        return "move" if self._crop_widget_rect().contains(pos) else None

    def _image_pos(self, pos):
        return QPointF(
            (pos.x() - self._pan.x()) / self._zoom,
            (pos.y() - self._pan.y()) / self._zoom,
        )

    def _resize_crop(self, mode, pos):
        image_rect = QRectF(self._orig.rect())
        start = self._crop_rect_start
        if mode == "move":
            dx = pos.x() - self._crop_start.x()
            dy = pos.y() - self._crop_start.y()
            x = min(max(0.0, start.x() + dx), image_rect.width() - start.width())
            y = min(max(0.0, start.y() + dy), image_rect.height() - start.height())
            self._crop = QRectF(x, y, start.width(), start.height())
            if self._crop_ratio is None:
                self._custom_crop = QRectF(self._crop)
            return
        if self._crop_ratio:
            self._resize_ratio_crop(mode, pos)
            return
        x1, y1, x2, y2 = start.left(), start.top(), start.right(), start.bottom()
        min_size = self.CROP_MIN_SIZE
        if "w" in mode:
            x1 = min(max(0.0, pos.x()), x2 - min_size)
        if "e" in mode:
            x2 = max(min(image_rect.width(), pos.x()), x1 + min_size)
        if "n" in mode:
            y1 = min(max(0.0, pos.y()), y2 - min_size)
        if "s" in mode:
            y2 = max(min(image_rect.height(), pos.y()), y1 + min_size)
        self._crop = QRectF(QPointF(x1, y1), QPointF(x2, y2)).normalized()
        self._custom_crop = QRectF(self._crop)

    def _resize_ratio_crop(self, mode, pos):
        if mode not in ("nw", "ne", "sw", "se"):
            return
        start = self._crop_rect_start
        anchor = {
            "nw": start.bottomRight(), "ne": start.bottomLeft(),
            "sw": start.topRight(), "se": start.topLeft(),
        }[mode]
        left = "w" in mode
        top = "n" in mode
        max_w = anchor.x() if left else self._orig.width() - anchor.x()
        max_h = anchor.y() if top else self._orig.height() - anchor.y()
        width = max(abs(pos.x() - anchor.x()), self.CROP_MIN_SIZE)
        height = max(abs(pos.y() - anchor.y()), self.CROP_MIN_SIZE)
        ratio = self._crop_ratio
        if width / ratio < height:
            width = height * ratio
        else:
            height = width / ratio
        width = min(width, max_w, max_h * ratio)
        height = width / ratio
        x = anchor.x() - width if left else anchor.x()
        y = anchor.y() - height if top else anchor.y()
        self._crop = QRectF(x, y, width, height)

    def _refresh_crop_blur(self):
        if not self._editing:
            return
        source = self._result or self._orig
        width = max(1, round(self._orig.width() * self._zoom))
        height = max(1, round(self._orig.height() * self._zoom))
        shown = source.scaled(
            width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self._crop_blur = _blur_pixmap(shown, 3.5)

    def _center(self):
        w = self._orig.width() * self._zoom
        h = self._orig.height() * self._zoom
        self._pan = QPointF((self.width() - w) / 2, (self.height() - h) / 2)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(THEME["view_bg"]))
        if not self._orig:
            p.setPen(QColor(THEME["faint"]))
            p.drawText(self.rect(), Qt.AlignCenter, "导入图片后在此预览")
            return
        target = QRectF(self._pan.x(), self._pan.y(),
                        self._orig.width() * self._zoom, self._orig.height() * self._zoom)
        if self._editing:
            self._paint_edit(p, target)
            return
        if self._result:
            div_x = self._pan.x() + self._orig.width() * self._div * self._zoom
            p.save()
            p.setClipRect(QRectF(div_x, target.top(), target.right() - div_x, target.height()))
            p.drawPixmap(target, self._result, QRectF(self._result.rect()))
            p.restore()
            p.save()
            p.setClipRect(QRectF(self._pan.x(), self._pan.y(),
                                 div_x - self._pan.x(), target.height()))
            p.drawPixmap(target, self._orig, QRectF(self._orig.rect()))
            p.restore()
            line_shadow = QColor(THEME["view_bg"])
            line_shadow.setAlpha(55)
            p.setPen(QPen(line_shadow, 2))
            p.drawLine(QPointF(div_x + 0.5, target.top()),
                       QPointF(div_x + 0.5, target.bottom()))
            p.setPen(QPen(QColor(THEME["div"]), 1))
            p.drawLine(QPointF(div_x, target.top()), QPointF(div_x, target.bottom()))
            handle_y = target.top() + target.height() * self._div_y
            p.setPen(QPen(QColor(THEME["border"]), 1))
            surface = QColor(THEME["surface"])
            p.setBrush(surface)
            p.drawEllipse(QPointF(div_x, handle_y),
                          self.HANDLE_RADIUS, self.HANDLE_RADIUS)
            arrows = QPainterPath()
            arrows.moveTo(div_x - 7, handle_y)
            arrows.lineTo(div_x - 3.5, handle_y - 2.5)
            arrows.moveTo(div_x - 7, handle_y)
            arrows.lineTo(div_x - 3.5, handle_y + 2.5)
            arrows.moveTo(div_x + 7, handle_y)
            arrows.lineTo(div_x + 3.5, handle_y - 2.5)
            arrows.moveTo(div_x + 7, handle_y)
            arrows.lineTo(div_x + 3.5, handle_y + 2.5)
            p.setPen(QPen(QColor(THEME["div"]), 1.25, Qt.SolidLine, Qt.RoundCap,
                          Qt.RoundJoin))
            p.drawPath(arrows)
        else:
            p.drawPixmap(target, self._orig, QRectF(self._orig.rect()))

    def _paint_edit(self, p, target):
        if self._crop_blur is not None:
            p.drawPixmap(target, self._crop_blur, QRectF(self._crop_blur.rect()))
        else:
            p.drawPixmap(target, self._orig, QRectF(self._orig.rect()))
        p.fillRect(target, QColor(0, 0, 0, 58))
        source = self._result or self._orig
        crop = self._crop_widget_rect()
        p.save()
        p.setClipRect(crop)
        p.drawPixmap(target, source, QRectF(source.rect()))
        p.restore()
        shadow = QColor(0, 0, 0, 105)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(shadow, 4))
        p.drawRect(crop.adjusted(-1, -1, 1, 1))
        p.setPen(QPen(QColor(THEME["div"]), 1.5))
        p.drawRect(crop)
        p.setPen(QPen(shadow, 1))
        p.setBrush(QColor(THEME["div"]))
        for point in self._crop_handles().values():
            p.drawEllipse(point, self.CROP_HANDLE_RADIUS / 2,
                          self.CROP_HANDLE_RADIUS / 2)

    def mousePressEvent(self, e):
        if not self._orig or e.button() != Qt.LeftButton:
            return
        if self._editing:
            action = self._hit_crop(e.position())
            if action:
                self._crop_action = action
                self._crop_start = self._image_pos(e.position())
                self._crop_rect_start = QRectF(self._crop)
                self.setCursor(
                    Qt.SizeAllCursor if action == "move"
                    else self._crop_cursor(action))
            return
        div_x = self._pan.x() + self._orig.width() * self._div * self._zoom
        handle_y = self._pan.y() + self._orig.height() * self._div_y * self._zoom
        on_handle = ((e.position().x() - div_x) ** 2
                     + (e.position().y() - handle_y) ** 2
                     ) <= self.HANDLE_HIT_RADIUS ** 2
        if self._result and on_handle:
            self._mode = "div"
            self._div_y = min(1.0, max(0.0, (
                e.position().y() - self._pan.y()) / (
                self._orig.height() * self._zoom)))
            self.setCursor(Qt.SizeHorCursor)
        else:
            self._mode = "pan"
            self._last = e.position()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._editing:
            if self._crop_action:
                self._resize_crop(self._crop_action, self._image_pos(e.position()))
                self.update()
            else:
                action = self._hit_crop(e.position())
                self.setCursor(
                    Qt.ArrowCursor if action is None
                    else Qt.SizeAllCursor if action == "move"
                    else self._crop_cursor(action))
            return
        if self._mode == "div" and self._result:
            x = (e.position().x() - self._pan.x()) / (self._orig.width() * self._zoom)
            self._div = min(1.0, max(0.0, x))
            self._div_y = min(1.0, max(0.0, (
                e.position().y() - self._pan.y()) / (
                self._orig.height() * self._zoom)))
            self.update()
        elif self._mode == "pan":
            self._pan += e.position() - self._last
            self._last = e.position()
            self.update()
        elif self._result:
            div_x = self._pan.x() + self._orig.width() * self._div * self._zoom
            handle_y = self._pan.y() + self._orig.height() * self._div_y * self._zoom
            on_handle = ((e.position().x() - div_x) ** 2
                         + (e.position().y() - handle_y) ** 2
                         ) <= self.HANDLE_HIT_RADIUS ** 2
            self.setCursor(Qt.SizeHorCursor if on_handle else Qt.OpenHandCursor)

    def mouseReleaseEvent(self, e):
        if self._editing:
            self._crop_action = None
            self.setCursor(Qt.ArrowCursor)
            return
        self._mode = None
        self.setCursor(Qt.OpenHandCursor)

    def wheelEvent(self, e):
        if not self._orig or self._editing:
            return
        if MAC:
            dy = e.pixelDelta().y() or e.angleDelta().y()
            if not dy:
                return
            new_zoom = max(self._fit_zoom, min(16.0, self._zoom * 1.25 ** (max(-240, min(240, dy)) / 120)))
        elif e.angleDelta().y() <= 0:
            new_zoom = max(self._fit_zoom, self._zoom * 0.8)
            if new_zoom >= self._zoom:
                return
        else:
            new_zoom = min(16.0, self._zoom * 1.25)
        pos = e.position()
        img_x = (pos.x() - self._pan.x()) / self._zoom
        img_y = (pos.y() - self._pan.y()) / self._zoom
        self._zoom = new_zoom
        self._pan = QPointF(pos.x() - img_x * new_zoom, pos.y() - img_y * new_zoom)
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._orig is not None:
            self._fit_zoom = max(0.02, min((self.width() - 48) / self._orig.width(),
                                           (self.height() - 48) / self._orig.height()))
            self._zoom = max(self._zoom, self._fit_zoom)
            self._center()
            if self._editing:
                self._refresh_crop_blur()
            self.update()

    def dragEnterEvent(self, e):
        self.window().dragEnterEvent(e)

    def dropEvent(self, e):
        self.window().dropEvent(e)


class ParticleSlider(QSlider):
    """Four-stop slider with particles, tick dots and a fading level tag."""

    PERCENTS = [0, 30, 70, 100]
    TITLES = ["原图", "普通", "推荐", "Ultra"]
    SPEED_SCALE = [1.0, 1.0, 1.8, 2.8]
    PARTICLE_COUNTS = [30, 60, 90, 120]

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setMinimumHeight(40)
        self.setRange(0, 3)
        self.setSingleStep(1)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        rng = random.Random(7)
        self._hover = False
        self._dragging = False
        self._scale = 1.0
        self._pos = 0.0
        self._hover_dot = None
        self._dot_scale = 1.0
        self._particles = [
            [rng.random(), rng.uniform(-1, 1), rng.uniform(0.10, 0.50),
             rng.uniform(0.55, 1.35), rng.uniform(0, 2 * math.pi)]
            for _ in range(120)
        ]
        self._timer = QTimer(self)
        self._timer.setInterval(ANIMATION_INTERVAL_MS)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def percent(self):
        return self.PERCENTS[self.value()]

    def title(self):
        return self.TITLES[self.value()]

    def particle_count(self):
        return self.PARTICLE_COUNTS[self.value()]

    def _tick(self):
        particle_motion = True
        frame_scale = ANIMATION_INTERVAL_MS / 16.0
        speed_scale = self.SPEED_SCALE[self.value()]
        for p in self._particles[:self.particle_count()]:
            p[0] += p[2] * 0.005 * speed_scale * frame_scale
            if p[0] > 1.0:
                p[0] -= 1.0
            p[4] += 0.11 * frame_scale
        before = (self._scale, self._dot_scale, self._pos)
        target = 1.15 if (self._hover or self._dragging) else 1.0
        self._scale += (target - self._scale) * 0.06 * frame_scale
        if abs(target - self._scale) < 0.002:
            self._scale = target
        target_dot = 1.35 if self._hover_dot is not None else 1.0
        self._dot_scale += (target_dot - self._dot_scale) * 0.15 * frame_scale
        if abs(target_dot - self._dot_scale) < 0.002:
            self._dot_scale = target_dot
        target_pos = self.value() / max(1, self.maximum())
        self._pos += (target_pos - self._pos) * (
            0.2 if self._dragging else 0.12) * frame_scale
        if abs(target_pos - self._pos) < 0.002:
            self._pos = target_pos
        if particle_motion or before != (self._scale, self._dot_scale, self._pos):
            self.update()

    def enterEvent(self, e):
        self._hover = True
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self._hover_dot = None
        super().leaveEvent(e)

    def _station_at(self, x):
        best, best_d = None, 1e9
        for i in range(self.maximum() + 1):
            dx = abs(x - (12 + (i / self.maximum()) * (self.width() - 24)))
            if dx < best_d:
                best, best_d = i, dx
        return best if best_d <= 12 else None

    def _value_from_pos(self, x):
        left = 12
        right = self.width() - 12
        frac = (x - left) / max(1, right - left)
        frac = max(0.0, min(1.0, frac))
        span = self.maximum() - self.minimum()
        return round(self.minimum() + frac * span)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._dragging = True
            self.setValue(self._value_from_pos(e.position().x()))
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self.setValue(self._value_from_pos(e.position().x()))
            e.accept()
            return
        self._hover_dot = self._station_at(int(e.position().x()))
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._dragging = False
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        w, h = self.width(), self.height()
        track_h = 24
        ty = (h - track_h) / 2
        radius = track_h / 2
        track = QRectF(0.5, ty + 0.5, w - 1, track_h - 1)
        span = max(1, self.maximum())
        fill_w = 0 if self._pos <= 0 else min(w, 12 + self._pos * (w - 24) + 13)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(THEME["border"]), 1))
        p.setBrush(QColor(THEME["surface2"]))
        p.drawRoundedRect(track, radius, radius)

        if fill_w > 1:
            fill = QRectF(track.left(), ty, fill_w, track_h)
            grad = QLinearGradient(fill.left(), 0, fill.right(), 0)
            c1 = QColor(THEME["accent"])
            c1.setAlpha(55)
            c2 = QColor(THEME["accent"])
            c2.setAlpha(14)
            grad.setColorAt(0, c1)
            grad.setColorAt(1, c2)
            track_clip = QPainterPath()
            track_clip.addRoundedRect(track, radius, radius)
            fill_clip = QPainterPath()
            fill_clip.addRoundedRect(fill, radius, radius)
            clip = fill_clip.intersected(track_clip)
            p.save()
            p.setClipPath(clip)
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawRoundedRect(fill, radius, radius)
            for px, py, _spd, size, phase in self._particles[:self.particle_count()]:
                if px > self._pos + 0.002:
                    continue
                x = track.left() + px * track.width()
                y = ty + track_h / 2 + py * (track_h / 2 - 5)
                alpha = int(18 + 72 * (0.5 + 0.5 * math.sin(phase)))
                glow = QColor(THEME["accent"])
                glow.setAlpha(int(alpha * 0.12))
                p.setBrush(glow)
                p.drawEllipse(QPointF(x, y), size * 1.4, size * 1.4)
                c = QColor(THEME["accent"])
                c.setAlpha(min(255, alpha + 22))
                p.setBrush(c)
                p.drawEllipse(QPointF(x, y), size, size)
            p.restore()

        handle_r = 9 * self._scale

        def px_at(f):
            return 12 + f * (w - 24)

        p.setPen(Qt.NoPen)
        for i in range(int(span) + 1):
            dot = QColor(THEME["dot"])
            dot.setAlpha(230)
            p.setBrush(dot)
            radius = 2.2 * (self._dot_scale if i == self._hover_dot else 1.0)
            p.drawEllipse(QPointF(px_at(i / span), ty + track_h / 2), radius, radius)

        hx = px_at(self._pos)
        if self._scale > 1.001:
            glow = QColor(THEME["accent"])
            glow.setAlpha(int(70 * (self._scale - 1) / 0.15))
            track_path = QPainterPath()
            track_path.addRoundedRect(track, UI_RADIUS, UI_RADIUS)
            p.save()
            p.setClipPath(track_path)
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(QPointF(hx, h / 2), handle_r + 4, handle_r + 4)
            p.restore()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(THEME["accent"]))
        p.drawEllipse(QPointF(hx, h / 2), handle_r, handle_r)
        if _keyboard_focus_visible(self):
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(THEME["accent"]), 1.5))
            p.drawRoundedRect(
                QRectF(self.rect()).adjusted(1, 1, -1, -1),
                UI_RADIUS, UI_RADIUS)


class RepairPanel(QWidget):
    start_requested = Signal()

    def __init__(self):
        super().__init__()
        self.scene = ThemedCombo()
        for text in ["通用 / 照片", "动漫 / 插画", "老照片", "人脸修复 / 人像",
                     "截图 / 文字",
                     "去噪 / 降噪", "压缩伪影 / JPEG", "实拍照片 / 高噪点"]:
            self.scene.addItem(text)
        self.scene.currentIndexChanged.connect(self._scene_changed)

        self.model = ThemedCombo()
        self.model.setIconSize(QSize(20, 20))
        self.scale = ThemedCombo()
        self.fmt = ThemedCombo()
        self.fmt.addItems(["PNG", "JPG", "WEBP", "TIFF"])
        if MAC:
            self.fmt.addItem("HEIC")
        self.fmt.setCurrentIndex(0)

        self.strength = ParticleSlider()
        self.strength.setValue(1)
        self.strength_tag = QLabel("普通")
        self.strength_tag.setObjectName("strengthTag")
        self.strength_val = _label("30%")
        self.strength_val.setFixedWidth(36)
        self.strength_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.strength.valueChanged.connect(self._strength_changed)
        self._source_size = None
        self.src_res = _label("", "hint")
        self.dst_res = _label("", "hint")
        self.arrow = _label("→", "hint")
        self.src_res.setAlignment(Qt.AlignCenter)
        self.dst_res.setAlignment(Qt.AlignCenter)
        for lbl in (self.src_res, self.dst_res, self.arrow):
            lbl.setVisible(False)

        self._out_dir = None
        self.browse = TipButton("选择…")
        self.browse.setObjectName("saveBtn")
        self.browse.set_tip("默认保存到原图所在目录")
        self.browse.clicked.connect(self._browse_out)

        self.mem_box = RoundedPanel("surface2", "border")
        self.mem_box.setObjectName("memBox")
        mrow = QHBoxLayout(self.mem_box)
        mrow.setContentsMargins(12, 4, 4, 4)
        mrow.setSpacing(6)
        self.mem_on_btn = NavButton("开启")
        self.mem_off_btn = NavButton("关闭")
        for b in (self.mem_on_btn, self.mem_off_btn):
            b.setObjectName("nav")
            b.setFixedSize(60, 32)
            b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        _bind_segment_group((self.mem_on_btn, self.mem_off_btn))
        self.mem_off_btn.setChecked(True)
        mrow.addWidget(_label("显存优化"))
        mrow.addStretch(1)
        mrow.addWidget(self.mem_on_btn)
        mrow.addWidget(self.mem_off_btn)

        self.perf = ThemedCombo()
        self.perf.addItems(["最强", "稳定", "低显存"])
        self.perf.setCurrentIndex(0)

        self.start = QPushButton("开始修复")
        self.start.setObjectName("primary")
        self.start.clicked.connect(self.start_requested)

        strength_head = QHBoxLayout()
        strength_head.addWidget(_label("修复强度", "fieldLabel"))
        strength_head.addStretch(1)
        strength_head.addWidget(self.strength_tag)
        strength_head.addSpacing(46)
        strength_row = QHBoxLayout()
        strength_row.setSpacing(2)
        strength_row.addWidget(self.strength)
        strength_row.addWidget(self.strength_val)
        strength_box = QVBoxLayout()
        strength_box.setSpacing(6)
        strength_box.addLayout(strength_head)
        strength_box.addLayout(strength_row)
        content = QWidget()
        content.setObjectName("repairCard")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(14)
        cl.addLayout(_field("修复场景", self.scene))
        cl.addLayout(_field("选择 AI 模型", self.model))
        cl.addWidget(_section_divider())
        cl.addLayout(strength_box)
        scale_fmt_row = QHBoxLayout()
        scale_fmt_row.setSpacing(10)
        scale_fmt_row.addLayout(_field("放大倍率", self.scale), 1)
        scale_fmt_row.addLayout(_field("输出格式", self.fmt), 1)
        cl.addLayout(scale_fmt_row)
        res_row = QHBoxLayout()
        res_row.setSpacing(10)
        res_row.addWidget(self.src_res, 1)
        res_row.addWidget(self.arrow)
        res_row.addWidget(self.dst_res, 1)
        cl.addLayout(res_row)
        cl.addWidget(_section_divider())
        perf_save_row = QHBoxLayout()
        perf_save_row.setSpacing(10)
        perf_save_row.addLayout(_field("性能模式", self.perf), 1)
        perf_save_row.addLayout(_field("保存位置", self.browse), 1)
        cl.addLayout(perf_save_row)
        cl.addWidget(self.mem_box)
        cl.addStretch(1)
        cl.addWidget(_section_divider())
        cl.addSpacing(2)
        cl.addWidget(self.start)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(content, 1)

        self.start.setEnabled(False)
        self.start.setFixedHeight(46)
        self.model.currentIndexChanged.connect(self._model_changed)
        self._rebuild_model_combo()
        self.scale.currentIndexChanged.connect(self._update_res)

    def _browse_out(self):
        d = QFileDialog.getExistingDirectory(self, "选择保存目录")
        if d:
            self._out_dir = d
            self.browse.set_tip(d)

    def _strength_changed(self, _v):
        self.strength_val.setText(f"{self.strength.percent()}%")
        self.strength_tag.setText(self.strength.title())

    def set_source_size(self, w, h):
        self._source_size = (w, h)
        for lbl in (self.src_res, self.dst_res, self.arrow):
            lbl.setVisible(True)
        self._update_res()

    def clear_source(self):
        self._source_size = None
        for lbl in (self.src_res, self.dst_res, self.arrow):
            lbl.setVisible(False)

    def _update_res(self):
        if not self._source_size:
            return
        w, h = self._source_size
        s = self.scale.currentData() or 1
        self.src_res.setText(f"{w}×{h}")
        self.dst_res.setText(f"{w * s}×{h * s}")

    def _scene_changed(self):
        scene = self.scene.currentText()
        model_id = {
            "动漫 / 插画": "realesrgan-anime",
            "人脸修复 / 人像": "gfpgan",
            "截图 / 文字": "realesrgan-x2plus",
            "去噪 / 降噪": "drunet-color",
            "压缩伪影 / JPEG": "drunet-jpeg",
            "实拍照片 / 高噪点": "scunet-real",
        }.get(scene, "realesrgan-x4plus")
        idx = self.model.findData(model_id)
        if idx >= 0:
            self.model.setCurrentIndex(idx)

    def _rebuild_model_combo(self):
        self.model.blockSignals(True)
        self.model.clear()
        for m in models.CATALOG:
            ready = models.is_ready(m)
            if MAC and not ready:
                continue
            label = m["name"] if ready else f"{m['name']} · 未下载"
            self.model.addItem(QIcon(str(models.icon_path(m))), label, m["id"])
            item = self.model.model().item(self.model.count() - 1)
            if not ready:
                item.setEnabled(False)
        self.model.blockSignals(False)
        self._model_changed()

    def _model_changed(self):
        model_id = self.model.currentData()
        m = models.by_id(model_id)
        if not m:
            return
        self.scale.blockSignals(True)
        self.scale.clear()
        for s in range(1, 5):
            self.scale.addItem(f"{s}x", s)
        idx = self.scale.findData(2)
        if idx >= 0:
            self.scale.setCurrentIndex(idx)
        self.scale.blockSignals(False)
        self._update_res()
        tunable = not m.get("face") and not m.get("fixed")
        self.perf.setEnabled(tunable)
        self.mem_box.setEnabled(tunable)

    def options(self) -> dict:
        perf = self.perf.currentText()
        tile = {"最强": 128, "稳定": 96, "低显存": 64}.get(perf, 128)
        return {
            "model_id": self.model.currentData(),
            "scale": self.scale.currentData(),
            "strength": self.strength.percent() / 100.0,
            "fmt": ["png", "jpg", "webp", "tiff", "heic"][self.fmt.currentIndex()],
            "out_dir": self._out_dir,
            "tile": tile,
            "margin": 16,
        }

    def mem_on(self):
        return self.mem_on_btn.isChecked()


class SettingsPanel(QWidget):
    theme_requested = Signal(str)
    gpu_requested = Signal(bool)

    def __init__(self, hw):
        super().__init__()

        self.theme_light = NavButton("浅色")
        self.theme_dark = NavButton("深色")
        for b in (self.theme_light, self.theme_dark):
            b.setObjectName("nav")
            b.setFixedHeight(36)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        _bind_segment_group((self.theme_light, self.theme_dark))
        self.theme_light.setChecked(True)
        self.theme_light.clicked.connect(lambda: self.theme_requested.emit("light"))
        self.theme_dark.clicked.connect(lambda: self.theme_requested.emit("dark"))
        theme_bar = RoundedPanel("surface2", "border")
        theme_bar.setObjectName("themeBar")
        tl = QHBoxLayout(theme_bar)
        tl.setContentsMargins(3, 3, 3, 3)
        tl.setSpacing(2)
        tl.addWidget(self.theme_light, 1)
        tl.addWidget(self.theme_dark, 1)
        QTimer.singleShot(0, self._normalize_theme_buttons)
        appear = QGroupBox("外观")
        alay = QVBoxLayout(appear)
        alay.setContentsMargins(0, 6, 0, 0)
        alay.addWidget(theme_bar)

        self.gpu_on = NavButton("开启")
        self.gpu_off = NavButton("关闭")
        for button in (self.gpu_on, self.gpu_off):
            button.setObjectName("nav")
            button.setFixedHeight(36)
            button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        _bind_segment_group((self.gpu_on, self.gpu_off))
        self.gpu_on.setChecked(True)
        self.gpu_on.clicked.connect(lambda: self.gpu_requested.emit(True))
        self.gpu_off.clicked.connect(lambda: self.gpu_requested.emit(False))
        self.gpu_bar = RoundedPanel("surface2", "border")
        self.gpu_bar.setObjectName("gpuBar")
        gl = QHBoxLayout(self.gpu_bar)
        gl.setContentsMargins(3, 3, 3, 3)
        gl.setSpacing(2)
        gl.addWidget(self.gpu_on, 1)
        gl.addWidget(self.gpu_off, 1)
        gpu = QWidget()
        gpu_layout = QVBoxLayout(gpu)
        gpu_layout.setContentsMargins(0, 0, 0, 0)
        gpu_layout.setSpacing(8)
        gpu_layout.addLayout(_field("GPU 加速", self.gpu_bar))

        cpu = hw["cpu"]
        cpu_text = cpu["name"]
        if cpu.get("cores"):
            cpu_text += f"\n{cpu['cores']} 核 / {cpu.get('threads', '?')} 线程"
        gpu_blocks = []
        for g in hw["gpus"]:
            block = g["name"]
            if g.get("vram_gb"):
                block += f"\n{g['vram_gb']} GB"
            if g.get("driver"):
                block += f"\n驱动 {g['driver']}"
            gpu_blocks.append(block)
        gpu_text = "\n\n".join(gpu_blocks) or "未检测到独立显卡"
        backend_text = ACCELERATOR + " / CPU" if hw["dml_available"] else "CPU"
        hardware = QGroupBox("硬件信息")
        hardware.setObjectName("hwGroup")
        hl = QVBoxLayout(hardware)
        hl.setContentsMargins(0, 6, 0, 0)
        info_box = RoundedPanel("surface2", "border")
        info_box.setObjectName("hwBox")
        grid = QGridLayout(info_box)
        grid.setContentsMargins(12, 10, 12, 10)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        grid.setColumnMinimumWidth(0, 64)
        for i, (key, value) in enumerate(
                [("CPU", cpu_text), ("GPU", gpu_text), ("推理后端", backend_text),
                 ("版本信息", f"VERO {__import__('app').__version__}"),
                 ("开发者", "吟年")]):
            k = _label(key, "hwKey")
            k.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            v = _label(value)
            v.setWordWrap(True)
            v.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            v.setMinimumWidth(0)
            v.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            grid.addWidget(k, i, 0)
            grid.addWidget(v, i, 1)
        grid.setColumnStretch(1, 1)
        hl.addWidget(info_box)

        cache = QWidget()
        cl = QVBoxLayout(cache)
        cl.setContentsMargins(0, 10, 0, 0)
        self.cache_label = _label("当前缓存：正在扫描…", "info")
        self.cache_label.setAlignment(Qt.AlignCenter)
        self.cache_label.setFixedHeight(38)
        self.clear_btn = QPushButton("清空日志与缓存")
        self.clear_btn.clicked.connect(self._clear_cache)
        cl.addWidget(self.cache_label)
        cl.addSpacing(6)
        cl.addWidget(self.clear_btn)
        self._cache_worker = None
        self._cache_refresh_pending = False
        self._cache_protector = None

        content = QWidget()
        content.setObjectName("settingsCard")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(6)
        cl.addWidget(appear)
        cl.addWidget(_section_divider())
        cl.addWidget(gpu)
        cl.addWidget(_section_divider())
        cl.addWidget(hardware)
        cl.addWidget(_section_divider())
        cl.addWidget(cache)
        cl.addStretch(1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(content, 1)
        QTimer.singleShot(0, self.refresh_cache)

    def _clear_cache(self):
        if self._cache_worker is not None:
            self._cache_refresh_pending = True
            return
        self.cache_label.setText("当前缓存：正在清理…")
        self.clear_btn.setEnabled(False)
        protected = (
            self._cache_protector()
            if callable(self._cache_protector)
            else ()
        )
        worker = CacheCleanWorker(protected, self)
        self._cache_worker = worker
        worker.cleaned.connect(self._cache_cleaned)
        worker.finished.connect(self._cache_worker_finished)
        worker.start()

    def _cache_cleaned(self, result):
        self.cache_label.setText(
            f"已释放 {format_bytes(result['released'])} · "
            f"剩余 {format_bytes(result['remaining'])}"
        )
        self._cache_refresh_pending = True

    def refresh_cache(self):
        if not self.isVisible() and not self._cache_worker:
            return
        if self._cache_worker is not None:
            self._cache_refresh_pending = True
            return
        self.cache_label.setText("当前缓存：正在扫描…")
        worker = CacheScanWorker(self)
        self._cache_worker = worker
        worker.scanned.connect(self._cache_scanned)
        worker.finished.connect(self._cache_worker_finished)
        worker.start()

    def _cache_scanned(self, usage):
        self.cache_label.setText(f"当前缓存：{format_bytes(usage.total)}")

    def _cache_worker_finished(self):
        worker, self._cache_worker = self._cache_worker, None
        if worker is not None:
            worker.deleteLater()
        self.clear_btn.setEnabled(True)
        if self._cache_refresh_pending:
            self._cache_refresh_pending = False
            QTimer.singleShot(0, self.refresh_cache)

    def wait_for_cache(self, timeout=5000):
        worker = self._cache_worker
        return worker is None or worker.wait(timeout)

    def set_cache_protector(self, provider):
        self._cache_protector = provider

    def sync(self, theme, gpu_enabled):
        self.theme_dark.setChecked(theme == "dark")
        self.theme_light.setChecked(theme == "light")
        self._normalize_theme_buttons()
        self.gpu_on.setChecked(gpu_enabled)
        self.gpu_off.setChecked(not gpu_enabled)

    def _normalize_theme_buttons(self):
        for button in (self.theme_light, self.theme_dark):
            button.setMinimumWidth(0)
            button.setMaximumWidth(16777215)

    def set_locked(self, locked):
        for w in (self.gpu_on, self.gpu_off, self.clear_btn):
            w.setEnabled(not locked)


class WorkspacePanel(QWidget):
    cancel_requested = Signal()
    reselect_requested = Signal()
    undo_requested = Signal()
    image_edited = Signal(object)
    original_restored = Signal(object)
    edit_started = Signal()
    edit_finished = Signal()

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.drop = DropZone()
        self.view = ComparisonView()
        self.info = _label("", "info")
        self.info.setVisible(False)
        self.info.setFixedHeight(PREVIEW_CONTROL_HEIGHT)
        self.undo_btn = QPushButton("撤回图片")
        self.undo_btn.setObjectName("tool")
        self.undo_btn.setFixedHeight(PREVIEW_CONTROL_HEIGHT)
        self.undo_btn.clicked.connect(self.undo_requested)
        self.edit_btn = QPushButton("编辑图片")
        self.edit_btn.setObjectName("tool")
        self.edit_btn.setFixedHeight(PREVIEW_CONTROL_HEIGHT)
        self.edit_btn.clicked.connect(self.begin_edit)
        self.restore_btn = QPushButton("恢复原图")
        self.restore_btn.setObjectName("tool")
        self.restore_btn.setFixedHeight(PREVIEW_CONTROL_HEIGHT)
        self.restore_btn.hide()
        self.restore_btn.clicked.connect(self.restore_original)
        self.cancel_edit_btn = QPushButton("取消")
        self.confirm_edit_btn = QPushButton("确认")
        for button in (self.cancel_edit_btn, self.confirm_edit_btn):
            button.setFixedHeight(PREVIEW_CONTROL_HEIGHT)
            button.hide()
        self.cancel_edit_btn.setObjectName("tool")
        self.confirm_edit_btn.setObjectName("confirmTool")
        self.cancel_edit_btn.clicked.connect(self.cancel_edit)
        self.confirm_edit_btn.clicked.connect(self.confirm_edit)

        self.crop_ratio = ThemedCombo()
        self.crop_ratio.setObjectName("cropRatio")
        for text, ratio in [
            ("1:1", 1.0), ("3:4", 3 / 4), ("4:3", 4 / 3),
            ("16:9", 16 / 9), ("9:16", 9 / 16), ("自定义", 0.0),
        ]:
            self.crop_ratio.addItem(text, ratio)
        self.crop_ratio.setFixedText("比例")
        self.crop_ratio.setFixedSize(88, PREVIEW_CONTROL_HEIGHT)
        self.crop_ratio.hide()
        self.crop_ratio.currentIndexChanged.connect(
            lambda: self.view.set_crop_aspect(
                self.crop_ratio.currentData() or None))
        self.rotate_btn = QPushButton("旋转")
        self.mirror_btn = QPushButton("镜像")
        for button in (self.rotate_btn, self.mirror_btn):
            button.setObjectName("tool")
            button.setFixedHeight(PREVIEW_CONTROL_HEIGHT)
            button.hide()
        self.rotate_btn.clicked.connect(self.view.rotate_edit)
        self.mirror_btn.clicked.connect(self.view.mirror_edit)
        self.view.edit_committed.connect(self._on_image_edited)
        self.view.original_restored.connect(self._on_original_restored)
        self.last_size = None
        self._editing = False
        self._display_name = ""
        self._overlay = None
        self._progress_backdrop = None

        self.reset_btn = QPushButton("复位")
        self.reset_btn.setObjectName("tool")
        self.reset_btn.setFixedHeight(PREVIEW_CONTROL_HEIGHT)
        self.reset_btn.clicked.connect(self.view.reset_view)
        self.reselect_btn = QPushButton("重新选择")
        self.reselect_btn.setObjectName("tool")
        self.reselect_btn.setFixedHeight(PREVIEW_CONTROL_HEIGHT)
        self.reselect_btn.clicked.connect(self.reselect_requested)
        bar = QHBoxLayout()
        bar.setSpacing(PREVIEW_CONTROL_SPACING)
        bar.setContentsMargins(8, 8, 8, 8)
        bar.addWidget(self.info)
        bar.addWidget(self.undo_btn)
        bar.addWidget(self.edit_btn)
        bar.addWidget(self.restore_btn)
        bar.addWidget(self.cancel_edit_btn)
        bar.addWidget(self.confirm_edit_btn)
        bar.addStretch(1)
        for w in (self.crop_ratio, self.rotate_btn, self.mirror_btn,
                  self.reselect_btn, self.reset_btn):
            bar.addWidget(w)
        self.toolbar = RoundedPanel("surface", "border")
        self.toolbar.setObjectName("workspaceToolbar")
        self.toolbar.setLayout(bar)
        self.toolbar.setFixedHeight(PREVIEW_CONTROL_HEIGHT + 16)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.drop)
        self.stack.addWidget(self.view)
        self.canvas = RoundedPanel("view_bg", "border", radius=PANEL_RADIUS)
        self.canvas.setObjectName("canvasSurface")
        canvas_layout = QVBoxLayout(self.canvas)
        canvas_layout.setContentsMargins(8, 8, 8, 8)
        canvas_layout.addWidget(self.stack)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(12)
        lay.addWidget(self.toolbar)
        lay.addWidget(self.canvas, 1)
        self.sync_control_heights()
        self._set_loaded(False)

    def sync_control_heights(self):
        controls = (
            self.info, self.undo_btn, self.edit_btn, self.restore_btn,
            self.cancel_edit_btn, self.confirm_edit_btn, self.crop_ratio,
            self.rotate_btn, self.mirror_btn, self.reselect_btn, self.reset_btn,
        )
        for control in controls:
            control.setFixedHeight(PREVIEW_CONTROL_HEIGHT)
            control.setSizePolicy(
                control.sizePolicy().horizontalPolicy(), QSizePolicy.Fixed)
            control.updateGeometry()

    def _set_loaded(self, ok):
        for b in (self.reselect_btn, self.reset_btn):
            b.setEnabled(ok)
        self.undo_btn.setVisible(ok)
        self.undo_btn.setEnabled(ok)
        self.edit_btn.setVisible(ok)
        self.edit_btn.setEnabled(ok)
        self.restore_btn.setVisible(ok and self.view.has_restore_state())
        self.restore_btn.setEnabled(ok)

    def begin_edit(self):
        if self._editing or not self.edit_btn.isEnabled() or not self.view.enter_edit():
            return
        self._editing = True
        self.crop_ratio.blockSignals(True)
        self.crop_ratio.setCurrentIndex(self.crop_ratio.findData(0.0))
        self.crop_ratio.blockSignals(False)
        for w in (self.cancel_edit_btn, self.confirm_edit_btn,
                  self.crop_ratio, self.rotate_btn, self.mirror_btn):
            w.show()
        self.restore_btn.hide()
        for w in (self.edit_btn, self.restore_btn, self.undo_btn,
                  self.reselect_btn, self.reset_btn):
            w.setEnabled(False)
        self.edit_started.emit()

    def cancel_edit(self):
        if not self._editing:
            return
        self.view.cancel_edit()
        self._end_edit()

    def confirm_edit(self):
        if not self._editing:
            return
        self.view.confirm_edit()
        self._end_edit()

    def _end_edit(self):
        self._editing = False
        for w in (self.cancel_edit_btn, self.confirm_edit_btn,
                  self.crop_ratio, self.rotate_btn, self.mirror_btn):
            w.hide()
        for w in (self.edit_btn, self.undo_btn, self.reselect_btn, self.reset_btn):
            w.setEnabled(True)
        self.restore_btn.setEnabled(True)
        self.restore_btn.setVisible(self.view.has_restore_state())
        self.edit_finished.emit()

    def _on_image_edited(self, image):
        self.last_size = image.size
        self.info.setText(
            f"{self._display_name} · {image.width}×{image.height} · 已编辑")
        self.restore_btn.show()
        self.restore_btn.setEnabled(True)
        self.image_edited.emit(image)

    def _on_original_restored(self, image):
        self.last_size = image.size
        self.info.setText(f"{self._display_name} · {image.width}×{image.height}")
        self.restore_btn.hide()
        self.original_restored.emit(image)

    def restore_original(self):
        if self._editing or not self.view.restore_original():
            return

    def clear_preview(self):
        if self._editing:
            self._end_edit()
        self.view.clear_image()
        self.stack.setCurrentWidget(self.drop)
        self.info.setText("")
        self.info.setVisible(False)
        self.last_size = None
        self._display_name = ""
        self._set_loaded(False)

    def begin_progress(self):
        snapshot = self.view.grab()
        if not snapshot.isNull():
            reduced = snapshot.scaled(
                max(1, snapshot.width() // 4),
                max(1, snapshot.height() // 4),
                Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            blurred = _blur_pixmap(reduced, 2.5).scaled(
                snapshot.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            self._progress_backdrop = QLabel(self.stack)
            self._progress_backdrop.setObjectName("progressBackdrop")
            self._progress_backdrop.setAttribute(
                Qt.WA_TransparentForMouseEvents, True)
            self._progress_backdrop.setPixmap(blurred)
            self._progress_backdrop.setScaledContents(True)
            self._progress_backdrop.setGeometry(self.view.geometry())
            self._progress_backdrop.show()
            self._progress_backdrop.raise_()
        self.view.setEnabled(False)
        self._overlay = ProgressPanel(self)
        self._overlay.cancel_requested.connect(self.cancel_requested)
        self._place_overlay()
        self._overlay.show()
        self._overlay.raise_()
        motion.fade_in(self._overlay, 150, 0.35, 1.0)

    def set_progress(self, done, total):
        if self._overlay is not None:
            self._overlay.set_progress(done, total)

    def end_progress(self, completed=False):
        overlay = self._overlay
        self._overlay = None
        backdrop = self._progress_backdrop
        self._progress_backdrop = None
        show_complete = (
            completed and overlay is not None
            and overlay.ring._target >= 1.0
        )

        def cleanup():
            if overlay is not None:
                overlay.hide()
                overlay.setParent(None)
                overlay.deleteLater()
            if backdrop is not None:
                backdrop.hide()
                backdrop.deleteLater()

        if show_complete:
            overlay.ring.complete()
            QTimer.singleShot(220, cleanup)
        else:
            cleanup()
        self.view.setEnabled(True)
        self.view.update()

    def _place_overlay(self):
        if self._progress_backdrop is not None:
            self._progress_backdrop.setGeometry(self.view.geometry())
        if self._overlay is None:
            return
        geo = QRect(self.stack.mapTo(self, QPoint(0, 0)), self.stack.size())
        w, h = 220, 190
        self._overlay.setGeometry(
            geo.center().x() - w // 2, geo.center().y() - h // 2, w, h)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_overlay()

    def dragEnterEvent(self, e):
        self.window().dragEnterEvent(e)

    def dropEvent(self, e):
        self.window().dropEvent(e)

    def show_original(self, path):
        try:
            im = pipeline.load_image(path).convert("RGBA" if MAC else "RGB")
            size = Path(path).stat().st_size
        except Exception as exc:
            _message(self, f"图片读取失败：{exc}")
            return False
        w, h = im.size
        self.last_size = (w, h)
        self._display_name = Path(path).name
        data = im.tobytes()
        qimg = QImage(data, w, h, w * (4 if MAC else 3),
                      QImage.Format_RGBA8888 if MAC else QImage.Format_RGB888).copy()
        self.view.set_original(QPixmap.fromImage(qimg))
        self.stack.setCurrentWidget(self.view)
        self._set_loaded(True)
        QTimer.singleShot(0, self.view.fit)
        self.info.setText(f"{Path(path).name} · {w}×{h} · {size/1e6:.2f} MB")
        self.info.setVisible(True)
        return True

    def show_result(self, path):
        try:
            im = pipeline.load_image(path).convert("RGBA" if MAC else "RGB")
        except Exception:
            return
        w, h = im.size
        data = im.tobytes()
        qimg = QImage(data, w, h, w * (4 if MAC else 3),
                      QImage.Format_RGBA8888 if MAC else QImage.Format_RGB888).copy()
        self.view.set_result(QPixmap.fromImage(qimg))


class BreathingDot(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("breathDot")
        self.setFixedSize(12, 12)
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)
        if not motion.reduced_motion():
            self._timer.start()

    def _tick(self):
        self._phase = (self._phase + 0.02) % 1.0
        self.update()

    def paintEvent(self, e):
        t = 0.5 + 0.5 * math.sin(self._phase * 2 * math.pi)
        alpha = int(90 + 165 * t)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(48, 209, 88, int(alpha * 0.35)))
        p.drawEllipse(QRectF(0, 0, 12, 12))
        p.setBrush(QColor(48, 209, 88, alpha))
        p.drawEllipse(QRectF(3, 3, 6, 6))


class StatusChip(RoundedPanel):
    def __init__(self):
        super().__init__("surface2", "surface2")
        self.setObjectName("statusChip")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(11, 7, 12, 7)
        lay.setSpacing(7)
        self.dot = BreathingDot()
        self.label = _label("", "chipText")
        lay.addWidget(self.dot)
        lay.addWidget(self.label)
        lay.addStretch(1)

    def setText(self, text):
        self.label.setText(text)

    def text(self):
        return self.label.text()


class MainWindow(QMainWindow):
    def __init__(self, hw):
        super().__init__()
        app = QApplication.instance()
        if app is not None:
            install_focus_visibility(app)
        self.hw = hw
        self.theme = "light"
        self.gpu_enabled = True
        self.backend = hw["recommended"] if self.gpu_enabled else "cpu"
        self.worker = None
        self._run_output = None
        self._last_result = None
        self._cancelled_run = False
        self.current = None
        self._edited_source = None
        self.editing = False
        self.current_section = 0
        self.video_session = VideoSession()
        self.video_cache = VideoCache()
        self._video_worker = None
        self._video_worker_module = None
        self._video_task_preview = False
        self._export_worker = None
        self._video_batch_worker = None
        self._video_batches = {"interpolate": [], "upscale": []}
        self._batch_done_message = ""
        self._closing = False
        self._applied_theme = None
        self._pending_theme = None
        self._theme_timer = QTimer(self)
        self._theme_timer.setSingleShot(True)
        self._theme_timer.setInterval(0)
        self._theme_timer.setTimerType(Qt.PreciseTimer)
        self._theme_timer.timeout.connect(self._apply_pending_theme)
        self.setWindowTitle("VERO")
        self.setMinimumSize(1000 if MAC else 1120, 580 if MAC else 780)
        self.setAcceptDrops(True)
        self.resize(1360, 860)
        if MAC and self.screen():
            area = self.screen().availableGeometry()
            self.resize(min(1360, area.width()), min(860, area.height() - 34))

        self.workspace = WorkspacePanel()
        self.workspace.drop.files_dropped.connect(self.add_files)
        self.workspace.cancel_requested.connect(self.cancel)
        self.workspace.reselect_requested.connect(self.pick_files)
        self.workspace.undo_requested.connect(self.undo_image)
        self.workspace.image_edited.connect(self._on_image_edited)
        self.workspace.original_restored.connect(self._on_original_restored)
        self.workspace.edit_started.connect(lambda: self._set_edit_locked(True))
        self.workspace.edit_finished.connect(lambda: self._set_edit_locked(False))

        self.repair = RepairPanel()
        self.repair.start_requested.connect(self.start)
        self.settings = SettingsPanel(hw)
        self.settings.theme_requested.connect(self.set_theme)
        self.settings.gpu_requested.connect(self.set_gpu)
        self.interpolate = VideoControlPanel("interpolate")
        self.upscale = VideoControlPanel("upscale")
        self.video_workspace = VideoWorkspace(self.video_session)
        self.settings.set_cache_protector(
            self.video_workspace.protected_cache_paths
        )
        video_panels = {
            "interpolate": self.interpolate,
            "upscale": self.upscale,
        }
        for module, panel in video_panels.items():
            panel.start_requested.connect(
                lambda checked=False, name=module:
                self.start_video(name, preview=False)
            )
            panel.quality_changed.connect(
                lambda name=module: self._quality_changed(name)
            )
        self.video_workspace.import_requested.connect(self.pick_video)
        self.video_workspace.preview_requested.connect(
            lambda seconds: self.start_video(
                self.video_workspace.module, preview=True, start_time=seconds
            )
        )
        self.video_workspace.export_requested.connect(self.export_video)
        self.video_workspace.cancel_requested.connect(self.cancel_video)
        self.video_workspace.replace_requested.connect(self.replace_video)

        self._brand_bar = QWidget()
        brand = QHBoxLayout(self._brand_bar)
        brand.setContentsMargins(0, 0, 0, 0)
        logo = QLabel()
        logo.setPixmap(QPixmap(str(LOGO)).scaled(
            36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.setFixedSize(36, 36)
        brand.addWidget(logo)
        brand.addWidget(_label("VERO", "brand"))
        brand.addSpacing(2)
        brand.addWidget(_label("1.0", "brandVersion"), 0, Qt.AlignBottom)
        brand.addStretch(1)

        self.nav_fix = NavButton("修图")
        self.nav_interpolate = NavButton("补帧")
        self.nav_upscale = NavButton("超分")
        self.nav_set = NavButton("设置")
        self.nav_buttons = (
            self.nav_fix, self.nav_interpolate, self.nav_upscale, self.nav_set
        )
        for b in self.nav_buttons:
            b.setObjectName("nav")
            b.setFixedHeight(32)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        _bind_segment_group(self.nav_buttons)
        self.nav_fix.setChecked(True)
        self._nav_bar = RoundedPanel("surface2", "border")
        self._nav_bar.setObjectName("navBar")
        navrow = QHBoxLayout(self._nav_bar)
        navrow.setContentsMargins(3, 3, 3, 3)
        navrow.setSpacing(2)
        for button in self.nav_buttons:
            navrow.addWidget(button, 1)
        nav_wrap = QHBoxLayout()
        nav_wrap.addWidget(self._nav_bar)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.repair)
        self.stack.addWidget(self.interpolate)
        self.stack.addWidget(self.upscale)
        self.stack.addWidget(self.settings)
        for idx in range(self.stack.count()):
            self.stack.widget(idx).setSizePolicy(
                QSizePolicy.Preferred,
                QSizePolicy.Preferred if idx == 0 else QSizePolicy.Ignored,
            )
        self.nav_fix.clicked.connect(lambda: self._show_panel(0))
        self.nav_interpolate.clicked.connect(lambda: self._show_panel(1))
        self.nav_upscale.clicked.connect(lambda: self._show_panel(2))
        self.nav_set.clicked.connect(lambda: self._show_panel(3))

        self.chip = StatusChip()

        left = QVBoxLayout()
        left.setContentsMargins(18, 16, 18, 14)
        left.setSpacing(10)
        left.addWidget(self._brand_bar)
        left.addSpacing(6)
        left.addLayout(nav_wrap)
        left.addSpacing(2)
        self._sidebar_scroll = None
        if MAC:
            from PySide6.QtWidgets import QScrollArea

            class _SidebarScroll(QScrollArea):
                def _sync_width(self):
                    w = self.widget()
                    if w is not None and self.viewport().width() > 0:
                        w.setFixedWidth(self.viewport().width())

                def resizeEvent(self, ev):
                    super().resizeEvent(ev)
                    self._sync_width()

                def viewportEvent(self, ev):
                    ok = super().viewportEvent(ev)
                    if ev.type() == QEvent.Resize:
                        self._sync_width()
                    return ok

            scroll = _SidebarScroll()
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setStyleSheet(
                "QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }"
                "QScrollBar:vertical { background: transparent; width: 5px; margin: 0; }"
                "QScrollBar::handle:vertical { background: rgba(128,128,128,0.35); border-radius: 2px; min-height: 24px; }"
                "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,"
                "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; height: 0; }"
            )
            scroll.setWidget(self.stack)
            self._sidebar_scroll = scroll
            left.addWidget(scroll, 1)
        else:
            left.addWidget(self.stack, 1)
        left.addWidget(self.chip)
        self.left_panel = QWidget()
        self.left_panel.setObjectName("sideBar")
        self.left_panel.setAutoFillBackground(True)
        self.left_panel.setLayout(left)

        self._divider = QFrame()
        self._divider.setObjectName("divider")
        self._divider.setFrameShape(QFrame.NoFrame)
        self._divider.setFixedWidth(1)
        self._divider.setAutoFillBackground(True)

        root = QHBoxLayout()
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.left_panel)
        root.addWidget(self._divider)
        self.right_stack = QStackedWidget()
        self.right_stack.addWidget(self.workspace)
        self.right_stack.addWidget(self.video_workspace)
        root.addWidget(self.right_stack, 1)
        central = QWidget()
        central.setAutoFillBackground(True)
        central.setLayout(root)
        self.setCentralWidget(central)
        self.right_stack.setAutoFillBackground(True)
        for button in self.findChildren(QPushButton):
            button.setFocusPolicy(Qt.TabFocus)
        self._open_shortcut = QShortcut(QKeySequence.StandardKey.Open, self)
        self._open_shortcut.activated.connect(self.pick_current)
        self._settings_shortcut = QShortcut(QKeySequence("Ctrl+,"), self)
        self._settings_shortcut.activated.connect(self._open_settings)
        self._refresh_chip()

    def _refresh_chip(self, actual=None):
        gpu = self.hw["gpus"][0]["name"] if self.hw["gpus"] else "GPU"
        short = gpu.replace("AMD ", "").replace("Radeon ", "")[:24]
        self.chip.setToolTip(str(actual or ""))
        if actual:
            if "Vulkan" in actual and "不可用" not in actual:
                self.chip.setText(f"{short} · Vulkan GPU")
            elif "DirectML" in actual and "不可用" not in actual:
                self.chip.setText(f"{short} · DirectML GPU")
            elif "Core ML" in actual:
                self.chip.setText(f"{short} · Core ML")
            elif "CPU" in actual:
                self.chip.setText("CPU 回退" if actual != "CPU" else "CPU 模式")
            else:
                self.chip.setText(str(actual))
            return
        if self.backend != "dml":
            self.chip.setText("CPU 模式")
        elif self.current_section in (1, 2):
            accelerator = "Core ML" if MAC else "Vulkan"
            self.chip.setText(f"{short} · {accelerator}")
        else:
            self.chip.setText(f"{short} · {ACCELERATOR}")

    def _on_active_backend(self, label):
        self._refresh_chip(label)

    def _show_panel(self, index):
        self.current_section = index
        self._refresh_chip()
        left_target = self.stack.widget(index)
        right_view = (
            self.workspace if index == 0
            else self.video_workspace if index in (1, 2)
            else self.right_stack.currentWidget()
        )
        applied = self._applied_theme
        if applied:
            stylesheet = qss()
            self._style_theme_widget(left_target, applied, stylesheet)
            self._style_right_view(right_view, applied, stylesheet)
        for idx in range(self.stack.count()):
            self.stack.widget(idx).setSizePolicy(
                QSizePolicy.Preferred,
                QSizePolicy.Preferred if idx == index else QSizePolicy.Ignored,
            )
        self.stack.setCurrentIndex(index)
        self.stack.updateGeometry()
        if self._sidebar_scroll is not None:
            self._sidebar_scroll._sync_width()
        _select_segment(self.nav_buttons, self.nav_buttons[index])
        if index == 0:
            self.right_stack.setCurrentWidget(self.workspace)
        elif index in (1, 2):
            module = "interpolate" if index == 1 else "upscale"
            panel = self.interpolate if index == 1 else self.upscale
            reference = self.video_session.input_for(module)
            panel.set_source(reference.info)
            self.video_workspace.set_module(module)
            self.right_stack.setCurrentWidget(self.video_workspace)
        elif index == 3:
            self.settings.refresh_cache()
        motion.fade_in(self.stack.currentWidget(), 150, 0.72, 1.0)
        if index == 0:
            motion.fade_in(self.right_stack.currentWidget(), 150, 0.72, 1.0)

    def _open_settings(self):
        if not self.editing and not self._video_busy():
            self._show_panel(3)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "left_panel"):
            self.left_panel.setFixedWidth(max(288, round(self.width() * 0.25)))
        overlay = getattr(self, "_combo_overlay", None)
        if overlay is not None and overlay.isVisible():
            overlay.close_popup()

    def dragEnterEvent(self, e):
        if self.worker is not None or self.editing or self._video_busy():
            return
        if not e.mimeData().hasUrls():
            return
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if self.current_section in (1, 2) and any(
            Path(path).suffix.lower() in {".mp4", ".mkv", ".mov", ".m4v", ".avi", ".webm"}
            for path in paths
        ):
            e.acceptProposedAction()
        elif self.current_section == 0 and any(pipeline.is_supported(p) for p in paths):
            e.acceptProposedAction()

    def dropEvent(self, e):
        if self.worker is not None or self.editing or self._video_busy():
            return
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if self.current_section in (1, 2) and paths:
            self.import_video(paths)
        elif self.current_section == 0 and paths:
            self.add_files(paths)

    def set_theme(self, name):
        if name not in THEMES:
            return
        if name == self._applied_theme and self._pending_theme is None:
            return
        self.theme = name
        self.settings.sync(name, self.gpu_enabled)
        if not self.isVisible():
            self._pending_theme = name
            self._apply_pending_theme()
            return
        self._pending_theme = name
        self._theme_timer.start()

    def _apply_pending_theme(self):
        name = self._pending_theme
        if not name:
            return
        self._pending_theme = None
        global THEME
        THEME = THEMES[name]
        self._apply_theme_palette(name)
        stylesheet = qss()
        for widget in (
            self._brand_bar, self._nav_bar, self.chip,
            self.stack.currentWidget(),
        ):
            self._style_theme_widget(widget, name, stylesheet)
        self._style_right_view(
            self.right_stack.currentWidget(), name, stylesheet)
        for overlay in (
            self.workspace._overlay, self.video_workspace._overlay,
        ):
            if overlay is not None:
                self._style_theme_widget(overlay, name, stylesheet)
        for window in QApplication.topLevelWidgets():
            if window is self or not window.isVisible():
                continue
            if isinstance(window, QDialog):
                window.setStyleSheet(stylesheet)
                window._vero_theme = name
        self.settings.sync(name, self.gpu_enabled)
        self.workspace.drop.apply_theme()
        self.workspace.view.update()
        self.video_workspace.canvas.update()
        overlay = getattr(self, "_combo_overlay", None)
        if overlay is not None and overlay.isVisible():
            overlay.setStyleSheet(stylesheet)
            overlay._vero_theme = name
            overlay.update()
        tip = getattr(self, "_hover_tip", None)
        if tip is not None and tip.isVisible():
            self._style_theme_widget(tip, name, stylesheet)
            tip.update()
        self._applied_theme = name

    @staticmethod
    def _style_theme_widget(widget, theme, stylesheet):
        if getattr(widget, "_vero_theme", None) == theme:
            return
        widget.setStyleSheet(stylesheet)
        widget._vero_theme = theme

    def _style_right_view(self, view, theme, stylesheet):
        if view is self.workspace:
            widgets = (self.workspace.toolbar,)
        elif view is self.video_workspace:
            widgets = (
                self.video_workspace.toolbar,
                self.video_workspace.drop,
                self.video_workspace.playback,
            )
        else:
            widgets = ()
        for widget in widgets:
            self._style_theme_widget(widget, theme, stylesheet)

    def _apply_theme_palette(self, name):
        theme = THEMES[name]
        self._set_palette_colors(self, theme["bg"], theme["fg"])
        self._set_palette_colors(
            self.centralWidget(), theme["bg"], theme["fg"])
        self._set_palette_colors(
            self.right_stack, theme["bg"], theme["fg"])
        self._set_palette_colors(
            self.left_panel, theme["sidebar"], theme["fg"])
        self._set_palette_colors(
            self._divider, theme["border"], theme["fg"])

    @staticmethod
    def _set_palette_colors(widget, background, foreground):
        palette = widget.palette()
        palette.setColor(QPalette.Window, QColor(background))
        palette.setColor(QPalette.WindowText, QColor(foreground))
        widget.setPalette(palette)

    def set_gpu(self, enabled):
        enabled = bool(enabled)
        if enabled == self.gpu_enabled:
            return
        self.gpu_enabled = enabled
        self.backend = self.hw["recommended"] if enabled else "cpu"
        self.settings.sync(self.theme, self.gpu_enabled)
        self._refresh_chip()
        for module in ("interpolate", "upscale"):
            self._quality_changed(module)

    def add_files(self, paths):
        if self.worker is not None or self.editing or self._video_busy():
            return
        path = next((p for p in paths if pipeline.is_supported(p)), None)
        if path and self.show_original(path):
            self._edited_source = None
            self._last_result = None
            self.repair.start.setEnabled(True)
            self._match_output_format(path)

    def _match_output_format(self, path):
        ext = Path(path).suffix.lower()
        name = {".png": "PNG", ".jpg": "JPG", ".jpeg": "JPG",
                ".webp": "WEBP", ".tif": "TIFF", ".tiff": "TIFF",
                ".bmp": "PNG", ".heic": "HEIC", ".heif": "HEIC"}.get(ext)
        if name:
            idx = self.repair.fmt.findText(name)
            if idx >= 0:
                self.repair.fmt.setCurrentIndex(idx)

    def pick_files(self):
        if self.worker is not None or self.editing or self._video_busy():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择图片", "",
            IMAGE_FILTER)
        if not path:
            return
        self.add_files([path])

    def pick_current(self):
        if self.current_section in (1, 2):
            self.pick_video()
        elif self.current_section == 0:
            self.pick_files()

    def show_original(self, path):
        if not self.workspace.show_original(path):
            return False
        self.current = path
        if self.workspace.last_size:
            self.repair.set_source_size(*self.workspace.last_size)
        return True

    def undo_image(self):
        if self.worker is not None or self.editing:
            return
        self.current = None
        self._edited_source = None
        self._last_result = None
        self.workspace.clear_preview()
        self.repair.clear_source()
        self.repair.start.setEnabled(False)

    def start(self):
        if self.editing or self.worker is not None or self._video_busy():
            return
        if not self.current:
            _message(self, "请先导入图片。")
            return
        model_id = self.repair.model.currentData()
        model = models.by_id(model_id)
        if not models.is_ready(model):
            _message(self, "模型文件缺失，请恢复随软件分发的模型文件。")
            return
        opts = self.repair.options()
        opts["backend"] = self.backend
        opts["dml_available"] = self.hw["dml_available"]
        if self.repair.mem_on():
            opts["tile"] = max(32, opts["tile"] // 2)
        self.worker = Worker(self.current, opts, model,
                             self._edited_source, self)
        self.worker.tile_progress.connect(self._on_tile)
        self.worker.active_backend.connect(self._on_active_backend)
        self.worker.result_ready.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_finished)
        self.worker.cancelled.connect(self._on_cancelled)
        self._run_output = None
        self._cancelled_run = False
        self.repair.setEnabled(False)
        self.settings.set_locked(True)
        self.nav_fix.setEnabled(False)
        self.nav_interpolate.setEnabled(False)
        self.nav_upscale.setEnabled(False)
        self.nav_set.setEnabled(True)
        self.repair.start.setEnabled(False)
        self.workspace.reselect_btn.setEnabled(False)
        self.workspace.reset_btn.setEnabled(False)
        self.workspace.undo_btn.setEnabled(False)
        self.workspace.edit_btn.setEnabled(False)
        self.workspace.restore_btn.setEnabled(False)
        self.workspace.begin_progress()
        self.worker.start(QThread.NormalPriority)

    def cancel(self):
        if self.worker:
            self._cancelled_run = True
            self.worker.cancel()

    def _on_cancelled(self):
        self._cancelled_run = True

    def _on_tile(self, done, total):
        self.workspace.set_progress(done, total)

    def _on_done(self, dest):
        self.workspace.show_result(dest)
        self._run_output = dest
        self._last_result = dest

    def _on_failed(self, msg):
        _message(self, msg)

    def _on_finished(self):
        if MAC and self.worker:
            self.worker.deleteLater()
        self.worker = None
        completed = not self._cancelled_run and self._last_result is not None
        self.repair.setEnabled(True)
        self.settings.set_locked(False)
        for button in self.nav_buttons:
            button.setEnabled(True)
        self.workspace.reselect_btn.setEnabled(True)
        self.workspace.reset_btn.setEnabled(True)
        self.workspace.undo_btn.setEnabled(True)
        self.workspace.edit_btn.setEnabled(not completed)
        self.workspace.restore_btn.setEnabled(True)
        self.workspace.end_progress(completed)
        if MAC:
            self._cancelled_run = False
            self._run_output = None
            self.repair.start.setEnabled(bool(self.current))
            if getattr(self, "_closing", False):
                QTimer.singleShot(0, self.close)
            return
        if self._cancelled_run:
            self._cancelled_run = False
            if self._run_output:
                try:
                    Path(self._run_output).unlink()
                except OSError:
                    pass
            self._run_output = None
            self._last_result = None
            self.repair.start.setEnabled(bool(self.current))
        else:
            self._run_output = None
            self._edited_source = None
            self.repair.start.setEnabled(False)

    def _video_busy(self):
        return (
            self._video_worker is not None
            or self._video_batch_worker is not None
            or self._export_worker is not None
        )

    def _set_nav_locked(self, locked):
        for button in self.nav_buttons:
            button.setEnabled(not locked)

    def _quality_changed(self, module):
        preview = self.video_workspace.previews.get(module)
        result = self.video_workspace.results.get(module)
        reference = self.video_session.input_for(module)
        if not reference.path:
            return
        panel = self.interpolate if module == "interpolate" else self.upscale
        options = panel.options(self.gpu_enabled)
        signature = preview_signature(
            reference.path, module, options["model_id"], options
        )
        stale_preview = bool(
            preview and signature != preview.get("signature")
        )
        stale_result = bool(
            result and signature != result.get("signature")
        )
        if not stale_preview and not stale_result:
            return
        old_path = result.get("path") if stale_result else None
        self.video_workspace.invalidate_preview(
            module, include_result=stale_result
        )
        if stale_result:
            self.video_session.invalidate_output(module, old_path)
            self._discard_complete_if_unreferenced(old_path)
        self._sync_video_start(module)

    def _video_completed(self, module):
        result = self.video_workspace.results.get(module)
        reference = self.video_session.input_for(module)
        return bool(
            result
            and reference.path
            and Path(result.get("source") or "").resolve()
            == Path(reference.path).resolve()
        )

    def _sync_video_start(self, module):
        if module not in ("interpolate", "upscale"):
            return
        panel = self.interpolate if module == "interpolate" else self.upscale
        panel.start.setEnabled(
            not self._video_busy() and not self._video_completed(module)
        )

    def _discard_complete_if_unreferenced(self, path):
        if not path:
            return
        resolved = Path(path).resolve()
        references = [
            Path(ref.path).resolve()
            for ref in self.video_session.inputs.values()
            if ref.path
        ]
        references.extend(
            Path(item["path"]).resolve()
            for item in self.video_workspace.results.values()
            if item.get("path")
        )
        if resolved in references:
            return
        if resolved == Path(self.video_session.original.path or "").resolve():
            return
        try:
            self.video_cache.discard_complete(resolved)
        except (OSError, ValueError):
            pass

    def _choose_video(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择视频", "",
            "视频 (*.mp4 *.mkv *.mov *.m4v *.avi *.webm)",
        )
        return path

    def pick_video(self):
        if self.editing or self.worker is not None or self._video_busy():
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择视频", "",
            "视频 (*.mp4 *.mkv *.mov *.m4v *.avi *.webm)",
        )
        if paths:
            self.import_video(paths)

    def import_video(self, paths):
        if self.editing or self.worker is not None or self._video_busy():
            return
        extensions = {".mp4", ".mkv", ".mov", ".m4v", ".avi", ".webm"}
        videos = [
            str(Path(item).resolve()) for item in paths
            if Path(item).suffix.lower() in extensions
        ]
        videos = list(dict.fromkeys(videos))
        if not videos:
            _message(self, "请选择受支持的视频文件。")
            return
        path = videos[0]
        try:
            reference = self.video_session.import_video(path)
        except Exception as exc:
            _message(self, f"视频读取失败：{exc}")
            return
        old_results = [
            item.get("path")
            for item in self.video_workspace.results.values()
        ]
        self.video_workspace.reset_results()
        for result_path in old_results:
            if result_path:
                try:
                    self.video_cache.discard_complete(Path(result_path))
                except (OSError, ValueError):
                    pass
        for panel in (self.interpolate, self.upscale):
            panel.set_source(reference.info)
        for module in ("interpolate", "upscale"):
            self._sync_video_start(module)
        self._video_batches = {
            "interpolate": list(videos),
            "upscale": list(videos),
        }
        module = (
            "interpolate" if self.current_section == 1
            else "upscale" if self.current_section == 2
            else self.video_workspace.module
        )
        self.video_workspace.set_module(module)

    def replace_video(self):
        if self.current_section not in (1, 2) or self._video_busy():
            return
        path = self._choose_video()
        if not path:
            return
        module = "interpolate" if self.current_section == 1 else "upscale"
        try:
            reference = self.video_session.replace_input(module, path)
        except Exception as exc:
            _message(self, f"视频读取失败：{exc}")
            return
        self.video_workspace.previews.pop(module, None)
        old_result = self.video_workspace.results.pop(module, None)
        if old_result:
            self._discard_complete_if_unreferenced(old_result.get("path"))
        panel = self.interpolate if module == "interpolate" else self.upscale
        panel.set_source(reference.info)
        self._video_batches[module] = [reference.path]
        self.video_workspace.set_module(module)
        self._sync_video_start(module)

    def start_video(self, module, preview=False, start_time=0.0):
        if self.editing or self.worker is not None or self._video_busy():
            return
        if not preview and self._video_completed(module):
            return
        reference = self.video_session.input_for(module)
        if not reference.path or not reference.info:
            _message(self, "请先导入视频。")
            return
        panel = self.interpolate if module == "interpolate" else self.upscale
        options = panel.options(self.gpu_enabled)
        model = video_catalog.by_id(options["model_id"], module)
        if not model or not video_catalog.is_ready(model):
            _message(self, "视频模型或运行环境缺失，请检查模型文件。")
            return
        options["hardware"] = self.hw
        batch = self._video_batches.get(module, [])
        if (
            not preview
            and len(batch) > 1
            and batch[0] == str(Path(reference.path).resolve())
        ):
            self._start_video_batch(module, panel, model, options, batch)
            return
        worker = VideoTaskWorker(
            Path(reference.path), reference.info, module, model, options,
            preview, self.video_cache, start_time=start_time, parent=self,
        )
        self._video_worker = worker
        self._video_worker_module = module
        self._video_task_preview = preview
        worker.progress.connect(self.video_workspace.set_progress)
        worker.stage.connect(self.video_workspace.set_stage)
        worker.active_backend.connect(self._on_active_backend)
        worker.preview_ready.connect(self._video_preview_ready)
        worker.result_ready.connect(self._video_result_ready)
        worker.failed.connect(self._video_failed)
        worker.finished.connect(self._video_finished)
        panel.set_busy(True)
        self._set_nav_locked(True)
        self.video_workspace.begin_task(
            module, "正在生成 2 秒预览" if preview else "正在处理视频"
        )
        worker.start(QThread.NormalPriority)

    def _start_video_batch(self, module, panel, model, options, paths):
        worker = VideoBatchWorker(
            paths, module, model, options, self.video_cache, self.hw, self
        )
        self._video_batch_worker = worker
        self._video_worker_module = module
        self._batch_done_message = ""
        worker.item_started.connect(
            lambda index, path: self._batch_item_started(
                module, paths, index, path
            )
        )
        worker.progress.connect(self.video_workspace.set_progress)
        worker.stage.connect(self.video_workspace.set_stage)
        worker.active_backend.connect(self._on_active_backend)
        worker.result_ready.connect(self._video_result_ready)
        worker.failed.connect(self._video_failed)
        worker.finished.connect(self._video_batch_finished)
        panel.set_busy(True)
        self._set_nav_locked(True)
        self.video_workspace.begin_task(module, f"正在批量处理 {len(paths)} 个视频")
        worker.start(QThread.NormalPriority)

    def _batch_item_started(self, module, paths, index, path):
        reference = self.video_session.import_video(path)
        panel = self.interpolate if module == "interpolate" else self.upscale
        panel.set_source(reference.info)
        self.video_workspace.set_module(module)
        self.video_workspace.source_label.setText(
            f"批量 {index + 1}/{len(paths)} · {self.video_session.input_text(module)}"
        )

    def _video_preview_ready(self, payload):
        self.video_workspace.show_preview(payload)
        self.settings.refresh_cache()

    def _video_result_ready(self, payload):
        previous = self.video_workspace.results.get(payload["module"])
        self.video_workspace.show_complete(payload)
        try:
            self.video_session.complete(payload["module"], payload["path"])
        except Exception as exc:
            _message(self, f"完整结果无法传递到下一板块：{exc}")
        if previous and previous.get("path") != payload.get("path"):
            self._discard_complete_if_unreferenced(previous.get("path"))
        self._video_batches = {"interpolate": [], "upscale": []}
        if payload.get("exported_path"):
            self._batch_done_message = (
                f"批量处理完成。导出的视频位于：{Path(payload['exported_path']).parent}"
            )
        self.settings.refresh_cache()

    def _video_failed(self, message):
        _message(self, f"视频处理失败：{message}")

    def _video_finished(self):
        worker, self._video_worker = self._video_worker, None
        module = self._video_worker_module
        self._video_worker_module = None
        if worker is not None:
            worker.deleteLater()
        if module == "interpolate":
            self.interpolate.set_busy(False)
        elif module == "upscale":
            self.upscale.set_busy(False)
        self._sync_video_start(module)
        self.video_workspace.end_task()
        self._set_nav_locked(False)
        self.settings.refresh_cache()
        if self._closing and not self._video_busy() and self.worker is None:
            QTimer.singleShot(0, self.close)

    def _video_batch_finished(self):
        worker, self._video_batch_worker = self._video_batch_worker, None
        module = self._video_worker_module
        self._video_worker_module = None
        if worker is not None:
            worker.deleteLater()
        if module in self._video_batches:
            self._video_batches[module] = []
        if module == "interpolate":
            self.interpolate.set_busy(False)
        elif module == "upscale":
            self.upscale.set_busy(False)
        self._sync_video_start(module)
        self.video_workspace.end_task()
        self._set_nav_locked(False)
        self.settings.refresh_cache()
        message, self._batch_done_message = self._batch_done_message, ""
        if message:
            _message(self, message)
        if self._closing and not self._video_busy() and self.worker is None:
            QTimer.singleShot(0, self.close)

    def cancel_video(self):
        if self._export_worker is not None:
            self._export_worker.cancel()
        elif self._video_batch_worker is not None:
            self._video_batch_worker.cancel()
        elif self._video_worker is not None:
            self._video_worker.cancel()

    def export_video(self):
        if self._video_busy():
            _message(self, "请等待当前视频任务完成后再导出。")
            return
        if self.editing or self.worker is not None:
            return
        self.video_workspace.stop()
        module = self.video_workspace.module
        result = self.video_workspace.results.get(module)
        if not result:
            _message(self, "请先完成整段视频处理。")
            return
        panel = self.interpolate if module == "interpolate" else self.upscale
        options = panel.options(self.gpu_enabled)
        extension = options["format"]
        source = self.video_session.input_for(module)
        folder = options.get("out_dir") or str(Path(result["path"]).parent)
        suffix = "补帧" if module == "interpolate" else "超分"
        stem = Path(source.path).stem if source.path else "VERO"
        suggestion = str(Path(folder) / f"{stem}_{suffix}.{extension}")
        output, _ = QFileDialog.getSaveFileName(
            self, "导出视频", suggestion,
            f"{extension.upper()} (*.{extension})",
        )
        if not output:
            return
        output = Path(output)
        if output.suffix.lower() != f".{extension}":
            output = output.with_suffix(f".{extension}")
        if output.resolve() == Path(result["path"]).resolve():
            _message(self, "导出位置不能覆盖受管理的完整结果。")
            return
        worker = VideoExportWorker(
            result["path"], output, options["codec"], options["bitrate"],
            options["gpu"], self.hw, self.video_cache, self,
        )
        self._export_worker = worker
        worker.stage.connect(self.video_workspace.set_stage)
        worker.progress.connect(self.video_workspace.set_progress)
        worker.result_ready.connect(self._export_ready)
        worker.failed.connect(self._export_failed)
        worker.finished.connect(self._export_finished)
        panel.set_busy(True)
        self._set_nav_locked(True)
        self.video_workspace.begin_task(module, "正在导出视频")
        worker.start(QThread.NormalPriority)

    def _export_ready(self, result):
        text = f"已导出到 {result['path']}\n实际编码器：{result['encoder']}"
        if result.get("fallback"):
            text += f"\n{result['fallback']}"
        _message(self, text)

    def _export_failed(self, message):
        _message(self, f"导出失败：{message}")

    def _export_finished(self):
        worker, self._export_worker = self._export_worker, None
        if worker is not None:
            worker.deleteLater()
        for panel in (self.interpolate, self.upscale):
            panel.set_busy(False)
        for module in ("interpolate", "upscale"):
            self._sync_video_start(module)
        self.video_workspace.end_task()
        self._set_nav_locked(False)
        self.settings.refresh_cache()
        if self._closing and not self._video_busy() and self.worker is None:
            QTimer.singleShot(0, self.close)

    def _on_image_edited(self, image):
        self._edited_source = image
        self.repair.set_source_size(image.width, image.height)
        self._save_result_preview()

    def _on_original_restored(self, image):
        self._edited_source = None
        self.repair.set_source_size(image.width, image.height)
        self._save_result_preview()

    def _save_result_preview(self):
        if MAC:
            # An edit is a new source. Never overwrite a previous export.
            self.workspace.view._result = None
            self._last_result = None
            self.repair.start.setEnabled(bool(self.current))
            return
        if self._last_result and self.workspace.view._result is not None:
            fmt = {
                ".png": "png", ".jpg": "jpg", ".jpeg": "jpg",
                ".webp": "webp", ".tif": "tiff", ".tiff": "tiff",
            }.get(Path(self._last_result).suffix.lower())
            if fmt:
                try:
                    pipeline.save_image(
                        _pixmap_to_pil(self.workspace.view._result).convert("RGB"),
                        None, None, self._last_result, fmt)
                except Exception as exc:
                    _message(self, f"裁剪结果保存失败：{exc}")

    def _set_edit_locked(self, locked):
        self.editing = locked
        self.repair.setEnabled(not locked)
        self.settings.setEnabled(not locked)
        for button in self.nav_buttons:
            button.setEnabled(not locked)

    def closeEvent(self, e):
        if self._video_batch_worker is not None:
            self._video_batch_worker.cancel()
            if not self._video_batch_worker.wait(8000):
                self._closing = True
                e.ignore()
                return
        if self._video_worker is not None:
            self._video_worker.cancel()
            if not self._video_worker.wait(5000):
                self._closing = True
                e.ignore()
                return
        if self._export_worker is not None:
            self._export_worker.cancel()
            if not self._export_worker.wait(5000):
                self._closing = True
                e.ignore()
                return
        if not self.settings.wait_for_cache():
            self._closing = True
            e.ignore()
            return
        if self.worker:
            self.worker.cancel()
            if MAC:
                self._closing = True
                e.ignore()
                return
            self.worker.wait(3000)
        e.accept()


def run(hw):
    app = QApplication.instance() or QApplication([])
    app.setWindowIcon(QIcon(str(ICON)))
    win = MainWindow(hw)
    win.set_theme("light")
    win.show()
    return app, win
