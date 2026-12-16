"""보관 위치 (2026-12-08): the lab's place lists, the classifier, multi-place cells, 세부 위치 and 위치 정리.

Dummy data in temp folders only."""
import json

import pytest

from app.core import people, places, settings
from app.core import personal_assets as PA
from app.core.project import Project


# ---- classifier ------------------------------------------------------------------------------
CASES = [
    ("-80˚C/2A-2, 2A-20", "common", ["-80℃"], "2A-2, 2A-20"),
    ("-20'C / Plasmid #5", "common", ["-20℃"], "Plasmid #5"),
    ("4˚C-3", "common", ["4℃"], None),
    ("RT 시약장", "common", ["RT"], "시약장"),
    ("P3 Liquid Nitrogen", "common", ["P3 Liquid N2"], ""),
    ("Liquid Nitrogen/ON cell stock-3 (common 3-2)", "common", ["Liquid N2"], "ON cell stock-3 (common 3-2)"),
    ("-80˚C 2D-4/ RT 시약장", "common", ["-80℃", "RT"], None),
    ("-80 / 4˚C", "common", ["-80℃", "4℃"], ""),
    ("(생명관) 컬쳐룸 -20˚C / 김로운 자리", "personal", ["-20℃"], "(생명관) 컬쳐룸 / 김로운 자리"),
    ("-80˚C / 1A-20", "common", ["-80℃"], "1A-20"),
    ("공동기기실", "common", [], "공동기기실"),
    ("-20℃ personal", "personal", ["-20℃"], "personal"),
    ("-20/김누리", "personal", ["-20℃"], "김누리"),
]


@pytest.mark.parametrize("text,scope,want,detail", CASES)
def test_classify_samples(text, scope, want, detail):
    g = places.classify_location(text, scope)
    assert g.names == want
    if detail is not None:
        assert g.detail == detail


def test_classify_flags():
    assert places.classify_location("-80˚C 2D-4/ RT 시약장", "common").reason.startswith("두 곳")
    assert places.classify_location("-80 / 4˚C", "common").check
    assert places.classify_location("공동기기실", "common").check
    assert places.classify_location("후드", "common").names == []
    assert not places.classify_location("-80˚C/2A-2, 2A-20", "common").check
    assert not places.classify_location("", "common").check
    # personal has no P3 Liquid N2: plain Liquid N2, flagged
    g = places.classify_location("P3 Liquid Nitrogen", "personal")
    assert g.names == ["Liquid N2"] and g.check
    assert places.classify_location("P3 -20℃ box", "common").names == ["P3 -20℃"]
    assert places.classify_location("P3 4˚C", "personal").names == ["P3 4℃"]
    # a rack code is not a temperature
    assert places.classify_location("2A-20", "common").names == []
    assert places.classify_location("Box 2D-20 / 4˚C", "common").names == ["4℃"]
    # the 4˚C-3 fridge keeps its whole text in 세부 위치 (a bare '3' would lose its meaning)
    assert places.classify_location("4˚C-3", "common").detail == "4˚C-3"


def test_classify_sheet_name():
    assert places.classify_location("", "common", "RT 시약장").names == ["RT"]
    assert places.classify_location("", "common", "인화성 캐비넷").names == ["RT"]
    assert places.classify_location("", "common", "Sheet1").names == []


