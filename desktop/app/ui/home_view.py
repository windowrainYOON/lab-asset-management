"""Who uses the app, and their own dashboard.

- UserDialog (Sheet): "누가 이 앱을 쓰고 있나요?" — a member, or 여러 사람이 함께 쓰기. Asked once
  per Mac (local settings `current_user`); changed from the sidebar's name row or 보기 메뉴.
- PersonalHome: "<이름> 님의 오늘" — 내 2주 (RowTimeline: 일정 · 공통 일정 · 업무 · 스프린트 · 주문 ·
  장비 예약 · 자리 비움), today's events, my 당번 due today or late, this month's attendance,
  재고 (HeatGrid, 내 품목 | 공용), today's 장비 예약, my 주문 lanes and the notices. What comes later
  is on the timeline only (2026-12-09). Managers see the 통합 dashboard instead and switch with
  통합 | 나 (people.home_kind).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QRadioButton, QScrollArea, QVBoxLayout, QWidget)

from ..core import people
from .theme import tokens

WEEKDAYS = "월화수목금토일"


def _day(d: date, today: date) -> str:
    if d == today:
        return "오늘"
    if d == today + timedelta(days=1):
        return "내일"
    return f"{d.month}/{d.day} ({WEEKDAYS[d.weekday()]})"


# ---- 누가 이 앱을 쓰고 있나요? ---------------------------------------------------------------
class UserDialog(QDialog):
    def __init__(self, members: list[dict], current: str | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("사용자")
        self.setObjectName("userSheet")
        self.setMinimumWidth(360)
        lay = QVBoxLayout(self)
        m = tokens.space("margin")
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(tokens.space("space-2"))
        title = QLabel("누가 이 앱을 쓰고 있나요?")
        title.setObjectName("sectionTitle")
        lay.addWidget(title)
        sub = QLabel("매니저는 통합 대시보드, 다른 구성원은 개인 대시보드가 열립니다. 이 Mac에만 저장됩니다.")
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        lay.addWidget(sub)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QRadioButton] = {}
        for n in people.names(members):
            label = n + ("  ·  매니저" if people.is_manager(members, n) else "")
            b = QRadioButton(label)
            self.group.addButton(b)
            self.buttons[n] = b
            lay.addWidget(b)
        shared = QRadioButton("여러 사람이 함께 쓰기 (통합 대시보드)")
        self.group.addButton(shared)
        self.buttons[people.SHARED_USER] = shared
        lay.addWidget(shared)
        (self.buttons.get(current or "") or (next(iter(self.buttons.values())))).setChecked(True)
        row = QHBoxLayout()
        row.addStretch(1)
        ok = QPushButton("계속")
        ok.setObjectName("primary")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        lay.addLayout(row)

    def choice(self) -> str:
        return next((k for k, b in self.buttons.items() if b.isChecked()), people.SHARED_USER)


# ---- the data, read off the UI thread --------------------------------------------------------
class _HomeWorker(QThread):
    done = Signal(object, object, object)  # events (this week), (holidays, excluded, leaves), errors

    def __init__(self, setting, members, today: date, parent=None):
        super().__init__(parent)
        self.setting, self.members, self.today = setting, list(members), today

    def run(self):
        from ..core import attendance as att
        from ..integrations import gcalendar
        errors: list[str] = []
        events, cal = [], ({}, {}, {})
        try:
            if gcalendar.can_use() and gcalendar.selected_calendars(self.setting):
                from ..core.dash_data import window
                lo, hi = window(self.today)  # the 내 2주 timeline's whole range (today is in it)
                t0 = datetime.combine(lo, time()).astimezone()
                events, errs = gcalendar.list_all(gcalendar.selected_calendars(self.setting), t0,
                                                  datetime.combine(hi + timedelta(days=1), time()).astimezone())
                errors += errs
                first = self.today.replace(day=1)
                h, e, lv, errs = att.load_calendar_info(self.setting, first, self.today, self.members)
                cal = (h, e, lv)
                errors += errs
        except Exception as exc:  # noqa: BLE001  the cards still show what they can
            errors.append(str(exc))
        self.done.emit(events, cal, errors)


# ---- cards -----------------------------------------------------------------------------
class HomeCard(QFrame):
    """A dashboard card: title, a ‘탭 ›’ link to where it is edited, then rows."""
    open_tab = Signal(str)

    def __init__(self, title: str, tab: str = "", link: str = ""):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        p = tokens.space("card-pad")
        lay.setContentsMargins(p, p, p, p)
        lay.setSpacing(tokens.space("space-2"))
        head = QHBoxLayout()
        t = QLabel(title)
        t.setObjectName("sectionTitle")
        t.setWordWrap(True)
        self.title_label = t
        head.addWidget(t, 1)
        if tab:
            more = QPushButton(f"{link or title} ›")
            more.setObjectName("plain")
            more.clicked.connect(lambda: self.open_tab.emit(tab))
            head.addWidget(more, 0, Qt.AlignTop)
        lay.addLayout(head)
        self.body = QVBoxLayout()
        self.body.setSpacing(tokens.space("space-1"))
        lay.addLayout(self.body)
        lay.addStretch(1)

    def clear(self) -> None:
        while self.body.count():
            it = self.body.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif it.layout() is not None:
                _drop_layout(it.layout())

    def add(self, *cells: str | QWidget, muted_first: bool = False) -> QHBoxLayout:
        """One row: text cells (the last one takes the rest) or widgets."""
        row = QHBoxLayout()
        row.setSpacing(tokens.space("space-2"))
        for i, c in enumerate(cells):
            w = c if isinstance(c, QWidget) else QLabel(c)
            if isinstance(w, QLabel):
                w.setWordWrap(True)  # FitBox: wrap, never clip
                if muted_first and i == 0:
                    w.setObjectName("muted")
            row.addWidget(w, 1 if i == len(cells) - 1 else 0)
        self.body.addLayout(row)
        return row

    def note(self, text: str) -> None:
        lab = QLabel(text)
        lab.setObjectName("muted")
        lab.setWordWrap(True)
        self.body.addWidget(lab)


def _drop_layout(lay) -> None:
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            # One reference for all three calls: with setParent(None) the widget became Python's,
            # and the throw-away wrapper of it.widget() then deleted it at once, so the next
            # it.widget() handed back a freed widget. That corrupted memory and the app quit at
            # launch whenever 내 당번 had a task due today (2026-12-09).
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            _drop_layout(it.layout())


def _big(value: str, label: str) -> QWidget:
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(0)
    a = QLabel(value)
    a.setObjectName("bigNumber")
    f = tokens.tabular(a.font())
    f.setPixelSize(tokens.type_style("mac-title-1")["size"])
    f.setWeight(f.Weight.DemiBold)
    a.setFont(f)
    b = QLabel(label)
    b.setObjectName("muted")
    v.addWidget(a)
    v.addWidget(b)
    return w


class PersonalHome(QWidget):
    """<이름> 님의 오늘: only what is mine (people.home_kind = 'personal')."""
    open_tab = Signal(str)          # a home tab key: schedule, work, attendance, reservations, orders, notices
    open_notice = Signal(str)
    open_order = Signal(str)        # an order request id: opens it in the 주문 tab
    open_lane = Signal(str)         # an order lane (doing | mine | incoming): the 주문 tab, filtered
    open_target = Signal(object)    # a 내 2주 bar or 재고 cell (core/dash_data targets)
    home_switch = Signal(str)       # managers: 'lab' (통합) | 'personal' (나)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = None
        self.session = None
        self.work = None            # WorkController
        self.user = ""
        self.events: list = []
        self.cal = ({}, {}, {})
        self._errors: list[str] = []
        self._worker: _HomeWorker | None = None
        self._loaded_day: date | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("pageBody")
        scroll.setWidget(body)
        root = QVBoxLayout(body)
        m = tokens.space("margin")
        root.setContentsMargins(m, m, m, m)
        root.setSpacing(tokens.space("gap-section"))
        from .widgets import PageHeader, Segmented
        self.header = PageHeader()
        self.title = self.header.title
        self.sub = self.header  # setText = meta
        self.switch = Segmented([("lab", "통합"), ("personal", "나")])
        self.switch.set_current("personal")
        self.switch.changed.connect(self.home_switch)
        self.header.add_action(self.switch)
        root.addWidget(self.header)

        from .dash_viz import MY_KINDS, StockHeatCard, TimelineCard
        self.c_timeline = TimelineCard("내 2주", "종류별", MY_KINDS)
        self.c_timeline.open_target.connect(self.open_target)
        self.c_stock = StockHeatCard("재고", ("personal", "common"))
        self.c_stock.open_target.connect(self.open_target)
        self.c_stock.scope_changed.connect(lambda _k: self._fill_stock())
        self.c_events = HomeCard("오늘 일정", "schedule", "일정")
        self.c_work = HomeCard("내 당번", "work", "업무")
        self.c_att = HomeCard("내 출근", "attendance", "기록")
        self.c_res = HomeCard("내 장비 예약", "reservations", "예약")
        # 주문: the three lanes (진행 중 · 내 요청 · 들어온 요청), two columns wide
        self.c_orders = HomeCard("주문", "orders", "주문 탭 열기")
        from .widgets import LaneBoard
        self.order_lanes = LaneBoard(variant="card", rows=2)
        self.order_lanes.open_order.connect(self.open_order)
        self.order_lanes.lane_clicked.connect(lambda k: k and self.open_lane.emit(k))
        self.c_orders.layout().insertWidget(1, self.order_lanes)
        self.c_fee = HomeCard("내 랩비", "budget", "예산")
        self.c_notices = HomeCard("공지", "notices", "공지사항")
        # 카드 배치는 사람마다 (편집: 옮기기 · 숨기기 · 크기, 2026-12-16)
        from .card_board import CardBoard
        self.board = CardBoard("me")
        for key, title, card, w, h in (("timeline", "내 2주", self.c_timeline, 3, 1),
                                       ("att", "내 출근", self.c_att, 2, 2),
                                       ("events", "오늘 일정", self.c_events, 1, 1),
                                       ("work", "내 당번", self.c_work, 1, 1),
                                       ("res", "내 장비 예약", self.c_res, 1, 1),
                                       ("stock", "재고", self.c_stock, 2, 1),
                                       ("fee", "내 랩비", self.c_fee, 1, 1),
                                       ("orders", "주문", self.c_orders, 2, 2),
                                       ("notices", "공지", self.c_notices, 1, 2)):
            self.board.add_card(key, title, card, w, h)
            if isinstance(card, HomeCard):
                card.open_tab.connect(self.open_tab)
        self.cards = [t.card for t in self.board.tiles.values()]
        self.header.add_action(self.board.bar)
        root.addWidget(self.board)
        root.addStretch(1)

    # -- data ----------------------------------------------------------------------------------
    def set_sources(self, project, session, work) -> None:
        self.project, self.session, self.work = project, session, work
        self._loaded_day = None
        if self.user:
            self.board.set_owner(project, self.user)

    def set_user(self, name: str, manager: bool) -> None:
        self.user = name
        self.board.set_owner(self.project, name or people.SHARED_USER)
        self.switch.setVisible(manager)
        self.switch.set_current("personal")
        self.refresh()

    def members(self) -> list[dict]:
        return self.project.members() if self.project is not None else []

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        if self._loaded_day != date.today():
            self.load()
        else:
            self.refresh()

    def load(self) -> None:
        """Read this week's events and this month's 휴가/공휴일 in the background."""
        if self.project is None or (self._worker is not None and self._worker.isRunning()):
            self.refresh()
            return
        self._loaded_day = date.today()
        w = _HomeWorker(self.project.setting("calendar"), self.members(), date.today(), self)
        w.done.connect(self._loaded)
        self._worker = w
        w.start()
        self.refresh()

    def _loaded(self, events, cal, errors) -> None:
        self.events, self.cal, self._errors = list(events or []), cal, list(errors or [])
        self.refresh()

    # -- drawing ---------------------------------------------------------------------------------
    def refresh(self) -> None:
        today = date.today()
        first = self.user.split()[0] if self.user else ""
        short = first[1:] if len(first) == 3 else first  # 김다온 → 하늘
        self.title.setText(f"{short} 님의 오늘" if short else "나의 오늘")
        self.sub.setText(f"{today.month}월 {today.day}일 {WEEKDAYS[today.weekday()]}요일")
        self._fill_timeline(today)
        self._fill_events(today)
        self._fill_work(today)
        self._fill_stock()
        self._fill_attendance(today)
        self._fill_reservations(today)
        self._fill_orders()
        self._fill_fee()
        self._fill_notices()

    def _mine(self, ev) -> bool:
        who = people.persons_of(ev, self.members())
        if who and not people.is_all(ev):
            return self.user in who
        if who and self.user in who:  # 전체 미팅 the user leads
            return True
        from ..integrations import gcalendar
        lab = gcalendar.lab_calendar(self.project.setting("calendar") if self.project else None)
        return ((getattr(ev, "assignee", "") or "") == "all" or people.kind_of(ev) == "official"
                or (lab is not None and getattr(ev, "calendar_id", "") == lab["id"]))

    def _fill_timeline(self, today: date) -> None:
        """내 2주: one row per kind, two weeks shown, two before and four after drawn."""
        from ..core import dash_data as D
        from ..integrations import gcalendar
        from .dash_viz import me_email
        if not self.user:
            self.c_timeline.timeline.empty_text = "사용자를 고르면 내 일정이 보입니다."
            self.c_timeline.set_rows([], today)
            return
        s = self.session
        orders = s.order_requests.requests() if s is not None and getattr(s, "order_requests", None) else []
        res = s.reservations.reservations() if s is not None and getattr(s, "reservations", None) else []
        projects = self.work.projects() if self.work is not None else []
        tasks = self.work.tasks() if self.work is not None else []
        requests = self.work.requests() if self.work is not None else []
        lab = gcalendar.lab_calendar(self.project.setting("calendar") if self.project else None)
        rows = D.my_timeline(self.user, self.members(), self.events, projects, tasks, requests, orders, res,
                             today, is_lab=lambda ev: lab is not None and getattr(ev, "calendar_id", "") == lab["id"],
                             me_email=me_email(self.members(), self.user))
        self.c_timeline.set_rows(rows, today)

    def _fill_stock(self) -> None:
        """재고: 종류 × 보관 위치, 부족+소진, of my own items or the lab's (내 품목 | 공용)."""
        from .dash_viz import stock_rows
        scope = self.c_stock.scope
        if self.project is None:
            return
        try:
            from ..core import personal_assets as PA
            owner = None
            if scope == "personal":
                owner = self.user if self.user in PA.owners(self.project, "personal") else "\x00none"
            self.c_stock.set_heat(stock_rows(self.project, scope, owner), scope)
        except Exception:  # noqa: BLE001  a view must never break the home page
            self.c_stock.setVisible(False)

    def _fill_events(self, today: date) -> None:
        """오늘 일정 only: the days after are on the 내 2주 timeline."""
        from .calendar_views import event_label
        c = self.c_events
        c.clear()
        now = datetime.now().astimezone()
        rows = []
        for ev in self.events:
            if not self._mine(ev):
                continue
            days = people.event_days(ev)
            if not days or days[-1] < today or days[0] > today:
                continue
            end = ev.end if isinstance(ev.end, datetime) else None
            if end is not None and (end.astimezone() if end.tzinfo else end.astimezone()) < now:
                continue  # already over
            d = max(days[0], today)
            when = "종일" if ev.all_day or not isinstance(ev.start, datetime) else \
                (ev.start.astimezone() if ev.start.tzinfo else ev.start).strftime("%H:%M")
            rows.append((d, ev.all_day, when, event_label(ev)))
        rows.sort(key=lambda r: (r[0], not r[1], r[2]))
        for d, _ad, when, label in rows[:8]:
            c.add(f"{_day(d, today)} {when}", label, muted_first=True)
        if not rows:
            c.note("오늘 남은 내 일정이 없습니다." if not self._errors else
                   "일정을 읽지 못했습니다: " + "; ".join(self._errors[:1]))

    def _fill_work(self, today: date) -> None:
        c = self.c_work
        c.clear()
        if self.work is None:
            c.note("업무 파일이 없습니다.")
            return
        projects = {p.id: p for p in self.work.projects()}
        # today's and late turns (and today's done ones); the turns to come are on the timeline
        rot = {p.id for p in projects.values() if p.kind != "milestone"}
        since = today - timedelta(days=31)
        mine = [t for t in self.work.tasks() if t.day and since <= t.day <= today and self.user in t.people
                and not t.person_done(self.user) and t.project_id in rot]
        mine += [t for t in self.work.tasks() if t.day == today and self.user in t.people and t.done]
        mine.sort(key=lambda t: (t.day, t.done))
        for t in mine[:5]:
            p = projects.get(t.project_id)
            name = t.title or (p.duty() if p else "") or (p.name if p else "")
            row = c.add(_day(t.day, today), name, muted_first=True)
            if t.day == today:
                b = QPushButton("완료 취소" if t.done else "완료")
                b.setObjectName("plain" if t.done else "primary")
                b.clicked.connect(lambda _=False, tid=t.id, done=t.done: self._done(tid, not done))
                row.addWidget(b)
        if not mine:
            c.note("오늘이나 밀린 당번이 없습니다. 다음 차례는 위 ‘내 2주’에 있습니다.")

    def _done(self, tid: str, done: bool) -> None:
        self.work.set_done(tid, done)
        self.refresh()

    def _fill_attendance(self, today: date) -> None:
        from ..core import attendance as att
        c = self.c_att
        c.clear()
        store = getattr(self.session, "attendance", None) if self.session is not None else None
        book = store.book if store is not None and getattr(store, "book", None) else None
        m = book.month(att.month_key(today)) if book is not None else None
        if m is None or self.user not in m.people:
            c.note("이번 달 출퇴근 기록에 내 열이 없습니다." if m is not None else "출퇴근 기록 시트가 없습니다.")
            return
        s = book.settings
        h, e, lv = self.cal
        st = att.person_stats(m, self.user, s, h, e, today, lv)
        marks = {}
        for d in m.dates():
            if d.year != today.year or d.month != today.month:
                continue
            if not att.day_info(d, s, h, e).workday:
                marks[d.day] = "off"
                continue
            if d > today:
                continue
            kind = att.day_status(m, d, self.user, s, lv)
            marks[d.day] = {"late": "late", "ontime": "in", "excused": "in", "halfday": "in",
                            "leave": "away", "text": "away"}.get(kind, "")
        from .widgets import HourScale, MonthDots, Ring, WeekBars, YearGrid
        away = sum(1 for v in marks.values() if v == "away")
        hs = att.hour_stats(m, self.user, today)
        prev_key = att.month_key(date(today.year, today.month, 1) - timedelta(days=1))
        pm = book.month(prev_key)
        prev_same = att.hour_stats(pm, self.user, today, until_day=today.day) if pm and self.user in pm.people else None
        prev_all = att.hour_stats(pm, self.user, today) if pm and self.user in pm.people else None

        def diff(now: int | None, before: int | None, what: str) -> str:
            if now is None or not before:
                return what + " 비교 없음"
            d = now - before
            return f"{what} {'+' if d >= 0 else '−'}{att.hours_text(abs(d))}"

        top = QHBoxLayout()
        top.setSpacing(tokens.space("gap-section"))
        ring_box = QHBoxLayout()
        ring_box.setSpacing(tokens.space("space-2"))
        ring = Ring(st.present, st.workdays, f"{round(100 * st.present / st.workdays)}%" if st.workdays else "—",
                    diameter=52)
        ring_box.addWidget(ring, 0, Qt.AlignVCenter)
        words = QVBoxLayout()
        words.setSpacing(0)
        a = QLabel(f"출근 {st.present} / {st.workdays}일")
        a.setObjectName("sectionTitle")
        b = QLabel(f"지각 {st.late}회 · 휴가 {max(st.leave, away)}일")
        b.setObjectName("muted")
        words.addWidget(a)
        words.addWidget(b)
        ring_box.addLayout(words)
        top.addLayout(ring_box, 1)
        top.addWidget(_big(att.hours_text(hs.total) if hs.days else "—",
                           "이번 달 총 근무 · " + diff(hs.total if hs.days else None,
                                                     prev_same.total if prev_same else None, "지난달 같은 기간")), 1)
        top.addWidget(_big(att.hours_text(hs.avg), "하루 평균 · " + diff(hs.avg, prev_all.avg if prev_all else None,
                                                                    "지난달")), 1)
        c.body.addLayout(top)

        mid = QHBoxLayout()
        mid.setSpacing(tokens.space("gap-section"))
        mid.addWidget(MonthDots(today.year, today.month, marks, today), 0, Qt.AlignBottom)
        weeks = QVBoxLayout()
        weeks.setSpacing(tokens.space("space-1"))
        cap = QLabel("주별 근무 시간 · 최근 8주")
        cap.setObjectName("muted")
        weeks.addWidget(cap)
        bars = WeekBars(110)
        wk = att.week_totals(book, self.user, today)
        bars.set_bars([(f"{mon.month}/{mon.day}", mins, i == len(wk) - 1) for i, (mon, mins) in enumerate(wk)])
        weeks.addWidget(bars)
        mid.addLayout(weeks, 1)
        c.body.addLayout(mid)

        first, days = att.year_days(book, self.user, today)
        mins = [v for v in days.values() if isinstance(v, int)]
        head = QLabel(f"지난 1년 · 하루 근무 시간  ·  총 {sum(mins) // 60:,}시간 · 출근 "
                      f"{sum(1 for v in days.values() if v != 'away')}일")
        head.setObjectName("muted")
        c.body.addWidget(head)
        grid = YearGrid()
        grid.set_days(first, days, today)
        c.body.addWidget(grid)
        c.body.addWidget(HourScale())

        v = m.get(today, self.user)
        status = att.day_status(m, today, self.user, s, lv)
        word = {"late": "지각", "excused": "지각 감안", "ontime": "정시", "leave": "휴가", "halfday": "오전 반차",
                "text": str(v)}.get(status, "아직 기록 없음")
        out = m.get_out(today, self.user)
        state = (" · 근무 중" if out is None else f" · {out.strftime('%H:%M')} 퇴근") if isinstance(v, time) else ""
        line = QLabel("오늘 " + (v.strftime("%H:%M") + " · " if isinstance(v, time) else "") + word + state)
        line.setWordWrap(True)
        c.body.addWidget(line)

    def _fill_reservations(self, today: date) -> None:
        from ..core.reservations import same_person
        c = self.c_res
        c.clear()
        board = getattr(self.session, "reservations", None) if self.session is not None else None
        if board is None:
            c.note("장비 예약 파일이 없습니다.")
            return
        eq = {x.id: x.name for x in board.equipment()}
        now = datetime.now()
        mine = sorted((r for r in board.reservations() if same_person(r.person, self.user) and r.end >= now
                       and r.start.date() <= today), key=lambda r: r.start)
        for r in mine[:5]:
            c.add(eq.get(r.equipment_id, r.equipment),
                  f"{_day(r.start.date(), today)} {r.start:%H:%M}–{r.end:%H:%M}")
        if not mine:
            c.note("오늘 남은 내 예약이 없습니다.")

    def _fill_orders(self) -> None:
        """주문: 진행 중 · 내 요청 · 들어온 요청 (LaneBoard card, two rows per lane)."""
        from .orders_view import lane_groups
        c = self.c_orders
        c.clear()
        board = getattr(self.session, "order_requests", None) if self.session is not None else None
        if board is None or not self.user:
            self.order_lanes.setVisible(False)
            c.title_label.setText("주문")
            c.note("주문 요청 파일이 없습니다." if board is None else "사용자를 고르면 내 주문이 보입니다.")
            return
        m = people.member(self.members(), self.user) or {}
        lanes = board.lanes(self.user, m.get("email", ""))
        n = {k: len(g["open"]) for k, g in lanes.items()}
        c.title_label.setText(f"주문 · 진행 {n['doing']} · 내 요청 {n['mine']} · 들어온 요청 {n['incoming']}")
        self.order_lanes.set_groups(lane_groups(lanes))
        self.order_lanes.setVisible(True)

    def _fill_fee(self) -> None:
        """내 랩비: the newest round, paid (✓) or what is left, in a Ring."""
        from ..core import budget as B
        from .widgets import Ring
        c = self.c_fee
        c.clear()
        book = getattr(self.session, "budget", None) if self.session is not None else None
        state = getattr(book, "state", None) if book is not None else None
        if not state:
            c.note("랩비 통장 파일이 없습니다.")
            return
        m = people.member(self.members(), self.user) or {}
        rnd, me = B.my_fee(state, self.user, m.get("english", ""))
        if rnd is None:
            c.note("아직 랩비 회차가 없습니다.")
            return
        if me is None:
            c.note(f"{B.round_month(rnd.label)} 회차에 내 줄이 없습니다.")
            return
        left = me.left
        short = f"{left / 10000:.1f}".rstrip("0").rstrip(".") + "만" if left >= 10000 else f"{left:,}"
        row = QHBoxLayout()
        row.setSpacing(tokens.space("space-3"))
        row.addWidget(Ring(min(me.paid, me.total), me.total or 1, "✓" if not left else short, warning=bool(left)),
                      0, Qt.AlignVCenter)
        month = B.round_month(rnd.label)
        if not left:
            text = f"{month} 회차 냄" + (f" · {me.last}" if me.last else "") + f" · {B.won(me.total)}"
        elif me.paid:
            text = f"{month} 회차 일부 냄 · 남은 {B.won(left)} ({B.won(me.total)} 중)"
        else:
            text = f"{month} 회차 아직 · {B.won(me.total)}"
        lab = QLabel(text)
        lab.setWordWrap(True)
        row.addWidget(lab, 1)
        c.body.addLayout(row)

    def _fill_notices(self) -> None:
        from ..core.notices import newest
        c = self.c_notices
        c.clear()
        board = getattr(self.session, "notices", None) if self.session is not None else None
        notices = newest(board.notices, 3) if board is not None else []
        for n in notices:
            b = QPushButton(("● " if not n.read_by(self.user) else "") + n.title)
            b.setObjectName("plain")
            b.setToolTip("안 읽음" if not n.read_by(self.user) else "읽음")
            b.clicked.connect(lambda _=False, nid=n.id: self.open_notice.emit(nid))
            c.add(b, "안 읽음" if not n.read_by(self.user) else "읽음")
        if not notices:
            c.note("공지가 없습니다.")
