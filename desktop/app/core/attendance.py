"""출퇴근 기록: clock-in (and optional clock-out) times kept in a Google Sheet, read by the app;
managers may fix a cell in the app (the cell gets a note: who, when, the old value).

The sheet ("출퇴근 기록" in the lab folder) has

- one tab per month named "YYYY-MM": row 1 = 날짜 | 요일 | <member> | <member> …,
  then one row per date; a cell holds the clock-in time ("09:02"), clock-in and clock-out
  ("09:02–19:10"; a clock-out earlier than the clock-in is the next day's dawn, "09:02–03:40"),
  or a word such as "휴가" / "출장". Records are written only by the web app (door tag).
- a "설정" tab: key | value rows — 출근 시간, 지각 허용(분), 근무 요일, 출근 자동 범위(분),
  어제 퇴근 마감, 늦은 퇴근 기준. The app and the web app read the same rule; the app's
  settings dialog writes these cells.

A day counts only if it is a work day (근무 요일), not a Korean public holiday and not
covered by a calendar event marked "출퇴근 기록에서 제외". Late = clock-in after
출근 시간 + 지각 허용, unless the day before was a late leave: clock-out at or after
늦은 퇴근 기준 (03:00) the next dawn, with both days 근무 요일 ("excused", 감안).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

SHEET_NAME = "출퇴근 기록"
SETTINGS_TAB = "설정"
KEY_START, KEY_GRACE, KEY_DAYS = "출근 시간", "지각 허용(분)", "근무 요일"
KEY_WINDOW, KEY_CUTOFF, KEY_LATE_OUT = "출근 자동 범위(분)", "어제 퇴근 마감", "늦은 퇴근 기준"
SPAN_RE = re.compile(r"^\s*(.+?)\s*[–~\-]\s*(.+?)\s*$")
WEEKDAYS = "월화수목금토일"  # Monday first, like date.weekday()
MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
EXCLUDE_KEY = "am_attendance_exclude"   # private extended property on a calendar event
# Google's public calendars of Korean holidays: official public holidays only, else all
HOLIDAY_CALENDARS = ("ko.south_korea.official#holiday@group.v.calendar.google.com",
                     "ko.south_korea#holiday@group.v.calendar.google.com")


@dataclass
class AttendanceSettings:
    start: time = time(9, 0)
    grace: int = 10                       # minutes
    workdays: frozenset = frozenset(range(5))  # 0 = Monday
    window: int = 60                      # minutes around 출근 시간 where a tap is the clock-in (web app)
    cutoff: time = time(8, 30)            # a tap before this closes the day before (web app)
    late_out: time = time(3, 0)           # leaving at/after this the next dawn excuses the next day

    @property
    def deadline(self) -> time:
        t = datetime.combine(date.today(), self.start) + timedelta(minutes=self.grace)
        return t.time()

    def is_late(self, t: time) -> bool:
        return (t.hour, t.minute) > (self.deadline.hour, self.deadline.minute)

    def late_by(self, t: time) -> int:
        """Minutes after 출근 시간 (not after the tolerance)."""
        return max(0, (t.hour * 60 + t.minute) - (self.start.hour * 60 + self.start.minute))

    def days_text(self) -> str:
        return ",".join(WEEKDAYS[d] for d in sorted(self.workdays))

    def rows(self) -> list[list[Any]]:
        return [["항목", "값"], [KEY_START, self.start.strftime("%H:%M")], [KEY_GRACE, self.grace],
                [KEY_DAYS, self.days_text()], [KEY_WINDOW, self.window],
                [KEY_CUTOFF, self.cutoff.strftime("%H:%M")], [KEY_LATE_OUT, self.late_out.strftime("%H:%M")]]


@dataclass
class Month:
    key: str                                   # "2026-11"
    people: list[str] = field(default_factory=list)
    days: dict[date, dict[str, Any]] = field(default_factory=dict)  # value: clock-in time or text
    outs: dict[date, dict[str, time]] = field(default_factory=dict)  # clock-out (may be the next dawn)
    prev: "Month | None" = None                # the month before, for the late-leave rule on day 1
    rows: dict[date, int] = field(default_factory=dict)   # sheet row (0-based) of each date
    cols: dict[str, int] = field(default_factory=dict)    # sheet column (0-based) of each person
    notes: dict[tuple[date, str], str] = field(default_factory=dict)  # cell notes (app edits)
    leaves: dict[tuple[date, str], str] = field(default_factory=dict)  # 연차 / 반차 written in the cell

    @property
    def year(self) -> int:
        return int(self.key[:4])

    @property
    def month(self) -> int:
        return int(self.key[5:7])

    def dates(self) -> list[date]:
        """Every date of the month (whether the sheet has a row or not)."""
        d = date(self.year, self.month, 1)
        out = []
        while d.month == self.month:
            out.append(d)
            d += timedelta(days=1)
        return out

    def get(self, day: date, person: str) -> Any:
        return self.days.get(day, {}).get(person)

    def get_out(self, day: date, person: str) -> time | None:
        if day.month != self.month and self.prev is not None:
            return self.prev.get_out(day, person)
        return self.outs.get(day, {}).get(person)

    def get_any(self, day: date, person: str) -> Any:
        """get() that also looks at the month before."""
        if day.month != self.month and self.prev is not None:
            return self.prev.get(day, person)
        return self.get(day, person)


@dataclass
class Book:
    settings: AttendanceSettings = field(default_factory=AttendanceSettings)
    months: dict[str, Month] = field(default_factory=dict)
    has_settings_tab: bool = False

    def month(self, key: str) -> Month | None:
        return self.months.get(key)


# ---- reading cells ---------------------------------------------------------------------
# 휴가 written in the cell itself (2026-12-16): "연차", "오전 반차" or "13:10 오전 반차",
# "오후 반차" or "08:58–12:00 오후 반차" (the clock-in stays, the clock-out is noon).
LEAVE_WORDS = {"full": "연차", "am": "오전 반차", "pm": "오후 반차"}
LEAVE_RE = re.compile(r"\s*(연차|오전\s*반차|오후\s*반차)\s*$")
PM_OUT = time(12, 0)


def split_leave(v: Any) -> tuple[Any, str]:
    """(the rest of the cell, 'full' | 'am' | 'pm' | '') for a cell that may end with a 휴가 word."""
    if not isinstance(v, str):
        return v, ""
    m = LEAVE_RE.search(v)
    if not m:
        return v, ""
    word = re.sub(r"\s+", "", m.group(1))
    kind = next(k for k, w in LEAVE_WORDS.items() if w.replace(" ", "") == word)
    return v[:m.start()].strip() or None, kind


def with_leave(clock_in: Any, kind: str) -> str:
    """The cell for a 휴가 of `kind` on a day whose clock-in (a time, or None) is kept."""
    if kind == "full" or not isinstance(clock_in, time):
        return LEAVE_WORDS[kind]
    t = clock_in.strftime("%H:%M")
    return f"{t}–{PM_OUT.strftime('%H:%M')} 오후 반차" if kind == "pm" else f"{t} 오전 반차"


def parse_time(v: Any) -> time | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.time().replace(second=0, microsecond=0)
    if isinstance(v, time):
        return v.replace(second=0, microsecond=0)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        frac = float(v) % 1
        mins = round(frac * 24 * 60)
        if 0 < mins < 24 * 60 or v == 0:
            return time(mins // 60, mins % 60)
        return None
    m = re.match(r"^\s*(\d{1,2})\s*[:시]\s*(\d{1,2})", str(v))
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return time(int(m.group(1)), int(m.group(2)))
    return None


def parse_out(v: Any) -> time | None:
    """The clock-out of a "09:02–19:10" cell (None when there is none)."""
    if v is None or isinstance(v, (time, datetime, int, float)):
        return None
    m = SPAN_RE.match(str(v))
    if m and re.search(r"\d\s*[:시]\s*\d", m.group(1)) and parse_time(m.group(1)) and parse_time(m.group(2)):
        return parse_time(m.group(2))
    return None


def parse_cell(v: Any) -> Any:
    """A clock-in time, a word (휴가 / 출장 …), or None. "09:02–19:10" gives 09:02."""
    t = parse_time(v)
    if t is not None:
        return t
    text = str(v).strip() if v is not None else ""
    return text or None


def parse_date(v: Any) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 20000 < v < 80000:
        return date(1899, 12, 30) + timedelta(days=int(v))
    m = re.match(r"^\s*(\d{4})[-./]\s*(\d{1,2})[-./]\s*(\d{1,2})", str(v or ""))
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


def parse_settings(rows: list[list[Any]]) -> AttendanceSettings:
    s = AttendanceSettings()
    for row in rows:
        if not row or row[0] is None:
            continue
        key = str(row[0]).strip()
        val = row[1] if len(row) > 1 else None
        if key == KEY_START:
            s.start = parse_time(val) or s.start
        elif key.startswith("지각 허용"):
            try:
                s.grace = max(0, int(float(str(val).replace("분", "").strip())))
            except (TypeError, ValueError):
                pass
        elif key.startswith("출근 자동 범위"):
            try:
                s.window = max(0, int(float(str(val).replace("분", "").strip())))
            except (TypeError, ValueError):
                pass
        elif key == KEY_CUTOFF:
            s.cutoff = parse_time(val) or s.cutoff
        elif key == KEY_LATE_OUT:
            s.late_out = parse_time(val) or s.late_out
        elif key == KEY_DAYS and val:
            days = frozenset(WEEKDAYS.index(ch) for ch in str(val) if ch in WEEKDAYS)
            if days:
                s.workdays = days
    return s


def parse_month(key: str, rows: list[list[Any]]) -> Month:
    m = Month(key)
    header_at = next((i for i, r in enumerate(rows[:10]) if r and str(r[0] or "").strip() == "날짜"), None)
    if header_at is None:
        return m
    header = rows[header_at]
    cols = []  # (column, person)
    for c, h in enumerate(header[1:], start=1):
        name = str(h).strip() if h is not None else ""
        if name and name != "요일":
            cols.append((c, name))
    m.people = [p for _, p in cols]
    m.cols = {p: c for c, p in cols}
    for i, r in enumerate(rows[header_at + 1:], start=header_at + 1):
        if not r:
            continue
        d = parse_date(r[0])
        if d is None:
            continue
        m.rows[d] = i
        m.days[d] = {}
        for c, p in cols:
            put_cell(m, d, p, r[c] if c < len(r) else None)
    return m


def put_cell(m: Month, d: date, person: str, raw: Any) -> None:
    """One cell into the month: clock-in (or word), clock-out, and a 휴가 word."""
    rest, kind = split_leave(raw)
    m.days.setdefault(d, {}).pop(person, None)
    m.outs.get(d, {}).pop(person, None)
    m.leaves.pop((d, person), None)
    v = parse_cell(rest)
    if v is None and kind:
        v = LEAVE_WORDS[kind]
    if v is not None:
        m.days[d][person] = v
    o = parse_out(rest) if isinstance(v, time) else None
    if o is not None:
        m.outs.setdefault(d, {})[person] = o
    if kind:
        m.leaves[(d, person)] = kind


def read_book(path: Path) -> Book:
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True)
    book = Book()
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        title = ws.title.strip()
        if title == SETTINGS_TAB:
            book.settings = parse_settings(rows)
            book.has_settings_tab = True
        elif MONTH_RE.match(title):
            m = book.months[title] = parse_month(title, rows)
            # iter_rows starts at the first used row/column: make them sheet positions
            m.rows = {d: i + ws.min_row - 1 for d, i in m.rows.items()}
            m.cols = {p: c + ws.min_column - 1 for p, c in m.cols.items()}
            for d, i in m.rows.items():  # notes (Google Sheets exports them as comments)
                for p, c in m.cols.items():
                    cm = ws.cell(row=i + 1, column=c + 1).comment
                    if cm is not None and cm.text:
                        m.notes[(d, p)] = cm.text.strip()
    for key, m in book.months.items():
        first = date(m.year, m.month, 1) - timedelta(days=1)
        m.prev = book.months.get(month_key(first))
    return book


# ---- what counts ----------------------------------------------------------------------
def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


@dataclass
class DayInfo:
    workday: bool
    reason: str = ""   # why it does not count: "주말", "개천절", "연구실 워크숍" …
    kind: str = ""     # "weekend" | "holiday" | "event" | ""


def day_info(d: date, settings: AttendanceSettings, holidays: dict[date, str],
             excluded: dict[date, str]) -> DayInfo:
    if d in holidays:
        return DayInfo(False, holidays[d], "holiday")
    if d in excluded:
        return DayInfo(False, excluded[d], "event")
    if d.weekday() not in settings.workdays:
        return DayInfo(False, "주말" if d.weekday() >= 5 else "근무 요일 아님", "weekend")
    return DayInfo(True)


def _mins(t: time) -> int:
    return t.hour * 60 + t.minute


def late_leave(m: Month, d: date, person: str, settings: AttendanceSettings) -> bool:
    """d's clock-out was the next dawn at/after 늦은 퇴근 기준, and d and d+1 are both 근무 요일."""
    t_in, t_out = m.get_any(d, person), m.get_out(d, person)
    if not isinstance(t_in, time) or t_out is None or _mins(t_out) >= _mins(t_in):
        return False
    if _mins(t_out) < _mins(settings.late_out):
        return False
    nxt = d + timedelta(days=1)
    return d.weekday() in settings.workdays and nxt.weekday() in settings.workdays