# ---- lists and permission ----------------------------------------------------------------
@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    p = Project.create(tmp_path / "t.labproj", "t")
    reag = p.add_category("common", "Reagents")
    rn = p.add_field(reag.id, "Name", role="name")
    rl = p.add_field(reag.id, "Location", role="location")
    rb = p.add_field(reag.id, "Location (bacteria stock)")
    rq = p.add_field(reag.id, "Qty", "number", role="quantity")
    rt = p.add_category("common", "RT reagent")
    tn = p.add_field(rt.id, "Name", role="name")
    tq = p.add_field(rt.id, "Qty", "number", role="quantity")
    me = p.add_category("personal", "윤가온 개인 품목")
    mn = p.add_field(me.id, "이름", role="name")
    ml = p.add_field(me.id, "위치", role="location")
    ids = {
        "Q5": p.add_item(reag.id, {rn.id: "Q5", rl.id: "-80˚C/2A-2, 2A-20", rb.id: "-80 box 3", rq.id: "1"}),
        "Puro": p.add_item(reag.id, {rn.id: "Puromycin", rl.id: "-80 / 4˚C", rq.id: "2"}),
        "Trypan": p.add_item(reag.id, {rn.id: "Trypan", rl.id: "공동기기실", rq.id: "1"}),
        "Cells": p.add_item(reag.id, {rn.id: "HeLa", rl.id: "P3 Liquid Nitrogen", rq.id: "1"}),
        "Done": p.add_item(reag.id, {rn.id: "Done", rl.id: "4℃", rq.id: "1"}),
        "EtOH": p.add_item(rt.id, {tn.id: "Ethanol", tq.id: "1"}, subgroup="인화성 캐비넷"),
        "Mine": p.add_item(me.id, {mn.id: "TMRM", ml.id: "(생명관) 컬쳐룸 -20˚C / 김로운 자리"}),
        "Blank": p.add_item(me.id, {mn.id: "Tips", ml.id: ""}),
    }
    p.set_members([{"name": "윤가온", "email": "a@x", "manager": True}, {"name": "김소담", "email": "b@x"}])
    yield p, {"reag": reag, "rt": rt, "me": me, "rl": rl, "rb": rb, "ml": ml}, ids
    p.close()


def test_defaults_and_save(lab):
    p, *_ = lab
    assert places.names(p, "common") == places.DEFAULTS["common"]
    assert "P3 Liquid N2" in places.names(p, "common") and "P3 Liquid N2" not in places.names(p, "personal")
    assert places.add(p, "personal", "4℃ 냉장고 B")
    assert not places.add(p, "personal", "4℃ 냉장고 B")      # duplicate
    assert not places.add(p, "personal", "a + b")            # '+' joins places
    assert not places.add(p, "personal", places.NO_PLACE)
    assert places.names(p, "personal")[-1] == "4℃ 냉장고 B"
    assert places.names(p, "common") == places.DEFAULTS["common"]  # the other list is untouched
    assert p.setting(places.KEY)["personal"][-1] == "4℃ 냉장고 B"


def test_only_the_head_edits(lab, monkeypatch):
    p, *_ = lab
    assert places.is_head(p, "윤가온")
    assert not places.is_head(p, "김소담")
    assert not places.is_head(p, people.SHARED_USER)   # 2026-12-10: a shared Mac is not the head
    monkeypatch.setattr(people, "current_user", lambda: None)
    assert not places.is_head(p)                        # nobody chosen yet


def test_join_and_split():
    order = places.DEFAULTS["common"]
    assert places.join(["4℃", "-80℃", "4℃"], order) == "-80℃ + 4℃"
    assert places.split("-80℃ + 4℃", order) == ["-80℃", "4℃"]
    assert places.split("4℃+-80℃", order) == ["-80℃", "4℃"]
    assert places.split("", order) == []
    assert places.split("-80˚C/2A-2", order) is None
    assert places.label("", order) == places.NO_PLACE
    assert places.keys("-80℃ + 4℃", order) == ["-80℃", "4℃"]
    assert places.keys("", order) == [places.NO_PLACE]
    assert places.keys("공동기기실", order) == ["공동기기실"]


# ---- writing --------------------------------------------------------------------------------
def test_set_places_adds_detail_after_location(lab):
    p, c, ids = lab
    n = places.set_places(p, [ids["Done"]], ["-20℃", "4℃"])
    assert n == 1
    reag = c["reag"].id
    names = [f.name for f in p.fields(reag)]
    assert names.index(places.DETAIL) == names.index("Location") + 1
    assert p.item(ids["Done"]).get(c["rl"].id) == "-20℃ + 4℃"
    # free text being replaced is kept in 세부 위치
    places.set_places(p, [ids["Q5"]], ["-80℃"])
    assert p.item(ids["Q5"]).get(c["rl"].id) == "-80℃"
    assert places.detail_value(p, ids["Q5"]) == "2A-2, 2A-20"
    assert p.item(ids["Q5"]).get(c["rb"].id) == "-80 box 3"  # the bacteria-stock column is untouched
    assert places.set_detail(p, [ids["Q5"]], "2A-3") == 1
    assert places.detail_value(p, ids["Q5"]) == "2A-3"
    # an existing 세부 위치 column is reused
    assert sum(1 for f in p.fields(reag) if f.name == places.DETAIL) == 1


