"""Lab members as people: who uses this Mac, who is a manager, each person's calendar color,
and what an event says about a person (종류: 휴가 · 수업 · 공식 일정 · 개인 미팅).

Personal calendars are not separate Google calendars. Every event stays in the lab's Google
calendar; the person (am_assignee / am_assignee_name, as before) and the kind (am_kind,
am_leave) sit in the event's private extended properties, and the app shows them as one
calendar per person. An event can be for several people (comma separated); it shows in
each of their calendars. Events for nobody are the lab's (전체 미팅).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from . import settings as app_settings

# ---- event kinds ----------------------------------------------------------------------
KIND_KEY = "am_kind"
LEAVE_KEY = "am_leave"
ALL_KEY = "am_all"     # "1": a 전체 미팅 even though people are set (they are its 담당)
KINDS = [("", "일반"), ("leave", "휴가"), ("class", "수업"), ("official", "공식 일정"), ("meeting", "개인 미팅")]
KIND_LABELS = dict(KINDS)
KIND_SHORT = {"leave": "휴가", "class": "수업", "official": "공식", "meeting": "미팅"}
LEAVES = [("full", "연차"), ("am", "오전 반차"), ("pm", "오후 반차")]
LEAVE_LABELS = dict(LEAVES)

# person colors: design-system color tokens (they have light, dark and contrast values)
PALETTE = ["blue", "pink", "green", "orange", "purple", "teal", "indigo", "brown", "mint", "red", "cyan", "yellow"]
# automatic colors skip blue and cyan: 전체 미팅 (the lab calendar) is blue, and a person in
# nearly the same color could not be told apart from it
AUTO_PALETTE = [c for c in PALETTE if c not in ("blue", "cyan")]

# local (this Mac) settings keys
USER_KEY = "current_user"     # a member's name, SHARED_USER, or missing (never asked)
SHARED_USER = "__shared__"     # "여러 사람이 함께 쓰기": the 통합 dashboard, nothing personal
HOME_KEY = "manager_home"     # a manager's last choice of 통합 | 나


def kind_of(ev) -> str:
    k = str((getattr(ev, "extra", None) or {}).get(KIND_KEY, "") or "")
    return k if k in KIND_LABELS else ""


def leave_of(ev) -> str:
    """'full' | 'am' | 'pm' for a 휴가 event, '' otherwise."""
    if kind_of(ev) != "leave":
        return ""
    v = str((getattr(ev, "extra", None) or {}).get(LEAVE_KEY, "") or "")
    return v if v in LEAVE_LABELS else "full"


def kind_label(ev) -> str:
    k = kind_of(ev)
    if k == "leave":
        return LEAVE_LABELS[leave_of(ev)]
    return KIND_LABELS.get(k, "") if k else ""


def is_all(ev) -> bool:
    """A lab-wide event (전체 미팅): nobody chosen, the old 'all' alert marker, or the
    전체 미팅 switch turned on for an event that has 담당 people."""
    a = (getattr(ev, "assignee", "") or "").strip()
    if a == "all":
        return True
    if str((getattr(ev, "extra", None) or {}).get(ALL_KEY, "") or "") == "1":
        return kind_of(ev) != "leave"
    return False


def lead_label(ev, members: list[dict]) -> str:
    """'담당 박세온' for a 전체 미팅 with people, '' otherwise."""
    if not is_all(ev):
        return ""
    who = persons_of(ev, members) if members else split_list(getattr(ev, "assignee_name", "") or "")
    return f"담당 {', '.join(who)}" if who else ""


# ---- members ------------------------------------------------------------------------------
def names(members: list[dict]) -> list[str]:
    return [m.get("name") or m.get("email", "") for m in members if m.get("name") or m.get("email")]


def member(members: list[dict], name: str) -> dict | None:
    n = (name or "").strip().lower()
    return next((m for m in members if n and (m.get("name") or m.get("email", "")).strip().lower() == n), None)


def is_manager(members: list[dict], name: str) -> bool:
    m = member(members, name)
    return bool(m and m.get("manager"))


def color_name(members: list[dict], name: str) -> str:
    """The person's color token: their chosen one, else the palette by member order."""
    for i, m in enumerate(members):
        if (m.get("name") or m.get("email", "")) == name:
            c = m.get("color") or ""
            return c if c in PALETTE else AUTO_PALETTE[i % len(AUTO_PALETTE)]
    return "gray"


def split_list(text: str) -> list[str]:
    """'a@x, name:김하람' → ['a@x', 'name:김하람'] (an event's people, comma separated)."""
    return [p.strip() for p in (text or "").split(",") if p.strip()]


def persons_of(ev, members: list[dict]) -> list[str]:
    """The members an event belongs to, in order ([] for 전체 미팅 / lab-wide events).
    am_assignee and am_assignee_name hold one entry per person, comma separated."""
    raw = (getattr(ev, "assignee", "") or "").strip()
    if not raw or raw == "all":
        return []
    ids = split_list(raw)
    shown = split_list(getattr(ev, "assignee_name", "") or "")
    out = []
    for i, a in enumerate(ids):
        who = shown[i] if i < len(shown) else ""
        if a.startswith("name:"):
            who = who or a[5:]
        found = ""
        for m in members:
            n = m.get("name") or m.get("email", "")
            if (who and n == who) or ("@" in a and (m.get("email") or "").strip().lower() == a.lower()):
                found = n
                break
        name = found or who
        if name and name not in out:
            out.append(name)
    return out


def person_of(ev, members: list[dict]) -> str:
    """The first member an event belongs to ('' for lab-wide or unassigned events)."""
    got = persons_of(ev, members)
    return got[0] if got else ""


