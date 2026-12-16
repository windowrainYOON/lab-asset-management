"""데일리 브리핑: one morning mail per lab member (it replaces the old 운영 브리핑).

Four numbers on top (내 할 일 · 오늘 장비 예약 · 안 읽은 공지 · 오늘 없는 사람), then three parts,
each switchable in 설정 → 데일리 브리핑 (cfg["parts"]):

나 ("me") — what is mine:

  · 오늘 내 장비 예약          bookings made by me today
  · 내 당번·업무 (이번 주)      open 업무 tasks I am on, today through 6 days ahead
  · 오늘 내 일정              Google Calendar events assigned to me (or to everyone)
  · 처리할 주문               open 주문 요청 assigned to me, with the item's current stock.
                              Stock only appears here: an item is listed only when someone
                              asked for it with the cart (주문 요청 보내기).
연구실 오늘 — "absent" (오늘 없는 사람 · 당번), "reservations" (오늘 장비 예약, everyone's),
"notices" (공지 I have not read).
매니저 ("manager", only to members marked 매니저) — 어제 출퇴근, 진행 중인 주문, 예산 · 랩비,
이번 주 공식 일정.
Stock is not summarised (user, 2026-12-03): it only shows inside 처리할 주문.
A section with nothing in it is left out; a mail with no section at all is not sent.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from ..models import state_label
from .mail_reports import _e, _table, _text_table, _wrap, item_line


def recipients(project) -> list[dict]:
    """Members with an email, plus category owners not in the member list."""
    out, seen = [], set()
    for m in project.members():
        e = (m.get("email") or "").strip()
        if e and e.lower() not in seen:
            seen.add(e.lower())
            out.append({"name": m.get("name", "").strip() or e, "email": e})
    for cat in project.categories():
        o = project.owner(cat.id)
        e = (o.get("email") or "").strip()
        if e and e.lower() not in seen:
            seen.add(e.lower())
            out.append({"name": o.get("name", "").strip() or e, "email": e})
    return out


def _same(a: str, b: str) -> bool:
    return bool(a) and bool(b) and a.strip().lower() == b.strip().lower()


def _mine_event(ev, person: dict) -> bool:
    from ..people import is_all
    a = (ev.assignee or "").strip().lower()
    if a == "all" or is_all(ev):
        return True
    ids = [x.strip() for x in a.split(",")]
    names = [x.strip() for x in (ev.assignee_name or "").split(",")]
    return any(_same(x, person["email"]) for x in ids) or any(_same(n, person["name"]) for n in names)


def _ev_day(ev) -> date | None:
    s = ev.start
    if isinstance(s, datetime):
        return s.astimezone().date() if s.tzinfo else s.date()
    return s if isinstance(s, date) else None


def _ev_time(ev) -> str:
    if ev.all_day or not isinstance(ev.start, datetime):
        return "하루 종일"
    s = ev.start.astimezone() if ev.start.tzinfo else ev.start
    e = ev.end.astimezone() if isinstance(ev.end, datetime) and ev.end.tzinfo else ev.end
    return f"{s:%H:%M}" + (f"–{e:%H:%M}" if isinstance(e, datetime) else "")


def _stock_of(project, req) -> tuple[str, str]:
    """(current quantity, state label) of the inventory item the request is for, if found."""
    if project is None:
        return "", ""
    cat_name = (req.category or "").strip().lower()
    cats = [c for c in project.categories() if not cat_name or c.name.strip().lower() == cat_name]
    want_cat = (req.catalog or "").strip().lower()
    want_name = (req.item or "").strip().lower()
    for cat in cats:
        cat_f = project.field_by_role(cat.id, "catalog")
        for item in project.items(cat.id):
            hit = (want_cat and cat_f and (item.get(cat_f.id) or "").strip().lower() == want_cat) or \
                  (want_name and project.item_title(item.id).strip().lower() == want_name)
            if hit:
                ln = item_line(project, cat, item)
                return ln.quantity, state_label(ln.state, cat.kind)
    return "", ""


def sections(person: dict, project=None, reservations=None, work=None, order_requests=None,
             events=None, today: date | None = None) -> list[tuple[str, list[str], list[list[str]]]]:
    """[(title, headers, rows)] for one person; empty sections are left out."""
    today = today or date.today()
    out = []
    if reservations is not None:
        eq = {e.id: e for e in reservations.equipment()}
        mine = sorted(reservations.on_day(today, person["name"]), key=lambda r: r.start)
        rows = [[eq[r.equipment_id].name if r.equipment_id in eq else r.equipment,
                 f"{r.start:%H:%M}–{r.end:%H:%M}" if r.start.date() == r.end.date() else r.when(),
                 eq[r.equipment_id].location if r.equipment_id in eq else "", r.purpose] for r in mine]
        if rows:
            out.append(("오늘 내 장비 예약", ["장비", "시간", "위치", "용도"], rows))
    if work is not None:
        names = {p.id: p for p in work.projects}
        end = today + timedelta(days=6)
        mine = [t for t in work.tasks if not t.done and t.day and today <= t.day <= end
                and any(_same(p, person["name"]) for p in t.people)]
        mine.sort(key=lambda t: t.date)
        rows = []
        for t in mine:
            p = names.get(t.project_id)
            when = "오늘" if t.day == today else f"{t.day:%m/%d} ({'월화수목금토일'[t.day.weekday()]})"
            others = [x for x in t.people if not _same(x, person["name"])]
            rows.append([when, t.title or (p.duty() if p else ""), p.name if p else "", ", ".join(others)])
        if rows:
            out.append(("내 당번·업무 (이번 주)", ["날짜", "할 일", "업무", "함께"], rows))
    if events:
        mine = sorted((e for e in events if _ev_day(e) == today and e.calendar_id not in ("work", "reservations")
                       and _mine_event(e, person)), key=lambda e: (not e.all_day, _ev_time(e)))
        rows = [[_ev_time(e), e.title, e.location, e.calendar_name] for e in mine]
        if rows:
            out.append(("오늘 내 일정", ["시간", "일정", "장소", "캘린더"], rows))
    if order_requests is not None:
        mine = order_requests.for_owner(person["name"], person["email"], open_only=True)
        mine.sort(key=lambda o: (o.state != "요청", o.date))
        rows = []
        for o in mine:
            qty, state = _stock_of(project, o)
            rows.append([o.state, o.item, o.catalog, o.qty, o.requester, (o.date or "")[:10],
                         f"{qty} ({state})" if qty or state else "-"])
        if rows:
            out.append(("처리할 주문 (장바구니 요청)", ["상태", "품목", "Cat#", "수량", "요청자", "요청일", "현재 재고"], rows))
    return out


# ---- settings ---------------------------------------------------------------------------
PARTS = [("me", "나", "내 일정 · 내 장비 예약 · 이번 주 당번·업무 · 처리할 주문"),
         ("absent", "오늘 없는 사람 · 당번", ""),
         ("reservations", "오늘 장비 예약 (모두)", ""),
         ("notices", "안 읽은 공지", ""),
         ("manager", "매니저", "어제 출퇴근 · 진행 중인 주문 · 예산·랩비 · 이번 주 공식 일정")]
LATE_LIMITS = [("09:00", "오전 9:00까지만 보내기"), ("10:00", "오전 10:00까지만 보내기"),
               ("12:00", "낮 12:00까지만 보내기"), ("", "늦더라도 보내기")]
VERSION = 2
DEFAULTS = {"enabled": False, "time": "08:00", "weekdays": [0, 1, 2, 3, 4], "late_limit": "10:00",
            "skip_empty": False, "off": [], "parts": {k: True for k, _, _ in PARTS}, "v": VERSION}


def config(raw: dict | None) -> dict:
    """The saved schedule with defaults filled in. An old 운영 브리핑 schedule (no "v") moves to
    weekdays 8:00 (user, 2026-12-03); its on/off and last send date are kept."""
    raw = dict(raw or {})
    if raw.get("v") != VERSION:
        raw.pop("time", None)
        raw.pop("weekdays", None)
    cfg = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
           for k, v in DEFAULTS.items()}
    parts = cfg["parts"]
    parts.update({k: bool(v) for k, v in (raw.pop("parts", None) or {}).items() if k in parts})
    cfg.update(raw)
    cfg["parts"] = parts
    cfg["v"] = VERSION
    return cfg


def too_late(cfg: dict, now: datetime) -> bool:
    """The Mac was asleep or off at the set time and woke up after 늦게 켜졌을 때's limit."""
    limit = cfg.get("late_limit") or ""
    if not limit:
        return False
    h, m = (int(x) for x in limit.split(":"))
    return now.time() > time(h, m)


