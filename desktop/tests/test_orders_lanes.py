"""주문 세 갈래 (2026-12-08): 진행 중 · 내 요청 · 들어온 요청, and the widgets that draw them."""
import os
from datetime import date

from app.core.order_requests import (OrderRequest, OrderRequestBoard, days_label, days_open, is_fresh, lane,
                                     lanes)

TODAY = date(2026, 12, 8)
ME, MAIL = "윤가온", "me@lab.org"


def _r(**kw) -> OrderRequest:
    kw.setdefault("date", "2026-12-07 10:00")
    return OrderRequest(**kw)


def test_lane_owner_requester_and_no_owner():
    # I am in charge: 요청 → incoming, 주문함 → doing
    assert lane(_r(requester="박지호", owner=ME), ME, MAIL, TODAY) == "incoming"
    assert lane(_r(requester="박지호", owner_email="ME@lab.org", state="주문함"), ME, MAIL, TODAY) == "doing"
    # nobody in charge and I asked: doing (also while 요청)
    assert lane(_r(requester=ME), ME, MAIL, TODAY) == "doing"
    assert lane(_r(requester_email=MAIL, state="주문함"), ME, MAIL, TODAY) == "doing"
    # I asked, someone else is in charge: mine
    assert lane(_r(requester=ME, owner="김다온"), ME, MAIL, TODAY) == "mine"
    assert lane(_r(requester=ME, owner="김다온", state="주문함"), ME, MAIL, TODAY) == "mine"
    # not mine at all, or closed
    assert lane(_r(requester="박지호", owner="김다온"), ME, MAIL, TODAY) == ""
    assert lane(_r(requester="박지호"), ME, MAIL, TODAY) == ""
    assert lane(_r(requester=ME, owner="김다온", state="취소"), ME, MAIL, TODAY) == ""
    # names compare without case or spaces at the ends; an empty name never matches
    assert lane(_r(requester=" 윤가온 ", owner="김다온"), ME, "", TODAY) == "mine"
    assert lane(_r(requester="", owner=""), "", "", TODAY) == ""


def test_lane_arrived_seven_day_edge():
    def arrived(day):
        return _r(requester=ME, owner="김다온", state="입고됨", received=day)
    assert lane(arrived("2026-12-08"), ME, MAIL, TODAY) == "mine"
    assert lane(arrived("2026-12-01"), ME, MAIL, TODAY) == "mine"      # 7 days: still shown
    assert lane(arrived("2026-11-30"), ME, MAIL, TODAY) == ""          # 8 days: gone
    assert lane(arrived(""), ME, MAIL, TODAY) == ""
    # arrived with me in charge is 'doing' (never 'incoming')
    got = _r(requester="박지호", owner=ME, state="입고됨", received="2026-12-06")
    assert lane(got, ME, MAIL, TODAY) == "doing"


def test_lanes_counts_and_days():
    reqs = [
        _r(requester="박지호", owner=ME, date="2026-12-01 09:00"),                       # incoming, 7 days
        _r(requester="김다온", owner=ME, date="2026-12-07 09:00"),                       # incoming, 1 day
        _r(requester="박지호", owner=ME, state="주문함", ordered="2026-11-07"),          # doing
        _r(requester=ME, state="요청"),                                                  # doing (no owner)
        _r(requester="박지호", owner=ME, state="입고됨", received="2026-12-05"),         # doing, arrived
        _r(requester=ME, owner="김다온"),                                                # mine
        _r(requester=ME, owner="김다온", state="입고됨", received="2026-11-01"),         # too old
        _r(requester="남", owner="김다온"),                                              # not mine
    ]
    got = lanes(reqs, ME, MAIL, TODAY)
    assert {k: len(g["open"]) for k, g in got.items()} == {"doing": 2, "mine": 1, "incoming": 2}
    assert got["doing"]["arrived"] == 1 and got["mine"]["arrived"] == 0
    assert got["incoming"]["old"] == 1
    assert [r.date[:10] for r in got["incoming"]["open"]] == ["2026-12-01", "2026-12-07"]  # oldest first
    assert all(r.state != "입고됨" for g in got.values() for r in g["open"])
    # 며칠째: from 요청일, or from 주문일 once ordered
    assert days_open(reqs[0], TODAY) == 7 and days_open(reqs[2], TODAY) == 31
    assert days_open(_r(date="2026-12-08 08:00"), TODAY) == 0
    assert days_label(0) == "오늘" and days_label(3) == "3일째"
    assert is_fresh(reqs[1], TODAY) and not is_fresh(reqs[0], TODAY)


