"""Work (업무): projects with people in charge, kept in one Excel file in the Drive folder.

Three kinds of project:
- owner (담당): no dates, only the people in charge and a memo. Not on the schedule or the
  dashboard's duty box; people send it 업무 요청 (requests) instead.
- milestone (마일스톤): split into 스프린트 (2026-12-08, like GitHub milestones): each sprint has a
  start, a 마감일, a one-line 목표 and checkable 목표 rows (업무 rows with a 스프린트 ID, 담당자
  optional). A sprint never closes by itself; closing it can move its open goals to the next one.
  Old milestone steps (a date and a person each) are put into 2-week sprints by date once.
- rotation (당번제): a duty that comes back on a schedule (매일, 평일, 격일, 매주, 격주, 매달);
  the people take turns in the project's order, one or more at a time (회차 인원: two
  people per turn take the next two names, and so on). Filling starts from a chosen first person
  and date and continues in order; re-sorting or deleting works from a date onwards.

The current task of a project is its first one not done (by date); the next is the one
after it. Marking the current one done moves the highlight on.

The file (업무.xlsx) is an ordinary workbook people can also open in Excel:
  프로젝트: ID | 이름 | 종류 | 담당자 | 주기 | 시작일 | 개수 | 업무 이름 | 메모 | 회차 인원
  업무:     ID | 프로젝트 ID | 프로젝트 | 날짜 | 담당자 (several: comma separated) | 업무 | 완료 | 완료 시각
  요청:     ID | 날짜 | 업무 ID | 업무 | 보낸 사람 | 받는 사람 | 내용 | 상태 | 확인한 사람 | 확인 시각 | 메일
  온보딩:   업무 ID | 순서 | 제목 | 내용 | 체크박스 (the step's checkbox lines, one per line)
            (written only when some 업무 has an onboarding or the tab is there already; the
            프로젝트 tab's 온보딩 보이기 = "끔" hides one from the web app)
  스프린트: ID | 프로젝트 ID | 번호 | 이름 | 시작일 | 마감일 | 목표 | 닫힘 | 닫은 시각
            (마일스톤 only; its 간격 = 스프린트 길이 in weeks, 기간 = 최종 마감 date)
It is not shown as an inventory category.

업무 요청: a short memo (no title) to the people of one 업무 (an owner duty's people, or the
current turn of a rotation / milestone). The mobile web app writes the same 요청 tab. A row whose
메일 cell is empty is mailed by the web app's server (time trigger, every 5 minutes), so requests
sent here reach people by mail without any app staying open. Tabs this module does not own are
kept as they are when the file is written.
"""
from __future__ import annotations

import calendar
import copy
import re
import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from .importer import clean_text

WORK_NAME = "업무.xlsx"
KINDS = {"rotation": "당번제", "milestone": "마일스톤", "owner": "담당"}
FREQS = {"daily": "매일", "weekdays": "평일마다", "alternate": "격일", "weekly": "매주",
         "biweekly": "격주", "monthly": "매달", "asneeded": "필요할 때"}
# 당번 단위 (2026-12-04): 주 (N주마다) · 날짜 (매일 · 평일 · N일마다) · 필요할 때 (날짜 없이 순서만)
UNITS = {"week": "주", "date": "날짜", "asneeded": "필요할 때"}
PROJECT_HEADERS = ["ID", "이름", "종류", "담당자", "주기", "시작일", "기간", "업무 이름", "메모", "회차 인원", "간격",
                   "온보딩 보이기"]
TASK_HEADERS = ["ID", "프로젝트 ID", "프로젝트", "날짜", "담당자", "업무", "완료", "완료 시각", "완료한 사람", "넘김",
                "스프린트 ID", "옮긴 곳"]
REQUEST_HEADERS = ["ID", "날짜", "업무 ID", "업무", "보낸 사람", "받는 사람", "내용", "상태", "확인한 사람", "확인 시각", "메일"]
# 공용 업무 온보딩 (2026-12-08): one row per step; 체크박스 = the step's checkbox lines joined by "\n"
GUIDE_TAB = "온보딩"
GUIDE_HEADERS = ["업무 ID", "순서", "제목", "내용", "체크박스"]
GUIDE_HIDDEN = "끔"  # 프로젝트 tab, 온보딩 보이기: old files only; ignored since 2026-12-10 (always shown)
# 온보딩 함께 체크 (2026-12-10): one shared checklist per 업무, the same tab the web app writes.
# Anyone checks any box in any order; only the checker unchecks; a full round ends and the next starts empty.
CHECK_TAB = "온보딩 체크"
CHECK_HEADERS = ["ID", "업무 ID", "회차", "단계", "칸", "누가", "언제"]
# 스프린트 (2026-12-08): 마일스톤 업무 split into sprints, like GitHub milestones
SPRINT_TAB = "스프린트"
SPRINT_HEADERS = ["ID", "프로젝트 ID", "번호", "이름", "시작일", "마감일", "목표", "닫힘", "닫은 시각"]
SPRINT_WEEKS = 2  # default sprint length
OWN_TABS = ("프로젝트", "업무", "요청", GUIDE_TAB, SPRINT_TAB)   # CHECK_TAB: owned only when written
HALVES = {1: "상반기", 2: "하반기"}
TRUE = ("o", "y", "yes", "true", "1", "완료", "✓", "✔")


def _id() -> str:
    return uuid.uuid4().hex[:8]


@dataclass
class OnboardingStep:
    """One step of a 업무's onboarding (공용 업무 온보딩): a title, a body, checkbox lines."""
    title: str = ""
    body: str = ""
    checks: list[str] = field(default_factory=list)


def clean_steps(steps: list[OnboardingStep]) -> list[OnboardingStep]:
    """Steps as saved: no empty title, no empty checkbox line, text trimmed at the ends."""
    out = []
    for s in steps or []:
        title = (s.title or "").strip()
        if not title:
            continue
        out.append(OnboardingStep(title=title, body=(s.body or "").strip("\n"),
                                  checks=[c.strip() for c in s.checks if c and c.strip()]))
    return out


@dataclass
class GuideCheck:
    """One checked box of a 업무's onboarding (tab 온보딩 체크; step and box from 1)."""
    project_id: str = ""
    round: int = 1
    step: int = 1
    box: int = 1
    who: str = ""
    at: str = ""
    id: str = field(default_factory=lambda: _id())


@dataclass
class GuideState:
    round: int = 1
    checks: dict = field(default_factory=dict)   # (step, box) -> GuideCheck of this round
    total: int = 0
    last_done: str = ""                          # when the last full round was filled ('' = never)

    @property
    def filled(self) -> int:
        return len(self.checks)


def guide_boxes(steps: list[OnboardingStep]) -> list[int]:
    """Boxes per step: a step with no checkbox has one (읽었어요)."""
    return [max(1, len(s.checks)) for s in steps]