def test_file_without_location_column_gets_one(lab):
    p, c, ids = lab
    rt = c["rt"].id
    assert PA.location_field(p, rt) is None
    places.set_places(p, [ids["EtOH"]], ["RT"])
    loc = PA.location_field(p, rt)
    assert loc.name == "위치" and p.item(ids["EtOH"]).get(loc.id) == "RT"


def test_location_field_skips_secondary_columns(tmp_path):
    p = Project.create(tmp_path / "x.labproj", "x")
    cat = p.add_category("common", "Plasmids")
    p.add_field(cat.id, "Name", role="name")
    p.add_field(cat.id, "Location (bacteria stock)")
    assert PA.location_field(p, cat.id) is None
    loc = p.add_field(cat.id, "Location")
    assert PA.location_field(p, cat.id).id == loc.id
    p.close()


def test_rename_and_remove_rewrite_cells(lab):
    p, c, ids = lab
    places.set_places(p, [ids["Done"]], ["-80℃", "4℃"])
    places.set_places(p, [ids["Puro"]], ["4℃"])
    assert places.counts(p, "common")["4℃"] == 2
    assert places.rename(p, "common", "4℃", "4℃ 냉장고") == 2
    assert "4℃ 냉장고" in places.names(p, "common") and "4℃" not in places.names(p, "common")
    assert p.item(ids["Done"]).get(c["rl"].id) == "-80℃ + 4℃ 냉장고"
    assert places.rename(p, "common", "-80℃", "RT") == 0          # taken
    assert places.remove(p, "common", "4℃ 냉장고", "RT") == 2
    assert p.item(ids["Done"]).get(c["rl"].id) == "-80℃ + RT"
    assert p.item(ids["Puro"]).get(c["rl"].id) == "RT"
    assert places.remove(p, "common", "RT") == 2                    # → 위치 미등록
    assert p.item(ids["Done"]).get(c["rl"].id) == "-80℃"
    assert p.item(ids["Puro"]).get(c["rl"].id) == ""
    assert places.counts(p, "common")[places.NO_PLACE] >= 1


def test_place_groups_follow_the_list(lab):
    p, c, ids = lab
    places.set_places(p, [ids["Puro"]], ["-80℃", "4℃"])
    order = places.names(p, "common")
    rows = PA.collect(p, scope="common")
    gs = PA.groups(rows, "loc", order)
    keys = [g.key for g in gs]
    assert keys.index("-80℃") < keys.index("4℃")             # list order
    assert keys[-1] == places.NO_PLACE                         # the RT file: no 위치 column
    puro = {g.key for g in gs if any(r.item_id == ids["Puro"] for r in g.rows)}
    assert puro == {"-80℃", "4℃"}                           # in both boxes
    assert "공동기기실" in keys                                 # not cleaned up yet: its own box
    assert [r.name for r in PA.in_group(rows, "loc", "4℃", order)] == ["Puromycin", "Done"] or \
        {r.name for r in PA.in_group(rows, "loc", "4℃", order)} == {"Puromycin", "Done"}


def test_add_asset_with_places(lab):
    p, c, ids = lab
    iid = PA.add_asset(p, c["reag"].id, "", PA.NewAsset(name="G418", location="-20℃ + 4℃", detail="2칸"))
    assert p.item(iid).get(c["rl"].id) == "-20℃ + 4℃"
    assert places.detail_value(p, iid) == "2칸"


