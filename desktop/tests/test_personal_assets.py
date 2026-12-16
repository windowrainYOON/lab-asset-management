"""자산 관리 (Personal Asset): grouping by 종류 / 위치 / 재고 상태, the 마지막 주문 table, edits."""
import os
from datetime import date

import pytest

from app.core import nav_tabs, settings
from app.core import personal_assets as PA
from app.core.project import Project

TODAY = date(2026, 12, 3)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    p = Project.create(tmp_path / "t.labproj", "t")
    p.add_category("common", "Reagents")
    a = p.add_category("personal", "윤가온 개인 품목")
    b = p.add_category("personal", "Kim stuff")
    p.set_meta(f"orderer:{b.id}", "김소담")
    f = {}
    for cat in (a, b):
        f[cat.id] = {
            "name": p.add_field(cat.id, "이름", role="name"),
            "qty": p.add_field(cat.id, "수량", "number", "quantity"),
            "bought": p.add_field(cat.id, "구입일", "date"),
        }
    cls = p.add_field(a.id, "분류")
    loc = p.add_field(a.id, "위치", role="location")
    rows = [("Anti-GAPDH", "0", "항체", "−20 ℃ 2칸", "2026-01-10"),
            ("Anti-actin", "1", "항체", "−20 ℃  2칸", "2026.11.20"),
            ("DAPI", "4", "시약", "4 ℃", ""),
            ("TRIzol", "", "", "", "2026-06-01")]
    ids = {}
    for n, q, k, l, d in rows:
        ids[n] = p.add_item(a.id, {f[a.id]["name"].id: n, f[a.id]["qty"].id: q, cls.id: k, loc.id: l,
                                   f[a.id]["bought"].id: d})
    ids["Q5"] = p.add_item(b.id, {f[b.id]["name"].id: "Q5", f[b.id]["qty"].id: "2"}, subgroup="효소")
    ids["Tips"] = p.add_item(b.id, {f[b.id]["name"].id: "Tips", f[b.id]["qty"].id: "1"}, subgroup="플라스틱")
    yield p, a, b, ids
    p.close()


def test_collect_owner_state_and_dates(lab):
    p, a, b, ids = lab
    assert PA.owners(p) == ["윤가온", "김소담"]
    rows = {r.name: r for r in PA.collect(p)}
    assert rows["Anti-GAPDH"].owner == "윤가온" and rows["Q5"].owner == "김소담"
    assert [rows[n].state for n in ("Anti-GAPDH", "Anti-actin", "DAPI", "TRIzol")] == ["out", "low", "ok", "unknown"]
    assert rows["Anti-actin"].last == "2026-11-20" and rows["DAPI"].last == ""
    # a file without a 분류 column: its sheets are the kinds
    assert rows["Q5"].kind == "효소" and rows["Tips"].kind == "플라스틱"
    assert [r.name for r in PA.collect(p, "김소담")] == ["Q5", "Tips"]


def test_groups(lab):
    p, *_ = lab
    rows = PA.collect(p)
    kinds = PA.groups(rows, "kind")
    assert kinds[0].key == "항체" and kinds[-1].key == PA.NO_KIND  # most 부족+소진 first, blanks last
    assert kinds[0].counts["out"] == 1 and kinds[0].counts["low"] == 1
    assert [r.name for r in kinds[0].top()] == ["Anti-GAPDH", "Anti-actin"]
    locs = PA.groups(rows, "loc")
    assert locs[0].key == "−20 ℃ 2칸" and len(locs[0].rows) == 2  # spacing differences share a box
    assert [g.key for g in PA.groups(rows, "stock")] == ["소진", "부족", "충분", "미확인"]
    assert PA.groups(rows, "last") == []
    assert sum(PA.is_old(r, TODAY) for r in rows) == 2  # GAPDH (Jan) and TRIzol (Jun)
    assert [r.name for r in PA.in_group(rows, "loc", "−20 ℃ 2칸")] == ["Anti-GAPDH", "Anti-actin"]