def status(value: Any, settings: AttendanceSettings, excused: bool = False, leave: str = "") -> str:
    """'late' | 'excused' (late, but the day before was a late leave) | 'ontime' | 'text' | 'none',
    or, from a 휴가 event in the calendar: 'leave' (연차: counted as 휴가, not a workday) and
    'halfday' (오전 반차: counted as 출근 and never late, with or without a clock-in).
    오후 반차 changes nothing: the usual rules apply in the morning."""
    if leave == "full":
        return "leave"
    if leave == "am":
        return "halfday"
    if isinstance(value, time):
        if settings.is_late(value):
            return "excused" if excused else "late"
        return "ontime"
    if value:
        return "text"
    return "none"


def day_status(m: Month, d: date, person: str, settings: AttendanceSettings, leaves: dict | None = None) -> str:
    v = m.get(d, person)
    late = isinstance(v, time) and settings.is_late(v)
    leave = (m.leaves.get((d, person)) if d.month == m.month else "") or (leaves or {}).get((d, person), "")
    return status(v, settings, late and late_leave(m, d - timedelta(days=1), person, settings), leave)


PRESENT = ("late", "ontime", "excused", "halfday")


@dataclass
class PersonStats:
    workdays: int = 0
    present: int = 0
    late: int = 0
    ontime: int = 0
    excused: int = 0                       # late, but after a late leave (counted as ontime)
    leave: int = 0                         # 연차 days (휴가): not workdays, not absences
    halfday: int = 0                       # 오전 반차 days (counted as 출근, never late)
    avg_in: time | None = None
    late_days: list[tuple[date, time]] = field(default_factory=list)