def test_board_lanes(tmp_path):
    b = OrderRequestBoard(None, tmp_path)
    b.load()
    b.save(_r(requester="박지호", owner=ME, date=f"{date.today():%Y-%m-%d} 09:00"))
    b.save(_r(requester=ME, owner="김다온", date=f"{date.today():%Y-%m-%d} 09:00"))
    got = b.lanes(ME, MAIL)
    assert len(got["incoming"]["open"]) == 1 and len(got["mine"]["open"]) == 1 and not got["doing"]["open"]
    assert len(b.new_for(ME)) == 1  # the sidebar badge: 들어온 요청 not opened yet


def test_widgets_smoke():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app.ui.orders_view import lane_groups
    from app.ui.widgets import LaneBoard, MonthDots, Ring, StageTrack, UnitDots

    def render(w):
        w.resize(w.sizeHint().expandedTo(w.minimumSizeHint()))
        img = QImage(max(1, w.width()), max(1, w.height()), QImage.Format_ARGB32)
        img.fill(0)
        w.render(img)
        return img

    dots = UnitDots([("blue", False, True), ("green", True, False), (None, False, False)], size="lg")
    assert dots.d == 10 and dots.toolTip() == "3개"
    render(dots)
    assert UnitDots([]).d == 7
    md = MonthDots(2026, 12, {1: "in", 2: "late", 3: "away", 6: "off"}, TODAY)
    assert md.first_col == 1 and md.days == 31  # 2026-12-01 is a Tuesday
    render(md)
    st = StageTrack("주문함")
    assert st.width() == 39
    render(st)
    ring = Ring(3, 5, "3/5", warning=True, diameter=52)
    assert ring.width() == 52
    render(ring)

    reqs = [_r(requester="박지호", owner=ME, date="2026-12-01 09:00"),
            _r(requester="박지호", owner=ME, date="2026-12-02 09:00"),
            _r(requester="박지호", owner=ME, date="2026-12-03 09:00"),
            _r(requester="박지호", owner=ME, date="2026-12-07 09:00"),
            _r(requester=ME, owner="김다온", state="주문함", ordered="2026-11-07")]
    groups = lane_groups(lanes(reqs, ME, MAIL, TODAY), TODAY)
    assert [g["key"] for g in groups] == ["doing", "mine", "incoming"]
    inc = groups[2]
    assert inc["count"] == 4 and inc["memo_warn"] and inc["memo"] == "3일 넘은 것 3"
    assert inc["rows"][0]["warn"] and inc["rows"][0]["trail"] == "7일째"
    assert groups[1]["rows"][0]["sub"] == "김다온 담당 · 11/7 주문"
    assert groups[0]["count"] == 0 and groups[0]["empty"]
    board = LaneBoard(groups, variant="board", rows=3)
    seen, opened = [], []
    board.lane_clicked.connect(seen.append)
    board.open_order.connect(opened.append)
    board.columns["incoming"].clicked.emit("incoming")
    assert seen == ["incoming"] and board.columns["incoming"].selected
    board.columns["incoming"].clicked.emit("incoming")  # again: let go
    assert seen == ["incoming", ""] and not board.columns["incoming"].selected
    from app.ui.widgets import _LaneRow
    rows = board.columns["incoming"].findChildren(_LaneRow)
    assert len(rows) == 3  # rows=3, then '외 1건'
    rows[0].clicked.emit(rows[0].rid)
    assert opened == [reqs[0].id]
    render(board)
    LaneBoard(groups, variant="card", rows=2).set_groups(groups)


