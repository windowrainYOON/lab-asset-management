"""Order requests (주문 요청), kept in one workbook in Drive:

  주문 요청: ID | 요청일 | 요청자 | 요청자 이메일 | 품목 | 제조사 | Cat# | 수량 | 단가 | 링크 |
             카테고리 | 담당자 | 담당자 이메일 | 용도·메모 | 상태 | 담당자 메일 | 주문일 | 입고일 | 알림 |
             구분 | 알림 방식 | 담당자 확인 | 주문서

Flow: 요청 (shown on the person in charge's dashboard; mail only when 알림 방식 says so) → 주문함
→ 입고됨, or 취소. An order with no person in charge is exported as a 랩 주문서 (.docx); 주문서
holds when, and exporting moves an open 요청 to 주문함. 구분 = 개인 | 공용 (new orders default to 개인; old rows without it read as 공용).
담당자 확인 = when the person in charge first opened it (until then it is ‘새’). When 알림 is on,
the requester gets a mail when the state changes. Cart requests are recorded here too.
The person in charge comes from the item's category owner (담당자 지정), changeable.
"""
from __future__ import annotations

import html as _html
from dataclasses import dataclass, field
from datetime import date, datetime

from .records import RecordBoard, new_id

ORDER_REQ_NAME = "주문 요청.xlsx"
SHEET = "주문 요청"
HEADERS = ["ID", "요청일", "요청자", "요청자 이메일", "품목", "제조사", "Cat#", "수량", "단가", "링크", "카테고리",
           "담당자", "담당자 이메일", "용도·메모", "상태", "담당자 메일", "주문일", "입고일", "알림",
           "구분", "알림 방식", "담당자 확인", "주문서"]
KINDS = ["개인", "공용"]
VIA_DASH, VIA_MAIL = "대시보드", "대시보드+메일"
STATES = ["요청", "주문함", "입고됨", "취소"]
OPEN_STATES = ("요청", "주문함")
TRUE = ("o", "y", "yes", "true", "1", "켬", "on")


@dataclass
class OrderRequest:
    id: str = field(default_factory=new_id)
    date: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M"))
    requester: str = ""
    requester_email: str = ""
    item: str = ""
    company: str = ""
    catalog: str = ""
    qty: str = "1"
    price: str = ""
    link: str = ""
    category: str = ""
    owner: str = ""
    owner_email: str = ""
    note: str = ""
    state: str = "요청"
    mailed: str = ""
    ordered: str = ""
    received: str = ""
    notify: bool = True
    kind: str = "개인"
    via: str = VIA_DASH
    seen: str = ""       # 담당자 확인: when the person in charge first opened it
    form: str = ""       # 주문서: when it was exported as a 랩 주문서

    @classmethod
    def from_row(cls, r: dict) -> "OrderRequest":
        return cls(r.get("ID") or new_id(), r.get("요청일", ""), r.get("요청자", ""), r.get("요청자 이메일", ""),
                   r.get("품목", ""), r.get("제조사", ""), r.get("Cat#", ""), r.get("수량", ""), r.get("단가", ""),
                   r.get("링크", ""), r.get("카테고리", ""), r.get("담당자", ""), r.get("담당자 이메일", ""),
                   r.get("용도·메모", ""), r.get("상태") if r.get("상태") in STATES else "요청",
                   r.get("담당자 메일", ""), r.get("주문일", ""), r.get("입고일", ""),
                   (r.get("알림") or "켬").strip().lower() in TRUE,
                   r.get("구분") if r.get("구분") in KINDS else "공용",
                   r.get("알림 방식") or (VIA_MAIL if r.get("담당자 메일") else VIA_DASH),
                   r.get("담당자 확인", ""), r.get("주문서", ""))

    def to_row(self) -> dict:
        return {"ID": self.id, "요청일": self.date, "요청자": self.requester, "요청자 이메일": self.requester_email,
                "품목": self.item, "제조사": self.company, "Cat#": self.catalog, "수량": self.qty, "단가": self.price,
                "링크": self.link, "카테고리": self.category, "담당자": self.owner, "담당자 이메일": self.owner_email,
                "용도·메모": self.note, "상태": self.state, "담당자 메일": self.mailed, "주문일": self.ordered,
                "입고일": self.received, "알림": "켬" if self.notify else "끔", "구분": self.kind,
                "알림 방식": self.via, "담당자 확인": self.seen, "주문서": self.form}

    @property
    def is_open(self) -> bool:
        return self.state in OPEN_STATES

    @property
    def day(self) -> str:
        return (self.date or "")[:10]

    @property
    def needs_form(self) -> bool:
        """No person in charge: the order goes out as a 랩 주문서 instead."""
        return not (self.owner or self.owner_email).strip() and self.is_open

    @property
    def is_new(self) -> bool:
        """Open, has a person in charge, and they have not opened it yet."""
        return self.is_open and bool((self.owner or self.owner_email).strip()) and not self.seen

    @property
    def notice(self) -> str:
        """How the person in charge hears of it (the 알림 column of the 주문 table)."""
        if self.needs_form or (not self.owner and self.form):
            return f"주문서 내보냄 {self.form[5:10].replace('-', '/')}" if self.form else "주문서 대기"
        if not (self.owner or self.owner_email):
            return "—"
        return "대시보드 · 메일" if self.mailed else "대시보드"


