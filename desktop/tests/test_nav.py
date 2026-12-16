"""Sidebar tabs: sections, hiding tabs into 숨긴 항목, and the two dashboards."""
import os

import pytest

from app.core import nav_tabs, settings
from app.core.project import Project


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    p = Project.create(tmp_path / "t.labproj", "t")
    p.add_category("common", "Reagents")
    p.add_category("common", "Antibody")
    p.add_category("personal", "김다은 개인 품목")
    yield p
    p.close()


def test_sections_and_hidden_tabs(isolated):
    p = isolated
    secs = nav_tabs.all_sections(p)
    assert [s.key for s in secs] == ["home", "common", "personal", "sequence"]
    assert [t.key for t in secs[-1].tabs] == ["seq:common", "seq:personal"]
    # 2026-12-10: 나의 오늘 + 연구실 대시보드; 개인 자산 heads Personal Asset; 업무 요청 is a top-bar icon
    assert [t.key for t in secs[0].tabs] == ["dash:me", "dash:common", "schedule", "work",
                                              "reservations", "orders", "budget", "notices", "attendance"]
    assert secs[2].tabs[0].key == "dash:personal" and secs[2].tabs[0].label == "개인 자산"
    assert nav_tabs.collapsed_sections() == {"hidden"}  # 숨긴 항목 starts folded

    nav_tabs.set_tab_hidden("notices", True)
    nav_tabs.set_tab_hidden(nav_tabs.category_key("common", "Antibody"), True)
    shown, hid = nav_tabs.split(nav_tabs.all_sections(p), nav_tabs.hidden_tabs())
    assert [t.label for t in shown[1].tabs] == ["공용 자산 관리", "Reagents"]  # 2026-12-09 row
    assert [t.key for t in hid] == ["notices", "cat:common:Antibody"]  # sidebar order

    nav_tabs.rename_tab("cat:common:Antibody", "cat:common:Antibodies")  # stays hidden after a rename
    assert "cat:common:Antibodies" in nav_tabs.hidden_tabs()
    nav_tabs.set_tab_hidden("notices", False)
    assert nav_tabs.hidden_tabs() == {"cat:common:Antibodies"}