def person_key(name: str) -> str:
    """The calendar-list id of a person's calendar (hidden ids are saved per Mac)."""
    return f"person:{name}"


def assignee_for(m: dict) -> tuple[str, str]:
    """(am_assignee, am_assignee_name) for a member; members with no email get 'name:<name>'."""
    name = m.get("name") or m.get("email", "")
    return ((m.get("email") or "").strip() or f"name:{name}", name)


def assignees_for(members: list[dict], chosen: list[str]) -> tuple[str, str]:
    """(am_assignee, am_assignee_name) for several people (names); a name that is not a
    member is kept as 'name:<name>'."""
    ids, shown = [], []
    for n in chosen:
        n = (n or "").strip()
        if not n or n in shown:
            continue
        m = member(members, n)
        a, name = assignee_for(m) if m else (f"name:{n}", n)
        ids.append(a)
        shown.append(name)
    return ", ".join(ids), ", ".join(shown)


def emails_of(members: list[dict], chosen: list[str]) -> list[str]:
    out = []
    for n in chosen:
        m = member(members, n)
        e = (m or {}).get("email", "").strip()
        if e and e not in out:
            out.append(e)
    return out


# ---- who uses this Mac -------------------------------------------------------------------
def current_user() -> str | None:
    """A member's name, SHARED_USER, or None when nobody has been chosen yet."""
    v = app_settings.load_settings().get(USER_KEY)
    return v if isinstance(v, str) and v else None


def set_current_user(name: str) -> None:
    data = app_settings.load_settings()
    data[USER_KEY] = name or SHARED_USER
    app_settings.save_settings(data)


def needs_user(members: list[dict]) -> bool:
    """Ask who uses the app: members exist and nobody (or someone who left) is chosen."""
    if not members:
        return False
    u = current_user()
    return u is None or (u != SHARED_USER and member(members, u) is None)


def home_kind(members: list[dict], user: str | None = None) -> str:
    """'personal' (the user's own dashboard) or 'lab' (the 통합 dashboard).
    Managers choose with 통합 | 나 (remembered here); everyone else gets their own."""
    user = current_user() if user is None else user
    if not user or user == SHARED_USER or member(members, user) is None:
        return "lab"
    if is_manager(members, user):
        return "personal" if app_settings.load_settings().get(HOME_KEY) == "personal" else "lab"
    return "personal"


# ---- one identity (2026-12-10) ----------------------------------------------------------
# The app used to keep two names: current_user (this Mac's user) and requester_name (typed in the
# cart, the notices, 예약 …). Now current_user is the only one; requester_name is read once to
# fill current_user on Macs that never chose a user, and nothing writes it any more.
LEGACY_NAME_KEY = "requester_name"
START_KEY = "start_page"   # 'me' (나의 오늘) | 'lab' (연구실 대시보드); missing = by role


def migrate_identity(members: list[dict]) -> None:
    """Never chose a user but typed a name before (cart, notices): that name is the user."""
    if current_user() is not None:
        return
    old = str(app_settings.load_settings().get(LEGACY_NAME_KEY, "") or "").strip()
    if old and member(members, old) is not None:
        set_current_user(old)


def me() -> str:
    """The member using this Mac, or "" on a shared Mac (여러 사람이 함께 쓰기) or when not chosen.
    Every 'my name' in the app comes from here."""
    u = current_user()
    if u and u != SHARED_USER:
        return u
    if u is None:  # never asked yet: the old typed name, until the user is chosen
        return str(app_settings.load_settings().get(LEGACY_NAME_KEY, "") or "").strip()
    return ""


def is_shared() -> bool:
    return current_user() == SHARED_USER


def start_page(members: list[dict], user: str | None = None) -> str:
    """설정 → 일반 → 시작 화면: 'me' (나의 오늘) or 'lab' (연구실 대시보드).
    Not chosen: managers (and a shared Mac) start on the lab, everyone else on 나의 오늘."""
    user = current_user() if user is None else user
    if not user or user == SHARED_USER or member(members, user) is None:
        return "lab"
    v = app_settings.load_settings().get(START_KEY)
    if v in ("me", "lab"):
        return v
    return "lab" if is_manager(members, user) else "me"


def set_start_page(kind: str) -> None:
    data = app_settings.load_settings()
    data[START_KEY] = "me" if kind == "me" else "lab"
    app_settings.save_settings(data)


def set_manager_home(kind: str) -> None:
    data = app_settings.load_settings()
    data[HOME_KEY] = "personal" if kind == "personal" else "lab"
    app_settings.save_settings(data)


# ---- leave in attendance -----------------------------------------------------------------
def event_days(ev) -> list[date]:
    s, e = ev.start, ev.end or ev.start
    if isinstance(s, datetime):
        s = s.astimezone().date() if s.tzinfo else s.date()
    if isinstance(e, datetime):
        e2 = e.astimezone() if e.tzinfo else e
        e = (e2 - timedelta(microseconds=1)).date() if e2.time() == time(0) and e2.date() > s else e2.date()
    out, d = [], s
    while d <= e and len(out) < 400:
        out.append(d)
        d += timedelta(days=1)
    return out


def leaves_from_events(events, members: list[dict]) -> dict[tuple[date, str], str]:
    """(day, person) -> 'full' | 'am' | 'pm' from 휴가 events. A full day wins over a half."""
    out: dict[tuple[date, str], str] = {}
    for ev in events:
        kind = leave_of(ev)
        for who in (persons_of(ev, members) if kind else []):
            for d in event_days(ev):
                if out.get((d, who)) != "full":
                    out[(d, who)] = kind
    return out
