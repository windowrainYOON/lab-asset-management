"""자산 관리 for Common Asset (sheets are the kinds) and ＋ 자산 추가 on both pages."""
import os

import pytest

from app.core import nav_tabs, settings
from app.core import personal_assets as PA
from app.core.project import Project

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    p = Project.create(tmp_path / "t.labproj", "t")
    reag = p.add_category("common", "Reagents")
    enz = p.add_category("common", "restriction enzyme")
    oligo = p.add_category("common", "Oligos")
    cells = p.add_category("common", "Cell lines", kind="status")
    me = p.add_category("personal", "윤가온 개인 품목")
    f = {}
    f["r_name"] = p.add_field(reag.id, "Name", role="name")
    f["r_co"] = p.add_field(reag.id, "Company")
    f["r_cat"] = p.add_field(reag.id, "Cat#", role="catalog")
    f["r_loc"] = p.add_field(reag.id, "Stock Location", role="location")
    f["r_cond"] = p.add_field(reag.id, "Condition")
    f["r_day"] = p.add_field(reag.id, "Purchased", "date")
    f["r_note"] = p.add_field(reag.id, "Remarks")
    f["e_name"] = p.add_field(enz.id, "restriction enzyme stock", role="name")
    f["e_qty"] = p.add_field(enz.id, "stock number", "number", "quantity")
    f["e_cat"] = p.add_field(enz.id, "Cat#", role="catalog")
    p.add_field(oligo.id, "제품명", role="name")
    p.add_field(cells.id, "Name", role="name")
    f["m_name"] = p.add_field(me.id, "Name (제품명)", role="name")
    f["m_cat"] = p.add_field(me.id, "Cat#", role="catalog")
    f["m_loc"] = p.add_field(me.id, "Location (위치)")
    f["m_day"] = p.add_field(me.id, "마지막 주문일", "date")
    ids = {
        "Q5": p.add_item(reag.id, {f["r_name"].id: "Q5", f["r_cat"].id: "M0491S", f["r_loc"].id: "−20 ℃"},
                         subgroup="Enzymes"),
        "Puro": p.add_item(reag.id, {f["r_name"].id: "Puromycin", f["r_loc"].id: "4 ℃"}, subgroup="Antibiotics"),
        "BamHI": p.add_item(enz.id, {f["e_name"].id: "BamHI-HF", f["e_qty"].id: "2", f["e_cat"].id: "R3136S"},
                            subgroup="1"),
        "DAPI": p.add_item(me.id, {f["m_name"].id: "DAPI", f["m_cat"].id: "D1306"}, subgroup="품목"),
    }
    yield p, reag, enz, me, f, ids
    p.close()


def test_common_files_and_sheet_kinds(lab):
    p, reag, enz, me, f, ids = lab
    assert [c.name for c in PA.categories(p, "common")] == ["Reagents", "restriction enzyme"]  # no Oligos/status
    assert PA.owners(p, "common") == ["Reagents", "restriction enzyme"]
    rows = {r.name: r for r in PA.collect(p, scope="common")}
    assert rows["Q5"].kind == "Reagents › Enzymes" and rows["Puromycin"].kind == "Reagents › Antibiotics"
    assert rows["BamHI-HF"].kind == "restriction enzyme"  # one sheet: just the file
    assert rows["Q5"].owner == "Reagents" and rows["Q5"].location == "−20 ℃"
    assert [r.name for r in PA.collect(p, "restriction enzyme", "common")] == ["BamHI-HF"]
    assert [r.name for r in PA.collect(p)] == ["DAPI"]  # personal unchanged
    s = settings.load_settings()
    s[PA.COMMON_FILES_KEY] = ["Reagents"]
    settings.save_settings(s)
    assert [c.name for c in PA.categories(p, "common")] == ["Reagents"]


def test_nav_has_no_assets_rows(lab):
    """개인 자산 관리 is part of its dashboard; 공용 자산 관리 has a sidebar row since 2026-12-09
    (so members who are not managers can look up the lab's stock)."""
    p, *_ = lab
    keys = [t.key for s in nav_tabs.all_sections(p) for t in s.tabs]
    assert nav_tabs.ASSETS_KEY not in keys and keys.count(nav_tabs.ASSETS_COMMON_KEY) == 1


def test_add_common_row_maps_columns(lab):
    p, reag, enz, me, f, ids = lab
    used = PA.mapped_fields(p, reag.id)
    assert f["r_cond"].id not in used and {f["r_name"].id, f["r_co"].id, f["r_loc"].id, f["r_day"].id} <= used
    iid = PA.add_asset(p, reag.id, "Antibiotics", PA.NewAsset(
        name="G418", company="Gibco", catalog="10131035", location="4 ℃", day="2026-12-04", state="ok",
        extra={f["r_cond"].id: "4 ℃ dark"}))
    it = p.item(iid)
    assert it.subgroup == "Antibiotics"
    assert it.get(f["r_name"].id) == "G418" and it.get(f["r_co"].id) == "Gibco"
    assert it.get(f["r_cat"].id) == "10131035" and it.get(f["r_loc"].id) == "4 ℃"
    assert it.get(f["r_day"].id) == "2026-12-04" and it.get(f["r_cond"].id) == "4 ℃ dark"
    assert it.status == "ok"  # no quantity column: the state is kept on the item
    assert PA.class_field(p, reag.id) is None  # no 분류 column in a common file
    rows = {r.name: r for r in PA.collect(p, scope="common")}
    assert rows["G418"].kind == "Reagents › Antibiotics" and rows["G418"].state == "ok"
    q = PA.add_asset(p, enz.id, "1", PA.NewAsset(name="XhoI", quantity="3"))
    assert p.item(q).get(f["e_qty"].id) == "3"


