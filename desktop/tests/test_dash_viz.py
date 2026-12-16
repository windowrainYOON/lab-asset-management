"""대시보드 타임라인 · 바둑판 (2026-12-09) and the 위치 guess fix (stock numbers are not places)."""
import os
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core import dash_data as D
from app.core import importer, nav_tabs, settings
from app.core import personal_assets as PA
from app.core import work as W
from app.core.project import Project

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TODAY = date(2026, 12, 9)
MEMBERS = [{"name": "김누리", "email": "nari@x"}, {"name": "박서준", "email": "sj@x"}]


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    p = Project.create(tmp_path / "t.labproj", "t")
    reag = p.add_category("common", "Reagents")
    fp = p.add_category("common", "FP database")
    mouse = p.add_category("common", "Mouse 관리")
    rn = p.add_field(reag.id, "Name", role="name")
    rl = p.add_field(reag.id, "Location", role="location")
    rq = p.add_field(reag.id, "Vials", "number", "quantity")
    fn = p.add_field(fp.id, "Name", role="name")
    # the old import guessed this stock-number column as 위치
    fl = p.add_field(fp.id, "Location (Lab stock No.)", role="location")
    p.add_field(mouse.id, "Cage")
    for i, (n, loc, q) in enumerate([("Q5", "-20℃", "0"), ("Taq", "-20℃", "1"), ("PBS", "RT", "5"),
                                     ("Trizol", "4℃", "1"), ("BSA", "", "1")]):
        p.add_item(reag.id, {rn.id: n, rl.id: loc, rq.id: q}, subgroup="Enzymes" if i < 2 else "Buffers")
    for i in range(4):
        p.add_item(fp.id, {fn.id: f"mScarlet-{i}", fl.id: f"No.{750 + i}"})
    yield p, reag, fp, mouse
    p.close()


# ---- 위치 ------------------------------------------------------------------------------
def test_stock_number_column_is_not_a_place(lab):
    p, reag, fp, mouse = lab
    assert PA.location_field(p, reag.id).name == "Location"
    assert PA.location_field(p, fp.id) is None          # 'Location (Lab stock No.)'
    assert all(r.location == "" for r in PA.collect(p, "FP database", "common"))


def test_place_like_and_headers():
    assert not PA.place_like(["No.757", "No. 12", "758", "#3"])
    assert PA.place_like(["-20℃", "RT 시약장", "No.3"])
    assert PA.place_like([])
    assert PA.id_header("Location (Lab stock No.)") and not PA.id_header("Stock Location")
    assert importer.guess_role("Location (Lab stock No.)") == ""
    assert importer.guess_role("Location") == "location"


def test_common_files_skip_non_stock_lists(lab):
    p, reag, fp, mouse = lab
    names = [c.name for c in PA.categories(p, "common")]
    assert "Reagents" in names and "Mouse 관리" not in names
    assert "FP database" not in names  # a name but no 수량 / 재고 유무 / real 위치


def test_column_map_choice_wins(lab, monkeypatch):
    p, reag, fp, mouse = lab
    p.set_setting("column_map", {"Reagents": {"roles": {"location": ""}},
                                 "Mouse 관리": {"include": True}})
    assert PA.location_field(p, reag.id) is None         # the person said: no 위치 column
    assert "Mouse 관리" in [c.name for c in PA.categories(p, "common")]