def test_orders_page_lane_filter(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app.ui import orders_view
    monkeypatch.setattr(orders_view, "me", lambda: ME)
    b = OrderRequestBoard(None, tmp_path)
    b.load()
    b.save(_r(requester="박지호", owner=ME, item="DMEM"))
    b.save(_r(requester=ME, owner="김다온", item="PBS"))
    b.save(_r(requester="남", owner="김다온", item="FBS"))
    page = orders_view.OrdersPage()
    page.set_board(b, None)
    assert page.table.rowCount() == 3 and page.table.horizontalHeaderItem(0).text() == "단계"
    assert page.table.horizontalHeaderItem(1).text() == "상태"
    assert isinstance(page.table.cellWidget(0, 0).findChild(orders_view.StageTrack), orders_view.StageTrack)
    assert not page.lane_board.isHidden() and set(page.lane_board.columns) == {"doing", "mine", "incoming"}
    page.lane_board.columns["incoming"].clicked.emit("incoming")
    assert page.lane == "incoming" and page.table.rowCount() == 1
    assert page.table.item(0, 5).text() == "DMEM"
    assert not page.lane_chip.isHidden() and page.lane_chip.text().startswith("나에게 들어온 요청만 · 1")
    page.lane_chip.click()
    assert page.lane == "" and page.table.rowCount() == 3 and page.lane_chip.isHidden()
    page.set_lane("mine")
    assert page.table.rowCount() == 1 and page.table.item(0, 5).text() == "PBS"
    page.set_mode("common")
    assert page.lane_board.isHidden() and page.lane_chip.isHidden()
    page.set_mode("requests")
    assert not page.lane_board.isHidden() and page.table.rowCount() == 1


def _fee_state():
    from dataclasses import asdict
    from app.core import budget as B
    rnd = B.FeeRound("2026.12", "2026-12-01", 300_000, 270_000, 3,
                     [B.FeeLine("Yoon", ME, 0), B.FeeLine("Park", "박지호", 0), B.FeeLine("Kim", "김다온", 0)],
                     fee_override=10_000)
    return {"ledger": [asdict(B.Entry("2026.12.02", f"{ME} 랩비", 10_000)),
                       asdict(B.Entry("2026.12.03", "박지호 랩비", 4_000))],
            "rounds": [asdict(rnd)]}


def test_fee_statuses():
    from app.core import budget as B
    rnd, stats = B.fee_statuses(_fee_state())
    assert rnd.label == "2026.12" and [s.state for s in stats] == ["paid", "partial", "none"]
    assert stats[0].last == "2026.12.02" and stats[1].left == 6_000
    _, mine = B.my_fee(_fee_state(), ME)
    assert mine.state == "paid" and B.round_month(rnd.label) == "12월"
    assert B.my_fee(_fee_state(), "없는 사람")[1] is None and B.fee_statuses({}) == (None, [])


def test_dashboards_smoke(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication, QLabel
    QApplication.instance() or QApplication([])
    from app.ui.budget_view import LabFeeCard
    from app.ui.home_view import PersonalHome
    from app.ui.widgets import LaneBoard, Ring
    b = OrderRequestBoard(None, tmp_path)
    b.load()
    b.save(_r(requester="박지호", owner=ME, item="DMEM"))
    b.save(_r(requester=ME, owner="김다온", item="PBS"))
    session = SimpleNamespace(order_requests=b, budget=SimpleNamespace(state=_fee_state()), attendance=None,
                              reservations=None, notices=None)
    home = PersonalHome()
    home.set_sources(None, session, None)
    home.set_user(ME, False)
    home.refresh()
    assert home.c_orders.title_label.text() == "주문 · 진행 0 · 내 요청 1 · 들어온 요청 1"
    assert isinstance(home.order_lanes, LaneBoard) and home.order_lanes.rows == 2
    texts = " ".join(lab.text() for lab in home.c_fee.findChildren(QLabel))
    assert "12월 회차 냄" in texts and home.c_fee.findChild(Ring).text == "✓"
    assert "출퇴근 기록 시트가 없습니다." in " ".join(lab.text() for lab in home.c_att.findChildren(QLabel))
    # nothing to read: the boxes stay, with one line
    home.set_sources(None, SimpleNamespace(order_requests=None, budget=None, attendance=None,
                                           reservations=None, notices=None), None)
    home.refresh()
    assert home.c_fee.isVisibleTo(home) or not home.isVisible()
    assert "랩비 통장 파일이 없습니다." in " ".join(lab.text() for lab in home.c_fee.findChildren(QLabel))
    card = LabFeeCard()
    card.set_budget(SimpleNamespace(state=_fee_state()))
    assert card.ring.text == "1/3" and card.ring.warning and card.unpaid.text() == "안 낸 사람 2"
    assert card.names.text().startswith("박지호, 김다온")
    assert [i[0] for i in card.dots.items] == ["green", "orange", None] and card.dots.d == 10
    card.set_budget(SimpleNamespace(state={}))
    assert card.card.empty.isVisibleTo(card)