def person_stats(m: Month, person: str, settings: AttendanceSettings, holidays: dict, excluded: dict,
                 today: date, leaves: dict | None = None) -> PersonStats:
    st = PersonStats()
    mins = []
    for d in m.dates():
        if d > today or not day_info(d, settings, holidays, excluded).workday:
            continue
        v = m.get(d, person)
        s = day_status(m, d, person, settings, leaves)
        if s == "leave":
            st.leave += 1
            continue
        st.workdays += 1
        if s == "halfday":
            st.present += 1
            st.ontime += 1
            st.halfday += 1
            continue
        if s in ("late", "ontime", "excused"):
            st.present += 1
            mins.append(v.hour * 60 + v.minute)
            if s == "late":
                st.late += 1
                st.late_days.append((d, v))
            else:
                st.ontime += 1
                if s == "excused":
                    st.excused += 1
    if mins:
        avg = round(sum(mins) / len(mins))
        st.avg_in = time(avg // 60, avg % 60)
    return st


@dataclass
class DaySummary:
    present: list[str] = field(default_factory=list)
    late: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)   # no record yet (and no word like 휴가)
    away: list[str] = field(default_factory=list)      # 휴가 / 출장 …


def day_summary(m: Month, d: date, settings: AttendanceSettings, leaves: dict | None = None) -> DaySummary:
    out = DaySummary()
    for p in m.people:
        s = day_status(m, d, p, settings, leaves)
        if s == "leave":
            out.away.append(p)
        elif s in PRESENT:
            out.present.append(p)
            if s == "late":
                out.late.append(p)
        elif s == "text":
            out.away.append(p)
        else:
            out.missing.append(p)
    return out


