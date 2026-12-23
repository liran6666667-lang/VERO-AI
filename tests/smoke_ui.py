"""Offscreen UI + end-to-end smoke test, with screenshots under work/out/shots."""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "tests" / "fixtures" / "demo.png"
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtCore import (  # noqa: E402
    QEvent, QMimeData, QPoint, QPointF, QRectF, QSize, QThread, QUrl, Qt,
)
from PySide6.QtGui import (  # noqa: E402
    QColor, QDragEnterEvent, QFocusEvent, QFont, QFontMetrics, QMouseEvent,
    QPixmap, QWheelEvent,
)
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QGroupBox, QLabel, QPushButton, QScrollArea, QWidget,
)

from app.hardware import detect  # noqa: E402
from app import mac_runtime  # noqa: E402
from app.ui import (  # noqa: E402
    PANEL_RADIUS, PREVIEW_CONTROL_HEIGHT, THEMES, UI_RADIUS, ComparisonView,
    HoverTip, MainWindow, ProgressPanel, RingProgress, VeroDialog,
)


def drag_event():
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(DEMO))])
    ev = QDragEnterEvent(QPoint(10, 10), Qt.CopyAction, mime,
                         Qt.LeftButton, Qt.NoModifier)
    ev._mime = mime  # keep QMimeData alive for the event lifetime
    return ev


def contrast_ratio(foreground, background):
    def luminance(color):
        channels = [v / 255 for v in QColor(color).getRgb()[:3]]
        channels = [
            v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
            for v in channels
        ]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    light, dark = sorted((luminance(foreground), luminance(background)),
                         reverse=True)
    return (light + 0.05) / (dark + 0.05)