def guide_state(steps: list[OnboardingStep], checks: list[GuideCheck], pid: str) -> GuideState:
    """The round going on now for one 업무 (same rules as the web app's Guide.gs)."""
    boxes = guide_boxes(steps)
    total = sum(boxes)
    rounds: dict[int, dict] = {}
    for c in checks:
        if c.project_id != pid or not (1 <= c.step <= len(boxes) and 1 <= c.box <= boxes[c.step - 1]):
            continue
        rounds.setdefault(c.round, {}).setdefault((c.step, c.box), c)
    full = [n for n in sorted(rounds) if total and len(rounds[n]) >= total]
    top = max(rounds) if rounds else 0
    cur = 1 if not top else (top + 1 if top in full else top)
    last = ""
    if full:
        last = max(c.at for c in rounds[full[-1]].values())
    return GuideState(round=cur, checks=dict(rounds.get(cur, {})), total=total, last_done=last)


def guide_check(steps: list[OnboardingStep], checks: list[GuideCheck], pid: str, step: int, box: int,
                who: str, on: bool = True, when: datetime | None = None) -> tuple[list[GuideCheck], bool]:
    """(checks after, whether this filled the round). Raises ValueError for someone else's box."""
    boxes = guide_boxes(steps)
    if not (1 <= step <= len(boxes) and 1 <= box <= boxes[step - 1]):
        raise ValueError("온보딩이 그 사이에 바뀌었어요.")
    st = guide_state(steps, checks, pid)
    hit = st.checks.get((step, box))
    if on:
        if hit is not None:
            return list(checks), False
        new = GuideCheck(project_id=pid, round=st.round, step=step, box=box, who=who,
                         at=(when or datetime.now()).strftime("%Y-%m-%d %H:%M"))
        return list(checks) + [new], st.filled + 1 >= st.total
    if hit is None:
        return list(checks), False
    if hit.who.strip().lower() != (who or "").strip().lower():
        raise ValueError(f"{hit.who}님이 체크한 칸이에요. 체크한 사람만 풀 수 있어요.")
    return [c for c in checks if c.id != hit.id], False


def guide_done_since(steps: list[OnboardingStep], checks: list[GuideCheck], pid: str, since: str) -> bool:
    """A 업무 with onboarding is done only after a full round was filled on or after `since`
    (the turn's first day). No onboarding: always True."""
    if not steps:
        return True
    last = guide_state(steps, checks, pid).last_done
    return bool(last) and last[:10] >= (since or "")[:10]


def read_guide_checks(path: Path) -> list[GuideCheck] | None:
    """The 온보딩 체크 tab, or None when the file has none (then it is not written back)."""
    from openpyxl import load_workbook

    if not Path(path).exists():
        return None
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        return None
    try:
        if CHECK_TAB not in wb.sheetnames:
            return None
        rs = [[clean_text(c) for c in r] for r in wb[CHECK_TAB].iter_rows(values_only=True)]
    finally:
        wb.close()
    if not rs:
        return []
    col = {h.strip(): i for i, h in enumerate(rs[0])}

    def get(r, h):
        i = col.get(h)
        return r[i].strip() if i is not None and i < len(r) else ""

    def num(v):
        try:
            return int(float(v))
        except ValueError:
            return 0
    out = [GuideCheck(id=get(r, "ID"), project_id=get(r, "업무 ID"), round=num(get(r, "회차")) or 1,
                      step=num(get(r, "단계")), box=num(get(r, "칸")), who=get(r, "누가"), at=get(r, "언제"))
           for r in rs[1:] if any(r)]
    return [c for c in out if c.id and c.project_id]


def onboarding_summary(steps: list[OnboardingStep]) -> str:
    """'3단계 · 체크 7개' (the inspector card's row), '' when there are no steps."""
    if not steps:
        return ""
    return f"{len(steps)}단계 · 체크 {sum(len(s.checks) for s in steps)}개"


def set_onboarding(projects: list["WorkProject"], pid: str, steps: list[OnboardingStep] | None = None,
                   visible: bool | None = None) -> list["WorkProject"]:
    """The projects with one 업무's onboarding replaced (steps None = keep them, visible None = keep)."""
    out = []
    for p in projects:
        if p.id == pid:
            p = replace(p, guide=copy.deepcopy(clean_steps(steps)) if steps is not None else p.guide,
                        guide_visible=p.guide_visible if visible is None else bool(visible))
        out.append(p)
    return out


def can_edit_onboarding(members: list[dict], user: str | None) -> bool:
    """Only the lab head (a manager) makes or edits an onboarding (2026-12-10: a shared Mac or an
    unknown user no longer counts as the head). A lab with no manager set yet: anyone."""
    from . import people
    if not members or not any(m.get("manager") for m in members):
        return True
    if not user or user == people.SHARED_USER or people.member(members, user) is None:
        return False
    return people.is_manager(members, user)


@dataclass
class WorkProject:
    id: str = field(default_factory=_id)
    name: str = ""
    kind: str = "rotation"
    members: list[str] = field(default_factory=list)  # rotation order
    freq: str = "weekly"
    start: str = field(default_factory=lambda: date.today().isoformat())
    until: str = ""  # rotation: fill up to the end of this half, "2026-2" (연도-반기); "" = start's half
    task_title: str = ""  # rotation: the duty's name ("청소"); empty = the project name
    note: str = ""
    per_turn: int = 1  # rotation: how many people share one turn
    every: int = 1  # rotation: 주 단위 = N주마다, 날짜 단위 = N일마다 (매일 · 평일은 1)
    guide: list[OnboardingStep] = field(default_factory=list)  # 온보딩 tab (any kind)
    guide_visible: bool = True  # 프로젝트 tab 온보딩 보이기: False ("끔") = hidden in the web app
    sprints: list["Sprint"] = field(default_factory=list)  # 마일스톤: 스프린트 tab
    final_due: str = ""  # 마일스톤: 최종 마감 (ISO date, "" = none)

    @property
    def sprint_weeks(self) -> int:
        """마일스톤: one sprint's length in weeks (the 간격 column; 2 when unset)."""
        return max(1, int(self.every or SPRINT_WEEKS))

    @property
    def unit(self) -> str:
        """주 · 날짜 · 필요할 때 (the 방식 segment)."""
        if self.freq == "asneeded":
            return "asneeded"
        return "week" if self.freq in ("weekly", "biweekly") else "date"

    @property
    def step(self) -> int:
        """Weeks (주) or days (날짜) between turns; old 격주 / 격일 count as 2."""
        if self.freq in ("biweekly", "alternate"):
            return 2
        return max(1, int(self.every or 1))

    def groups(self) -> list[list[str]]:
        """The 순번 boxes: the members in order, `per_turn` people to a box (the last may be short)."""
        k = max(1, min(self.per_turn, len(self.members) or 1))
        return [self.members[i:i + k] for i in range(0, len(self.members), k)]

    def group_of(self, person: str) -> int | None:
        for i, g in enumerate(self.groups()):
            if person in g:
                return i
        return None

    @property
    def unit_label(self) -> str:
        if self.unit == "asneeded":
            return "필요할 때"
        if self.unit == "week":
            return "매주" if self.step == 1 else f"{self.step}주마다"
        if self.freq in ("daily", "alternate"):
            return "매일" if self.step == 1 else f"{self.step}일마다"
        return self.freq_label

    @property
    def kind_label(self) -> str:
        return KINDS.get(self.kind, self.kind)

    @property
    def freq_label(self) -> str:
        return FREQS.get(self.freq, self.freq)

    def duty(self) -> str:
        return self.task_title or self.name

    @property
    def until_half(self) -> tuple[int, int]:
        """(year, half) the rotation is laid out to; the start's own half when unset."""
        return parse_half(self.until) or half_of(_iso(self.start) or date.today())

    @property
    def period_label(self) -> str:
        y, h = self.until_half
        return half_label(y, h)