def test_sidebar_and_dashboards(isolated, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from app.ui.main_window import MainWindow
    from app.ui.sidebar import KIND_ROLE, KEY_ROLE

    app = QApplication.instance() or QApplication([])
    p = isolated
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    nav_tabs.set_tab_hidden("schedule", True)
    w = MainWindow(p)

    def rows():
        t = w.sidebar.tree
        out = []
        for i in range(t.topLevelItemCount()):
            head = t.topLevelItem(i)
            out.append((head.data(0, KEY_ROLE), [head.child(j).data(0, KEY_ROLE) for j in range(head.childCount())]))
        return out

    assert rows() == [("home", ["dash:me", "dash:common", "work", "reservations", "orders",
                                "budget", "notices", "attendance"]),
                      ("common", ["assets:common", "cat:common:Reagents", "cat:common:Antibody"]),
                      ("personal", ["dash:personal", "cat:personal:김다은 개인 품목"]),
                      ("sequence", ["seq:common", "seq:personal"]),
                      ("hidden", ["schedule"])]
    assert w.stack.currentWidget() is w.dashboard and w.dashboard.scope == "common"
    w.open_tab("dash:personal")
    assert w.stack.currentWidget() is w.personal_dashboard and w.personal_dashboard.scope == "personal"
    assert w.sidebar.tree.currentItem().data(0, KEY_ROLE) == "dash:personal"
    w.open_tab("schedule")  # a hidden tab still opens from 숨긴 항목
    assert w.stack.currentWidget() is w.schedule_page
    cid = next(c.id for c in p.categories("common") if c.name == "Antibody")
    w.sidebar._set_hidden("cat:common:Antibody", True)
    w.show_category(cid)
    cur = w.sidebar.tree.currentItem()
    assert cur.data(0, KEY_ROLE) == "cat:common:Antibody" and cur.parent().data(0, KEY_ROLE) == "hidden"
    assert cur.data(0, KIND_ROLE) == "tab"
    w.close()


def test_dashboard_assets_only(isolated, monkeypatch):
    """Both dashboards show only the 자산 관리 area: no chips, no 재고 관리/현황, no 최근 변경;
    an old saved dashboard_kind ('managed') is ignored."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QAbstractButton, QApplication
    from app.ui.main_window import MainWindow
    from app.ui.widgets import Segmented

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    data = settings.load_settings()
    data["dashboard_kind"] = "managed"
    data["dashboard_kind_personal"] = "status"
    settings.save_settings(data)
    w = MainWindow(isolated)
    for d in (w.dashboard, w.personal_dashboard):
        d.refresh()
        assert d.kind == "assets" and d.assets.isVisibleTo(d)
        chips = [b.text() for seg in d.findChildren(Segmented) for b in seg.findChildren(QAbstractButton)]
        assert "재고 관리" not in chips and "재고 현황" not in chips
        assert not hasattr(d, "sections") and not hasattr(d, "hist_card") and not hasattr(d, "export_btn")
        d.set_kind("managed")  # old callers: still 자산 관리
        assert d.kind == "assets" and d.assets.isVisibleTo(d)
    assert settings.load_settings()["dashboard_kind"] == "managed"  # left alone, just not used
    w.close()


def test_kind_section_batch_cart(isolated):
    """The kept 재고 관리 widget (no longer on the dashboards): ticked shortages go into the cart at once."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from app.ui.dashboard import KindSection

    app = QApplication.instance() or QApplication([])
    p = isolated
    cat = next(c for c in p.categories("common") if c.name == "Reagents")
    name = p.add_field(cat.id, "Name", role="name")
    qty = p.add_field(cat.id, "Qty", "number", role="quantity")
    low = [p.add_item(cat.id, {name.id: n, qty.id: q}) for n, q in (("PBS", "0"), ("Tris", "1"))]
    p.add_item(cat.id, {name.id: "EDTA", qty.id: "9"})
    sec = KindSection("managed")
    sec.refresh(p, "common")
    got = []
    sec.add_to_cart.connect(got.append)
    assert sec.table.rowCount() == 2 and not sec.cart_btn.isEnabled()
    sec.table.item(0, 0).setCheckState(Qt.Checked)
    assert sec.checked_ids() == [low[0]] and sec.cart_btn.text() == "장바구니에 담기 (1)"
    sec._check_all()
    assert sorted(sec.checked_ids()) == sorted(low)
    sec.cart_btn.click()
    assert sorted(got[0]) == sorted(low) and sec.checked_ids() == []


def test_state_folder_override(tmp_path, monkeypatch):
    """The app's state (token, settings, cache) can live in the project folder."""
    monkeypatch.setenv(settings.STATE_ENV, str(tmp_path / "state"))
    assert settings.user_data_dir() == tmp_path / "state" and (tmp_path / "state").is_dir()
    monkeypatch.delenv(settings.STATE_ENV)
    assert settings.user_data_dir() != tmp_path / "state"


def test_region_boxes(isolated, monkeypatch):
    """RegionLayout 띄운 상자: canvas box + inspector box on the window base; the inspector
    box shows only on pages with an inspector (목록 always, 일정 in the day view or editing)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.ui.main_window import MainWindow
    from app.ui.theme import tokens
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    w = MainWindow(isolated)
    w.show()
    assert tokens.space("region-box-gap") == 10 and tokens.radius("region-box-radius") == 16
    assert w.box_split.handleWidth() == 10 and not w.inspector_box.isVisible()  # dashboard
    w.show_category(isolated.categories("common")[0].id)
    assert w.inspector_box.isVisible() and w.category_page.detail.isVisibleTo(w)
    w.open_tab("schedule")
    w.schedule_page.set_view("month")
    app.processEvents()
    assert not w.inspector_box.isVisible()
    w.schedule_page.set_view("day")
    assert w.inspector_box.isVisible()
    w.close()


def test_sidebar_search_switches_and_returns(isolated, monkeypatch):
    """The sidebar's small search field: typing opens 검색 with 범위 preset to the open list;
    clearing it (or esc) returns to that list. The list's Selects stay in the title row."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication
    from app.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    p = isolated
    cid = p.categories("common")[0].id
    w = MainWindow(p)
    w.show()
    assert not hasattr(w, "search_bar") and not hasattr(w, "in_category")
    assert w.search_edit.window() is w and w.sidebar.isAncestorOf(w.search_edit)
    filters = w.category_page.header.filters
    assert not filters.isVisibleTo(w)
    w.show_category(cid)
    assert filters.isVisibleTo(w) and w.category_page.header.isAncestorOf(w.category_page.group_combo)
    w.search_edit.setText("abc")
    w.run_search()
    assert w.stack.currentWidget() is w.search_page
    assert w.search_page.scope.currentData() == cid      # 범위: the list that was open
    w.search_edit.setText("")
    w.run_search()
    assert w.stack.currentWidget() is w.category_page and w.current_category == cid
    w.search_edit.setText("abc")
    w.run_search()
    app.sendEvent(w.search_edit, QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
    assert w.stack.currentWidget() is w.category_page and w.search_edit.text() == ""
    w.close()


def test_hidden_lists_leave_the_dashboards(isolated):
    from app.core.services.inventory import build_report
    from app.ui.dashboard import hidden_categories
    p = isolated
    nav_tabs.set_tab_hidden(nav_tabs.category_key("personal", "김다은 개인 품목"), True)
    gone = hidden_categories(p)
    assert [c.name for c in p.categories() if c.id in gone] == ["김다은 개인 품목"]
    assert build_report(p, "personal", None, gone).summaries == []
    assert len(build_report(p, "common", None, gone).summaries) == 2