class OrderRequestBoard(RecordBoard):
    SPEC = {SHEET: HEADERS}
    WIDTHS = {SHEET: [10, 17, 10, 22, 30, 14, 14, 7, 11, 24, 18, 10, 22, 30, 8, 17, 11, 11, 6, 6, 12, 17, 17]}
    NAME = ORDER_REQ_NAME
    CACHE = "order_requests.xlsx"

    def requests(self) -> list[OrderRequest]:
        return sorted((OrderRequest.from_row(r) for r in self.rows(SHEET)), key=lambda o: o.date, reverse=True)

    def get(self, rid: str) -> OrderRequest | None:
        return next((o for o in self.requests() if o.id == rid), None)

    def save(self, req: OrderRequest) -> None:
        self.upsert(SHEET, req.to_row())

    def remove(self, rid: str) -> None:
        self.delete(SHEET, rid)

    def set_state(self, rid: str, state: str) -> OrderRequest | None:
        req = self.get(rid)
        if req is None or state not in STATES:
            return None
        req.state = state
        today = date.today().isoformat()
        if state == "주문함" and not req.ordered:
            req.ordered = today
        if state == "입고됨" and not req.received:
            req.received = today
        self.save(req)
        return req

    def for_owner(self, name: str, email: str = "", open_only: bool = True) -> list[OrderRequest]:
        n, e = (name or "").strip().lower(), (email or "").strip().lower()
        out = [o for o in self.requests()
               if (n and o.owner.strip().lower() == n) or (e and o.owner_email.strip().lower() == e)]
        return [o for o in out if o.is_open] if open_only else out

    def lanes(self, me_name: str, me_email: str = "", today: date | None = None) -> dict[str, dict]:
        return lanes(self.requests(), me_name, me_email, today)

    def new_for(self, name: str, email: str = "") -> list[OrderRequest]:
        """Open orders for this person in charge that they have not opened yet."""
        return [o for o in self.for_owner(name, email) if o.is_new]

    def mark_seen(self, rid: str) -> None:
        req = self.get(rid)
        if req is not None and not req.seen:
            req.seen = datetime.now().strftime("%Y-%m-%d %H:%M")
            self.save(req)

    def mark_form(self, rids: list[str], kinds: dict[str, str] | None = None) -> list[OrderRequest]:
        """Exported as a 랩 주문서: 주문서 = now, an open 요청 becomes 주문함 (user, 2026-12-08),
        and 구분 follows the form it went on."""
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        done = []
        for rid in rids:
            req = self.get(rid)
            if req is None:
                continue
            req.form = now
            if (kinds or {}).get(rid) in KINDS:
                req.kind = kinds[rid]
            if req.state == "요청":
                req.state = "주문함"
            if req.state == "주문함" and not req.ordered:
                req.ordered = now[:10]
            self.save(req)
            done.append(req)
        return done