def test_last_order_table(lab):
    p, *_ = lab
    order = [r.name for r in PA.by_last_order(PA.collect(p))]
    assert order[:3] == ["Anti-actin", "TRIzol", "Anti-GAPDH"]
    assert order[3:] == ["DAPI", "Q5", "Tips"]  # no date: at the end, by name


def test_set_values_writes_and_adds_columns(lab):
    p, a, b, ids = lab
    assert PA.missing_columns(p, [ids["DAPI"], ids["Q5"]], "loc") == ["Kim stuff"]
    assert PA.set_values(p, [ids["DAPI"], ids["Q5"]], "loc", "실온 선반 3") == 2
    rows = {r.name: r for r in PA.collect(p)}
    assert rows["DAPI"].location == rows["Q5"].location == "실온 선반 3"
    assert PA.location_field(p, b.id).role == "location"
    # 분류 on a file that used its sheets as kinds: the others keep their sheet name
    assert PA.set_values(p, [ids["Q5"]], "kind", "시약") == 1
    rows = {r.name: r for r in PA.collect(p)}
    assert rows["Q5"].kind == "시약" and rows["Tips"].kind == "플라스틱"
    assert PA.set_values(p, [ids["Anti-actin"]], "qty", "0") == 1
    assert {r.name: r for r in PA.collect(p)}["Anti-actin"].state == "out"
    assert PA.set_values(p, [ids["Anti-actin"]], "qty", "0") == 0  # unchanged: nothing written


def test_can_edit():
    assert PA.can_edit("윤가온", "윤가온", False)
    assert not PA.can_edit("김소담", "윤가온", False)
    assert PA.can_edit("김소담", "윤가온", True)
    assert PA.can_edit("김소담", None, False)


def test_dashboard_chip_and_page(lab, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from app.core import people
    from app.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    p, a, b, ids = lab
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    p.set_members([{"name": "윤가온"}, {"name": "김소담"}])
    people.set_current_user("윤가온")
    w = MainWindow(p)
    w.open_tab(nav_tabs.ASSETS_KEY)  # an old saved tab: the dashboard (자산 관리 area only)
    d = w.personal_dashboard
    page = d.assets
    assert w.stack.currentWidget() is d and d.kind == "assets" and page.isVisibleTo(d)
    assert w.dashboard.kind == "assets"
    assert page.who == "윤가온" and page.view == "kind"  # not a manager: starts with own items
    assert [bx.key for bx in page.boxes] == ["항체", "시약", PA.NO_KIND]
    assert page.tiles["out"].value.text() == "1" and page.tiles["low"].value.text() == "1"
    page.open_group("항체")
    assert page.table.rowCount() == 2 and page.table.item(0, 0).text() == "Anti-GAPDH"
    page.table.selectRow(0)
    assert page.inspector_panel.wanted and page.kind_edit.isEnabled()
    assert w.inspector_box.isVisibleTo(w) and w.inspector_box.stack.currentWidget() is page.inspector_panel
    page.kind_edit.setCurrentText("항체 (토끼)")
    page.apply_edit("kind")
    assert {r.name: r for r in PA.collect(p)}["Anti-GAPDH"].kind == "항체 (토끼)"
    page.back()
    page.set_view("last")
    assert page.table.isVisibleTo(page) and page.table.item(0, 0).text() == "Anti-actin"
    page.set_who("김소담")  # someone else's items: read only
    page.set_view("stock")
    page.open_group("부족")
    page.table.selectRow(0)
    assert page.table.item(0, 0).text() == "Tips" and not page.kind_edit.isEnabled()
    page.set_who(PA.ALL if hasattr(PA, "ALL") else "전체")
    d.set_kind("managed")  # an old chip value: still the 자산 관리 area
    assert d.kind == "assets" and page.isVisibleTo(d)
    w.close()