def month_late_total(m: Month, settings: AttendanceSettings, holidays: dict, excluded: dict, today: date,
                     leaves: dict | None = None) -> int:
    return sum(person_stats(m, p, settings, holidays, excluded, today, leaves).late for p in m.people)


# ---- work hours: 퇴근 − 출근 (lunch not taken off) -------------------------------------------
def work_minutes(m: Month, d: date, person: str) -> int | None:
    """Minutes from clock-in to clock-out on d (a next-dawn clock-out counts), None without both."""
    t_in, t_out = m.get_any(d, person), m.get_out(d, person)
    if not isinstance(t_in, time) or t_out is None:
        return None
    span = _mins(t_out) - _mins(t_in)
    return span + 1440 if span < 0 else span


@dataclass
class HourStats:
    total: int = 0                     # minutes, over the days with both times
    days: int = 0
    no_out: int = 0                    # clock-in but no clock-out (today not counted)
    avg_in: int | None = None          # minutes after midnight
    avg_out: int | None = None         # may pass 1440 (next dawn)

    @property
    def avg(self) -> int | None:
        return round(self.total / self.days) if self.days else None


def hour_stats(m: Month, person: str, today: date, until_day: int | None = None) -> HourStats:
    """The month's hours up to today (or up to day `until_day` of the month)."""
    st = HourStats()
    ins, outs = [], []
    for d in m.dates():
        if d > today or (until_day is not None and d.day > until_day):
            continue
        w = work_minutes(m, d, person)
        if w is None:
            if isinstance(m.get(d, person), time) and d < today:
                st.no_out += 1
            continue
        st.total += w
        st.days += 1
        t_in = _mins(m.get(d, person))
        ins.append(t_in)
        outs.append(t_in + w)
    if ins:
        st.avg_in, st.avg_out = round(sum(ins) / len(ins)), round(sum(outs) / len(outs))
    return st


