"""설정 → 화면 모양: translucency and title bar settings, and how the window follows them."""
import os

import pytest

from app.core import chrome_prefs, settings
from app.core.project import Project


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    p = Project.create(tmp_path / "t.labproj", "t")
    p.add_category("common", "Antibody")
    yield p
    p.close()


def test_defaults_are_plan_b(isolated):
    p = chrome_prefs.load()
    assert p["glass"] and p["boxes_glass"]          # B안: sidebar and boxes translucent
    assert p["hide_titlebar"] and p["lights"] == "band"
    assert not p["statusbar"]


def test_clean_drops_bad_values(isolated):
    p = chrome_prefs.clean({"glass": "yes", "sidebar_level": "huge", "lights": "default", "x": 1})
    assert p["glass"] is True and p["sidebar_level"] == "normal" and p["lights"] == "default" and "x" not in p
    chrome_prefs.save({"boxes_glass": False})
    assert chrome_prefs.load()["boxes_glass"] is False
    assert chrome_prefs.reset()["boxes_glass"] is True


def _window(p):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from app.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    return app, MainWindow(p)


def test_window_without_appkit_keeps_stock_frame(isolated):
    app, w = _window(isolated)
    ch = w.chrome
    assert not ch.available                       # tests run without macOS / PyObjC
    assert ch.stylesheet() == ""                  # opaque tokens from base.qss
    assert w.sidebar.title_row.isHidden()         # the Mac title bar stays, no title row
    assert w.statusBar().isHidden()               # no status bar by default
    w.statusBar().showMessage("장바구니에 1개를 담았습니다")
    assert ch.toast.isVisibleTo(w) and "장바구니" in ch.toast.toolTip()
    w.sync_label.setText("☁ 최신 상태")
    assert w.brand_dot.text() == "●" and not w.brand_dot.isHidden()   # the sync line is a dot now
    assert "최신 상태" in w.brand_dot.toolTip()
    w.sync_label.setText("⚠ 동기화하지 못했습니다")
    assert w.brand_dot.text() == "!" and w.toolbar_subtitle.property("error") is True
    w.sync_label.setText("☁ 최신 상태")
    assert w.toolbar_subtitle.property("error") is not True
    ch.set_prefs({**ch.prefs, "statusbar": True})
    assert not w.statusBar().isHidden() and w.brand_dot.isHidden()
    assert chrome_prefs.load()["statusbar"] is True
    w.close()


def test_translucent_faces(isolated, monkeypatch):
    app, w = _window(isolated)
    ch = w.chrome
    monkeypatch.setattr(ch.mac, "ok", True)
    monkeypatch.setattr(ch.mac, "reduce_transparency", lambda: False)
    css = ch.stylesheet()
    assert "#mainArea" in css and "rgba(" in css   # B안: the boxes are translucent too
    ch.prefs = chrome_prefs.clean({"boxes_glass": False})
    css = ch.stylesheet()
    assert "#windowBack" in css and "#mainArea" not in css   # A안: only the window base
    monkeypatch.setattr(ch.mac, "reduce_transparency", lambda: True)
    assert ch.stylesheet() == ""                   # Reduce transparency: opaque
    w.close()


def test_title_row_and_drag_area(isolated, monkeypatch):
    app, w = _window(isolated)
    ch = w.chrome
    monkeypatch.setattr(ch.mac, "ok", True)
    monkeypatch.setattr(ch.mac, "place_lights", lambda *a: None)
    w.show()
    ch.apply(chrome_prefs.DEFAULTS, save=False)
    assert not w.sidebar.title_row.isHidden()
    assert w.sidebar_btn.parentWidget() is w.sidebar.title_row   # the toggle sits beside the lights
    from app.ui.window_chrome import top_row_center
    assert top_row_center() == 26                  # the lights at the native spot, y26 of the top 52
    assert w.sidebar.title_row.height() == 44      # 52 − the tahoe inset 8
    # v6: the toggle is centred on the lights' line (y26 = 8 inset + 18): band [0, 36) of the row
    assert w.sidebar._title_lay.contentsMargins().bottom() == 44 - 2 * (26 - 8)
    assert ch.toggle_center() == 26.0              # no AppKit: the top row's middle
    holder = w.box_split.parentWidget()
    w.toggle_sidebar()                             # sidebar hidden: the boxes' own gap, not the lights'
    assert holder.layout().contentsMargins().left() == 10
    w.toggle_sidebar()
    assert holder.layout().contentsMargins().left() == 0
    ch.apply({**chrome_prefs.DEFAULTS, "hide_titlebar": False}, save=False)
    assert w.sidebar.title_row.isHidden() and w.sidebar_btn.parentWidget() is not w.sidebar.title_row
    w.close()


def test_appearance_dialog_applies_at_once(isolated, monkeypatch):
    app, w = _window(isolated)
    from app.ui.appearance_dialog import AppearanceDialog
    monkeypatch.setattr(w.chrome.mac, "ok", True)
    monkeypatch.setattr(w.chrome.mac, "place_lights", lambda *a: None)
    dlg = AppearanceDialog(w.chrome, w)
    assert dlg.boxes.isChecked() and dlg.hide_bar.isChecked()
    dlg.status.setChecked(True)
    assert chrome_prefs.load()["statusbar"] is True and not w.statusBar().isHidden()
    dlg.boxes_level.buttons["more"].click()
    assert chrome_prefs.load()["boxes_level"] == "more"
    dlg._reset()
    assert chrome_prefs.load() == chrome_prefs.DEFAULTS and not dlg.status.isChecked()
    w.close()