@dataclass
class WorkRequest:
    """One 업무 요청: a memo to the people of one 업무. state "보냄" until a receiver presses 확인."""
    id: str = field(default_factory=_id)
    date: str = ""  # "YYYY-MM-DD HH:MM"
    work_id: str = ""
    work: str = ""
    sender: str = ""
    to: list[str] = field(default_factory=list)
    memo: str = ""
    state: str = "보냄"
    ack_by: str = ""
    ack_at: str = ""
    mailed: str = ""

    @property
    def acked(self) -> bool:
        return self.state == "확인함"


@dataclass
class WorkTask:
    id: str = field(default_factory=_id)
    project_id: str = ""
    date: str = ""  # ISO yyyy-mm-dd
    assignee: str = ""
    title: str = ""
    done: bool = False
    done_at: str = ""
    done_by: str = ""  # "나 2026-12-04, 박서준 2026-12-05": who checked it and on which day
    handed: str = ""   # 필요할 때: the next person who took it over early (이어받기)
    sprint_id: str = ""   # 마일스톤: the sprint this 목표 is in ("" = an old dated step)
    moved_from: str = ""  # 마일스톤: "스프린트 2" when the goal was moved from there

    @property
    def people(self) -> list[str]:
        return split_people(self.assignee)

    def checks(self) -> dict[str, str]:
        """{person: "YYYY-MM-DD"} for the people who checked this turn."""
        return parse_checks(self.done_by)

    def person_done(self, person: str) -> bool:
        return self.done or person in self.checks()

    @property
    def day(self) -> date | None:
        try:
            return date.fromisoformat(self.date[:10])
        except ValueError:
            return None


_CHECK = re.compile(r"^(.*?)\s+(\d{4}-\d{2}-\d{2})$")