def day_minutes(book: Book, d: date, person: str) -> int | None:
    m = book.month(month_key(d))
    return work_minutes(m, d, person) if m is not None and person in m.people else None


def week_totals(book: Book, person: str, last: date, weeks: int = 8) -> list[tuple[date, int]]:
    """(Monday, minutes) for the `weeks` weeks ending with the week of `last`, oldest first."""
    mon = last - timedelta(days=last.weekday())
    out = []
    for i in range(weeks - 1, -1, -1):
        start = mon - timedelta(weeks=i)
        days = [start + timedelta(days=k) for k in range(7)]
        out.append((start, sum(day_minutes(book, d, person) or 0 for d in days if d <= last)))
    return out


def year_days(book: Book, person: str, today: date) -> tuple[date, dict[date, Any]]:
    """The first Monday of a 53-week grid ending with today's week, and per day:
    minutes (int), 'open' (clock-in without clock-out), 'away' (a word like 휴가), or nothing."""
    first = today - timedelta(days=today.weekday()) - timedelta(weeks=52)
    days: dict[date, Any] = {}
    d = first
    while d <= today:
        m = book.month(month_key(d))
        if m is not None and person in m.people:
            w = work_minutes(m, d, person)
            v = m.get(d, person)
            if w is not None:
                days[d] = w
            elif isinstance(v, time):
                days[d] = "open"
            elif v:
                days[d] = "away"
        d += timedelta(days=1)
    return first, days


def hours_text(minutes: int | None) -> str:
    if minutes is None:
        return "—"
    return f"{minutes // 60}시간 {minutes % 60}분"


def clock_text(minutes: int | None) -> str:
    if minutes is None:
        return "—"
    m = minutes % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def hours_level(minutes: int | None) -> int:
    """0 none · 1 under 8 h · 2 8–9.5 · 3 9.5–11 · 4 11 h and more."""
    if not minutes:
        return 0
    h = minutes / 60
    return 1 if h < 8 else 2 if h < 9.5 else 3 if h < 11 else 4


# ---- calendar: holidays and excluded events -------------------------------------------
def holidays_from_events(events) -> dict[date, str]:
    """date -> holiday name, from the Korean holiday calendar's events."""
    out: dict[date, str] = {}
    for ev in events:
        desc = (getattr(ev, "description", "") or "").lower()
        if "기념일" in desc or "observance" in desc:
            continue  # 어버이날, 스승의 날 …: not days off
        for d in _event_days(ev):
            out.setdefault(d, ev.title)
    return out


def excluded_from_events(events) -> dict[date, str]:
    """date -> event title, for events marked 출퇴근 기록에서 제외 (every day they cover)."""
    out: dict[date, str] = {}
    for ev in events:
        if str((getattr(ev, "extra", None) or {}).get(EXCLUDE_KEY, "")) == "1":
            for d in _event_days(ev):
                out.setdefault(d, ev.title)
    return out