# ---- 연구실 오늘 ------------------------------------------------------------------------------
LEAVE_TEXT = {"full": "연차", "am": "오전 반차", "pm": "오후 반차"}


def lab_sections(person: dict, members: list[dict], reservations=None, work=None, notices=None,
                 events=None, today: date | None = None,
                 parts: dict | None = None) -> list[tuple[str, list[str], list[list[str]]]]:
    from ..people import leaves_from_events

    today = today or date.today()
    parts = parts or {}
    out = []
    if parts.get("absent", True):
        rows = []
        leaves = leaves_from_events(events or [], members)
        away = [f"{who} ({LEAVE_TEXT.get(kind, '휴가')})" for (d, who), kind in sorted(leaves.items()) if d == today]
        if away:
            rows.append(["없는 사람", ", ".join(away)])
        if work is not None:
            names = {p.id: p for p in work.projects}
            for t in sorted((t for t in work.tasks if t.day == today and not t.done), key=lambda t: t.project_id):
                p = names.get(t.project_id)
                rows.append(["당번", f"{t.title or (p.duty() if p else '') or (p.name if p else '')}: "
                                    f"{', '.join(t.people) or '-'}"])
        if rows:
            out.append(("오늘 없는 사람 · 당번", ["", "내용"], rows))
    if parts.get("reservations", True) and reservations is not None:
        eq = {e.id: e for e in reservations.equipment()}
        rows = [[f"{r.start:%H:%M}–{r.end:%H:%M}" if r.start.date() == r.end.date() else r.when(),
                 eq[r.equipment_id].name if r.equipment_id in eq else r.equipment, r.person, r.purpose]
                for r in sorted(reservations.on_day(today), key=lambda r: r.start)]
        if rows:
            out.append(("오늘 장비 예약", ["시간", "장비", "예약자", "용도"], rows))
    if parts.get("notices", True) and notices is not None:
        total = len(members) or 0
        unread = [n for n in notices if not n.read_by(person["name"])][:5]
        rows = [[(n.date or "")[:10], ("[중요] " if n.pinned else "") + n.title, n.author,
                 f"{len(n.readers)}/{total}" if total else str(len(n.readers))] for n in unread]
        if rows:
            out.append(("안 읽은 공지", ["날짜", "제목", "작성자", "열람"], rows))
    return out