# ---- 재고 바둑판 --------------------------------------------------------------------------
def test_stock_heat_and_cross(lab):
    p, reag, fp, mouse = lab
    rows = PA.collect(p, scope="common")
    order = ["-80℃", "-20℃", "4℃", "RT"]
    heat = D.stock_heat(rows, order)
    labels = [c[0] for c in heat.cols]
    assert labels[:3] == ["-20℃", "4℃", "RT"] and labels[-1] == D.NO_PLACE_SHORT
    by = {r[0]: r for r in heat.rows}
    enz = by["Reagents › Enzymes"][2]
    assert enz[labels.index("-20℃")].out == 1 and enz[labels.index("-20℃")].low == 1
    assert heat.total() == 4  # Q5 소진, Taq · Trizol · BSA 부족
    best = heat.best()
    assert best[0] == "Reagents › Enzymes" and best[1] == "-20℃" and best[2].short == 2
    got = PA.cross(rows, {"Reagents › Enzymes"}, {"-20℃"}, {"low", "out"}, order)
    assert [r.name for r in got] == ["Q5", "Taq"]  # 소진 first
    assert [r.name for r in PA.cross(rows, None, {"위치 미등록"}, None, order)] == ["BSA"]


def test_stock_heat_folds_extra_columns():
    rows = [PA.AssetRow(i, 1, "f", f"n{i}", kind="k", location=f"선반{i}", state="low") for i in range(14)]
    heat = D.stock_heat(rows, [])
    assert len(heat.cols) == D.MAX_COLS and heat.cols[-1][0] == D.OTHER
    assert heat.total() == 14


# ---- 업무 바둑판 · 타임라인 ------------------------------------------------------------------
def _work():
    rot = W.WorkProject(id="r", name="배양실 청소", kind="rotation", members=["김누리", "박서준"],
                        freq="weekly", task_title="배양실 청소")
    ms = W.WorkProject(id="m", name="Lentivirus", kind="milestone", members=["김누리"])
    ms.sprints = [W.Sprint(id="s1", project_id="m", no=1, start="2026-12-01", due="2026-12-08"),
                  W.Sprint(id="s2", project_id="m", no=2, start="2026-12-09", due="2026-12-22")]
    tasks = [W.WorkTask(id="t1", project_id="r", date="2026-12-01", assignee="김누리", done=True),
             W.WorkTask(id="t2", project_id="r", date="2026-12-08", assignee="박서준"),
             W.WorkTask(id="t3", project_id="r", date="2026-12-15", assignee="김누리"),
             W.WorkTask(id="g1", project_id="m", assignee="김누리", title="벡터", sprint_id="s1"),
             W.WorkTask(id="g2", project_id="m", assignee="김누리", title="패키징", sprint_id="s2", done=True),
             W.WorkTask(id="g3", project_id="m", assignee="김누리", title="감염", sprint_id="s2")]
    reqs = [W.WorkRequest(id="q1", date="2026-12-02 10:00", work="배양실 청소", sender="박서준", to=["김누리"]),
            W.WorkRequest(id="q2", date="2026-12-08 10:00", work="배양실 청소", sender="김누리", to=["박서준"],
                          state="확인함", ack_at="2026-12-08 11:00")]
    return [rot, ms], tasks, reqs


def test_work_heat_completion():
    projects, tasks, reqs = _work()
    heat = D.work_heat(MEMBERS, projects, tasks, reqs, TODAY)
    assert [c[0] for c in heat.cols] == ["배양실 청소", "Lentivirus", "받은 요청"]
    rows = dict(heat.rows)
    nari, sj = rows["김누리"], rows["박서준"]
    assert (nari[0].done, nari[0].total) == (1, 1)
    assert (sj[0].done, sj[0].total, sj[0].late) == (0, 1, 0)       # this week's turn, not late yet
    assert (nari[1].done, nari[1].total, nari[1].late) == (1, 3, 1)  # s1 overdue goal
    assert (nari[2].done, nari[2].total, nari[2].late) == (0, 1, 1)  # request 7 days unanswered
    assert (sj[2].done, sj[2].total) == (1, 1)
    w = heat.worst()
    assert w[0] == "김누리" and w[1] == "Lentivirus"


def _ev(title, a, b, who="", kind="", all_day=True, cal=""):
    return SimpleNamespace(title=title, start=a, end=b + timedelta(days=1), all_day=all_day,
                           assignee=who, assignee_name="", extra={"am_kind": kind} if kind else {},
                           calendar_id=cal)