def parse_checks(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in (text or "").replace("\n", ",").split(","):
        part = part.strip()
        m = _CHECK.match(part)
        if m and m.group(1).strip():
            out[m.group(1).strip()] = m.group(2)
        elif part:
            out[part] = ""
    return out


def format_checks(checks: dict[str, str]) -> str:
    return ", ".join(f"{n} {d}".strip() for n, d in checks.items())


def split_people(text: str) -> list[str]:
    out = []
    for n in (text or "").replace("\n", ",").split(","):
        n = n.strip()
        if n and n not in out:
            out.append(n)
    return out


def join_people(names) -> str:
    return ", ".join(split_people(", ".join(names)))


# ---- schedule arithmetic ----------------------------------------------------------
def _iso(text: str) -> date | None:
    try:
        return date.fromisoformat((text or "")[:10])
    except ValueError:
        return None


def half_of(d: date) -> tuple[int, int]:
    return d.year, 1 if d.month <= 6 else 2


def half_start(year: int, half: int) -> date:
    return date(year, 1 if half == 1 else 7, 1)


def half_end(year: int, half: int) -> date:
    return date(year, 6, 30) if half == 1 else date(year, 12, 31)


def half_label(year: int, half: int) -> str:
    return f"{year}년 {HALVES.get(half, '')}"


def parse_half(text: str) -> tuple[int, int] | None:
    """"2026-2", "2026 하반기", "2026년 상반기" → (2026, 2)."""
    m = re.match(r"\s*(\d{4})\D*?(상반기|하반기|[12])?\s*$", text or "")
    if not m:
        return None
    h = m.group(2) or "1"
    return int(m.group(1)), 2 if h in ("2", "하반기") else 1


def format_half(year: int, half: int) -> str:
    return f"{year}-{half}"


def _add_month(d: date, n: int = 1) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def first_on_or_after(d: date, freq: str) -> date:
    """Weekday duties never fall on a weekend."""
    if freq == "weekdays":
        while d.weekday() >= 5:
            d += timedelta(days=1)
    return d


def next_date(d: date, freq: str, anchor: date | None = None, step: int = 1) -> date:
    step = max(1, int(step or 1))
    if freq == "daily":
        return d + timedelta(days=step)
    if freq == "weekdays":
        return first_on_or_after(d + timedelta(days=1), freq)
    if freq == "alternate":
        return d + timedelta(days=2)
    if freq == "weekly":
        return d + timedelta(weeks=step)
    if freq == "biweekly":
        return d + timedelta(weeks=2)
    if freq == "monthly":  # keep the anchor's day of month (31 → 30 → 31)
        a = anchor or d
        months = (d.year - a.year) * 12 + d.month - a.month + 1
        return _add_month(a, months)
    raise ValueError(freq)


def dates(start: date, freq: str, count: int, step: int = 1) -> list[date]:
    out, d = [], first_on_or_after(start, freq)
    for _ in range(max(0, count)):
        out.append(d)
        d = next_date(d, freq, anchor=start, step=step)
    return out


def dates_until(start: date, freq: str, end: date, step: int = 1) -> list[date]:
    """Every turn from `start` through `end` (inclusive)."""
    out, d = [], first_on_or_after(start, freq)
    while d <= end:
        out.append(d)
        d = next_date(d, freq, anchor=start, step=step)
    return out


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def turn_span(project: "WorkProject", t: "WorkTask") -> tuple[date, date] | None:
    """The days a turn covers: 주 단위 = the one week from its date (N주마다 leaves the
    weeks between turns empty), 날짜 단위 = that day; 필요할 때 = from the day it was taken to the day it ended
    (or today while it is open)."""
    d = t.day
    if d is None:
        return None
    if project.unit == "week":
        return d, d + timedelta(days=6)
    if project.unit == "asneeded":
        end = _iso(t.done_at) if t.done else None
        return d, max(d, end or date.today())
    return d, d


def _order_from(members: list[str], first: str) -> list[str]:
    """The rotation starting with `first` (a name not in the list just goes first)."""
    if not members:
        return [first] if first else []
    if first in members:
        i = members.index(first)
        return members[i:] + members[:i]
    return ([first] if first else []) + members


# ---- edits (pure: lists in, new lists out) ----------------------------------------
def of_project(tasks: list[WorkTask], project_id: str) -> list[WorkTask]:
    return sorted((t for t in tasks if t.project_id == project_id), key=lambda t: (t.date, t.id))


def fill_rotation(project: WorkProject, tasks: list[WorkTask], first: str, start: date,
                  until: date | None = None, count: int | None = None) -> list[WorkTask]:
    """Rotation: drop this project's tasks not done from `start` on and lay out new ones
    from `start` through `until` (default: the end of the project's period, 연도 + 반기),
    or exactly `count` of them, in turn from `first` in the project's order. Done ones stay."""
    freq = "weekly" if project.unit == "week" else ("daily" if project.freq == "alternate" else project.freq)
    if project.unit == "asneeded":
        days = [start]  # one open turn at a time; 완료 hands it to the next box
    elif count is not None:
        days = dates(start, freq, count, project.step)
    else:
        days = dates_until(start, freq, until or half_end(*project.until_half), project.step)
    keep = [t for t in tasks if t.project_id != project.id
            or t.done or (t.day is not None and t.day < start)]
    if project.unit == "asneeded":
        keep = [t for t in keep if t.project_id != project.id or t.done]
    groups = project.groups()
    if not groups and first:
        groups = [[first]]
    g0 = project.group_of(first) if first else 0
    g0 = 0 if g0 is None else g0
    new = [WorkTask(project_id=project.id, date=d.isoformat(),
                    assignee=join_people(groups[(g0 + i) % len(groups)]) if groups else "",
                    title=project.duty())
           for i, d in enumerate(days)]
    return keep + new


def next_group(project: WorkProject, t: WorkTask | None) -> list[str]:
    """The 순번 box after the one that has this turn (the first box when unknown)."""
    gs = project.groups()
    if not gs:
        return []
    i = None
    for name in (t.people if t else []):
        i = project.group_of(name)
        if i is not None:
            break
    return gs[0] if i is None else gs[(i + 1) % len(gs)]


def relay_after_current(project: WorkProject, tasks: list[WorkTask], today: date | None = None
                        ) -> tuple[WorkProject, list[WorkTask]]:
    """After the 방식 or the 순번 changed: the turn on now stays as it is, the open turns after
    it are laid out again from the next box in the new order (주 · 날짜), through the project's
    period (moved on a half when it ends within 8 weeks). 필요할 때 keeps only the open turn."""
    today = today or date.today()
    cur, _ = current_next(tasks, project.id)
    if project.unit == "asneeded":
        if cur is None:
            first = project.groups()[0][0] if project.groups() else ""
            return project, fill_rotation(project, tasks, first, today) if first else tasks
        # drop dated turns left from an earlier unit: only the open one stays
        return project, [t for t in tasks if t.project_id != project.id or t.done or t.id == cur.id]
    end = half_end(*project.until_half)
    if end < today + timedelta(weeks=8):
        y, h = half_of(today + timedelta(weeks=8))
        project = replace(project, until=format_half(y, h))
        end = half_end(y, h)
    if cur is None or cur.day is None:
        start = week_start(today) if project.unit == "week" else today
        first = project.groups()[0][0] if project.groups() else ""
        return project, fill_rotation(project, tasks, first, start, end) if first else tasks
    freq = "weekly" if project.unit == "week" else ("daily" if project.freq == "alternate" else project.freq)
    start = next_date(cur.day, freq, anchor=cur.day, step=project.step)
    nxt = next_group(project, cur)
    out = [t for t in tasks if t.project_id != project.id or t.done or t.id == cur.id
           or (t.day is not None and t.day < cur.day)]
    return project, fill_rotation(project, out, nxt[0] if nxt else "", start, end)


def restart_from(project: WorkProject, tasks: list[WorkTask], start: date
                 ) -> tuple[WorkProject, list[WorkTask]]:
    """방식 카드의 '시작' (2026-12-04): the rotation starts again on `start` (주 단위: that
    week's Monday) from 순번 box 1. Turns someone already did (or checked) stay; every other
    turn of this project is laid out again through the period (moved on a half when it ends
    within 8 weeks of the start)."""
    if project.unit == "asneeded":
        return project, tasks
    if project.unit == "week":
        start = week_start(start)
    end = half_end(*project.until_half)
    until = project.until
    if end < start + timedelta(weeks=8):
        y, h = half_of(start + timedelta(weeks=8))
        until, end = format_half(y, h), half_end(y, h)
    q = replace(project, start=start.isoformat(), until=until)
    keep = [t for t in tasks if t.project_id != project.id or t.done or t.checks()]
    groups = q.groups()
    first = groups[0][0] if groups else ""
    return q, (fill_rotation(q, keep, first, start, end) if first else keep)


def check(project: WorkProject, tasks: list[WorkTask], task_id: str, person: str, on: bool = True,
          when: datetime | None = None) -> list[WorkTask]:
    """One person checks (or un-checks) their part of a turn; the day is recorded. The turn is
    done when everyone on it checked. 필요할 때: a done turn hands over to the next box today."""
    when = when or datetime.now()
    out, finished = [], None
    for t in tasks:
        if t.id != task_id:
            out.append(t)
            continue
        cs = t.checks()
        if on:
            cs[person] = when.date().isoformat()
        else:
            cs.pop(person, None)
        people = t.people or [person]
        done = all(p in cs for p in people)
        nt = replace(t, done_by=format_checks(cs), done=done,
                     done_at=(t.done_at or when.strftime("%Y-%m-%d %H:%M")) if done else "")
        if done and not t.done:
            finished = nt
        out.append(nt)
    if finished is not None and project.unit == "asneeded" \
            and not any(t.project_id == project.id and not t.done for t in out):
        nxt = next_group(project, finished)
        if nxt:
            out.append(WorkTask(project_id=project.id, date=when.date().isoformat(),
                                assignee=join_people(nxt), title=project.duty()))
    return out


def can_take_over(project: WorkProject, tasks: list[WorkTask], person: str) -> bool:
    """이어받기: only the people of the box right after the open turn (필요할 때)."""
    if project.unit != "asneeded":
        return False
    cur, _ = current_next(tasks, project.id)
    return cur is not None and person not in cur.people and person in next_group(project, cur)


def take_over(project: WorkProject, tasks: list[WorkTask], person: str,
              when: datetime | None = None) -> list[WorkTask]:
    """The next person takes the duty early: the open turn ends today (marked 넘김 → person)
    and a new turn starts for the next box."""
    if not can_take_over(project, tasks, person):
        raise ValueError("바로 다음 차례인 사람만 이어받을 수 있어요.")
    when = when or datetime.now()
    cur, _ = current_next(tasks, project.id)
    nxt = next_group(project, cur)
    stamp = when.strftime("%Y-%m-%d %H:%M")
    out = [replace(t, done=True, done_at=stamp, handed=person) if t.id == cur.id else t for t in tasks]
    out.append(WorkTask(project_id=project.id, date=when.date().isoformat(), assignee=join_people(nxt),
                        title=project.duty()))
    return out


def move_person(project: WorkProject, person: str, target_group: int, before: str | None = None
                ) -> WorkProject:
    """Drag a person to another 순번 box. A full box swaps: the person dropped on (`before`)
    goes back to where the dragged one came from. Returns the project with the new order."""
    gs = [list(g) for g in project.groups()]
    src = project.group_of(person)
    if src is None or not (0 <= target_group < len(gs)):
        return project
    k = max(1, project.per_turn)
    if src == target_group:
        g = gs[src]
        g.remove(person)
        g.insert(g.index(before) if before in g else len(g), person)
    elif len(gs[target_group]) >= k:
        other = before if before in gs[target_group] else gs[target_group][-1]
        i, j = gs[src].index(person), gs[target_group].index(other)
        gs[src][i], gs[target_group][j] = other, person
    else:
        gs[src].remove(person)
        g = gs[target_group]
        g.insert(g.index(before) if before in g else len(g), person)
    return replace(project, members=[m for g in gs for m in g])


def move_group(project: WorkProject, src: int, dst: int) -> WorkProject:
    """Drag a whole 순번 box to another place."""
    gs = project.groups()
    if not (0 <= src < len(gs)) or not (0 <= dst < len(gs)) or src == dst:
        return project
    g = gs.pop(src)
    gs.insert(dst, g)
    return replace(project, members=[m for x in gs for m in x])


def resort_from(project: WorkProject, tasks: list[WorkTask], start: date) -> list[WorkTask]:
    """Re-lay the open tasks from `start` on: same number of tasks, dates again by the
    frequency from the first one's date, people again in order from its person."""
    open_ = [t for t in of_project(tasks, project.id) if not t.done and t.day and t.day >= start]
    if not open_:
        return tasks
    first = open_[0]
    lead = first.people[0] if first.people else ""
    return fill_rotation(project, tasks, lead, first.day, count=len(open_))


def delete_from(project_id: str, tasks: list[WorkTask], start: date) -> list[WorkTask]:
    """Remove the project's open tasks from `start` on (done ones are kept as a record)."""
    return [t for t in tasks if t.project_id != project_id or t.done or (t.day and t.day < start)]


def current_next(tasks: list[WorkTask], project_id: str) -> tuple[WorkTask | None, WorkTask | None]:
    open_ = [t for t in of_project(tasks, project_id) if not t.done]
    return (open_[0] if open_ else None), (open_[1] if len(open_) > 1 else None)


def set_done(tasks: list[WorkTask], task_id: str, done: bool = True) -> list[WorkTask]:
    """The whole turn done (everyone on it, today) or not done."""
    now = datetime.now()
    stamp = now.strftime("%Y-%m-%d %H:%M") if done else ""

    def one(t):
        cs = t.checks()
        if done:
            for p in t.people:
                cs.setdefault(p, now.date().isoformat())
        else:
            cs = {}
        return replace(t, done=done, done_at=stamp, done_by=format_checks(cs), handed="" if not done else t.handed)
    return [one(t) if t.id == task_id else t for t in tasks]


def move(tasks: list[WorkTask], task_id: str, day: date) -> list[WorkTask]:
    return [replace(t, date=day.isoformat()) if t.id == task_id else t for t in tasks]


def assign(tasks: list[WorkTask], task_id: str, person: str) -> list[WorkTask]:
    """Set the task's people (one name, or several comma separated)."""
    return [replace(t, assignee=join_people([person])) if t.id == task_id else t for t in tasks]


def add_person(tasks: list[WorkTask], task_id: str, person: str) -> list[WorkTask]:
    return [replace(t, assignee=join_people(t.people + [person])) if t.id == task_id else t for t in tasks]


def toggle_person(tasks: list[WorkTask], task_id: str, person: str) -> list[WorkTask]:
    def flip(t):
        ps = [x for x in t.people if x != person] if person in t.people else t.people + [person]
        return replace(t, assignee=join_people(ps))
    return [flip(t) if t.id == task_id else t for t in tasks]


def swap_people(tasks: list[WorkTask], a: str, b: str) -> list[WorkTask]:
    """Two tasks trade their people (a task dropped on another)."""
    ta = next(t for t in tasks if t.id == a)
    tb = next(t for t in tasks if t.id == b)
    pa, pb = ta.assignee, tb.assignee
    return [replace(t, assignee=pb) if t.id == a else replace(t, assignee=pa) if t.id == b else t for t in tasks]


def reorder(members: list[str], name: str, index: int) -> list[str]:
    out = [m for m in members if m != name]
    out.insert(max(0, min(index, len(out))), name)
    return out


# ---- 스프린트 (마일스톤) ------------------------------------------------------------------
@dataclass
class Sprint:
    """One sprint of a 마일스톤 업무 (a GitHub milestone): dates, a one-line 목표, open or closed."""
    id: str = field(default_factory=_id)
    project_id: str = ""
    no: int = 1
    name: str = ""
    start: str = ""  # ISO
    due: str = ""    # ISO, 마감일 (inclusive)
    goal: str = ""
    closed: bool = False
    closed_at: str = ""

    @property
    def start_day(self) -> date | None:
        return _iso(self.start)

    @property
    def due_day(self) -> date | None:
        return _iso(self.due)

    @property
    def label(self) -> str:
        return f"스프린트 {self.no}"

    @property
    def title(self) -> str:
        return f"{self.label} · {self.name}" if self.name else self.label


def sprints_of(p: WorkProject) -> list[Sprint]:
    return sorted(p.sprints, key=lambda s: (s.start or "9999", s.no))


def sprint_of(p: WorkProject, sid: str) -> Sprint | None:
    return next((s for s in p.sprints if s.id == sid), None)


def goals_of(tasks: list[WorkTask], sid: str) -> list[WorkTask]:
    return [t for t in tasks if t.sprint_id == sid]


def progress(tasks: list[WorkTask], sid: str) -> tuple[int, int]:
    """(완료, 전체) goals of a sprint."""
    gs = goals_of(tasks, sid)
    return sum(1 for t in gs if t.done), len(gs)


def percent(done: int, total: int) -> int:
    return round(100 * done / total) if total else 0


def sprint_state(s: Sprint, today: date | None = None) -> tuple[str, str]:
    """(kind, text): closed "닫힘" · late "마감 3일 지남" · now "13일 남음" / "오늘 마감" · soon "12/22 시작"."""
    today = today or date.today()
    if s.closed:
        return "closed", "닫힘"
    st, due = s.start_day, s.due_day
    if due and due < today:
        return "late", f"마감 {(today - due).days}일 지남"
    if st and st > today:
        return "soon", f"{st.month}/{st.day} 시작"
    if due == today:
        return "now", "오늘 마감"
    if due:
        return "now", f"{(due - today).days}일 남음"
    return "now", "진행 중"


def current_sprint(p: WorkProject, today: date | None = None) -> Sprint | None:
    """The open sprint running today; else the oldest overdue open one; else the next to start."""
    today = today or date.today()
    open_ = [s for s in sprints_of(p) if not s.closed]
    for s in open_:
        if (s.start_day or today) <= today <= (s.due_day or today):
            return s
    late = [s for s in open_ if s.due_day and s.due_day < today]
    if late:
        return late[0]
    return next(iter(open_), None)


def open_sprints(p: WorkProject, today: date | None = None) -> list[Sprint]:
    """Open sprints that have started (overdue first, then by 마감일): what 내 목표 shows."""
    today = today or date.today()
    out = [s for s in p.sprints if not s.closed and (s.start_day is None or s.start_day <= today)]
    return sorted(out, key=lambda s: (0 if s.due_day and s.due_day < today else 1, s.due or "9999"))


def new_sprint(p: WorkProject, name: str = "", goal: str = "", start: date | None = None) -> Sprint:
    """The next sprint: from the day after the last one's 마감일 (or the 업무's 시작일), N weeks long."""
    ss = sprints_of(p)
    if start is None:
        last = max((s.due_day for s in ss if s.due_day), default=None)
        start = last + timedelta(days=1) if last else (_iso(p.start) or date.today())
    due = start + timedelta(days=7 * p.sprint_weeks - 1)
    return Sprint(project_id=p.id, no=max((s.no for s in ss), default=0) + 1, name=name, goal=goal,
                  start=start.isoformat(), due=due.isoformat())


def with_sprints(p: WorkProject, sprints: list[Sprint]) -> WorkProject:
    return replace(p, sprints=[copy.copy(s) for s in sprints])


def add_sprint(p: WorkProject, name: str = "", goal: str = "", start: date | None = None) -> tuple[WorkProject, Sprint]:
    s = new_sprint(p, name, goal, start)
    return with_sprints(p, list(p.sprints) + [s]), s


def update_sprint(p: WorkProject, sid: str, **fields) -> WorkProject:
    return with_sprints(p, [replace(s, **fields) if s.id == sid else s for s in p.sprints])


def delete_sprint(p: WorkProject, tasks: list[WorkTask], sid: str) -> tuple[WorkProject, list[WorkTask]]:
    """Remove a sprint and its goals."""
    return with_sprints(p, [s for s in p.sprints if s.id != sid]), [t for t in tasks if t.sprint_id != sid]


def close_sprint(p: WorkProject, tasks: list[WorkTask], sid: str, move_open: bool = True,
                 when: datetime | None = None) -> tuple[WorkProject, list[WorkTask]]:
    """Close a sprint. move_open: its open goals go to the next open sprint (made when there is none)."""
    s = sprint_of(p, sid)
    if s is None:
        return p, tasks
    p = update_sprint(p, sid, closed=True, closed_at=(when or datetime.now()).strftime("%Y-%m-%d %H:%M"))
    open_goals = [t for t in goals_of(tasks, sid) if not t.done]
    if not move_open or not open_goals:
        return p, tasks
    later = [x for x in sprints_of(p) if not x.closed and x.id != sid and (x.start or "") >= (s.start or "")]
    if later:
        target = later[0]
    else:
        p, target = add_sprint(p)
    return p, [replace(t, sprint_id=target.id, moved_from=s.label) if t.sprint_id == sid and not t.done else t
               for t in tasks]


def reopen_sprint(p: WorkProject, sid: str) -> WorkProject:
    return update_sprint(p, sid, closed=False, closed_at="")


def add_goal(p: WorkProject, tasks: list[WorkTask], sid: str, title: str, person: str = "") -> list[WorkTask]:
    title = title.strip()
    if not title:
        return tasks
    return tasks + [WorkTask(project_id=p.id, sprint_id=sid, title=title, assignee=person)]


def move_goal(p: WorkProject, tasks: list[WorkTask], tid: str, sid: str) -> list[WorkTask]:
    """Move one goal to another sprint; it remembers the sprint it came from."""
    def one(t):
        if t.id != tid or t.sprint_id == sid:
            return t
        src = sprint_of(p, t.sprint_id)
        return replace(t, sprint_id=sid, moved_from=src.label if src else t.moved_from)
    return [one(t) for t in tasks]


def set_goal_done(tasks: list[WorkTask], tid: str, done: bool, person: str = "",
                  when: datetime | None = None) -> list[WorkTask]:
    """Check a goal (who and when are kept), or uncheck it."""
    when = when or datetime.now()

    def one(t):
        if t.id != tid:
            return t
        if not done:
            return replace(t, done=False, done_at="", done_by="")
        return replace(t, done=True, done_at=when.strftime("%Y-%m-%d %H:%M"),
                       done_by=f"{person} {when.date().isoformat()}" if person else "")
    return [one(t) for t in tasks]


def needs_sprints(p: WorkProject, tasks: list[WorkTask]) -> bool:
    """A 마일스톤 with old dated steps and no sprints yet."""
    return p.kind == "milestone" and not p.sprints and any(t.project_id == p.id and not t.sprint_id for t in tasks)


def migrate_milestone(p: WorkProject, tasks: list[WorkTask]) -> tuple[WorkProject, list[WorkTask]]:
    """Old milestone steps → sprints: N-week sprints from the Monday of the first step's week through
    the last step; each step goes to the sprint its date falls in (undated ones to the first).
    Sprints that ended with every goal done are closed. Dates and titles are kept."""
    if not needs_sprints(p, tasks):
        return p, tasks
    steps = [t for t in tasks if t.project_id == p.id and not t.sprint_id]
    days = sorted(d for d in (t.day for t in steps) if d)
    first = week_start(days[0]) if days else week_start(date.today())
    last = days[-1] if days else first
    q = replace(p, sprints=[])
    made: list[Sprint] = []
    start = first
    while True:
        q, s = add_sprint(q, start=start)
        made.append(s)
        start = s.due_day + timedelta(days=1)
        if start > last:
            break

    def home(t):
        d = t.day
        if d is None:
            return made[0].id
        return next(s.id for s in made if s.start_day <= d <= s.due_day)
    out = [replace(t, sprint_id=home(t)) if t.project_id == p.id and not t.sprint_id else t for t in tasks]
    today = date.today()
    for s in made:
        done, total = progress(out, s.id)
        if s.due_day < today and total and done == total:
            q = update_sprint(q, s.id, closed=True, closed_at=s.due + " 00:00")
    return q, out


# ---- the workbook -------------------------------------------------------------------
def _names(text: str) -> list[str]:
    return [m.strip() for m in str(text or "").replace("\n", ",").split(",") if m.strip()]


def read_requests(path: Path) -> list[WorkRequest]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        if "요청" not in wb.sheetnames:
            return []
        rs = [[clean_text(c) for c in r] for r in wb["요청"].iter_rows(values_only=True)]
    finally:
        wb.close()
    if not rs:
        return []
    col = {h.strip(): i for i, h in enumerate(rs[0])}

    def get(r, h):
        i = col.get(h)
        return r[i].strip() if i is not None and i < len(r) else ""

    out = [WorkRequest(id=get(r, "ID"), date=get(r, "날짜"), work_id=get(r, "업무 ID"), work=get(r, "업무"),
                       sender=get(r, "보낸 사람"), to=_names(get(r, "받는 사람")), memo=get(r, "내용"),
                       state=get(r, "상태") or "보냄", ack_by=get(r, "확인한 사람"), ack_at=get(r, "확인 시각"),
                       mailed=get(r, "메일"))
           for r in rs[1:] if any(r)]
    return [x for x in out if x.id]


def _other_tabs(path: Path) -> list[tuple[str, list[list]]]:
    """Tabs of the file this module does not own (kept when the file is written again)."""
    if not Path(path).exists():
        return []
    from openpyxl import load_workbook
    try:
        wb = load_workbook(path, read_only=True, data_only=False)
    except Exception:  # noqa: BLE001  not a workbook yet
        return []
    try:
        return [(n, [list(r) for r in wb[n].iter_rows(values_only=True)]) for n in wb.sheetnames if n not in OWN_TABS]
    finally:
        wb.close()


def _has_tab(path: Path, name: str) -> bool:
    if not Path(path).exists():
        return False
    from openpyxl import load_workbook
    try:
        wb = load_workbook(path, read_only=True)
    except Exception:  # noqa: BLE001
        return False
    try:
        return name in wb.sheetnames
    finally:
        wb.close()


def request_targets(projects: list[WorkProject], tasks: list[WorkTask]) -> list[tuple[WorkProject, list[str]]]:
    """Who gets a request for each 업무: an owner duty's people; otherwise this turn's people
    (else everyone on it). Owner duties first."""
    out = []
    for p in projects:
        people = list(p.members)
        if p.kind != "owner":
            cur, _ = current_next(tasks, p.id)
            if cur is not None and cur.people:
                people = list(cur.people)
        out.append((p, people))
    return sorted(out, key=lambda x: 0 if x[0].kind == "owner" else 1)


def read_work(path: Path) -> tuple[list[WorkProject], list[WorkTask]]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)

    def rows(name):
        if name not in wb.sheetnames:
            return [], {}
        rs = [[clean_text(c) for c in r] for r in wb[name].iter_rows(values_only=True)]
        if not rs:
            return [], {}
        head = [h.strip() for h in rs[0]]
        return [r for r in rs[1:] if any(r)], {h: i for i, h in enumerate(head)}

    def get(r, col, h):
        i = col.get(h)
        return r[i].strip() if i is not None and i < len(r) else ""

    prs, pc = rows("프로젝트")
    trs, tc = rows("업무")
    grs, gc = rows(GUIDE_TAB)  # missing tab: no onboarding
    srs, sc = rows(SPRINT_TAB)  # missing tab: no sprints
    wb.close()
    kinds = {v: k for k, v in KINDS.items()}
    freqs = {v: k for k, v in FREQS.items()}
    projects = []
    for r in prs:
        until = parse_half(get(r, pc, "기간"))  # an old "개수" column is just ignored
        try:
            per_turn = max(1, int(float(get(r, pc, "회차 인원") or 1)))
        except ValueError:
            per_turn = 1
        kind = get(r, pc, "종류")
        freq = get(r, pc, "주기")
        try:
            every = max(1, int(float(get(r, pc, "간격") or (SPRINT_WEEKS if kind == KINDS["milestone"] else 1))))
        except ValueError:
            every = 1
        projects.append(WorkProject(
            id=get(r, pc, "ID") or _id(), name=get(r, pc, "이름"), kind=kinds.get(kind, kind or "rotation"),
            members=_names(get(r, pc, "담당자")),
            freq=freqs.get(freq, freq or "weekly"), start=get(r, pc, "시작일")[:10] or date.today().isoformat(),
            until=format_half(*until) if until and kind != KINDS["milestone"] else "",
            final_due=get(r, pc, "기간")[:10] if kind == KINDS["milestone"] and _iso(get(r, pc, "기간")) else "", task_title=get(r, pc, "업무 이름"), note=get(r, pc, "메모"), per_turn=per_turn,
            every=every, guide_visible=get(r, pc, "온보딩 보이기") != GUIDE_HIDDEN))
    steps: dict[str, list[tuple[float, int, OnboardingStep]]] = {}
    for i, r in enumerate(grs):
        pid = get(r, gc, "업무 ID")
        title = get(r, gc, "제목")
        if not pid or not title:
            continue
        try:
            order = float(get(r, gc, "순서") or i + 1)
        except ValueError:
            order = float(i + 1)
        body = r[gc["내용"]] if gc.get("내용") is not None and gc["내용"] < len(r) else ""
        checks = [c.strip() for c in get(r, gc, "체크박스").split("\n") if c.strip()]
        steps.setdefault(pid, []).append((order, i, OnboardingStep(title=title, body=body.strip("\n"), checks=checks)))
    for p in projects:
        p.guide = [s for _o, _i, s in sorted(steps.get(p.id, []), key=lambda x: (x[0], x[1]))]
    by_project: dict[str, list[Sprint]] = {}
    for r in srs:
        sid, pid = get(r, sc, "ID"), get(r, sc, "프로젝트 ID")
        if not sid or not pid:
            continue
        try:
            no = int(float(get(r, sc, "번호") or 0))
        except ValueError:
            no = 0
        by_project.setdefault(pid, []).append(Sprint(
            id=sid, project_id=pid, no=no, name=get(r, sc, "이름"), start=get(r, sc, "시작일")[:10],
            due=get(r, sc, "마감일")[:10], goal=get(r, sc, "목표"),
            closed=get(r, sc, "닫힘").lower() in TRUE + ("닫힘",), closed_at=get(r, sc, "닫은 시각")))
    for p in projects:
        p.sprints = by_project.get(p.id, [])
    tasks = [WorkTask(id=get(r, tc, "ID") or _id(), project_id=get(r, tc, "프로젝트 ID"), date=get(r, tc, "날짜")[:10],
                      assignee=get(r, tc, "담당자"), title=get(r, tc, "업무"),
                      done=get(r, tc, "완료").lower() in TRUE, done_at=get(r, tc, "완료 시각"),
                      done_by=get(r, tc, "완료한 사람"), handed=get(r, tc, "넘김"),
                      sprint_id=get(r, tc, "스프린트 ID"), moved_from=get(r, tc, "옮긴 곳"))
             for r in trs]
    return projects, tasks