# ---- 매니저 --------------------------------------------------------------------------------
def _prev_workday(today: date, workdays) -> date:
    d = today - timedelta(days=1)
    for _ in range(7):
        if d.weekday() in workdays:
            return d
        d -= timedelta(days=1)
    return today - timedelta(days=1)


def attendance_rows(store, members: list[dict], events, today: date) -> tuple[str, list[list[str]]]:
    from .. import attendance as att
    from ..people import leaves_from_events

    book = getattr(store, "book", None)
    if book is None:
        return "", []
    settings = book.settings
    day = _prev_workday(today, settings.workdays)
    m = book.month(att.month_key(day))
    if m is None or day not in m.dates():
        return "", []
    ds = att.day_summary(m, day, settings, leaves_from_events(events or [], members))
    late = [f"{p} {m.get(day, p):%H:%M}" for p in ds.late if isinstance(m.get(day, p), time)]
    rows = [["출근", f"{len(ds.present)}명"],
            ["지각", f"{len(ds.late)}명" + (f" · {', '.join(late)}" if late else "")],
            ["휴가·부재", f"{len(ds.away)}명" + (f" · {', '.join(ds.away)}" if ds.away else "")],
            ["기록 없음", f"{len(ds.missing)}명" + (f" · {', '.join(ds.missing)}" if ds.missing else "")]]
    return f"{day:%m/%d} ({'월화수목금토일'[day.weekday()]})", rows


