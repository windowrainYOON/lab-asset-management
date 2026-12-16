"""What the dashboard timeline (RowTimeline) and heat grids (HeatGrid) show. UI-free.

- lab_timeline: 연구실 2주 on the 통합 dashboard. One row per member (휴가 · 당번 · 일정), then one
  row per 스프린트 (start → 마감, goals done as a filled part, ◆ on the due day).
- my_timeline: 내 2주 on 나의 오늘. One row per kind: 일정 · 공통 일정 · 업무 · 스프린트 · 주문 ·
  장비 예약 · 자리 비움 (other people's 휴가 and 공식 일정 only).
- work_heat: 업무 진행, person × 업무, 완료율 (done / all) of this month's 당번 turns, the open
  sprints' goals and the 받은 요청 (acknowledged / received).
- stock_heat: 재고 상태, 종류 × 보관 위치, how many items are 부족 or 소진.

Click targets are small tuples the window understands:
("schedule", date) · ("work", project_id) · ("requests",) · ("orders", request_id) ·
("reservations", equipment_id) · ("assets", scope, kinds, places, states).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from . import people
from . import work as W

WINDOW_BEFORE, WINDOW_AFTER = 17, 24   # days drawn around today (2 weeks before the window, 4 after)
OLD_REQUEST_DAYS = 3                   # 받은 요청 not acknowledged after this many days: red dot
MAX_COLS, MAX_ROWS = 10, 8
OTHER = "기타"
NO_PLACE_SHORT = "미등록"


@dataclass
class TBar:
    start: date
    end: date                   # inclusive
    kind: str                   # 휴가 · 당번 · 일정 · 스프린트 · 요청 · 주문함 · 입고 · 예약 · 공통
    text: str = ""
    tip: str = ""
    target: object = None
    progress: float | None = None
    due: date | None = None
    late: bool = False
    open: bool = False
    next: bool = False


@dataclass
class TRow:
    label: str
    bars: list[TBar] = field(default_factory=list)
    sub: str = ""
    me: bool = False
    group: str = ""
    target: object = None


def window(today: date) -> tuple[date, date]:
    return today - timedelta(days=WINDOW_BEFORE), today + timedelta(days=WINDOW_AFTER)


def _in(a: date, b: date, lo: date, hi: date) -> bool:
    return a <= hi and b >= lo


def _span(a: date, b: date) -> str:
    if a == b:
        return f"{a.month}월 {a.day}일"
    if a.month == b.month:
        return f"{a.month}월 {a.day}일–{b.day}일"
    return f"{a.month}월 {a.day}일–{b.month}월 {b.day}일"


def _ev_days(ev) -> tuple[date, date] | None:
    days = people.event_days(ev)
    return (days[0], days[-1]) if days else None


def _ev_bar(ev, kind: str, text: str, who: str = "") -> TBar | None:
    d = _ev_days(ev)
    if d is None:
        return None
    a, b = d
    tip = ", ".join(x for x in (who, kind, _span(a, b), ev.title if text != ev.title else "") if x)
    return TBar(a, b, kind, text, tip, ("schedule", a))


# ---- 연구실 2주 -------------------------------------------------------------------------------
def _turn_bars(projects, tasks, person: str, lo: date, hi: date, today: date) -> list[TBar]:
    out = []
    by_id = {p.id: p for p in projects}
    for t in tasks:
        p = by_id.get(t.project_id)
        if p is None or p.kind != "rotation" or person not in t.people:
            continue
        span = W.turn_span(p, t)
        if span is None or not _in(span[0], span[1], lo, hi):
            continue
        a, b = span
        name = t.title or p.duty() or p.name
        out.append(TBar(a, b, "당번", name, f"{person}, 당번 {name}, {_span(a, b)}" +
                        (" · 완료" if t.person_done(person) else ""), ("work", p.id), next=a > today))
    return out


def _sprint_rows(projects, tasks, lo: date, hi: date, today: date, person: str | None = None) -> list[TRow]:
    rows = []
    for p in projects:
        if p.kind != "milestone":
            continue
        for s in W.sprints_of(p):
            a, b = s.start_day, s.due_day
            if a is None or b is None or not _in(a, b, lo, hi):
                continue
            goals = W.goals_of(tasks, s.id)
            if person is not None and not any(person in g.people for g in goals) and person not in p.members:
                continue
            done, total = sum(1 for g in goals if g.done), len(goals)
            late = not s.closed and b < today
            state = W.sprint_state(s, today)[1]
            rows.append(TRow(p.name, [TBar(a, b, "스프린트", s.name or s.label,
                                           f"{p.name} · {s.title}, {_span(a, b)}, 목표 {done}/{total} 완료 · {state}",
                                           ("work", p.id), progress=(done / total) if total else 0.0, due=b,
                                           late=late)],
                             sub=s.label, group="스프린트", target=("work", p.id)))
    return rows


def lab_timeline(members: list[dict], events, projects, tasks, today: date, me: str = "") -> list[TRow]:
    lo, hi = window(today)
    names = people.names(members)
    rows = []
    for n in names:
        bars = []
        for ev in events:
            who = people.persons_of(ev, members)
            if n not in who or people.is_all(ev):
                continue
            k = people.kind_of(ev)
            if k == "leave":
                b = _ev_bar(ev, "휴가", people.kind_label(ev) or "휴가", n)
            elif k == "official" or (ev.all_day and k not in ("meeting", "class")):
                b = _ev_bar(ev, "일정", ev.title or "일정", n)
            else:
                continue
            if b is not None and _in(b.start, b.end, lo, hi):
                bars.append(b)
        bars += _turn_bars(projects, tasks, n, lo, hi, today)
        rows.append(TRow(n, bars, me=(n == me), group="구성원", target=("schedule_person", n)))
    return rows + _sprint_rows(projects, tasks, lo, hi, today)


# ---- 내 2주 -----------------------------------------------------------------------------------
MY_ROWS = ["일정", "공통 일정", "업무", "스프린트", "주문", "장비 예약", "자리 비움"]


def _dt(text: str) -> date | None:
    try:
        return datetime.fromisoformat(str(text).strip()[:10]).date()
    except ValueError:
        return None


def my_timeline(me: str, members: list[dict], events, projects, tasks, requests, orders, reservations,
                today: date, is_lab=lambda ev: False, me_email: str = "") -> list[TRow]:
    lo, hi = window(today)
    rows = {k: [] for k in MY_ROWS}
    for ev in events:
        who = people.persons_of(ev, members)
        k = people.kind_of(ev)
        if me in who and not people.is_all(ev):
            b = _ev_bar(ev, "휴가" if k == "leave" else "일정",
                        (people.kind_label(ev) or "휴가") if k == "leave" else (ev.title or "일정"))
            if b:
                rows["일정"].append(b)
        elif people.is_all(ev) or (not who and (k == "official" or is_lab(ev))):
            b = _ev_bar(ev, "공통", ev.title or "일정")
            if b:
                rows["공통 일정"].append(b)
        elif who and me not in who and k in ("leave", "official"):
            names = ", ".join(who)
            b = _ev_bar(ev, "휴가" if k == "leave" else "일정",
                        f"{names} {people.kind_label(ev) or '휴가'}" if k == "leave" else f"{names} · {ev.title}",
                        names)
            if b:
                rows["자리 비움"].append(b)
    rows["업무"] += _turn_bars(projects, tasks, me, lo, hi, today)
    for r in requests or []:
        if me not in (r.to or []):
            continue
        a = _dt(r.date)
        if a is None:
            continue
        end = _dt(r.ack_at) if r.acked else None
        b = end or today
        if not _in(a, max(a, b), lo, hi):
            continue
        rows["업무"].append(TBar(a, max(a, b), "요청", r.work or "요청",
                                 f"{r.sender}의 요청 · {r.work}, {_span(a, max(a, b))}" +
                                 (" · 확인함" if r.acked else " · 아직 확인 전"),
                                 ("requests",), open=not r.acked))
    for s_row in _sprint_rows(projects, tasks, lo, hi, today, person=me):
        rows["스프린트"] += s_row.bars
    for o in orders or []:
        mine = people.person_key(o.requester) == people.person_key(me) or \
            people.person_key(o.owner) == people.person_key(me) or \
            (me_email and me_email.lower() in (o.requester_email.lower(), o.owner_email.lower()))
        if not mine or o.state == "취소":
            continue
        a = _dt(o.date)
        if a is None:
            continue
        if o.state == "입고됨":
            b = _dt(o.received) or a
            kind, open_ = "입고", False
        else:
            b, kind, open_ = today, ("주문함" if o.state == "주문함" else "요청"), True
        if not _in(a, max(a, b), lo, hi):
            continue
        rows["주문"].append(TBar(a, max(a, b), kind, o.item or "주문",
                                 f"{o.item}, {o.state}, {_span(a, max(a, b))}", ("orders", o.id), open=open_))
    from .reservations import same_person
    for r in reservations or []:
        if not same_person(r.person, me):
            continue
        a, b = r.start.date(), r.end.date()
        if not _in(a, b, lo, hi):
            continue
        rows["장비 예약"].append(TBar(a, b, "예약", r.equipment,
                                    f"{r.equipment}, {a.month}월 {a.day}일 {r.start:%H:%M}–{r.end:%H:%M}",
                                    ("reservations", r.equipment_id)))
    targets = {"일정": ("schedule", today), "공통 일정": ("schedule", today), "업무": ("work", None),
               "스프린트": ("work", None), "주문": ("orders", None), "장비 예약": ("reservations", None),
               "자리 비움": ("schedule", today)}
    out = []
    for k in MY_ROWS:
        bars = [b for b in rows[k] if _in(b.start, b.end, lo, hi)]
        if k == "자리 비움" and not bars:
            continue
        out.append(TRow(k, bars, target=targets[k]))
    return out


# ---- 업무 진행 (완료율) -----------------------------------------------------------------------
@dataclass
class WorkCell:
    done: int = 0
    total: int = 0
    late: int = 0


@dataclass
class WorkHeat:
    cols: list[tuple[str, object]]                 # (label, target)
    rows: list[tuple[str, list[WorkCell]]]          # (person, cells)

    def totals(self) -> tuple[int, int]:
        return (sum(c.done for _, cs in self.rows for c in cs), sum(c.total for _, cs in self.rows for c in cs))

    def worst(self) -> tuple[str, str, WorkCell] | None:
        best = None
        for name, cells in self.rows:
            for (label, _t), c in zip(self.cols, cells):
                if c.total >= 3 and (best is None or c.done / c.total < best[2].done / best[2].total):
                    best = (name, label, c)
        if best is None:
            for name, cells in self.rows:
                for (label, _t), c in zip(self.cols, cells):
                    if c.total and (best is None or c.done / c.total < best[2].done / best[2].total):
                        best = (name, label, c)
        return best


def work_heat(members: list[dict], projects, tasks, requests, today: date) -> WorkHeat:
    names = people.names(members)
    month0 = today.replace(day=1)
    cols: list[tuple[str, object]] = []
    per: list[dict[str, WorkCell]] = []
    for p in projects:
        if p.kind == "rotation":
            cells: dict[str, WorkCell] = {}
            for t in W.of_project(tasks, p.id):
                d = t.day
                if d is None or d < month0 or d > today:
                    continue
                span = W.turn_span(p, t)
                for who in t.people:
                    c = cells.setdefault(who, WorkCell())
                    c.total += 1
                    if t.person_done(who):
                        c.done += 1
                    elif span and span[1] < today:
                        c.late += 1
            if cells:
                cols.append((p.duty() or p.name, ("work", p.id)))
                per.append(cells)
        elif p.kind == "milestone":
            cells = {}
            for s in W.open_sprints(p, today):
                for g in W.goals_of(tasks, s.id):
                    for who in g.people:
                        c = cells.setdefault(who, WorkCell())
                        c.total += 1
                        if g.done:
                            c.done += 1
                        elif s.due_day and s.due_day < today:
                            c.late += 1
            if cells:
                cols.append((p.name, ("work", p.id)))
                per.append(cells)
    req: dict[str, WorkCell] = {}
    for r in requests or []:
        d = _dt(r.date)
        if d is None:
            continue
        if not r.acked and d < month0 - timedelta(days=60):
            continue  # very old unanswered requests are noise
        if r.acked and d < month0:
            continue
        for who in r.to or []:
            c = req.setdefault(who, WorkCell())
            c.total += 1
            if r.acked:
                c.done += 1
            elif (today - d).days > OLD_REQUEST_DAYS:
                c.late += 1
    if req:
        cols.append(("받은 요청", ("requests",)))
        per.append(req)
    rows = []
    for n in names:
        cells = [m.get(n, WorkCell()) for m in per]
        if any(c.total for c in cells):
            rows.append((n, cells))
    return WorkHeat(cols, rows)


# ---- 재고 상태 (종류 × 보관 위치) -------------------------------------------------------------
@dataclass
class StockCell:
    low: int = 0
    out: int = 0

    @property
    def short(self) -> int:
        return self.low + self.out


@dataclass
class StockHeat:
    cols: list[tuple[str, frozenset]]               # (label, place keys)
    rows: list[tuple[str, frozenset, list[StockCell]]]  # (label, kinds, cells)
    items: int = 0

    def total(self) -> int:
        return sum(c.short for _l, _k, cs in self.rows for c in cs)

    def best(self) -> tuple[str, str, StockCell] | None:
        best = None
        for label, _k, cells in self.rows:
            for (cl, _p), c in zip(self.cols, cells):
                if c.short and (best is None or c.short > best[2].short):
                    best = (label, cl, c)
        return best


def stock_heat(rows, order: list[str]) -> StockHeat:
    """rows: personal_assets.AssetRow. Columns follow the 보관 위치 list (only places that hold
    something), then other text, 미등록 last; past MAX_COLS the rarest fold into 기타. Rows are
    종류, most 부족+소진 first; past MAX_ROWS the rest fold into 기타."""
    from .personal_assets import NO_KIND
    from .places import NO_PLACE, keys
    rkeys = [(r, keys(r.location, order)) for r in rows]
    count = Counter(k for _r, ks in rkeys for k in ks)
    std = [n for n in order if count.get(n)]
    other = sorted((k for k in count if k not in order and k != NO_PLACE), key=lambda k: (-count[k], k))
    room = MAX_COLS - (1 if count.get(NO_PLACE) else 0)
    cols: list[tuple[str, set]] = [(n, {n}) for n in std + other]
    if len(cols) > room:
        keep, rest = cols[: room - 1], cols[room - 1:]
        cols = keep + [(OTHER, set().union(*(c[1] for c in rest)))]
    if count.get(NO_PLACE):
        cols.append((NO_PLACE_SHORT, {NO_PLACE}))
    col_of = {k: i for i, (_l, ks) in enumerate(cols) for k in ks}
    kinds = Counter(r.kind or NO_KIND for r in rows)
    short = Counter((r.kind or NO_KIND) for r in rows if r.state in ("low", "out"))
    ordered = sorted(kinds, key=lambda k: (-short[k], -kinds[k], k))
    groups: list[tuple[str, set]] = [(k, {k}) for k in ordered]
    if len(groups) > MAX_ROWS:
        groups = groups[: MAX_ROWS - 1] + [(OTHER, set().union(*(g[1] for g in groups[MAX_ROWS - 1:])))]
    row_of = {k: i for i, (_l, ks) in enumerate(groups) for k in ks}
    grid = [[StockCell() for _ in cols] for _ in groups]
    for r, ks in rkeys:
        if r.state not in ("low", "out"):
            continue
        i = row_of[r.kind or NO_KIND]
        for k in ks:
            c = grid[i][col_of[k]]
            if r.state == "out":
                c.out += 1
            else:
                c.low += 1
    return StockHeat([(l, frozenset(ks)) for l, ks in cols],
                     [(l, frozenset(ks), grid[i]) for i, (l, ks) in enumerate(groups)], len(rows))