def write_work(path: Path, projects: list[WorkProject], tasks: list[WorkTask],
               requests: list[WorkRequest] | None = None, guide_checks: list[GuideCheck] | None = None) -> None:
    """Write the file. `requests` None = keep the 요청 tab that is there; `guide_checks` None = keep the
    온보딩 체크 tab as it is; other tabs are always kept."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    keep = _other_tabs(path)
    if guide_checks is not None:
        keep = [(n, rows) for n, rows in keep if n != CHECK_TAB]
    if requests is None and Path(path).exists():
        try:
            requests = read_requests(path)
        except Exception:  # noqa: BLE001
            requests = []
    wb = Workbook()
    ws = wb.active
    ws.title = "프로젝트"
    ws.append(PROJECT_HEADERS)
    for p in projects:
        ws.append([p.id, p.name, p.kind_label, ", ".join(p.members),
                   p.freq_label if p.kind == "rotation" else "", p.start,
                   p.period_label if p.kind == "rotation" else (p.final_due if p.kind == "milestone" else ""),
                   p.task_title, p.note,
                   p.per_turn if p.kind == "rotation" else "",
                   p.every if p.kind == "rotation" and p.every > 1 else (p.sprint_weeks if p.kind == "milestone" else ""),
                   ""])   # 온보딩 보이기: always shown since 2026-12-10
    wt = wb.create_sheet("업무")
    wt.append(TASK_HEADERS)
    names = {p.id: p.name for p in projects}
    for t in sorted(tasks, key=lambda t: (names.get(t.project_id, ""), t.date)):
        wt.append([t.id, t.project_id, names.get(t.project_id, ""), t.date, t.assignee, t.title,
                   "완료" if t.done else "", t.done_at, t.done_by, t.handed, t.sprint_id, t.moved_from])
    sheets = [(ws, (10, 24, 10, 36, 10, 12, 6, 16, 30, 9, 6, 12)), (wt, (10, 10, 24, 12, 12, 24, 6, 17, 30, 10, 10, 10))]
    sprints = [s for p in projects for s in sprints_of(p)]
    if sprints or _has_tab(path, SPRINT_TAB):
        wsp = wb.create_sheet(SPRINT_TAB)
        wsp.append(SPRINT_HEADERS)
        for s in sprints:
            wsp.append([s.id, s.project_id, s.no, s.name, s.start, s.due, s.goal, "닫힘" if s.closed else "", s.closed_at])
        sheets.append((wsp, (10, 10, 6, 24, 12, 12, 40, 6, 17)))
    guides = [(p.id, s) for p in projects for s in clean_steps(p.guide)]
    if guides or _has_tab(path, GUIDE_TAB):
        wg = wb.create_sheet(GUIDE_TAB)
        wg.append(GUIDE_HEADERS)
        order: dict[str, int] = {}
        for pid, s in guides:
            order[pid] = order.get(pid, 0) + 1
            wg.append([pid, order[pid], s.title, s.body, "\n".join(s.checks)])
        sheets.append((wg, (10, 6, 24, 60, 40)))
    if guide_checks is not None:
        wc = wb.create_sheet(CHECK_TAB)
        wc.append(CHECK_HEADERS)
        for c in guide_checks:
            wc.append([c.id, c.project_id, str(c.round), str(c.step), str(c.box), c.who, c.at])
        sheets.append((wc, (10, 10, 6, 6, 6, 10, 17)))
    if requests:
        wr = wb.create_sheet("요청")
        wr.append(REQUEST_HEADERS)
        for q in requests:
            wr.append([q.id, q.date, q.work_id, q.work, q.sender, ", ".join(q.to), q.memo, q.state,
                       q.ack_by, q.ack_at, q.mailed])
        sheets.append((wr, (10, 17, 10, 20, 10, 18, 50, 8, 10, 17, 17)))
    for name, rows in keep:
        other = wb.create_sheet(name)
        for r in rows:
            other.append(r)
    for sheet, widths in sheets:
        for c in sheet[1]:
            c.font = Font(bold=True)
        for i, w in enumerate(widths):
            sheet.column_dimensions[chr(65 + i)].width = w
        sheet.freeze_panes = "A2"
    wb.save(path)


class WorkBoard:
    """업무.xlsx in the Drive folder (or a local file when the project is not a Drive
    folder). Edits show at once and go to Drive in batches by sync(); each change is
    re-applied on the newest file there, so what someone else wrote meanwhile is kept."""

    def __init__(self, remote, cache_dir: Path, file_id: str = "", local: Path | None = None):
        from .synced_file import SyncedFile
        self.local = Path(local) if local else None
        path = self.local or Path(cache_dir) / "work.xlsx"
        self.file = SyncedFile(remote, path, file_id, WORK_NAME,
                               lambda p: read_work(p) + (read_requests(p), read_guide_checks(p)),
                               lambda p, st: write_work(p, st[0], st[1], list(st[2]) if len(st) > 2 else None,
                                                        list(st[3]) if len(st) > 3 and st[3] is not None else None),
                               lambda: ([], [], [], None))

    def _rest(self, st=None) -> tuple:
        """The state after projects and tasks (요청, 온보딩 체크), kept as it is."""
        st = self.file.state if st is None else st
        return (list(st[2]) if len(st) > 2 else [], st[3] if len(st) > 3 else None)

    remote = property(lambda self: self.file.remote)
    file_id = property(lambda self: self.file.file_id)
    path = property(lambda self: self.file.path)

    @property
    def projects(self) -> list[WorkProject]:
        return self.file.state[0]

    @projects.setter
    def projects(self, value) -> None:
        self.file.state = (list(value), self.file.state[1]) + self._rest()

    @property
    def tasks(self) -> list[WorkTask]:
        return self.file.state[1]

    @tasks.setter
    def tasks(self, value) -> None:
        self.file.state = (self.file.state[0], list(value)) + self._rest()

    @property
    def requests(self) -> list[WorkRequest]:
        st = self.file.state
        return list(st[2]) if len(st) > 2 else []

    def load(self) -> tuple[list[WorkProject], list[WorkTask]]:
        st = self.file.load()
        return st[0], st[1]

    def sync(self) -> bool:
        return self.file.sync()

    def dirty(self) -> bool:
        return self.file.dirty()

    def save(self, change) -> None:
        """`change(projects, tasks) -> (projects, tasks)`; shows at once, sent with the next sync."""
        self.file.edit(lambda st: tuple(change(list(st[0]), list(st[1]))) + self._rest(st))

    def save_requests(self, change) -> None:
        """`change(requests) -> requests`; projects and tasks stay as they are."""
        self.file.edit(lambda st: (list(st[0]), list(st[1]), list(change(list(st[2]) if len(st) > 2 else [])),
                                   st[3] if len(st) > 3 else None))

    @property
    def guide_checks(self) -> list[GuideCheck]:
        st = self.file.state
        return list(st[3]) if len(st) > 3 and st[3] is not None else []

    def guide_state(self, pid: str) -> GuideState:
        p = self.project(pid)
        return guide_state(p.guide if p else [], self.guide_checks, pid)

    def check_guide(self, pid: str, step: int, box: int, who: str, on: bool = True,
                    when: datetime | None = None) -> bool:
        """Check (anyone) or uncheck (only the checker) one box; True when this filled the round.
        Re-applied on the newest file at sync, so checks made on phones meanwhile are kept."""
        filled = {"v": False, "first": True}

        def change(st):
            p = next((x for x in st[0] if x.id == pid), None)
            checks = list(st[3]) if len(st) > 3 and st[3] is not None else []
            try:
                out, done = guide_check(p.guide if p else [], checks, pid, step, box, who, on, when)
            except ValueError:
                if filled["first"]:
                    raise
                out, done = checks, False   # replayed on a newer file where it no longer fits: drop it
            if filled["first"]:
                filled["v"], filled["first"] = done, False
            return (list(st[0]), list(st[1]), list(st[2]) if len(st) > 2 else [], out)
        self.file.edit(change)
        return filled["v"]

    def send_request(self, sender: str, work_id: str, memo: str, when: datetime | None = None,
                     to: list[str] | None = None) -> WorkRequest:
        """A new 업무 요청 (mailed later by the web app's server). `to` = the people it goes to; the 업무 is
        optional (2026-12-10) — without `to` it goes to that 업무's people, as before."""
        memo = memo.strip()
        if not memo:
            raise ValueError("요청 내용을 적어 주세요.")
        to = [n.strip() for n in (to or []) if n and n.strip()]
        p, people = None, []
        if work_id:
            hit = next(((p, ppl) for p, ppl in request_targets(self.projects, self.tasks) if p.id == work_id), None)
            if hit is None:
                raise ValueError("그 업무를 찾지 못했어요.")
            p, people = hit
        to = list(dict.fromkeys(to or people))
        if not to:
            raise ValueError("받는 사람을 골라 주세요." if p is None else
                             "이 업무에는 담당자가 없어요. 받는 사람을 직접 골라 주세요.")
        req = WorkRequest(date=(when or datetime.now()).strftime("%Y-%m-%d %H:%M"), work_id=p.id if p else "",
                          work=p.name if p else "", sender=sender, to=to, memo=memo[:4000])
        self.save_requests(lambda rs: rs + [req])
        return req

    def ack_request(self, rid: str, who: str, when: datetime | None = None) -> None:
        stamp = (when or datetime.now()).strftime("%Y-%m-%d %H:%M")
        self.save_requests(lambda rs: [replace(r, state="확인함", ack_by=who, ack_at=stamp)
                                       if r.id == rid and not r.acked else r for r in rs])

    def replace_all(self, projects: list[WorkProject], tasks: list[WorkTask]) -> None:
        """Write this exact state (undo)."""
        ps, ts = copy.deepcopy(projects), copy.deepcopy(tasks)
        self.save(lambda _p, _t: (copy.deepcopy(ps), copy.deepcopy(ts)))

    def project(self, pid: str) -> WorkProject | None:
        return next((p for p in self.projects if p.id == pid), None)

    @property
    def onboarding(self) -> dict[str, list[OnboardingStep]]:
        """{업무 id: its onboarding steps} (업무 without one are left out)."""
        return {p.id: list(p.guide) for p in self.projects if p.guide}
