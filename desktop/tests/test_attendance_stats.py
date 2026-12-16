"""출퇴근 통계 (2026-12-16): work hours, weeks, a year grid, and the cards that draw them."""
import os
from datetime import date, time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.core import attendance as att


def _book() -> att.Book:
    nov = att.Month("2026-11", ["가나"])
    nov.days = {date(2026, 11, 2): {"가나": time(9, 0)}, date(2026, 11, 3): {"가나": time(9, 0)}}
    nov.outs = {date(2026, 11, 2): {"가나": time(18, 0)}, date(2026, 11, 3): {"가나": time(19, 0)}}
    dec = att.Month("2026-12", ["가나", "다라"], prev=nov)
    dec.days = {date(2026, 12, 1): {"가나": time(9, 0)},
                date(2026, 12, 2): {"가나": time(9, 30)},
                date(2026, 12, 3): {"가나": time(8, 50)},
                date(2026, 12, 4): {"가나": "휴가"},
                date(2026, 12, 7): {"가나": time(9, 0)}}
    dec.outs = {date(2026, 12, 1): {"가나": time(18, 30)},
                date(2026, 12, 2): {"가나": time(1, 30)}}   # next dawn
    return att.Book(months={"2026-11": nov, "2026-12": dec})


def test_work_minutes_and_month_hours():
    b = _book()
    m = b.month("2026-12")
    assert att.work_minutes(m, date(2026, 12, 1), "가나") == 9 * 60 + 30
    assert att.work_minutes(m, date(2026, 12, 2), "가나") == 16 * 60          # 09:30 → 01:30
    assert att.work_minutes(m, date(2026, 12, 3), "가나") is None             # no clock-out
    hs = att.hour_stats(m, "가나", date(2026, 12, 7))
    assert (hs.total, hs.days, hs.avg) == (25 * 60 + 30, 2, 765)
    assert hs.no_out == 1                                                     # 12/3; today (12/7) not counted
    assert att.clock_text(hs.avg_in) == "09:15" and att.clock_text(hs.avg_out) == "22:00"
    assert att.hour_stats(m, "가나", date(2026, 12, 7), until_day=1).total == 570
    assert att.hours_text(765) == "12시간 45분" and att.hours_text(None) == "—"
    assert [att.hours_level(x) for x in (None, 0, 400, 500, 600, 700)] == [0, 0, 1, 2, 3, 4]


def test_weeks_and_year():
    b = _book()
    wk = att.week_totals(b, "가나", date(2026, 12, 7), weeks=3)
    assert [d for d, _ in wk] == [date(2026, 11, 23), date(2026, 11, 30), date(2026, 12, 7)]
    assert [mins for _, mins in wk] == [0, 25 * 60 + 30, 0]
    first, days = att.year_days(b, "가나", date(2026, 12, 7))
    assert first == date(2025, 12, 8) and first.weekday() == 0
    assert days[date(2026, 11, 3)] == 600 and days[date(2026, 12, 3)] == "open"
    assert days[date(2026, 12, 4)] == "away" and date(2026, 12, 5) not in days
    assert att.year_days(b, "없는사람", date(2026, 12, 7))[1] == {}


def test_new_widgets_paint():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app.ui.widgets import HourScale, TimeBands, WeekBars, YearGrid
    b = _book()
    bars = WeekBars()
    bars.set_bars([("11/30", 1530, False), ("12/7", 0, True)])
    bands = TimeBands()
    bands.set_rows([("12/1 화", 540, 1110, "ontime", "09:00–18:30"), ("12/3 목", 530, None, "open", "퇴근 없음"),
                    ("12/4 금", None, None, "away", "휴가")], 550)
    assert bands.height() == bands.HEAD + 3 * (bands.ROW + bands.GAP)
    grid = YearGrid()
    grid.set_days(*att.year_days(b, "가나", date(2026, 12, 7))[:2], date(2026, 12, 7))
    assert grid.heightForWidth(700) == grid.TOP + 7 * (grid._cell(700) + grid.GAP)
    for w in (bars, bands, grid, HourScale()):
        w.resize(720, max(w.sizeHint().height(), 40))
        assert not w.grab().isNull()


def test_attendance_page_cards(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from pathlib import Path
    from app.core import people, settings
    from app.ui import attendance_view as av

    class Store(att.AttendanceStore):
        def __init__(self, book):
            super().__init__(None, Path("."), "g1")
            self.book = book

    class Proj:
        def members(self):
            return [{"name": "가나"}, {"name": "다라", "manager": True}]

    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "s.json")
    monkeypatch.setattr(av.AttendancePage, "_fetch_calendar", lambda self, force=False: None)
    monkeypatch.setattr(av, "date", type("D", (date,), {"today": staticmethod(lambda: date(2026, 12, 7))}))
    page = av.AttendancePage()
    page.month_key = "2026-12"
    page._cal_cache["2026-12"] = ({}, {}, {})
    people.set_current_user("가나")                       # a member: 근무 시간 + 출·퇴근 시각 (mine)
    page.set_store(Store(_book()), Proj(), "출퇴근 기록")
    assert not page.c_hours.isHidden() and page.c_today.isHidden() and page.c_heat.isHidden()
    assert page.people_list.isHidden()
    assert "25시간 30분" in page.h_total.text()
    assert len(page.bands.rows) == 5 and page.bands.rows[2][3] == "open"   # 12/1·2·3·4·7
    people.set_current_user("다라")                       # a manager: 오늘 현황 + 출·퇴근 시각 + 바둑판
    page.refresh()
    assert page.c_hours.isHidden() and not page.c_today.isHidden() and not page.c_heat.isHidden()
    assert page.people_list.count() == 2 and len(page.heat.cols) == 31
    assert page.people_list.variant == "row" and page.people_list.width() < 190   # names only
    page._pick_person("가나")
    assert "가나" in page.c_times.title.text()
    assert page.heat.rows[0].cells[1].text == "16"     # 12/2: 09:30 → 01:30


def test_my_today_card_year_grid():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app.ui.home_view import PersonalHome
    from app.ui.widgets import YearGrid

    class Session:
        attendance = type("S", (), {"book": _book()})()

    home = PersonalHome()
    home.session, home.user = Session(), "가나"
    home._fill_attendance(date(2026, 12, 7))
    grids = home.c_att.findChildren(YearGrid)
    assert len(grids) == 1 and grids[0].days[date(2026, 12, 1)] == 570
    assert home.board._entry("att")["w"] == 2


def test_manager_cards_keep_height_and_scroll(tmp_path, monkeypatch):
    from pathlib import Path
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app.core import people, settings
    from app.ui import attendance_view as av

    class Store(att.AttendanceStore):
        def __init__(self, book):
            super().__init__(None, Path("."), "g1")
            self.book = book

    class Proj:
        def members(self):
            return [{"name": "가나"}, {"name": "다라", "manager": True}]

    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "s.json")
    monkeypatch.setattr(av.AttendancePage, "_fetch_calendar", lambda self, force=False: None)
    page = av.AttendancePage()
    page.month_key = "2026-12"
    page._cal_cache["2026-12"] = ({}, {}, {})
    people.set_current_user("다라")
    page.set_store(Store(_book()), Proj(), "x")
    assert page.c_times.minimumHeight() == page.c_times.maximumHeight() == av.FIXED_CARD_H
    assert page.c_today.maximumHeight() == av.FIXED_CARD_H
    people.set_current_user("가나")
    page.refresh()
    assert page.c_times.maximumHeight() > av.FIXED_CARD_H