def _event_days(ev) -> list[date]:
    s, e = ev.start, ev.end or ev.start
    if isinstance(s, datetime):
        s = s.astimezone().date() if s.tzinfo else s.date()
    if isinstance(e, datetime):
        e2 = e.astimezone() if e.tzinfo else e
        # a timed event ending exactly at midnight does not cover the next day
        e = (e2 - timedelta(microseconds=1)).date() if e2.time() == time(0) and e2.date() > s else e2.date()
    out, d = [], s
    while d <= e and len(out) < 400:
        out.append(d)
        d += timedelta(days=1)
    return out


def load_calendar_days(calendar_setting: dict | None, start: date, end: date) -> tuple[dict, dict, list[str]]:
    """(holidays, excluded, errors) for start..end (inclusive), read from Google Calendar."""
    h, e, _leaves, errs = load_calendar_info(calendar_setting, start, end, [])
    return h, e, errs


def load_calendar_info(calendar_setting: dict | None, start: date, end: date,
                       members: list[dict]) -> tuple[dict, dict, dict, list[str]]:
    """(holidays, excluded, leaves, errors): leaves = {(day, person): 'full'|'am'|'pm'} from 휴가 events."""
    from .people import leaves_from_events
    from ..integrations import gcalendar

    t0 = datetime(start.year, start.month, start.day)
    t1 = datetime(end.year, end.month, end.day) + timedelta(days=1)
    errors: list[str] = []
    holidays: dict = {}
    for cal in HOLIDAY_CALENDARS:
        try:
            holidays = holidays_from_events(gcalendar.list_events(cal, t0, t1))
            break
        except Exception as exc:  # noqa: BLE001  try the next form, then go on without
            err = str(exc)
    else:
        errors.append(f"대한민국 공휴일: {err}")
    events, errs = gcalendar.list_all(gcalendar.selected_calendars(calendar_setting), t0, t1)
    errors += errs
    return holidays, excluded_from_events(events), leaves_from_events(events, members), errors


# ---- the sheet -------------------------------------------------------------------------
def month_rows(key: str, people: list[str]) -> list[list[Any]]:
    m = Month(key)
    rows: list[list[Any]] = [["날짜", "요일"] + list(people)]
    for d in m.dates():
        rows.append([d.isoformat(), WEEKDAYS[d.weekday()]] + [None] * len(people))
    return rows