def unpaid_fee(budget) -> tuple[str, list[str], int]:
    """(round label, names who have not paid all of the newest round, total owed)."""
    from ..budget import paid_since, rounds

    state = getattr(budget, "state", None)
    if not state:
        return "", [], 0
    rs = rounds(state)
    if not rs:
        return "", [], 0
    rnd = rs[-1]
    names, owed = [], 0
    for ln in rnd.lines:
        left = rnd.total(ln) - paid_since(state, ln.korean, ln.name, rnd.made)
        if left > 0:
            names.append(ln.korean or ln.name)
            owed += left
    return rnd.label, names, owed


def manager_sections(members: list[dict], attendance=None, order_requests=None, budget=None, events=None,
                     today: date | None = None) -> list[tuple[str, list[str], list[list[str]]]]:
    from ..budget import won
    from ..people import kind_of

    today = today or date.today()
    out = []
    if attendance is not None:
        try:
            label, rows = attendance_rows(attendance, members, events, today)
        except Exception:  # noqa: BLE001  a broken sheet must not stop the mail
            label, rows = "", []
        if rows:
            out.append((f"어제 출퇴근 ({label})", ["", "사람"], rows))
    if order_requests is not None:
        reqs = sorted((r for r in order_requests.requests() if r.is_open), key=lambda r: r.date)
        rows = []
        for r in reqs:
            try:
                age = (today - date.fromisoformat(r.day)).days
            except ValueError:
                age = None
            since = f"{age}일째" if age is not None else ""
            rows.append([r.state, f"{r.item} × {r.qty}" if r.qty else r.item, r.owner or "-",
                         f"{r.day} · {since}" if since else r.day])
        if rows:
            out.append(("진행 중인 주문", ["상태", "품목", "담당", "요청일"], rows))
    if budget is not None:
        rows = []
        try:
            rows.append(["잔액", won(budget.balance())])
            label, names, owed = unpaid_fee(budget)
            if label:
                rows.append([f"{label} 랩비", f"미납 {len(names)}명 · {won(owed)}" + (f" · {', '.join(names)}" if names else "")])
        except Exception:  # noqa: BLE001
            pass
        if rows:
            out.append(("예산 · 랩비", ["", "내용"], rows))
    if events:
        end = today + timedelta(days=7)
        from ..people import event_days
        rows = []
        for e in events:
            days = event_days(e) if e.start is not None else []
            if kind_of(e) == "official" and days and today < days[0] < end:
                rows.append([f"{days[0]:%m/%d} ({'월화수목금토일'[days[0].weekday()]})", e.title,
                             _ev_time(e), e.location])
        rows.sort()
        if rows:
            out.append(("이번 주 공식 일정", ["날짜", "일정", "시간", "장소"], rows))
    return out


# ---- the mail -------------------------------------------------------------------------------
TILE = ('<td style="background:#f2f2f4;border-radius:10px;padding:10px 12px;width:25%">'
        '<div style="font-size:22px;font-weight:700;color:{color}">{n}</div>'
        '<div style="font-size:12px;color:#6e6e73">{label}</div></td>')


def _part(title: str, parts) -> tuple[str, str]:
    html = [f'<h3 style="margin:22px 0 6px 0;font-size:14px;color:#6e6e73">{_e(title)}</h3>']
    text = [f"\n■ {title}"]
    for t, headers, rows in parts:
        html.append(f'<h4 style="margin:10px 0 2px 0;font-size:14px">{_e(t)} · {len(rows)}</h4>'
                    + _table([h for h in headers], rows))
        text.append(f"\n[{t}] {len(rows)}\n" + _text_table(headers, rows))
    return "".join(html), "\n".join(text)