# ---- 위치 정리 ------------------------------------------------------------------------------
def test_plan_and_apply(lab, tmp_path):
    p, c, ids = lab
    rows = places.plan(p)
    by = {(r.scope, r.original, r.sheet): r for r in rows}
    assert ("common", "4℃", "") not in by                         # already a list name: left alone
    assert by[("common", "-80˚C/2A-2, 2A-20", "")].names == ["-80℃"]
    assert by[("common", "-80 / 4˚C", "")].check
    assert by[("common", "P3 Liquid Nitrogen", "")].names == ["P3 Liquid N2"]
    assert by[("common", "", "인화성 캐비넷")].names == ["RT"]
    assert by[("common", "공동기기실", "")].unplaced and by[("common", "공동기기실", "")].check
    assert by[("personal", "(생명관) 컬쳐룸 -20˚C / 김로운 자리", "")].names == ["-20℃"]
    assert places.needs_cleanup(p)
    # the head changes one row in the preview: the whole original goes to 세부 위치
    by[("common", "-80 / 4˚C", "")].names = ["4℃"]
    src = tmp_path / "Reagents.xlsx"
    src.write_bytes(b"dummy")
    n, where = places.apply_plan(p, rows, tmp_path / "backup", {c["reag"].id: src})
    assert n >= 6
    rl, ml = c["rl"].id, c["ml"].id
    assert p.item(ids["Q5"]).get(rl) == "-80℃" and places.detail_value(p, ids["Q5"]) == "2A-2, 2A-20"
    assert p.item(ids["Puro"]).get(rl) == "4℃" and places.detail_value(p, ids["Puro"]) == "-80 / 4˚C"
    assert p.item(ids["Trypan"]).get(rl) == "" and places.detail_value(p, ids["Trypan"]) == "공동기기실"
    assert p.item(ids["Cells"]).get(rl) == "P3 Liquid N2" and places.detail_value(p, ids["Cells"]) == ""
    assert p.item(ids["Done"]).get(rl) == "4℃"
    assert p.item(ids["Mine"]).get(ml) == "-20℃"
    assert places.detail_value(p, ids["Mine"]) == "(생명관) 컬쳐룸 / 김로운 자리"
    assert p.item(ids["Blank"]).get(ml) == ""
    etoh = PA.location_field(p, c["rt"].id)
    assert p.item(ids["EtOH"]).get(etoh.id) == "RT"
    # the backup came first: original values and a copy of the file
    rec = json.loads((where / "위치 정리 전.json").read_text(encoding="utf-8"))
    q5 = next(r for r in rec if r["item_id"] == ids["Q5"])
    assert q5["위치"] == "-80˚C/2A-2, 2A-20" and q5["새 위치"] == "-80℃"
    assert (where / "Reagents.xlsx").read_bytes() == b"dummy"
    assert p.setting(places.MIGRATED_KEY) is True
    assert not places.needs_cleanup(p)
    # a second plan has nothing but the unplaced
    assert all(not r.names for r in places.plan(p))


def test_setting_survives_a_folder_reload(tmp_path):
    """The lists live in the folder's settings file, so every Mac sees the head's lists."""
    from tests.test_folder import FakeFolder, make_xlsx, open_model
    (tmp_path / "remote").mkdir()
    f = FakeFolder(tmp_path / "remote")
    f.add("Stock.xlsx", make_xlsx(tmp_path / "s.xlsx", [["Name", "Location"], ["A", "-80˚C/1A-2"]]))
    m, p = open_model(f, tmp_path, "a")
    places.add(p, "common", "Dry ice box")
    cid = p.categories()[0].id
    p.update_category(cid, kind="managed")
    places.set_places(p, [p.items(cid)[0].id], ["-80℃"])
    m.flush()
    p.close()
    m2, p2 = open_model(f, tmp_path, "b")
    assert places.names(p2, "common")[-1] == "Dry ice box"
    cid2 = p2.categories()[0].id
    it = p2.items(cid2)[0]
    assert it.get(PA.location_field(p2, cid2).id) == "-80℃"
    assert places.detail_value(p2, it.id) == "1A-2"
    p2.close()