def write_new_book(path: Path, people: list[str], months: list[str],
                   settings: AttendanceSettings | None = None) -> None:
    """The workbook a new 출퇴근 기록 sheet is made from (uploaded as a Google Sheet)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    wb.remove(wb.active)
    bold = Font(bold=True)
    for key in months:
        ws = wb.create_sheet(key)
        for row in month_rows(key, people):
            ws.append(row)
        for c in ws[1]:
            c.font = bold
        ws.freeze_panes = "C2"
        ws.column_dimensions["A"].width = 12
        ws.column_dimensions["B"].width = 6
    ws = wb.create_sheet(SETTINGS_TAB)
    for row in (settings or AttendanceSettings()).rows():
        ws.append(row)
    for c in ws[1]:
        c.font = bold
    ws.column_dimensions["A"].width = 16
    ws.column_dimensions["B"].width = 16
    wb.save(path)


def settings_requests(meta: dict, settings: AttendanceSettings) -> list[dict]:
    """Sheets batchUpdate requests that write the 설정 tab (adding it if missing).
    Times and numbers are written as text the web app can read the same way."""
    from .gsheet_ops import SheetMeta, typed_cell

    reqs: list[dict] = []
    m = meta.get(SETTINGS_TAB)
    if m is None:
        sid = 900_000_000 + len(meta)
        while any(x.sheet_id == sid for x in meta.values()):
            sid += 1
        reqs.append({"addSheet": {"properties": {"sheetId": sid, "title": SETTINGS_TAB,
                                                 "gridProperties": {"rowCount": 20, "columnCount": 4}}}})
        m = SheetMeta(sid, 20, 4)
    rows = settings.rows()
    reqs.append({"updateCells": {
        "start": {"sheetId": m.sheet_id, "rowIndex": 0, "columnIndex": 0},
        "rows": [{"values": [typed_cell(v) for v in r]} for r in rows],
        "fields": "userEnteredValue"}})
    return reqs


class AttendanceStore:
    """The 출퇴근 기록 sheet for the app: read on open and whenever its Drive revision
    moves (every sync); settings are written straight to its 설정 tab.
    Cell fixes and 휴가 (2026-12-16) show at once, wait in attendance.pending.json, and go up
    with the next sync (2 min). When the web app wrote the same cell meanwhile, the later
    change wins (the web app's time is the last clock time in its cell)."""

    def __init__(self, remote, cache_dir: Path, file_id: str = ""):
        self.remote = remote
        self.path = Path(cache_dir) / "attendance.xlsx"
        self.pending_path = Path(cache_dir) / "attendance.pending.json"
        self.file_id = file_id
        self.rev = ""
        self.book = Book()      # the sheet with the waiting changes on top (what the screens show)
        self.base = Book()      # the sheet as last read
        self.error = ""
        self.dropped: list[str] = []   # waiting changes the web app's later write replaced
        self.pending: list[dict] = self._read_pending()
        from .synced_file import StartCopy
        self.start = StartCopy(self.path)

    # ---- reading ----
    def _read(self, path: Path) -> None:
        self.base, self.book = read_book(path), read_book(path)
        for e in self.pending:
            m = self.book.month(e["key"])
            if m is not None:
                put_cell(m, date.fromisoformat(e["day"]), e["person"], e["text"] or None)

    def load_cached(self) -> bool:
        """The sheet as of the last sync, without the network. False when not kept."""
        rev = self.start.rev(self.file_id) if self.remote is not None else ""
        if not rev:
            return False
        try:
            self._read(self.start.path)
            self.rev = rev
        except Exception:  # noqa: BLE001  damaged copy: read from Drive instead
            self.start.drop()
            return False
        return True

    def load(self) -> Book:
        if not self.file_id or self.remote is None:
            return self.book
        rev = self.remote.revision(self.file_id)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.remote.download(self.file_id, self.path)
        self._read(self.path)
        self.rev = rev
        self.start.keep(self.path, self.file_id, rev)
        return self.book

    # ---- waiting changes ----
    def _read_pending(self) -> list[dict]:
        import json
        try:
            return list(json.loads(self.pending_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return []

    def _write_pending(self) -> None:
        import json
        if not self.pending:
            self.pending_path.unlink(missing_ok=True)
            return
        self.pending_path.parent.mkdir(parents=True, exist_ok=True)
        self.pending_path.write_text(json.dumps(self.pending, ensure_ascii=False, indent=1), encoding="utf-8")

    def is_pending(self, d: date, person: str) -> bool:
        return any(e["day"] == d.isoformat() and e["person"] == person for e in self.pending)

    def save_cell(self, key: str, d: date, person: str, text: str, editor: str,
                  now: datetime | None = None) -> None:
        self.save_cells([(key, d, person, text)], editor, now)

    def save_cells(self, cells: list[tuple[str, date, str, str]], editor: str,
                   now: datetime | None = None) -> None:
        """[(month key, day, person, text)]: shown at once, sent with the next sync."""
        if not self.file_id:
            raise RuntimeError("출퇴근 기록 시트가 아직 없습니다.")
        for key, d, person, _t in cells:
            m = self.book.month(key)
            if m is None or d not in m.rows or person not in m.cols:
                raise RuntimeError(f"시트에서 {person} · {d:%m/%d} 칸을 찾지 못했습니다 ({key} 탭).")
        at = (now or datetime.now()).isoformat(timespec="seconds")
        for key, d, person, text in cells:
            old = next((e for e in self.pending if e["day"] == d.isoformat() and e["person"] == person), None)
            if old is not None:
                old.update(text=text, at=at, editor=editor)
            else:
                mb = self.base.month(key)
                self.pending.append({"key": key, "day": d.isoformat(), "person": person, "text": text,
                                     "at": at, "editor": editor,   # base: the sheet's value when changed
                                     "base": shown_text(mb, d, person) if mb is not None else ""})
            put_cell(self.book.month(key), d, person, text or None)
        self._write_pending()

    # ---- board protocol (FolderSession syncs every board) ----
    def dirty(self) -> bool:
        return bool(self.pending)

    def sync(self) -> bool:
        if not self.file_id or self.remote is None:
            return False
        changed = False
        if self.remote.revision(self.file_id) != self.rev:
            self.load()
            changed = True
        if self.pending:
            self._push()
            changed = True
        return changed

    def _push(self) -> None:
        """Send the waiting changes, each with a note; a later web-app write to the same cell wins.
        The changes are compared with the sheet as read in this sync (`base`)."""
        meta = self.remote.sheet_meta(self.file_id)
        reqs, sent = [], []
        for e in self.pending:
            key, d, person = e["key"], date.fromisoformat(e["day"]), e["person"]
            m = self.base.month(key)
            if key not in meta or m is None or d not in m.rows or person not in m.cols:
                self.dropped.append(f"{person} · {d:%m/%d}: 시트에서 칸을 찾지 못해 올리지 못했습니다")
                continue
            now_text = shown_text(m, d, person)
            web = written_at(now_text, d)
            at = datetime.fromisoformat(e["at"])
            if now_text != e.get("base", now_text) and web is not None and web > at:
                self.dropped.append(f"{person} · {d:%m/%d}: 웹앱의 더 나중 기록({now_text})을 남겼습니다")
                continue
            note = edit_note(e["editor"], at, now_text, m.notes.get((d, person), ""))
            cell = {"userEnteredValue": {"stringValue": e["text"]}} if e["text"] else {}
            cell["note"] = note
            reqs.append({"updateCells": {
                "start": {"sheetId": meta[key].sheet_id, "rowIndex": m.rows[d], "columnIndex": m.cols[person]},
                "rows": [{"values": [cell]}], "fields": "userEnteredValue,note"}})
            sent.append((e, note))
        if reqs:
            self.remote.sheet_batch(self.file_id, reqs)
        done = {id(e): note for e, note in sent}
        for e in self.pending:
            key, d, person = e["key"], date.fromisoformat(e["day"]), e["person"]
            mb, mv = self.base.month(key), self.book.month(key)
            if mb is None or mv is None:
                continue
            if id(e) in done:   # sent: the sheet now holds it
                put_cell(mb, d, person, e["text"] or None)
                mb.notes[(d, person)] = mv.notes[(d, person)] = done[id(e)]
            else:               # not sent: show the sheet's value again
                put_cell(mv, d, person, shown_text(mb, d, person) or None)
        self.pending = []
        self._write_pending()
        if reqs:
            self.rev = self.remote.revision(self.file_id)

def cell_text(clock_in: time | None, clock_out: time | None = None, word: str = "") -> str:
    """What a 출퇴근 cell holds, the way the web app writes it: "09:02", "09:02–19:10", "휴가", ""."""
    if clock_in is None:
        return word.strip()
    t = clock_in.strftime("%H:%M")
    return f"{t}–{clock_out.strftime('%H:%M')}" if clock_out is not None else t


def shown_text(m: Month, d: date, person: str) -> str:
    """The cell as the sheet holds it (with its 휴가 word)."""
    v, kind = m.get(d, person), m.leaves.get((d, person), "")
    if not isinstance(v, time):
        return str(v or "")
    text = cell_text(v, m.outs.get(d, {}).get(person))
    return f"{text} {LEAVE_WORDS[kind]}" if kind else text


def written_at(text: str, d: date) -> datetime | None:
    """When the web app wrote a cell: its last clock time on that day (a clock-out before the
    clock-in is the next dawn; 오후 반차's 12:00 is not a tap). None for words."""
    rest, kind = split_leave(text)
    t_in, t_out = parse_time(rest), parse_out(rest)
    if t_in is None:
        return None
    if t_out is not None and not (kind == "pm" and t_out == PM_OUT):
        return datetime.combine(d + timedelta(days=1) if t_out < t_in else d, t_out)
    return datetime.combine(d, t_in)


def edit_note(editor: str, when: datetime, old: str, before: str = "") -> str:
    """The note left on a cell the app changed; older notes stay below."""
    line = f"{editor or '앱'}이(가) {when:%Y-%m-%d %H:%M}에 고침 · 이전 값 {old or '비어 있음'}"
    return line + ("\n" + before if before else "")


def create_sheet(client, folder_id: str, people: list[str], months: list[str], tmp_dir: Path):
    """Make the 출퇴근 기록 Google Sheet in folder_id. Returns its RemoteFile."""
    tmp = Path(tmp_dir) / "출퇴근 기록.new.xlsx"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    write_new_book(tmp, people, months)
    try:
        return client.upload_new(folder_id, SHEET_NAME + ".xlsx", tmp, as_sheet=True)
    finally:
        tmp.unlink(missing_ok=True)