def main():
    assert hasattr(mac_runtime.Worker, "active_backend")
    app = QApplication.instance() or QApplication([])
    out_dir = ROOT / "work" / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    shots = out_dir / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    win = MainWindow(detect())
    win.set_theme("dark")
    win.resize(1280, 820)
    win.show()
    app.processEvents()
    app.processEvents()
    assert win.workspace.reselect_btn.height() == PREVIEW_CONTROL_HEIGHT
    assert win.workspace.reset_btn.height() == PREVIEW_CONTROL_HEIGHT
    assert win.gpu_enabled
    assert win.settings.gpu_on.isChecked()
    assert not hasattr(win.repair, "gpu_box")
    assert not hasattr(win.interpolate, "gpu_box")
    assert not hasattr(win.upscale, "gpu_box")

    cv = ComparisonView()
    cv.resize(220, 120)
    cv.show()
    app.processEvents()
    orig = QPixmap(50, 50)
    orig.fill(Qt.red)
    res = QPixmap(50, 50)
    res.fill(Qt.green)
    cv.set_original(orig)
    cv.set_result(res)
    cv.fit()
    app.processEvents()
    comp = cv.grab().toImage()
    image_y = cv._pan.y()
    image_h = cv._orig.height() * cv._zoom
    divider_x = cv._pan.x() + cv._orig.width() * cv._zoom * cv._div
    for y in (image_y + 3, image_y + image_h - 4):
        line = comp.pixelColor(round(divider_x), round(y))
        assert min(line.red(), line.green(), line.blue()) > 220, line.getRgb()
    assert cv._div_y == 0.5
    move_pos = QPointF(cv._pan.x() + 8, image_y + image_h * 0.75)
    QApplication.sendEvent(cv, QMouseEvent(
        QEvent.MouseMove, move_pos, QPointF(cv.mapToGlobal(move_pos.toPoint())),
        Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    app.processEvents()
    assert cv._div_y == 0.5
    handle_pos = QPointF(divider_x, image_y + image_h * 0.5)
    QApplication.sendEvent(cv, QMouseEvent(
        QEvent.MouseButtonPress, handle_pos,
        QPointF(cv.mapToGlobal(handle_pos.toPoint())),
        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    move_pos = QPointF(divider_x + 8, image_y + image_h * 0.25)
    QApplication.sendEvent(cv, QMouseEvent(
        QEvent.MouseMove, move_pos, QPointF(cv.mapToGlobal(move_pos.toPoint())),
        Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    app.processEvents()
    assert cv._div > 0.5
    assert abs(cv._div_y - 0.25) < 0.03, cv._div_y
    QApplication.sendEvent(cv, QMouseEvent(
        QEvent.MouseButtonRelease, move_pos,
        QPointF(cv.mapToGlobal(move_pos.toPoint())),
        Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
    cv.reset_view()
    app.processEvents()

    edit_view = ComparisonView()
    edit_view.resize(260, 180)
    edit_view.show()
    edit_orig = QPixmap(100, 80)
    edit_orig.fill(Qt.blue)
    edit_result = QPixmap(200, 160)
    edit_result.fill(Qt.green)
    edit_view.set_original(edit_orig)
    edit_view.set_result(edit_result)
    assert edit_view.enter_edit()
    assert edit_view._crop.toRect() == edit_view._orig.rect()
    edit_view._crop_rect_start = QRectF(edit_view._orig.rect())
    edit_view._crop_start = QPointF(0, 0)
    edit_view._resize_crop("se", QPointF(60, 40))
    custom_crop = QRectF(edit_view._crop)
    edit_view.set_crop_aspect(1.0)
    assert abs(edit_view._crop.width() - edit_view._crop.height()) < 0.01
    edit_view.set_crop_aspect(None)
    assert edit_view._crop == custom_crop
    edit_view._crop = QRectF(10, 10, 50, 40)
    edit_view.confirm_edit()
    assert edit_view._orig.size() == QSize(50, 40)
    assert edit_view._result.size() == QSize(100, 80)
    edit_view.close()

    ring = RingProgress()
    assert (ring.width(), ring.height()) == (84, 84)
    assert ring.STROKE == 12
    ring.begin()
    assert not ring._timer.isActive()
    assert ring._target == 0 and ring._value == 0
    assert ring._count_text == ""
    ring.set_progress(1, 4)
    assert ring._timer.timerType() == Qt.PreciseTimer
    assert ring._timer.interval() == 10
    assert ring._timer.isActive()
    assert ring._target == 0.25
    assert ring._count_text == "1/4"
    ring._tick()
    assert 0 < ring._value < 0.25
    for _ in range(80):
        ring._tick()
    assert ring._value == 0.25
    assert not ring._timer.isActive()
    ring.set_progress(3, 4)
    assert ring._target == 0.75
    assert ring._count_text == "3/4"
    for _ in range(80):
        ring._tick()
    assert ring._value == 0.75
    ring.set_progress(4, 4)
    assert ring._target == 1.0
    assert ring._count_text == "4/4"
    for _ in range(80):
        ring._tick()
    assert ring._value == 1.0

    large_ring = RingProgress()
    large_ring.set_progress(1440, 4320)
    large_ring.show()
    app.processEvents()
    large_ring.grab()
    font = QFont(large_ring.font())
    font.setPixelSize(large_ring._count_font_size)
    metrics = QFontMetrics(font)
    inner_width = (
        large_ring.width()
        - 2 * (3 + large_ring.STROKE / 2)
        - large_ring.STROKE
    )
    assert metrics.horizontalAdvance(large_ring._count_text) <= inner_width
    assert metrics.height() <= inner_width
    large_ring.close()

    huge_ring = RingProgress()
    huge_ring.set_progress(345600, 345600)
    huge_ring.show()
    app.processEvents()
    huge_ring.grab()
    font = QFont(huge_ring.font())
    font.setPixelSize(huge_ring._count_font_size)
    metrics = QFontMetrics(font)
    inner_width = (
        huge_ring.width()
        - 2 * (3 + huge_ring.STROKE / 2)
        - huge_ring.STROKE
        - 10
    )
    assert metrics.horizontalAdvance(huge_ring._count_text) <= inner_width
    assert metrics.height() <= huge_ring.height() - 2 * (
        3 + huge_ring.STROKE / 2
    ) - huge_ring.STROKE - 4
    huge_ring.close()

    stable_ring = RingProgress()
    stable_ring.set_progress(9, 364)
    stable_ring.show()
    app.processEvents()
    stable_ring.grab()
    stable_size = stable_ring._count_font_size
    stable_ring.set_progress(148, 364)
    app.processEvents()
    stable_ring.grab()
    assert stable_ring._count_font_size == stable_size
    stable_ring.set_progress(1, 24)
    app.processEvents()
    stable_ring.grab()
    assert stable_ring._count_font_size == stable_size
    stable_ring.close()

    status_panel = ProgressPanel(None)
    status_panel.set_status(
        "批量 1/2 · 应用转场与重复帧保护 · 剩余约 00:23"
    )
    assert "剩余约 00:23" in status_panel.label.text()
    assert QFontMetrics(status_panel.label.font()).horizontalAdvance(
        status_panel.label.text()
    ) <= status_panel.label.width()
    status_panel.close()

    def at(rx):
        return comp.pixelColor(
            int(cv._pan.x() + cv._orig.width() * cv._zoom * rx),
            int(cv._pan.y() + cv._orig.height() * cv._zoom / 2))

    left, right = at(0.25), at(0.75)
    assert left.red() > 150 and left.green() < 100, left.getRgb()
    assert right.green() > 150 and right.red() < 100, right.getRgb()
    cv.close()

    dlg = VeroDialog(win, "测试消息")
    assert dlg.objectName() == "veroDialog"
    assert (dlg.width(), dlg.height()) == (280, 190)
    assert dlg.minimumSize() == dlg.maximumSize()
    ok_btn = next(b for b in dlg.findChildren(QPushButton) if b.text() == "确定")
    assert ok_btn.focusPolicy() == Qt.TabFocus
    assert (ok_btn.width(), ok_btn.height()) == (88, 38)
    assert dlg.isModal()
    dlg.show()
    app.processEvents()
    pc = win.frameGeometry().center()
    dc = dlg.frameGeometry().center()
    assert abs(pc.x() - dc.x()) <= 2 and abs(pc.y() - dc.y()) <= 2
    dlg2 = VeroDialog(win.settings, "面板内的对话框")
    dlg2.show()
    app.processEvents()
    c2 = dlg2.frameGeometry().center()
    assert abs(pc.x() - c2.x()) <= 2 and abs(pc.y() - c2.y()) <= 2, (pc, c2)
    dlg2.reject()
    dlg.grab().save(str(ROOT / "work" / "out" / "dialog.png"))
    dlg.reject()

    assert abs(win.left_panel.width() / win.width() - 0.25) < 0.01
    assert not win.workspace.info.isVisibleTo(win)
    assert not win.workspace.undo_btn.isVisibleTo(win)
    canvas = win.workspace.canvas
    assert canvas.objectName() == "canvasSurface"
    assert canvas.layout().contentsMargins().left() == 8
    assert win.workspace.toolbar.height() == PREVIEW_CONTROL_HEIGHT + 16
    divider = win.findChild(QWidget, "divider")
    assert divider is not None and divider.width() == 1
    card = win.workspace.drop.card
    assert card.graphicsEffect() is None
    assert abs((card.x() + card.width() / 2) - win.workspace.drop.width() / 2) <= 1
    assert abs((card.y() + card.height() / 2) - win.workspace.drop.height() / 2) <= 1
    for name, minimum in (("dark", 10), ("light", 0)):
        t = THEMES[name]
        diff = abs(QColor(t["surface2"]).lightness() - QColor(t["bg"]).lightness())
        assert diff >= minimum, (name, diff)
    assert THEMES["dark"]["btn_fg"] == "#f4f4f6"
    assert THEMES["light"]["btn_fg"] == "#18181a"
    assert THEMES["light"]["button"] == "#f3f3f6"
    assert "tool_hi" in THEMES["dark"] and "tool_hi" in THEMES["light"]
    assert THEMES["dark"]["shadow_rgb"] == (255, 255, 255)
    assert THEMES["light"]["shadow_rgb"] == (0, 0, 0)
    assert THEMES["dark"]["button"] != THEMES["dark"]["surface2"]
    assert UI_RADIUS == 10 and PANEL_RADIUS == 18
    for theme in THEMES.values():
        assert contrast_ratio(theme["fg"], theme["surface"]) >= 4.5
        assert contrast_ratio(theme["faint"], theme["surface"]) >= 4.5
        assert contrast_ratio(theme["faint"], theme["surface2"]) >= 4.5
        assert contrast_ratio(theme["faint"], theme["sidebar"]) >= 4.5
        assert contrast_ratio(theme["primary_text"], theme["primary"]) >= 4.5
    focus_failures = [
        (button.text(), button.focusPolicy())
        for button in win.findChildren(QPushButton)
        if button.focusPolicy() != Qt.TabFocus
    ]
    assert not focus_failures, focus_failures
    QApplication.sendEvent(
        win.nav_set, QFocusEvent(QEvent.FocusIn, Qt.TabFocusReason))
    app.processEvents()
    assert win.nav_set.property("keyboardFocus") is True
    QTest.mouseClick(win.nav_set, Qt.LeftButton)
    app.processEvents()
    assert win.nav_set.property("keyboardFocus") is False
    win.nav_fix.click()
    app.processEvents()
    nav = win.findChild(QWidget, "navBar")
    assert nav is not None
    assert all(button.width() == win.nav_fix.width()
               for button in win.nav_buttons)
    nav_pos = nav.mapTo(win, QPoint(0, 0))
    fix_pos = win.nav_fix.mapTo(win, QPoint(0, 0))
    last_pos = win.nav_buttons[-1].mapTo(win, QPoint(0, 0))
    last_button = win.nav_buttons[-1]
    margins = {
        fix_pos.y() - nav_pos.y(),
        fix_pos.x() - nav_pos.x(),
        (nav_pos.y() + nav.height()) - (fix_pos.y() + win.nav_fix.height()),
        (nav_pos.x() + nav.width()) - (last_pos.x() + last_button.width()),
    }
    assert margins == {3}, margins
    assert win.nav_fix.focusPolicy() == Qt.TabFocus
    assert win.nav_set.focusPolicy() == Qt.TabFocus
    version_label = next(label for label in win.findChildren(QLabel)
                         if label.objectName() == "brandVersion")
    assert version_label.text() == "1.0"
    content_w = win.left_panel.width() - 36
    assert abs(nav.width() / content_w - 1.0) < 0.05, (nav.width(), content_w)
    nav_x = nav.mapTo(win, QPoint(0, 0)).x()
    expect_x = win.left_panel.mapTo(win, QPoint(0, 0)).x() + (
        win.left_panel.width() - nav.width()) / 2
    assert abs(nav_x - expect_x) < 8, (nav_x, expect_x)
    assert "DirectML" in win.chip.text() or "CPU" in win.chip.text()
    dot_img = win.chip.dot.grab().toImage()
    alphas = []
    greens = []
    for y in range(dot_img.height()):
        for x in range(dot_img.width()):
            c = dot_img.pixelColor(x, y)
            if c.alpha() > 0:
                alphas.append(c.alpha())
                greens.append((c.red(), c.green()))
    assert alphas and max(greens, key=lambda v: v[1])[1] > 150
    first_alpha = dot_img.pixelColor(6, 6).alpha()
    for _ in range(12):
        win.chip.dot._tick()
    app.processEvents()
    second = win.chip.dot.grab().toImage()
    assert second.pixelColor(6, 6).alpha() != first_alpha
    p_reselect = win.workspace.reselect_btn.mapTo(win, QPoint(0, 0))
    p_reset = win.workspace.reset_btn.mapTo(win, QPoint(0, 0))
    assert p_reselect.y() == p_reset.y()
    assert p_reselect.x() < p_reset.x()
    win.resize(1920, 1080)
    app.processEvents()
    assert abs(win.left_panel.width() / win.width() - 0.25) < 0.01
    win.resize(1280, 820)
    app.processEvents()

    win.grab().save(str(shots / "repair-dark.png"))

    win.nav_set.click()
    app.processEvents()
    assert not hasattr(win.settings, "table")
    assert not hasattr(win.settings, "dl_btn")
    assert not hasattr(win.repair, "manage")
    assert all(g.title() not in ("性能", "软件设置")
               for g in win.settings.findChildren(QGroupBox))
    hwbox = win.settings.findChild(QWidget, "hwBox")
    assert hwbox is not None
    assert win.settings.gpu_bar.width() == hwbox.width()
    clear_btn = next(b for b in win.settings.findChildren(QPushButton)
                     if b.text() == "清空日志与缓存")
    assert clear_btn.width() == hwbox.width()
    assert not hasattr(win.settings, "mem_on_btn")
    assert win.repair.mem_off_btn.isChecked()
    assert not win.repair.mem_on()
    win.repair.mem_on_btn.click()
    assert win.repair.mem_on()
    win.repair.mem_off_btn.click()
    assert not win.repair.mem_on()
    texts = [l.text() for l in win.settings.findChildren(QLabel)]
    assert "版本信息" in texts and "VERO 1.0" in texts
    assert "开发者" in texts and "吟年" in texts
    for lbl in win.settings.findChildren(QLabel):
        if "驱动" in lbl.text():
            assert "\n" in lbl.text()
    cpu_label = next((l for l in win.settings.findChildren(QLabel)
                      if "核 /" in l.text()), None)
    if cpu_label is not None:
        assert "\n" in cpu_label.text()
    hw_grid = hwbox.layout()
    assert hw_grid.columnMinimumWidth(0) == 64
    theme_bar = win.settings.findChild(QWidget, "themeBar")
    assert theme_bar is not None and theme_bar.width() == hwbox.width()
    assert abs(win.settings.theme_light.width()
               - win.settings.theme_dark.width()) <= 1
    tpos = theme_bar.mapTo(win, QPoint(0, 0))
    lpos = win.settings.theme_light.mapTo(win, QPoint(0, 0))
    dpos = win.settings.theme_dark.mapTo(win, QPoint(0, 0))
    tm = {
        lpos.y() - tpos.y(),
        lpos.x() - tpos.x(),
        (tpos.y() + theme_bar.height())
        - (dpos.y() + win.settings.theme_dark.height()),
        (tpos.x() + theme_bar.width())
        - (dpos.x() + win.settings.theme_dark.width()),
    }
    assert tm == {3}, tm
    assert win.settings.theme_light.focusPolicy() == Qt.TabFocus
    assert win.settings.theme_dark.focusPolicy() == Qt.TabFocus
    win.settings.theme_light.click()
    app.processEvents()
    assert win.theme == "light"
    win.settings.theme_dark.click()
    app.processEvents()
    assert win.theme == "dark"
    assert win.settings.findChildren(QWidget, "settingsCard")
    assert not win.settings.findChildren(QScrollArea)
    win.grab().save(str(shots / "settings-dark.png"))

    win.set_theme("light")
    app.processEvents()
    win.grab().save(str(shots / "settings-light.png"))
    win.nav_fix.click()
    app.processEvents()
    win.grab().save(str(shots / "repair-light.png"))
    win.repair.scene.showPopup()
    app.processEvents()
    win._combo_overlay.grab().save(str(shots / "popup-light.png"))
    win._combo_overlay.close_popup()
    win.set_theme("dark")
    app.processEvents()

    r = win.repair
    assert r.model.itemText(0) == "VERO 通用增强"
    assert r.model.count() == 8
    model_icons = [r.model.itemIcon(i) for i in range(r.model.count())]
    assert all(not icon.isNull() for icon in model_icons)
    assert len({icon.cacheKey() for icon in model_icons}) == 8
    for path in sorted((ROOT / "app" / "assets" / "model_icons").glob("*.png")):
        with Image.open(path) as icon_image:
            alpha_box = icon_image.convert("RGBA").getchannel("A").getbbox()
        left, top, right, bottom = alpha_box
        assert left == top and left in (5, 6)
        assert (96 - right, 96 - bottom) == (left, top), (path.name, alpha_box)
    for i in range(r.model.count()):
        r.model.setCurrentIndex(i)
        assert [r.scale.itemData(j) for j in range(r.scale.count())] == [1, 2, 3, 4]
    r.model.setCurrentIndex(0)
    assert r.model.itemText(r.model.findData("gfpgan")) == "VERO 人像修复"
    assert r.model.itemText(r.model.findData("codeformer")) == "VERO 人像修复 Pro"
    assert r.strength.value() == 1
    assert r.strength_val.text() == "30%"
    assert r.strength_tag.text() == "普通"
    assert r.perf.currentText() == "最强"
    assert r.options()["tile"] == 128
    assert r.scale.currentData() == 2
    assert r.perf.isEnabled() and r.mem_on_btn.isEnabled()
    assert not r.src_res.isVisibleTo(win)
    s = r.strength
    assert s.PERCENTS == [0, 30, 70, 100]
    assert s.TITLES == ["原图", "普通", "推荐", "Ultra"]
    assert s.SPEED_SCALE == [1.0, 1.0, 1.8, 2.8]
    assert s.PARTICLE_COUNTS == [30, 60, 90, 120]
    assert s._timer.timerType() == Qt.PreciseTimer
    assert s._timer.interval() == 10
    assert s._timer.isActive()
    s._hover_dot = 2
    for _ in range(20):
        s._tick()
    assert s._dot_scale > 1.25
    s._hover_dot = None
    for _ in range(60):
        s._tick()
    assert abs(s._dot_scale - 1.0) < 0.02
    station_x = 12 + (1 / s.maximum()) * (s.width() - 24)
    assert s._station_at(int(station_x)) == 1
    x0 = s._particles[0][0]
    s._tick()
    assert s._particles[0][0] != x0
    assert s.height() >= 36
    assert len(s._particles) == 120
    s.setValue(1)
    assert s.particle_count() == 60
    s.setValue(2)
    assert s.particle_count() == 90
    s.setValue(3)
    assert s.particle_count() == 120
    s.setValue(1)
    s._particles[0][0] = 0.5
    s._tick()
    step_normal = s._particles[0][0] - 0.5
    s.setValue(3)
    s._particles[0][0] = 0.5
    s._tick()
    step_ultra = s._particles[0][0] - 0.5
    assert step_ultra > step_normal * 2
    s.setValue(1)
    assert r.strength_val.text() == "30%"
    assert s.percent() == 30
    assert r.strength_tag.text() == "普通"
    s.setValue(2)
    assert r.strength_tag.text() == "推荐"
    assert s.title() == "推荐"
    strength_label = next(l for l in r.findChildren(QLabel) if l.text() == "修复强度")
    assert (strength_label.mapTo(win, QPoint(0, 0)).y()
            == r.strength_tag.mapTo(win, QPoint(0, 0)).y())
    tag_right = r.strength_tag.mapTo(win, QPoint(r.strength_tag.width(), 0)).x()
    slider_right = r.strength.mapTo(win, QPoint(r.strength.width(), 0)).x()
    assert abs(tag_right - slider_right) <= 8, (tag_right, slider_right)
    assert THEMES["dark"]["dot"] == "#0b0b0d"
    assert THEMES["light"]["dot"] == "#ffffff"

    def slider_image(widget):
        pix = QPixmap(widget.size())
        pix.fill(QColor(THEMES[win.theme]["sidebar"]))
        widget.render(pix)
        return pix.toImage()

    s.setValue(0)
    for _ in range(80):
        s._tick()
    app.processEvents()
    sim = slider_image(s)
    track_center = sim.height() - 18
    left_px = sim.pixelColor(1, track_center)
    assert abs(left_px.lightness()
               - QColor(THEMES["dark"]["surface2"]).lightness()) <= 10
    xs = [x for y in range((sim.height() - 24) // 2,
                           (sim.height() - 24) // 2 + 24)
          for x in range(sim.width())
          if sim.pixelColor(x, y).lightness() > 200]
    assert xs and min(xs) <= 4

    s.setValue(3)
    for _ in range(80):
        s._tick()
    app.processEvents()
    sim = slider_image(s)
    xs = [x for y in range((sim.height() - 24) // 2,
                           (sim.height() - 24) // 2 + 24)
          for x in range(sim.width())
          if sim.pixelColor(x, y).lightness() > 200]
    assert xs and max(xs) >= sim.width() - 4

    s.setValue(1)
    for _ in range(80):
        s._tick()
    app.processEvents()
    low = slider_image(s)
    lw, lh = low.width(), low.height()
    top = (lh - 24) // 2
    bottom = top + 24

    def inside_track(x, y):
        if not (0 <= x < lw and top <= y <= bottom):
            return False
        cx = min(max(x, 12), lw - 12)
        cy = min(max(y, top + 12), bottom - 12)
        return (x - cx) ** 2 + (y - cy) ** 2 <= (12 + 1.3) ** 2

    leaks = [(x, y) for y in range(top, bottom + 1) for x in range(lw)
             if not inside_track(x, y) and low.pixelColor(x, y).lightness() > 110]
    assert not leaks, leaks[:5]
    s.setValue(3)
    for _ in range(80):
        s._tick()
    assert abs(s._pos - 1.0) < 0.01
    s.setValue(0)
    s._tick()
    assert 0.0 < s._pos < 1.0
    for _ in range(80):
        s._tick()
    assert abs(s._pos) < 0.01
    s._hover = True
    for _ in range(40):
        s._tick()
    assert s._scale > 1.1
    s._dragging = True
    s._hover = False
    s._tick()
    assert s._scale > 1.1
    s._dragging = False
    for _ in range(80):
        s._tick()
    assert abs(s._scale - 1.0) < 0.02
    tip = HoverTip(win)
    tip.show_for(r.browse, r.browse._tip_text)
    app.processEvents()
    assert tip.isVisible()
    assert tip.grab().toImage().pixelColor(0, 0).alpha() == 0
    tip.hide()
    p_scale = r.scale.mapTo(win, QPoint(0, 0))
    p_fmt = r.fmt.mapTo(win, QPoint(0, 0))
    assert p_scale.y() == p_fmt.y(), (p_scale, p_fmt)
    assert p_scale.x() < p_fmt.x(), (p_scale, p_fmt)
    p_perf = r.perf.mapTo(win, QPoint(0, 0))
    p_save = r.browse.mapTo(win, QPoint(0, 0))
    assert p_perf.y() == p_save.y(), (p_perf, p_save)
    assert p_perf.x() < p_save.x(), (p_perf, p_save)
    assert not hasattr(r, "gpu_box")
    assert win.settings.gpu_on.isChecked()
    win.settings.gpu_off.click()
    app.processEvents()
    assert not win.gpu_enabled
    assert win.backend == "cpu"
    assert not win.interpolate.options(win.gpu_enabled)["gpu"]
    assert not win.upscale.options(win.gpu_enabled)["gpu"]
    win.settings.gpu_on.click()
    app.processEvents()
    assert win.gpu_enabled
    assert win.backend == win.hw["recommended"]
    assert win.interpolate.options(win.gpu_enabled)["gpu"]
    assert win.upscale.options(win.gpu_enabled)["gpu"]
    r.fmt._hover = True
    r.fmt.update()
    app.processEvents()
    hover_img = r.fmt.grab().toImage()
    hover_light = hover_img.pixelColor(
        hover_img.width() // 2, 5).lightness()
    expected_light = QColor(THEMES[win.theme]["button_hover"]).lightness()
    assert abs(hover_light - expected_light) <= 4, (hover_light, expected_light)
    r.fmt._hover = False
    p_start = r.start.mapTo(win, QPoint(0, 0))
    start_right = p_start.x() + r.start.width()
    gpu_right = r.mem_box.mapTo(win, QPoint(r.mem_box.width(), 0)).x()
    assert abs(start_right - gpu_right) <= 1, (start_right, gpu_right)
    for scene, mid in [("动漫 / 插画", "realesrgan-anime"),
                       ("人脸修复 / 人像", "gfpgan"),
                       ("去噪 / 降噪", "drunet-color"),
                       ("压缩伪影 / JPEG", "drunet-jpeg"),
                       ("实拍照片 / 高噪点", "scunet-real"),
                       ("截图 / 文字", "realesrgan-x2plus"),
                       ("通用 / 照片", "realesrgan-x4plus")]:
        r.scene.setCurrentText(scene)
        assert r.model.currentData() == mid, (scene, r.model.currentData())
        tunable = mid not in ("gfpgan", "scunet-real")
        assert r.perf.isEnabled() is tunable
        assert r.mem_on_btn.isEnabled() is tunable
    r.scene.setCurrentText("通用 / 照片")
    r.scene.showPopup()
    app.processEvents()
    win._combo_overlay.grab().save(str(shots / "popup-dark.png"))
    pop_img = win._combo_overlay.grab().toImage()
    assert abs(pop_img.pixelColor(5, 40).lightness()
               - QColor(THEMES["dark"]["surface"]).lightness()) <= 6
    assert win._combo_overlay.list.count() == r.scene.count()
    assert not win._combo_overlay.list.verticalScrollBar().isVisible()
    assert win._combo_overlay.width() == r.scene.width()
    assert win._combo_overlay.height() == r.scene.count() * 42 + 16
    win._combo_overlay._pick(win._combo_overlay.list.item(0))
    assert r.scene.currentIndex() == 0
    r.scene.showPopup()
    QTest.keyClick(r.scene, Qt.Key_Down)
    assert win._combo_overlay.list.currentRow() == 1
    QTest.keyClick(r.scene, Qt.Key_Return)
    assert r.scene.currentIndex() == 1
    assert not win._combo_overlay.isVisible()
    r.scene.setCurrentIndex(0)
    QTest.mouseClick(r.scene, Qt.LeftButton)
    app.processEvents()
    assert win._combo_overlay.isVisible()
    QTest.mouseClick(r.scene, Qt.LeftButton)
    app.processEvents()
    assert win._combo_overlay.isVisible()  # double-click keeps the list open
    r.scene._opened_at -= 0.25  # beyond the 200 ms guard
    QTest.mouseClick(r.scene, Qt.LeftButton)
    app.processEvents()
    assert not win._combo_overlay.isVisible()
    r.fmt.setCurrentIndex(r.fmt.findText("JPG"))
    win.add_files([str(DEMO)])
    app.processEvents()
    assert r.fmt.currentText() == "PNG"
    assert r.src_res.text() == "320×200"
    assert r.dst_res.text() == "640×400"
    assert r.src_res.alignment() & Qt.AlignHCenter
    assert r.dst_res.alignment() & Qt.AlignHCenter
    assert r.src_res.isVisibleTo(win) and r.arrow.isVisibleTo(win)
    r.scale.setCurrentIndex(r.scale.findData(4))
    assert r.dst_res.text() == "1280×800"
    r.model.setCurrentIndex((r.model.currentIndex() + 1) % r.model.count())
    assert r.scale.currentData() == 2
    assert r.dst_res.text() == "640×400"
    info_pos = win.workspace.info.mapTo(win, QPoint(0, 0))
    toolbar_pos = win.workspace.toolbar.mapTo(win, QPoint(0, 0))
    assert (info_pos.x() - toolbar_pos.x()) == (info_pos.y() - toolbar_pos.y())
    assert win.workspace.undo_btn.isEnabled()
    assert win.workspace.undo_btn.isVisibleTo(win)
    assert win.workspace.undo_btn.height() == win.workspace.info.height()
    preview_buttons = (
        win.workspace.undo_btn, win.workspace.edit_btn,
        win.workspace.restore_btn, win.workspace.cancel_edit_btn,
        win.workspace.confirm_edit_btn, win.workspace.crop_ratio,
        win.workspace.rotate_btn, win.workspace.mirror_btn,
        win.workspace.reselect_btn, win.workspace.reset_btn,
    )
    preview_heights = {button.text() if hasattr(button, "text") else "比例":
                       button.height() for button in preview_buttons}
    assert all(height == PREVIEW_CONTROL_HEIGHT
               for height in preview_heights.values()), preview_heights
    for theme in ("light", "dark"):
        win.set_theme(theme)
        app.processEvents()
        assert win.workspace.reselect_btn.height() == PREVIEW_CONTROL_HEIGHT
        assert win.workspace.reset_btn.height() == PREVIEW_CONTROL_HEIGHT
    assert win.workspace.crop_ratio._fixed_text == "比例"
    assert win.workspace.crop_ratio.findText("自定义") >= 0
    assert win.workspace.edit_btn.isVisibleTo(win)
    assert win.workspace.edit_btn.height() == win.workspace.undo_btn.height()
    assert (win.workspace.edit_btn.mapTo(win, QPoint(0, 0)).x()
            > win.workspace.undo_btn.mapTo(win, QPoint(0, 0)).x())
    win.workspace.edit_btn.click()
    app.processEvents()
    edit_view = win.workspace.view
    assert win.workspace._editing and edit_view._editing
    assert win.workspace.cancel_edit_btn.isVisibleTo(win)
    assert win.workspace.confirm_edit_btn.isVisibleTo(win)
    assert win.workspace.crop_ratio.isVisibleTo(win)
    assert win.workspace.rotate_btn.isVisibleTo(win)
    assert win.workspace.mirror_btn.isVisibleTo(win)
    assert not win.workspace.edit_btn.isEnabled()
    assert not win.workspace.undo_btn.isEnabled()
    assert not win.workspace.reselect_btn.isEnabled()
    assert not win.workspace.reset_btn.isEnabled()
    assert not win.repair.isEnabled()
    assert not win.settings.isEnabled()
    assert not any(button.isEnabled() for button in win.nav_buttons)
    assert edit_view._crop.toRect() == edit_view._orig.rect()
    left_edit_buttons = [
        win.workspace.undo_btn, win.workspace.edit_btn,
        win.workspace.cancel_edit_btn, win.workspace.confirm_edit_btn,
    ]
    right_edit_buttons = [
        win.workspace.crop_ratio, win.workspace.rotate_btn,
        win.workspace.mirror_btn, win.workspace.reselect_btn,
        win.workspace.reset_btn,
    ]
    left_edit_buttons.sort(key=lambda widget: widget.x())
    right_edit_buttons.sort(key=lambda widget: widget.x())
    left_gaps = [b.x() - (a.x() + a.width())
                 for a, b in zip(left_edit_buttons, left_edit_buttons[1:])]
    right_gaps = [b.x() - (a.x() + a.width())
                  for a, b in zip(right_edit_buttons, right_edit_buttons[1:])]
    assert all(gap == 8 for gap in left_gaps), left_gaps
    assert all(gap == 8 for gap in right_gaps), right_gaps
    pan_before = QPointF(edit_view._pan)
    press = QPointF(edit_view.width() / 2, edit_view.height() / 2)
    QApplication.sendEvent(edit_view, QMouseEvent(
        QEvent.MouseButtonPress, press,
        QPointF(edit_view.mapToGlobal(press.toPoint())),
        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    move = press - QPointF(20, 10)
    QApplication.sendEvent(edit_view, QMouseEvent(
        QEvent.MouseMove, move, QPointF(edit_view.mapToGlobal(move.toPoint())),
        Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    app.processEvents()
    assert edit_view._pan == pan_before
    QApplication.sendEvent(edit_view, QMouseEvent(
        QEvent.MouseButtonRelease, move,
        QPointF(edit_view.mapToGlobal(move.toPoint())),
        Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
    win.workspace.crop_ratio.showPopup()
    app.processEvents()
    win._combo_overlay.close_popup()
    ratio_idx = win.workspace.crop_ratio.findText("1:1")
    win.workspace.crop_ratio.setCurrentIndex(ratio_idx)
    assert abs(edit_view._crop.width() - edit_view._crop.height()) < 0.01
    custom_idx = win.workspace.crop_ratio.findText("自定义")
    win.workspace.crop_ratio.setCurrentIndex(custom_idx)
    assert edit_view._crop_ratio is None
    old_size = edit_view._orig.size()
    win.workspace.rotate_btn.click()
    assert edit_view._orig.size() == QSize(old_size.height(), old_size.width())
    win.workspace.mirror_btn.click()
    win.workspace.cancel_edit_btn.click()
    app.processEvents()
    assert not win.workspace._editing
    assert edit_view._orig.size() == old_size
    assert win.repair.isEnabled() and win.settings.isEnabled()
    win.workspace.edit_btn.click()
    app.processEvents()
    edit_view._crop = QRectF(10, 10, 100, 80)
    win.workspace.confirm_edit_btn.click()
    app.processEvents()
    assert edit_view._orig.size() == QSize(100, 80)
    assert win._edited_source.size == (100, 80)
    assert win.repair.src_res.text() == "100×80"
    assert not win.workspace.crop_ratio.isVisibleTo(win)
    assert win.workspace.edit_btn.isVisibleTo(win)
    expected_x = (edit_view.width() - edit_view._orig.width() * edit_view._zoom) / 2
    expected_y = (edit_view.height() - edit_view._orig.height() * edit_view._zoom) / 2
    assert abs(edit_view._pan.x() - expected_x) < 1
    assert abs(edit_view._pan.y() - expected_y) < 1
    assert win.workspace.restore_btn.isVisibleTo(win)
    assert win.workspace.restore_btn.height() == win.workspace.edit_btn.height()
    assert (win.workspace.restore_btn.mapTo(win, QPoint(0, 0)).x()
            > win.workspace.edit_btn.mapTo(win, QPoint(0, 0)).x())
    left_normal_buttons = [
        win.workspace.undo_btn, win.workspace.edit_btn,
        win.workspace.restore_btn,
    ]
    right_normal_buttons = [
        win.workspace.reselect_btn, win.workspace.reset_btn,
    ]
    left_normal_buttons.sort(key=lambda widget: widget.x())
    right_normal_buttons.sort(key=lambda widget: widget.x())
    left_normal_gaps = [b.x() - (a.x() + a.width())
                        for a, b in zip(left_normal_buttons, left_normal_buttons[1:])]
    right_normal_gaps = [b.x() - (a.x() + a.width())
                         for a, b in zip(right_normal_buttons,
                                         right_normal_buttons[1:])]
    assert all(gap == 8 for gap in left_normal_gaps), left_normal_gaps
    assert all(gap == 8 for gap in right_normal_gaps), right_normal_gaps
    workspace_right = win.workspace.mapTo(win, QPoint(win.workspace.width(), 0)).x()
    reset_right = win.workspace.reset_btn.mapTo(
        win, QPoint(win.workspace.reset_btn.width(), 0)).x()
    assert 0 <= workspace_right - reset_right <= 32
    win.workspace.restore_btn.click()
    app.processEvents()
    assert edit_view._orig.size() == QSize(320, 200)
    assert win._edited_source is None
    assert win.repair.src_res.text() == "320×200"
    assert not win.workspace.restore_btn.isVisibleTo(win)
    win.workspace.undo_btn.click()
    app.processEvents()
    assert win.workspace.stack.currentWidget() is win.workspace.drop
    assert not win.workspace.info.isVisibleTo(win)
    assert not win.workspace.undo_btn.isVisibleTo(win)
    assert not r.start.isEnabled()
    assert win.current is None
    assert win._edited_source is None
    assert not r.src_res.isVisibleTo(win)
    win.add_files([str(DEMO)])
    app.processEvents()
    assert win.workspace.stack.currentWidget() is win.workspace.view
    assert r.start.isEnabled()
    assert win.workspace.info.isVisibleTo(win)
    assert not hasattr(win.workspace, "import_btn")
    assert not hasattr(win.workspace, "zoom_slider")
    assert win.workspace.reset_btn.text() == "复位"
    view = win.workspace.view
    win.resize(1500, 900)
    app.processEvents()
    ex = (view.width() - view._orig.width() * view._zoom) / 2
    ey = (view.height() - view._orig.height() * view._zoom) / 2
    assert abs(view._pan.x() - ex) < 1 and abs(view._pan.y() - ey) < 1
    view.fit()
    app.processEvents()
    z_fit = view._zoom
    assert abs(view._fit_zoom - z_fit) < 1e-9
    pos = QPointF(300, 260)
    before = QPointF((pos.x() - view._pan.x()) / view._zoom,
                     (pos.y() - view._pan.y()) / view._zoom)
    ev = QWheelEvent(pos, QPointF(view.mapToGlobal(pos.toPoint())), QPoint(0, 0),
                     QPoint(0, 120), Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
    QApplication.sendEvent(view, ev)
    app.processEvents()
    after = QPointF((pos.x() - view._pan.x()) / view._zoom,
                    (pos.y() - view._pan.y()) / view._zoom)
    assert abs(before.x() - after.x()) < 0.5 and abs(before.y() - after.y()) < 0.5
    assert view._zoom > z_fit
    zoom_in = view._zoom
    ev_down = QWheelEvent(pos, QPointF(view.mapToGlobal(pos.toPoint())), QPoint(0, 0),
                          QPoint(0, -120), Qt.NoButton, Qt.NoModifier,
                          Qt.ScrollUpdate, False)
    QApplication.sendEvent(view, ev_down)
    app.processEvents()
    assert z_fit <= view._zoom < zoom_in
    for _ in range(10):
        QApplication.sendEvent(view, ev_down)
    app.processEvents()
    assert abs(view._zoom - z_fit) < 1e-6  # never smaller than the reset size
    r._out_dir = str(ROOT / "work" / "out")

    result = {}

    def on_finished():
        outs = sorted((ROOT / "work" / "out").glob("demo_vero*.png"),
                      key=lambda p: p.stat().st_mtime)
        with Image.open(outs[-1]) as im:
            assert im.size == (640, 400), im.size
        result["path"] = str(outs[-1])
        assert not win.repair.start.isEnabled()
        assert win.workspace.view._result is not None
        fixed_zoom = win.workspace.view._zoom
        ev_down2 = QWheelEvent(QPointF(200, 200), QPointF(0, 0), QPoint(0, 0),
                               QPoint(0, -120), Qt.NoButton, Qt.NoModifier,
                               Qt.ScrollUpdate, False)
        QApplication.sendEvent(win.workspace.view, ev_down2)
        app.processEvents()
        assert win.workspace.view._zoom == fixed_zoom  # repaired: no zoom-out
        assert win.workspace._overlay is None
        assert win.workspace._progress_backdrop is None
        overlays = [
            panel for panel in win.workspace.findChildren(ProgressPanel)
            if panel.isVisibleTo(win)
        ]
        assert len(overlays) == 1, len(overlays)
        assert overlays[0].ring._target == 1.0
        assert overlays[0].ring._done == overlays[0].ring._total
        QTest.qWait(190)
        assert overlays[0].ring._value == 1.0
        QTest.qWait(70)
        assert not any(panel.isVisibleTo(win)
                       for panel in win.workspace.findChildren(ProgressPanel))
        assert win.workspace.view.graphicsEffect() is None
        assert win.workspace.view.isEnabled()
        assert win.workspace.reselect_btn.isEnabled()
        assert win.workspace.restore_btn.isEnabled()
        assert not win.workspace.edit_btn.isEnabled()
        assert win.repair.isEnabled()
        assert win.settings.gpu_on.isEnabled()
        assert win.settings.gpu_off.isEnabled()
        assert win.settings.clear_btn.isEnabled()
        win.add_files([str(DEMO)])
        assert win.repair.start.isEnabled()
        assert win.workspace.reset_btn.isEnabled()
        ev_after = drag_event()
        win.workspace.view.dragEnterEvent(ev_after)
        assert ev_after.isAccepted()
        residue = ROOT / "work" / "out" / "cancel_residue_test.png"
        residue.write_bytes(b"x")
        win._run_output = str(residue)
        win.current = str(DEMO)
        win._cancelled_run = True
        win._on_finished()
        assert not residue.exists()
        assert win.repair.start.isEnabled()
        app.processEvents()
        win.grab().save(str(shots / "result-dark.png"))
        print("ui+process ok:", result["path"])
        app.quit()

    win.start()
    assert win.worker.priority() == QThread.NormalPriority
    assert win.repair.start.graphicsEffect() is None
    assert win.workspace._overlay is not None
    assert win.workspace._overlay.isVisible()
    assert win.workspace.view.graphicsEffect() is None
    assert win.workspace._progress_backdrop is not None
    assert not win.workspace.view.isEnabled()
    assert not win.workspace.reselect_btn.isEnabled()
    assert not win.workspace.edit_btn.isEnabled()
    assert not win.workspace.restore_btn.isEnabled()
    assert not win.repair.isEnabled()
    assert not win.settings.gpu_on.isEnabled()
    assert not win.settings.gpu_off.isEnabled()
    assert not win.repair.mem_on_btn.isEnabled()
    assert not win.settings.clear_btn.isEnabled()
    assert win.settings.theme_light.isEnabled() and win.settings.theme_dark.isEnabled()
    assert win.workspace._overlay.cancel_btn.text() == "取消任务"
    assert (win.workspace._overlay.cancel_btn.width()
            == win.workspace._overlay.ring.width())
    assert win.workspace._overlay.cancel_btn.focusPolicy() == Qt.TabFocus
    assert win.workspace._overlay.cancel_btn.height() == PREVIEW_CONTROL_HEIGHT
    assert not win.workspace.reset_btn.isEnabled()
    ev_busy = drag_event()
    win.workspace.view.dragEnterEvent(ev_busy)
    assert not ev_busy.isAccepted()
    ring_img = win.workspace._overlay.ring.grab().toImage()
    assert ring_img.pixelColor(1, 1).alpha() == 0
    win.grab().save(str(shots / "progress-dark.png"))
    win.worker.finished.connect(on_finished)
    app.exec()
    assert result.get("path")


if __name__ == "__main__":
    main()