def daily_mail(person: dict, today: date | None = None, cfg: dict | None = None, manager: bool = False,
               members: list[dict] | None = None, notices=None, attendance=None, budget=None,
               force: bool = False, **sources) -> tuple[str, str, str] | None:
    """(subject, html, text) for one person, or None when there is nothing to send.
    force (나에게 시험 발송): always a mail, even when 내 것이 없으면 보내지 않기 is on or nothing is there."""
    today = today or date.today()
    cfg = config(cfg)
    parts = cfg["parts"]
    members = members or []
    mine = sections(person, today=today, **sources) if parts.get("me", True) else []
    if cfg.get("skip_empty") and not mine and not force:
        return None
    lab = lab_sections(person, members, sources.get("reservations"), sources.get("work"), notices,
                       sources.get("events"), today, parts)
    mgr = []
    if manager and parts.get("manager", True):
        mgr = manager_sections(members, attendance, sources.get("order_requests"), budget,
                               sources.get("events"), today)
    if not (mine or lab or mgr) and not force:
        return None
    count = {t: len(r) for t, _, r in lab}
    todo = sum(len(r) for _, _, r in mine)
    resv = len(sources["reservations"].on_day(today)) if sources.get("reservations") is not None else 0
    unread = sum(1 for n in (notices or []) if not n.read_by(person["name"]))
    from ..people import leaves_from_events
    away = sum(1 for (d, _who) in leaves_from_events(sources.get("events") or [], members) if d == today)
    tiles = [(todo, "내 할 일", "#1d1d1f"), (resv, "오늘 장비 예약", "#1d1d1f"),
             (unread, "안 읽은 공지", "#c93400" if unread else "#1d1d1f"), (away, "오늘 없는 사람", "#1d1d1f")]
    wd = "월화수목금토일"[today.weekday()]
    bits = [f"내 할 일 {todo}"] + ([f"안 읽은 공지 {unread}"] if unread else [])
    subject = f"[Asset Manager] {today:%m/%d} ({wd}) 데일리 브리핑 · " + " · ".join(bits)
    html = [f'<p style="font-size:20px;font-weight:700;margin:0">{_e(person["name"])}님, 좋은 아침이에요.</p>'
            f'<p style="color:#6e6e73;margin:2px 0 14px 0">{today:%Y년 %-m월 %-d일} {wd}요일 · 오늘 챙길 것을 모았습니다.</p>'
            '<table role="presentation" style="border-collapse:separate;border-spacing:8px 0;width:100%;margin-left:-8px"><tr>'
            + "".join(TILE.format(n=n, label=_e(lb), color=c) for n, lb, c in tiles) + "</tr></table>"]
    text = [f"{person['name']}님, {today:%Y-%m-%d} ({wd}) 데일리 브리핑입니다.",
            " · ".join(f"{lb} {n}" for n, lb, _ in tiles)]
    if not (mine or lab or mgr):
        html.append('<p style="margin-top:18px">오늘은 챙길 것이 없어요.</p>')
        text.append("\n오늘은 챙길 것이 없어요.")
    for title, ps in (("나", mine), ("연구실 오늘", lab), ("매니저", mgr)):
        if ps:
            h, t = _part(title, ps)
            html.append(h)
            text.append(t)
    return subject, _wrap("데일리 브리핑", "".join(html)), "\n".join(text)


def ops_mail(person: dict, today: date | None = None, **sources) -> tuple[str, str, str] | None:
    """Only the 나 part (kept for older callers): None when the person has nothing of their own."""
    return daily_mail(person, today=today, cfg={"v": VERSION, "skip_empty": True,
                                               "parts": {"absent": False, "reservations": False,
                                                         "notices": False, "manager": False}}, **sources)


def all_mails(project, today: date | None = None, only: str | None = None, cfg: dict | None = None,
              force: bool = False, **sources) -> list[tuple[list[str], str, str, str]]:
    """[([email], subject, html, text)] for everyone who gets a mail today."""
    from ..people import is_manager

    cfg = config(cfg if cfg is not None else project.briefing())
    off = {x.strip().lower() for x in cfg.get("off") or []}
    members = project.members()
    out = []
    for person in recipients(project):
        if only and not _same(person["email"], only):
            continue
        if not only and person["email"].strip().lower() in off:
            continue
        body = daily_mail(person, today=today, cfg=cfg, manager=is_manager(members, person["name"]),
                          members=members, project=project, force=force, **sources)
        if body:
            out.append(([person["email"]], *body))
    return out