def test_same_item_adds_quantity(lab):
    p, reag, enz, me, f, ids = lab
    assert PA.duplicate(p, enz.id, "whatever", "r3136-s").id == ids["BamHI"]  # Cat# first
    assert PA.duplicate(p, enz.id, "bamhi hf").id == ids["BamHI"]               # else the name
    assert PA.duplicate(p, enz.id, "EcoRI") is None
    assert PA.add_quantity(p, ids["BamHI"], "3") == "5"
    assert p.item(ids["BamHI"]).get(f["e_qty"].id) == "5"
    assert PA.add_quantity(p, ids["BamHI"], "") == "6"
    assert PA.add_quantity(p, ids["Puro"], "2") == "충분"  # no quantity column
    assert p.item(ids["Puro"]).status == "ok"


def test_add_personal_and_new_person_file(lab):
    p, reag, enz, me, f, ids = lab
    iid = PA.add_asset(p, me.id, "품목", PA.NewAsset(name="TMRM", catalog="T668", kind="시약",
                                                   location="4 ℃ 위칸", quantity="1", day="2026-12-04"))
    rows = {r.name: r for r in PA.collect(p)}
    assert rows["TMRM"].kind == "시약" and rows["TMRM"].location == "4 ℃ 위칸" and rows["TMRM"].quantity == "1"
    assert rows["TMRM"].last == "2026-12-04" and rows["TMRM"].owner == "윤가온"
    assert p.item(iid).get(f["m_loc"].id) == "4 ℃ 위칸"  # 'Location (위치)' is the 위치 column
    assert PA.person_file(p, "김소담") is None
    cat = PA.make_person_file(p, "김소담")
    assert cat.name == "김소담 개인 품목" and PA.person_file(p, "김소담").id == cat.id
    PA.add_asset(p, cat.id, "", PA.NewAsset(name="Tips", catalog="X1"))
    assert [r.name for r in PA.collect(p, "김소담")] == ["Tips"]


def test_dialog_and_page(lab, qtbot=None):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    p, reag, enz, me, f, ids = lab
    from app.ui.add_asset_dialog import AddAssetDialog
    from app.ui.assets_view import AssetsPage
    d = AddAssetDialog(None, p, "common", "윤가온", True, {"place": (enz.id, "1")})
    assert d.target() == (enz.id, "1")
    assert d.qty_row.isVisibleTo(d) and not d.state_row.isVisibleTo(d)
    d.name.setText("BamHI-HF")
    assert d.dup_box.isVisibleTo(d) and d.ok.text() == "수량 더하기"
    d.qty.setText("2")
    d.accept_add()
    assert d.merged and p.item(ids["BamHI"]).get(f["e_qty"].id) == "4"
    d2 = AddAssetDialog(None, p, "common", "윤가온", True, {"place": (reag.id, "Enzymes")})
    assert d2.state_row.isVisibleTo(d2) and f["r_cond"].id in d2._extra and f["r_note"].id in d2._extra
    d2.name.setText("DpnI")
    d2.accept_add()
    assert p.item(d2.result_item).subgroup == "Enzymes"
    d3 = AddAssetDialog(None, p, "personal", "윤가온", False)
    assert d3.place.count() == 1 and not d3.place.isEnabled()  # not a manager: only me
    page = AssetsPage(p, embedded=True)
    page.start("common")
    assert page.scope == "common" and page.header is None
    page.show_item_row(d2.result_item)
    assert page.group == "Reagents › Enzymes" and page.selected_rows()[0].name == "DpnI"
    assert page.prefill()["place"] == (reag.id, "Enzymes")
    page.start("personal")
    assert page.scope == "personal" and [r.name for r in page.rows] == ["DAPI"]
    app.processEvents()


def test_boxes_are_a_third_of_the_canvas(lab):
    """Long titles and names are cut with …; they never widen a box, and every box is as tall."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    p, reag, enz, me, f, ids = lab
    from app.ui.assets_view import AssetsPage
    long_cat = p.add_category("common", "restriction enzyme (담당자 이해솔) " * 4)
    name = p.add_field(long_cat.id, "Name", role="name")
    qty = p.add_field(long_cat.id, "Qty", "number", role="quantity")
    for i in range(5):
        p.add_item(long_cat.id, {name.id: f"a very long restriction enzyme name {i} " * 4, qty.id: "0"})
    page = AssetsPage(p, embedded=True)
    page.start("common")
    page.resize(900, 700)
    page.show()
    app.processEvents()
    for view in ("kind", "loc", "stock"):
        page.set_view(view)
        app.processEvents()
        third = page.board.width() / 3
        assert page.board.width() <= 900 and page.boxes
        assert all(b.width() <= third and b.minimumSizeHint().width() <= third for b in page.boxes)
        assert len({b.width() for b in page.boxes}) <= 2  # equal, give or take a pixel
        assert len({b.height() for b in page.boxes}) == 1
        assert page.grid.columnCount() == 3
    before = page.boxes[0].width()
    page.resize(1200, 700)
    app.processEvents()
    assert page.boxes[0].width() > before
    page.close()