# ---- mails ---------------------------------------------------------------------------
def _e(t) -> str:
    return _html.escape("" if t is None else str(t))


def request_mail(reqs: list[OrderRequest]) -> tuple[str, str, str]:
    """(subject, html, text) for the person in charge: one or more requests from one requester."""
    from .services.mail_reports import _table, _text_table, _wrap
    first = reqs[0]
    who = first.owner or first.owner_email
    head = ["품목", "제조사", "Cat#", "수량", "단가", "카테고리", "링크", "용도·메모"]
    rows = [[o.item, o.company, o.catalog, o.qty, o.price, o.category, o.link, o.note] for o in reqs]
    subject = f"[Asset Manager] 주문 요청 {len(reqs)}건 · {first.requester or '요청자'}"
    intro = f"{who}님, {first.requester or '요청자'}님이 {first.day}에 아래 {len(reqs)}개 품목의 주문을 요청했습니다."
    html = _wrap("주문 요청", f"<p>{_e(intro)}</p>" + _table(head, rows)
                 + "<p>앱의 ‘주문’ 탭에서 주문함 · 입고됨으로 바꾸면 요청자에게 알림이 갑니다.</p>")
    return subject, html, intro + "\n\n" + _text_table(head, rows)


def state_mail(req: OrderRequest) -> tuple[str, str, str]:
    from .services.mail_reports import _wrap
    when = {"주문함": req.ordered, "입고됨": req.received}.get(req.state, "")
    line = f"{req.requester}님이 {req.day}에 요청한 ‘{req.item}’({req.qty})이(가) {req.state} 상태가 되었습니다" \
           + (f" ({when})." if when else ".")
    subject = f"[Asset Manager] 주문 {req.state} · {req.item}"
    return subject, _wrap(f"주문 {req.state}", f"<p>{_e(line)}</p><p>담당자: {_e(req.owner)}</p>"), line


def from_cart_lines(lines, requester: str, requester_email: str, note: str, mailed: bool = True) -> list[OrderRequest]:
    """Cart lines as order request records. mailed: the Mac mailed the owners (lines with an owner);
    otherwise nobody is mailed (2026-12-10: 주문 만들기 mails only when asked)."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    return [OrderRequest(requester=requester, requester_email=requester_email, item=ln.name, company=ln.company,
                         catalog=ln.catalog, qty=ln.request_qty or "1", category=ln.category, owner=ln.owner_name,
                         owner_email=ln.owner_email, note=note,
                         mailed=now if mailed and ln.owner_email else "",
                         kind="공용", via=VIA_MAIL if mailed and ln.owner_email else VIA_DASH)
            for ln in lines]


def from_form_lines(cart_lines, form_lines, requester: str, requester_email: str, note: str) -> list[OrderRequest]:
    """Cart lines exported as a 랩 주문서: recorded as already ordered (주문함), one per line.
    form_lines run alongside cart_lines and carry 구분 and any edits made in the export window.
    No mail to the requester: they made the form themselves."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    out = []
    for ln, fl in zip(cart_lines, form_lines):
        out.append(OrderRequest(requester=requester, requester_email=requester_email, item=fl.item or ln.name,
                                company=fl.company, catalog=fl.catalog, qty=ln.request_qty or "1",
                                category=ln.category, owner=ln.owner_name, owner_email=ln.owner_email,
                                note=fl.relevance or note, state="주문함", ordered=now[:10], notify=False,
                                kind=fl.kind if fl.kind in KINDS else "개인", via=VIA_DASH, seen=now, form=now))
    return out