# ---- the picker (offscreen) ----------------------------------------------------------------
def test_picker_multi_select():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app.ui.places_ui import PlacePicker
    got = []
    pk = PlacePicker()
    pk.edited.connect(got.append)
    pk.set_places(places.DEFAULTS["common"], manage=True)
    pk.set_text_value("공동기기실")
    assert pk.text() == "공동기기실"                 # free text shown until something is ticked
    pk._fill()
    pk._tick("4℃", True)
    pk._tick("-80℃", True)
    pk._closed()
    assert got[-1] == ["-80℃", "4℃"] and pk.text_value() == "-80℃ + 4℃"
    pk._fill()
    pk._clear()
    pk._closed()
    assert got[-1] == [] and pk.text() == places.NO_PLACE
    pk.set_text_value(None)
    assert pk.text() == "여러 값"


def test_dialogs_and_inspector(lab, monkeypatch):
    """Offscreen: the settings pane (head / not head), the preview, the add sheet and the inspector."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from app.ui import places_ui
    from app.ui.add_asset_dialog import AddAssetDialog
    from app.ui.assets_view import AssetsPage
    p, c, ids = lab
    monkeypatch.setattr(people, "current_user", lambda: "김소담")
    d = places_ui.PlacesDialog(p, scope="common")
    assert not d.head and not d.add_btn.isEnabled() and not d.cleanup_btn.isVisibleTo(d)
    assert "랩장만" in d.hint.text()
    assert d.list.item(d.list.count() - 1).text() == places.NO_PLACE
    monkeypatch.setattr(people, "current_user", lambda: "윤가온")
    d = places_ui.PlacesDialog(p, scope="personal")
    assert d.head and d.add_btn.isEnabled()
    assert d.list.count() == len(places.DEFAULTS["personal"]) + 1
    cd = places_ui.CleanupDialog(p)
    assert cd.table.rowCount() == len(cd.rows) > 0
    cd.set_filter("check")
    assert 0 < cd.table.rowCount() < len(cd.rows)
    cd.set_filter("unplaced")
    assert cd.table.rowCount() == sum(1 for r in cd.rows if r.unplaced) > 0
    dlg = AddAssetDialog(None, p, "common", "윤가온", True, {"location": "4℃"})
    assert dlg.location.text_value() == "4℃"
    dlg.name.setText("New")
    dlg.detail.fields["4℃"].setText("위칸")
    assert dlg.asset().location == "4℃" and dlg.asset().detail == "위칸"
    dlg.location.set_text_value("-80℃ + 4℃")   # a stock somewhere else: one field per place
    dlg._places_picked()
    assert set(dlg.detail.fields) == {"-80℃", "4℃"} and dlg.detail.fields["4℃"].text() == "위칸"
    dlg.detail.fields["-80℃"].setText("2A-2")
    assert dlg.asset().detail == "-80℃: 2A-2; 4℃: 위칸"
    page = AssetsPage(p, embedded=True)
    page.start("common")
    page.set_view("loc")
    app.processEvents()
    assert [b.key for b in page.boxes][-1] == places.NO_PLACE
    page.open_group("4℃")
    page.table.selectRow(0)
    app.processEvents()
    assert page.loc_edit.text_value() == "4℃"
    page.apply_places(["-20℃", "4℃"])
    assert p.item(ids["Done"]).get(c["rl"].id) == "-20℃ + 4℃"
    assert set(page.place_details.fields) == {"-20℃", "4℃"}
    page.apply_detail({"4℃": "문 쪽"})
    assert places.detail_value(p, ids["Done"]) == "4℃: 문 쪽"
    page.apply_detail({"-20℃": "1칸"})
    assert places.detail_value(p, ids["Done"]) == "-20℃: 1칸; 4℃: 문 쪽"
    row = page.table.item(page.table.currentRow(), 0)
    assert "-20℃ · 1칸" in places.describe_text(p.item(ids["Done"]).get(c["rl"].id),
                                                places.detail_value(p, ids["Done"]), places.names(p, "common"))


# ---- 상위 위치 + 세부 위치, one per place (2026-12-08 afternoon) --------------------------------
def test_detail_per_place_round_trip():
    order = places.DEFAULTS["common"]
    subs = places.parse_detail("-80℃: 1A-3 stock; 4℃: 김누리 개인 자리", ["-80℃", "4℃"])
    assert subs == {"-80℃": "1A-3 stock", "4℃": "김누리 개인 자리"}
    assert places.format_detail(subs, ["-80℃", "4℃"]) == "-80℃: 1A-3 stock; 4℃: 김누리 개인 자리"
    assert places.format_detail(subs, ["4℃"]) == "김누리 개인 자리"       # one place: plain text
    assert places.parse_detail("2A-2", ["-80℃"]) == {"-80℃": "2A-2"}
    assert places.parse_detail("공통 메모; 4℃: 위칸", ["-80℃", "4℃"]) == {"": "공통 메모", "4℃": "위칸"}
    assert places.describe("-80℃ + 4℃", "-80℃: 1A-3; 4℃: 김누리 개인 자리", order) == \
        [("-80℃", "1A-3"), ("4℃", "김누리 개인 자리")]
    assert places.describe_text("-80℃", "2A-2", order) == "-80℃ · 2A-2"


def test_classifier_splits_detail_per_place():
    g = places.classify_location("-80˚C 2D-4/ RT 시약장", "common")
    assert g.detail == "-80℃: 2D-4; RT: 시약장"
    g = places.classify_location("stock -80˚C 1A-3 / 사용분 4˚C 김누리 개인 자리", "personal")
    assert g.names == ["-80℃", "4℃"] and g.detail == "-80℃: stock 1A-3; 4℃: 사용분 김누리 개인 자리"


def test_stock_and_in_use_in_two_places(lab):
    """The same item kept in two places, each with its own 세부 위치; the dashboard boxes
    group by the place only."""
    p, c, ids = lab
    iid = ids["Done"]
    places.set_places(p, [iid], ["4℃"], detail="문 쪽")
    assert places.detail_value(p, iid) == "문 쪽"
    places.set_places(p, [iid], ["-80℃", "4℃"])                  # add the stock's place
    assert places.detail_value(p, iid) == "4℃: 문 쪽"
    places.set_place_details(p, iid, {"-80℃": "1A-3"})
    assert places.item_places(p, iid) == (["-80℃", "4℃"], {"-80℃": "1A-3", "4℃": "문 쪽"})
    order = places.names(p, "common")
    gs = {g.key: [r.item_id for r in g.rows] for g in PA.groups(PA.collect(p, scope="common"), "loc", order)}
    assert iid in gs["-80℃"] and iid in gs["4℃"]
    assert "1A-3" not in gs and "문 쪽" not in gs                     # boxes are places only
    # rename keeps the label in 세부 위치
    places.rename(p, "common", "-80℃", "-80℃ A")
    assert places.detail_value(p, iid) == "-80℃ A: 1A-3; 4℃: 문 쪽"
    # removing a place moves its 세부 위치 along with its items
    places.remove(p, "common", "-80℃ A", "-20℃")
    assert p.item(iid).get(c["rl"].id) == "-20℃ + 4℃"
    assert places.detail_value(p, iid) == "-20℃: 1A-3; 4℃: 문 쪽"
    # taken off without a target: the text stays with the item
    places.remove(p, "common", "-20℃")
    assert p.item(iid).get(c["rl"].id) == "4℃"
    assert "1A-3" in places.detail_value(p, iid) and "문 쪽" in places.detail_value(p, iid)
    # a single place moved: its 세부 위치 goes along
    places.set_places(p, [ids["Q5"]], ["4℃"])   # (-80℃ was renamed and removed above)
    places.set_places(p, [ids["Q5"]], ["RT"])
    assert p.item(ids["Q5"]).get(c["rl"].id) == "RT"
    assert places.detail_value(p, ids["Q5"]) == "2A-2, 2A-20"