def test_lab_timeline_rows():
    projects, tasks, _reqs = _work()
    events = [_ev("휴가", date(2026, 12, 10), date(2026, 12, 11), "name:박서준", "leave"),
              _ev("미팅", date(2026, 12, 10), date(2026, 12, 10), "name:박서준", "meeting")]
    rows = D.lab_timeline(MEMBERS, events, projects, tasks, TODAY, me="김누리")
    names = [r.label for r in rows]
    assert names[:2] == ["김누리", "박서준"] and rows[0].me
    sj = rows[1]
    kinds = sorted(b.kind for b in sj.bars)
    assert kinds == ["당번", "휴가"]  # the 개인 미팅 is left out
    nari_next = [b for b in rows[0].bars if b.kind == "당번" and b.start == date(2026, 12, 15)]
    assert nari_next and nari_next[0].next
    sprints = [r for r in rows if r.group == "스프린트"]
    assert len(sprints) == 2
    s1 = sprints[0].bars[0]
    assert s1.late and s1.due == date(2026, 12, 8) and s1.progress == 0.0
    assert sprints[1].bars[0].progress == pytest.approx(0.5)


def test_my_timeline_rows():
    projects, tasks, reqs = _work()
    events = [_ev("학회", date(2026, 12, 11), date(2026, 12, 12), "name:김누리", "official"),
              _ev("랩 미팅", date(2026, 12, 10), date(2026, 12, 10), "all"),
              _ev("휴가", date(2026, 12, 14), date(2026, 12, 15), "name:박서준", "leave"),
              _ev("치과", date(2026, 12, 14), date(2026, 12, 14), "name:박서준", "meeting")]
    orders = [SimpleNamespace(id="o1", date="2026-12-03 09:00", requester="김누리", requester_email="",
                              owner="", owner_email="", item="Q5", state="주문함", received=""),
              SimpleNamespace(id="o2", date="2026-12-01 09:00", requester="김누리", requester_email="",
                              owner="", owner_email="", item="Taq", state="입고됨", received="2026-12-05"),
              SimpleNamespace(id="o3", date="2026-12-01 09:00", requester="박서준", requester_email="",
                              owner="", owner_email="", item="PBS", state="요청", received="")]
    res = [SimpleNamespace(person="김누리", equipment="FACS", equipment_id="e1",
                           start=datetime(2026, 12, 10, 9), end=datetime(2026, 12, 10, 11))]
    rows = {r.label: r for r in D.my_timeline("김누리", MEMBERS, events, projects, tasks, reqs, orders, res, TODAY)}
    assert list(rows) == ["일정", "공통 일정", "업무", "스프린트", "주문", "장비 예약", "자리 비움"]
    assert [b.text for b in rows["일정"].bars] == ["학회"]
    assert [b.text for b in rows["공통 일정"].bars] == ["랩 미팅"]
    assert {b.kind for b in rows["업무"].bars} == {"당번", "요청"}
    assert len(rows["스프린트"].bars) == 2
    o = {b.text: b for b in rows["주문"].bars}
    assert set(o) == {"Q5", "Taq"} and o["Q5"].open and o["Q5"].end == TODAY and o["Taq"].kind == "입고"
    assert rows["장비 예약"].bars[0].target == ("reservations", "e1")
    assert [b.text for b in rows["자리 비움"].bars] == ["박서준 연차"]  # 치과 (개인 미팅) hidden


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ---- 사이드바 · 화면 ---------------------------------------------------------------------------
def test_sidebar_has_common_assets_row(lab):
    p = lab[0]
    common = next(s for s in nav_tabs.all_sections(p) if s.key == "common")
    assert common.tabs[0].key == nav_tabs.ASSETS_COMMON_KEY and common.tabs[0].label == "공용 자산 관리"
    assert common.tabs[0].category_id is None


