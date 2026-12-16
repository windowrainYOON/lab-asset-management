"""주문 이력: the order ledgers (Order History folder, read only) and the app's own finished
orders (주문 요청 rows that were ordered), as one list per kind (공용 / 개인).

Also the new-order helpers built on the same data: suggestions for the 품목 field (past
orders first, then stock items) and the last order date of an item (랩 주문서's
‘Date of last order’).
"""
from __future__ import annotations

from dataclasses import dataclass

from .orders import Order, OrderIndex, is_personal_source, norm_date, norm_key

LEDGER, APP = "장부", "앱"
DONE_STATES = ("주문함", "입고됨")


@dataclass
class HistoryRow:
    date: str          # YYYY-MM-DD
    product: str
    company: str
    catalog: str
    qty: str           # as written, e.g. "2 ea"
    price: str
    orderer: str
    kind: str          # 공용 | 개인
    sheet: str = ""    # ledger sheet (개인, Th-17, …) or "주문 요청"
    source: str = LEDGER
    ref: str = ""      # order request id for app rows
    category: str = ""
    link: str = ""

    @property
    def key(self) -> str:
        return norm_key(self.catalog) or "name:" + norm_key(self.product)


def _qty(o: Order) -> str:
    t = (o.qty_text or "").strip()
    if o.unit and o.unit not in t:
        t = f"{t} {o.unit}".strip()
    return t


def from_ledger(index: OrderIndex | None) -> list[HistoryRow]:
    out = []
    for o in (index.all() if index is not None else []):
        out.append(HistoryRow(o.date, o.product, o.company, o.catalog, _qty(o), o.price, o.orderer,
                              "개인" if is_personal_source(o.source) else "공용", o.sheet, LEDGER))
    return out


def from_requests(board) -> list[HistoryRow]:
    out = []
    for r in (board.requests() if board is not None else []):
        if r.state not in DONE_STATES:
            continue
        day = norm_date(r.ordered) or norm_date(r.received) or r.day
        out.append(HistoryRow(day, r.item, r.company, r.catalog, r.qty, r.price, r.requester, r.kind,
                              "주문 요청", APP, r.id, r.category, r.link))
    return out


def history(index: OrderIndex | None, board, kind: str) -> list[HistoryRow]:
    """Every order of one kind, newest first."""
    rows = [h for h in from_ledger(index) + from_requests(board) if h.kind == kind]
    rows.sort(key=lambda h: (h.date, h.product), reverse=True)
    return rows


def same_item(rows: list[HistoryRow], row: HistoryRow) -> list[HistoryRow]:
    """The orders of the same item (by Cat#, or by name when there is none), newest first."""
    k = row.key
    return sorted((h for h in rows if h.key == k), key=lambda h: h.date, reverse=True)


def in_period(day: str, period: str, today) -> bool:
    if period == "all" or not day:
        return period == "all"
    from datetime import date, timedelta
    try:
        d = date.fromisoformat(day)
    except ValueError:
        return False
    if period == "3m":
        return d >= today - timedelta(days=92)
    if period == "year":
        return d.year == today.year
    return True


# ---- new order: suggestions ------------------------------------------------------------
@dataclass
class Suggestion:
    name: str
    company: str = ""
    catalog: str = ""
    qty: str = ""
    price: str = ""
    link: str = ""
    category: str = ""
    kind: str = ""
    last_date: str = ""
    orderer: str = ""
    count: int = 0
    source: str = "order"   # order | stock
    item_id: int | None = None
    stock: str = ""         # stock items: current quantity / place


def _bare_qty(text: str) -> str:
    import re
    m = re.match(r"\s*(\d+(?:\.\d+)?)", text or "")
    return m.group(1) if m else (text or "").strip()


def suggestions(text: str, index: OrderIndex | None = None, board=None, project=None,
                limit: int = 6, stock_limit: int = 3) -> list[Suggestion]:
    """Past orders whose name, Cat# or company holds what was typed (one per item, the latest),
    then matching stock items. Needs at least two characters."""
    q = norm_key(text)
    if len(q) < 2:
        return []
    rows = from_ledger(index) + from_requests(board)
    if board is not None:  # still-open app orders are good suggestions too
        for r in board.requests():
            if r.state not in DONE_STATES and r.state != "취소":
                rows.append(HistoryRow(r.day, r.item, r.company, r.catalog, r.qty, r.price, r.requester,
                                       r.kind, "주문 요청", APP, r.id, r.category, r.link))
    groups: dict[str, list[HistoryRow]] = {}
    for h in rows:
        if q in norm_key(h.product) or q in norm_key(h.catalog) or q in norm_key(h.company):
            groups.setdefault(h.key, []).append(h)
    out = []
    for lst in groups.values():
        lst.sort(key=lambda h: h.date, reverse=True)
        last = lst[0]
        # fill gaps from older orders of the same item (the ledger has no link/category)
        def first(attr):
            return next((getattr(h, attr) for h in lst if getattr(h, attr)), "")
        out.append(Suggestion(last.product, last.company or first("company"), last.catalog or first("catalog"),
                              _bare_qty(last.qty), last.price or first("price"), first("link"), first("category"),
                              last.kind, last.date, last.orderer, len(lst)))

    def rank(s: Suggestion):
        starts = norm_key(s.name).startswith(q) or norm_key(s.catalog).startswith(q)
        return (0 if starts else 1, "".join(chr(0x10FFFF - ord(c)) for c in s.last_date))
    out.sort(key=rank)
    out = out[:limit]
    if project is not None and stock_limit:
        out += _stock(project, text, {norm_key(s.catalog) for s in out if s.catalog}, stock_limit)
    return out


def _stock(project, text: str, have: set[str], limit: int) -> list[Suggestion]:
    from .services.mail_reports import item_line
    from .services.search import search
    out = []
    try:
        hits = search(project, text)
    except Exception:  # noqa: BLE001  a bad query (e.g. a lone ':') just gives no stock rows
        return []
    for h in hits:
        ln = item_line(project, h.category, h.item)
        if ln.catalog and norm_key(ln.catalog) in have:
            continue
        place = " · ".join(x for x in (ln.location,) if x)
        out.append(Suggestion(ln.name, ln.company, ln.catalog, "1", category=ln.category,
                              kind="개인" if h.category.scope == "personal" else "공용",
                              last_date=norm_date(ln.last_order), source="stock", item_id=h.item.id,
                              stock=" · ".join(x for x in (f"재고 {ln.quantity}" if ln.quantity else "", place) if x)))
        if len(out) >= limit:
            break
    return out


def last_order_date(catalog: str, name: str, index: OrderIndex | None = None, board=None,
                    before: str = "") -> str:
    """The newest order date of this item (by Cat#, else by name); '' when never ordered.
    before: ignore orders on or after this day (the order being written itself)."""
    key = norm_key(catalog) or "name:" + norm_key(name)
    if key == "name:":
        return ""
    days = [h.date for h in from_ledger(index) + from_requests(board)
            if h.key == key and h.date and (not before or h.date < before)]
    return max(days) if days else ""