def test_appearance_dialog_without_appkit(isolated):
    app, w = _window(isolated)
    from app.ui.appearance_dialog import AppearanceDialog
    dlg = AppearanceDialog(w.chrome, w)
    assert not dlg.glass.isEnabled() and not dlg.hide_bar.isEnabled() and dlg.status.isEnabled()
    w.close()


def test_toolbar_window_frame(isolated, monkeypatch):
    """v6: the empty unified toolbar is attached only for the "band" lights; without it the
    lights are moved by hand (fallback); with it macOS places them."""
    app, w = _window(isolated)
    ch = w.chrome
    from PySide6.QtCore import Qt
    monkeypatch.setattr(ch.mac, "ok", True)
    calls = []
    monkeypatch.setattr(ch.mac, "set_appearance", lambda *a: None)
    monkeypatch.setattr(ch.mac, "set_glass", lambda *a: True)
    monkeypatch.setattr(ch.mac, "set_titlebar_hidden", lambda hidden, toolbar=True: calls.append(("bar", hidden, toolbar)))
    monkeypatch.setattr(ch.mac, "place_lights", lambda *a: calls.append(("place",) + a))
    monkeypatch.setattr(ch.mac, "native_lights", lambda: calls.append(("native",)))
    ch._shown = True
    ch.mac.toolbar_on = True
    ch._apply_native()
    assert ("bar", True, True) in calls and ("native",) in calls
    assert not any(c[0] == "place" for c in calls)
    calls.clear()
    ch.mac.toolbar_on = False                      # attaching failed: the old manual path
    ch._place_lights()
    assert calls and calls[0][0] == "place" and calls[0][1] == 26
    calls.clear()
    ch.prefs = chrome_prefs.clean({"lights": "default"})
    ch._apply_native()
    assert ("bar", True, False) in calls           # the stock spot: no toolbar
    w.close()


def test_safe_area_padding_off_on_mac(isolated, monkeypatch):
    """Qt pads a full-size-content window by the title bar's safe area; the chrome turns it off
    so the sidebar and the global bar start at the window's top edge."""
    from app.ui import window_chrome
    from PySide6.QtCore import Qt
    monkeypatch.setattr(window_chrome.MacWindow, "__init__",
                        lambda self, wd: (setattr(self, "widget", wd), setattr(self, "ok", True),
                                          setattr(self, "toolbar_on", False), setattr(self, "effect", None))[0])
    app, w = _window(isolated)
    assert not w.testAttribute(Qt.WA_ContentsMarginsRespectsSafeArea)
    w.close()


def test_build_stamps_macos26_sdk():
    from pathlib import Path
    sh = (Path(__file__).parents[1] / "scripts" / "build_macos.sh").read_text()
    assert "vtool -set-build-version macos" in sh and "26.0" in sh and "codesign --force -s -" in sh


def test_folded_sidebar_margins(isolated, monkeypatch):
    """v7: sidebar folded → canvas 10 from the left, right and bottom, 52 from the top; the toggle
    stays in the top row after the traffic lights and unfolds the sidebar again."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QWidget
    app, w = _window(isolated)
    monkeypatch.setattr(w, "_ask_user_once", lambda: None, raising=False)
    ch = w.chrome
    monkeypatch.setattr(ch.mac, "ok", True)
    monkeypatch.setattr(ch.mac, "place_lights", lambda *a: None)
    w.resize(1400, 800)
    w.show()
    ch.apply(chrome_prefs.DEFAULTS, save=False)
    root = w.centralWidget()                       # offscreen has a menu bar above it
    canvas = w.findChild(QWidget, "mainArea")

    def edges(box):
        at = box.mapTo(root, QPoint(0, 0))
        return (at.x(), at.y(), root.width() - at.x() - box.width(), root.height() - at.y() - box.height())

    QTest.qWait(50)
    before = edges(canvas)
    assert before[1:] == (52, 10, 10)
    QTest.mouseClick(w.sidebar_btn, Qt.LeftButton)
    QTest.qWait(50)
    assert w.splitter.sizes()[0] == 0
    assert edges(canvas) == (10, 52, 10, 10)
    btn = w.show_sidebar_btn
    x, y = edges(btn)[:2]
    assert btn.isVisible() and x == ch.mac.lights_width() and y + btn.height() / 2 == 26

    w.inspector_box.show()                         # canvas | 10 | inspector | 10
    QTest.qWait(50)
    insp = edges(w.inspector_box)
    assert edges(canvas)[0] == 10 and insp[2:] == (10, 10)
    assert insp[0] - (edges(canvas)[0] + canvas.width()) == 10
    w.inspector_box.hide()

    QTest.mouseClick(btn, Qt.LeftButton)
    QTest.qWait(50)
    assert w.sidebar.isVisible() and not btn.isVisible() and edges(canvas) == before
    w.close()