def test_widgets_paint_and_click(qapp):
    from PySide6.QtGui import QImage
    from app.ui.viz import HCell, HeatGrid, HRow, RowTimeline
    projects, tasks, _reqs = _work()
    tl = RowTimeline()
    tl.resize(900, 300)
    tl.set_rows(D.lab_timeline(MEMBERS, [], projects, tasks, TODAY), TODAY)
    assert tl.first_day() == TODAY - timedelta(days=3) and tl.range_label() == "12월 6일–19일"
    img = QImage(tl.size(), QImage.Format_ARGB32)
    tl.render(img)
    assert tl._hits  # bars and names were laid out
    got = []
    tl.activated.connect(got.append)
    tl._open(tl._hits[0][1])
    assert got
    tl.step_weeks(1)
    assert tl.range_label() == "12월 13일–26일"
    tl.step_weeks(5)
    assert tl.offset == tl.AFTER - tl.VISIBLE  # stops at the drawn range
    tl.go_today()
    assert tl.offset == 0
    hg = HeatGrid()
    hg.resize(600, 200)
    hg.set_data([("A", None), ("B", None)], [HRow("r", [HCell("3", 3, True, target="x"), HCell()], "3")], ["3", "0"], "3")
    hg.render(QImage(hg.size(), QImage.Format_ARGB32))
    cells = [h for h in hg._hits if isinstance(h[1], HCell)]
    assert len(cells) == 1  # the empty cell is not clickable


def test_dashboard_pages_build(lab, qapp, monkeypatch):
    from app.integrations import gcalendar
    monkeypatch.setattr(gcalendar, "can_use", lambda: False)  # never reach a real Google account
    from app.ui.dashboard import DashboardPage
    from app.ui.work_view import WorkController
    p = lab[0]
    page = DashboardPage(p, scope="common", work=WorkController())
    assert page.lab_timeline is not None and page.stock_heat is not None
    page.refresh_viz()
    alone = DashboardPage(p, scope="common", briefing=False)
    assert alone.lab_timeline is None and alone.work_section is None and alone.stock_heat is not None
    assert alone.header.title.text() == "공용 자산 관리"
    alone.refresh()
    _t, scope, kinds, places_, states, title = ("assets", "common", frozenset({"Reagents › Enzymes"}),
                                                frozenset({"-20℃"}), frozenset({"low", "out"}), "x")
    alone.assets.open_cross(title, kinds, places_, states)
    assert alone.assets.stack.currentWidget() is alone.assets.list_page
    assert {r.name for r in alone.assets.shown} == {"Q5", "Taq"}
    alone.assets.back()
    assert alone.assets.cross is None
    if page._loader is not None:
        page._loader.wait(5000)


def test_lab_dashboard_cards_on_board(lab, qapp, monkeypatch, tmp_path):
    """연구실 대시보드: the briefing cards sit on a CardBoard; 자산 관리 is pinned below (2026-12-16)."""
    from app.integrations import gcalendar
    monkeypatch.setattr(gcalendar, "can_use", lambda: False)
    from app.ui.dashboard import DashboardPage
    from app.ui.work_view import WorkController
    page = DashboardPage(lab[0], scope="common", work=WorkController())
    keys = [c["key"] for c in page.board.order]
    assert keys == ["res", "orders", "notices", "fee", "timeline", "work_heat", "work", "sprint", "stock", "assets"]
    page.resize(1200, 1600)
    page.show()
    import os
    if os.environ.get("DASH_SHOT"):
        page.board.set_editing(True)
        for _ in range(3):
            qapp.processEvents()
        page.grab().save(os.environ["DASH_SHOT"])
    page.set_owner("가나")
    page.board.set_editing(True)
    page.board.hide_card("assets")
    page.board.set_editing(False)
    assert page.assets.isHidden()
    assert lab[0].setting("dash_layout")["가나"]["lab"][-1] == {"key": "assets", "w": 3, "h": 1, "hidden": True}
    assert DashboardPage(lab[0], scope="common", briefing=False).board is None