# ---- 세 갈래 (진행 중 · 내 요청 · 들어온 요청) ------------------------------------------------
LANES = ("doing", "mine", "incoming")
LANE_TITLES = {"doing": "진행 중", "mine": "내 요청", "incoming": "들어온 요청"}
ARRIVED_DAYS = 7      # 입고됨 stays on the board this many days
OLD_DAYS = 3          # 들어온 요청 older than this is shown in red


def _same(a: str, b: str) -> bool:
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    return bool(a) and a == b


def _day(v: str) -> date | None:
    try:
        return date.fromisoformat((v or "").strip()[:10])
    except ValueError:
        return None


def arrived_recently(req: OrderRequest, today: date | None = None) -> bool:
    """입고됨 and the 입고일 is within ARRIVED_DAYS days (inclusive)."""
    if req.state != "입고됨":
        return False
    d = _day(req.received)
    return d is not None and 0 <= ((today or date.today()) - d).days <= ARRIVED_DAYS


def lane(req: OrderRequest, me_name: str, me_email: str = "", today: date | None = None) -> str:
    """'doing' | 'mine' | 'incoming' | '' for the person using the app.

    Only open orders (요청 · 주문함) and ones that arrived in the last 7 days count.
    I am in charge (or nobody is and I asked): 요청 with me in charge → incoming, else doing.
    I asked and someone else is in charge → mine."""
    if not (req.is_open or arrived_recently(req, today)):
        return ""
    owner_me = _same(req.owner, me_name) or _same(req.owner_email, me_email)
    no_owner = not (req.owner or req.owner_email).strip()
    asked = _same(req.requester, me_name) or _same(req.requester_email, me_email)
    if owner_me or (no_owner and asked):
        return "incoming" if (req.state == "요청" and owner_me) else "doing"
    if asked:
        return "mine"
    return ""


def started(req: OrderRequest) -> date | None:
    """When the order entered its current stage: 주문일 for 주문함, 입고일 for 입고됨, else 요청일."""
    if req.state == "주문함" and _day(req.ordered):
        return _day(req.ordered)
    if req.state == "입고됨" and _day(req.received):
        return _day(req.received)
    return _day(req.date)


def days_open(req: OrderRequest, today: date | None = None) -> int:
    """Days since 요청일 (주문함: since 주문일): 0 on the day itself."""
    d = _day(req.ordered) if req.state == "주문함" and _day(req.ordered) else _day(req.date)
    return max(0, ((today or date.today()) - d).days) if d else 0


def days_label(n: int) -> str:
    return "오늘" if n <= 0 else f"{n}일째"


def is_fresh(req: OrderRequest, today: date | None = None) -> bool:
    """Entered its current stage within a day (a ring around its dot)."""
    d = started(req)
    return d is not None and ((today or date.today()) - d).days <= 1


def lanes(reqs: list[OrderRequest], me_name: str, me_email: str = "",
          today: date | None = None) -> dict[str, dict]:
    """{lane: {"open": [open orders, oldest first], "arrived": n, "arrived_list": [...], "old": n}}.
    입고됨 (last 7 days) are counted only; 'old' = 들어온 요청 older than OLD_DAYS days."""
    today = today or date.today()
    out = {k: {"open": [], "arrived": 0, "arrived_list": [], "old": 0} for k in LANES}
    for r in reqs:
        k = lane(r, me_name, me_email, today)
        if not k:
            continue
        if r.state == "입고됨":
            out[k]["arrived"] += 1
            out[k]["arrived_list"].append(r)
        else:
            out[k]["open"].append(r)
    for k in LANES:
        out[k]["open"].sort(key=lambda r: (r.date or ""))
        out[k]["old"] = sum(1 for r in out[k]["open"] if days_open(r, today) > OLD_DAYS)
    return out
