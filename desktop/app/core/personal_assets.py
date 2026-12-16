"""자산 관리 (Personal Asset and Common Asset): every item in one place, grouped four ways.

UI-free: the page (app/ui/assets_view.py) only draws what this returns.

- 종류별 (kind): one box per 분류 value ("분류 없음" for blanks)
- 위치별 (loc): one box per 위치 value ("위치 없음" for blanks)
- 재고 상태 (stock): 소진 (≤0) · 부족 (≤ threshold, 1 by default) · 충분 · 미확인 (no quantity)
- 마지막 주문 (last): no boxes, one table, newest order first (no date last)

Each Personal Asset file belongs to one person: the orderer the file was made for
(meta ``orderer:<cid>``) or the name in front of "개인 품목" in the file name.
Changing 분류 / 위치 / 수량 writes the owner's file through the project, like the list page.

Common Asset (2026-12-04): the inventory files only (재고 관리 kind, not the Oligos order list),
or the names in the settings key ``assets_common_files``. Their "owner" is the file, and 종류 is
the sheet (``<file> › <sheet>``, just the file name when it has one sheet); no 분류 column is
written there. ``add_asset`` puts a new row at the bottom of a file's sheet (or adds to the
quantity of the same item, found by Cat# then name).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .orders import last_date_field
from .services.inventory import parse_quantity, stock_info

VIEWS = [("kind", "종류별"), ("loc", "위치별"), ("stock", "재고 상태"), ("last", "마지막 주문")]
STATES = ["out", "low", "ok", "unknown"]
STATE_LABELS = {"out": "소진", "low": "부족", "ok": "충분", "unknown": "미확인"}
STATE_COLORS = {"out": "red", "low": "orange", "ok": "green", "unknown": "gray"}
NO_KIND = "분류 없음"
NO_LOC = "위치 없음"
OLD_DAYS = 183  # "6개월 넘게 주문 없음"
TOP_N = 3       # items listed in a box

CLASS_NAMES = ("분류", "category", "class", "type", "종류")
LOC_NAMES = ("위치", "location", "보관 위치", "보관위치")
BOUGHT_NAMES = ("구입일", "구매일", "purchase date", "purchased")
COMPANY_NAMES = ("company", "company (제조사)", "제조사", "회사", "manufacturer", "vendor")
NOTE_NAMES = ("비고", "remarks", "remark", "note", "notes", "메모")
COMMON_FILES_KEY = "assets_common_files"  # settings: names of the common files to include
SKIP_PREFIXES = ("oligo",)                # order lists, not stock
SCOPES = ("personal", "common")
_OWNER_RE = re.compile(r"^\s*(.+?)\s*개인\s*(품목|자산)")


@dataclass
class AssetRow:
    item_id: int
    category_id: int
    owner: str
    name: str
    kind: str = ""        # 분류
    location: str = ""    # 위치
    detail: str = ""      # 세부 위치 (places.py: one per place when there are several)
    quantity: str = ""    # as written in the file
    state: str = "unknown"
    last: str = ""        # yyyy-mm-dd (last order, else purchase date)

    def key(self, view: str) -> str:
        if view == "kind":
            return self.kind or NO_KIND
        if view == "loc":
            return self.location or NO_LOC
        if view == "stock":
            return STATE_LABELS[self.state]
        return ""


@dataclass
class Group:
    key: str
    rows: list[AssetRow] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        c = {s: 0 for s in STATES}
        for r in self.rows:
            c[r.state] += 1
        return c

    def old(self, today: date | None = None) -> int:
        return sum(1 for r in self.rows if is_old(r, today))

    def top(self, n: int = TOP_N) -> list[AssetRow]:
        return sorted(self.rows, key=urgency)[:n]


# ---- reading -----------------------------------------------------------------------------
def categories(project, scope: str = "personal") -> list:
    """The files a 자산 관리 page reads: every Personal Asset file; for Common Asset the
    재고 관리 files (or the ones named in settings)."""
    if scope != "common":
        from . import column_map
        return [c for c in project.categories("personal") if column_map.included(project, c.id) is not False]
    cats = project.categories("common")
    try:
        from . import settings as _settings
        names = _settings.load_settings().get(COMMON_FILES_KEY)
    except Exception:  # noqa: BLE001
        names = None
    if names:
        return [c for c in cats if c.name in names]
    from . import column_map
    out = []
    for c in cats:
        picked = column_map.included(project, c.id)  # 파일 열 맞추기: the person's choice wins
        if picked is not None:
            if picked:
                out.append(c)
            continue
        if c.kind == "managed" and not c.name.strip().lower().startswith(SKIP_PREFIXES) and is_stock(project, c.id):
            out.append(c)
    return out


def is_stock(project, category_id: int) -> bool:
    """Not matched yet: a stock list has two or more of 이름 · 위치 · 수량 (재고 유무 counts as
    수량) — Mouse 관리, siRNA lists, 기기 조사 and freezer maps are not (Q1, 2026-12-10)."""
    from . import column_map
    return column_map.default_include(project, category_id)


def owner_of(project, category) -> str:
    if category.scope == "common":
        return category.name
    who = (project.get_meta(f"orderer:{category.id}") or "").strip()
    if who:
        return who
    m = _OWNER_RE.match(category.name)
    return m.group(1) if m else category.name


def owners(project, scope: str = "personal") -> list[str]:
    seen: list[str] = []
    for cat in categories(project, scope):
        o = owner_of(project, cat)
        if o not in seen:
            seen.append(o)
    return seen


def _named(fields, names) -> object | None:
    return next((f for f in fields if not f.virtual and f.name.strip().lower() in names), None)


def _like(fields, words) -> object | None:
    """The first real column whose header is one of `words`, else one that holds one of them."""
    exact = _named(fields, words)
    if exact is not None:
        return exact
    return next((f for f in fields if not f.virtual and any(w in f.name.strip().lower() for w in words)), None)


def sheet_kind(category, subgroup: str, sheets: int) -> str:
    """종류 of a common item: the sheet, with its file in front when the file has several."""
    sub = (subgroup or "").strip()
    return f"{category.name} › {sub}" if sheets > 1 and sub else category.name


def class_field(project, category_id: int):
    return _named(project.fields(category_id), CLASS_NAMES)


SECONDARY_LOC = ("bac", "세부", "detail")  # 'Location (bacteria stock)', 세부 위치: never the 위치 column


ID_HEADER = ("no.", "no)", "번호", "number", "stock no", "id")  # 'Location (Lab stock No.)': a code, not a place
_ID_VALUE = re.compile(r"^\s*(no\.?\s*|#\s*)?\d+(\.0)?\s*$", re.I)
_SAMPLE = 200


def id_header(name: str) -> bool:
    h = (name or "").strip().lower()
    return any(w in h for w in ID_HEADER)


def place_like(values) -> bool:
    """False when most filled cells are stock numbers ('No.757', '757', '#12'), not places."""
    vals = [str(v).strip() for v in values if v is not None and str(v).strip()]
    if not vals:
        return True
    ids = sum(1 for v in vals if _ID_VALUE.match(v))
    return ids * 2 < len(vals)


def location_field(project, category_id: int, check: bool = True):
    """The 위치 column: the one the person set in 파일 열 맞추기, else the guessed role, else a
    header like 위치/location. A guess is dropped when its header names a number (Lab stock
    No.) or its cells are mostly numbers, so a stock code never shows up as a place."""
    from . import column_map
    chosen = column_map.confirmed(project, category_id, "location")
    if chosen is not None:
        return chosen or None
    f = project.field_by_role(category_id, "location")
    if f is None:
        fields = [x for x in project.fields(category_id)
                  if not any(w in x.name.lower() for w in SECONDARY_LOC) and not id_header(x.name)]
        f = _like(fields, LOC_NAMES)
    if f is None or not check:
        return f
    if id_header(f.name):
        return None
    vals = [it.get(f.id) for it in project.items(category_id)[:_SAMPLE]]
    return f if place_like(vals) else None


def norm_date(text: str) -> str:
    """'2026.11.3' / '2026-11-03 00:00:00' / '26.11.03' -> '2026-11-03' ('' when not a date)."""
    m = re.search(r"(\d{2,4})[.\-/ 년]+\s*(\d{1,2})[.\-/ 월]+\s*(\d{1,2})", text or "")
    if not m:
        return ""
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if y < 100:
        y += 2000
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return ""


def _state(project, cat, item, qty_f, cache) -> str:
    if qty_f is not None:
        q, _unit = parse_quantity(item.get(qty_f.id))
        if q is not None and not (item.status and item.status != "unknown"):
            threshold = item.threshold if item.threshold is not None else cat.threshold
            return "out" if q <= 0 else "low" if q <= threshold else "ok"
    s = stock_info(project, cat, item, cache).state
    return {"soon": "low"}.get(s, s)


def collect(project, owner: str | None = None, scope: str = "personal") -> list[AssetRow]:
    """Every item of the scope's files (only `owner`'s — a person, or a common file — when given)."""
    rows: list[AssetRow] = []
    cache: dict = {}
    for cat in categories(project, scope):
        who = owner_of(project, cat)
        if owner and who != owner:
            continue
        fields = project.fields(cat.id)
        name_f = project.field_by_role(cat.id, "name")
        qty_f = project.field_by_role(cat.id, "quantity")
        cls_f = class_field(project, cat.id)
        loc_f = location_field(project, cat.id)
        from .places import detail_field
        det_f = detail_field(project, cat.id)
        from . import column_map
        picked = column_map.confirmed(project, cat.id, "date")
        last_f = (picked or None) if picked is not None else last_date_field(project, cat.id)
        bought_f = _named(fields, BOUGHT_NAMES)
        n_sheets = len(project.subgroups(cat.id))
        sheets = cls_f is None and n_sheets > 1  # no 분류 column: sheets are kinds
        common = cat.scope == "common"
        for item in project.items(cat.id):
            name = (item.get(name_f.id) if name_f else "") or project.item_title(item.id)
            last = norm_date(item.get(last_f.id)) if last_f else ""
            if not last and bought_f is not None:
                last = norm_date(item.get(bought_f.id))
            rows.append(AssetRow(
                item_id=item.id, category_id=cat.id, owner=who, name=name.strip(),
                kind=(sheet_kind(cat, item.subgroup, n_sheets) if common else
                      item.get(cls_f.id).strip() if cls_f else (item.subgroup.strip() if sheets else "")),
                location=(item.get(loc_f.id) if loc_f else "").strip(),
                detail=(item.get(det_f.id) if det_f else "").strip(),
                quantity=(item.get(qty_f.id) if qty_f else "").strip(),
                state=_state(project, cat, item, qty_f, cache),
                last=last,
            ))
    return rows


# ---- grouping ----------------------------------------------------------------------------
def days_since(row: AssetRow, today: date | None = None) -> int | None:
    if not row.last:
        return None
    return ((today or date.today()) - date.fromisoformat(row.last)).days


def is_old(row: AssetRow, today: date | None = None) -> bool:
    n = days_since(row, today)
    return n is not None and n > OLD_DAYS


def urgency(row: AssetRow):
    """소진, 부족, 미확인, 충분; then the longest since ordered (no date first), then name."""
    rank = {"out": 0, "low": 1, "unknown": 2, "ok": 3}[row.state]
    return (rank, row.last or "0000", row.name.lower())


def _fold(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def place_groups(rows: list[AssetRow], order: list[str]) -> list[Group]:
    """위치별 with the lab's 보관 위치 list: one box per name in list order (an item kept in two
    places is in both), then text not on the list yet, then 위치 미등록."""
    from .places import NO_PLACE, keys
    boxes: dict[str, Group] = {n: Group(n) for n in order}
    other: dict[str, Group] = {}
    blank = Group(NO_PLACE)
    for r in rows:
        for k in keys(r.location, order):
            if k == NO_PLACE:
                blank.rows.append(r)
            elif k in boxes:
                boxes[k].rows.append(r)
            else:
                other.setdefault(_fold(k), Group(k)).rows.append(r)
    rest = sorted(other.values(), key=lambda g: (-len(g.rows), g.key))
    return [g for g in boxes.values() if g.rows] + rest + ([blank] if blank.rows else [])


def groups(rows: list[AssetRow], view: str, order: list[str] | None = None) -> list[Group]:
    """Boxes for 종류별 / 위치별 / 재고 현황. 위치 values that differ only in case or spaces
    share a box (named as first written). With `order` (the 보관 위치 list) 위치별 follows it."""
    if view == "last":
        return []
    if view == "loc" and order is not None:
        return place_groups(rows, order)
    out: dict[str, Group] = {}
    for r in rows:
        k = r.key(view)
        fk = _fold(k) if view == "loc" else k
        out.setdefault(fk, Group(k)).rows.append(r)
    gs = list(out.values())
    if view == "stock":
        order = [STATE_LABELS[s] for s in STATES]
        gs.sort(key=lambda g: order.index(g.key))
    else:
        blank = NO_KIND if view == "kind" else NO_LOC

        def bad(g: Group) -> int:
            c = g.counts
            return c["out"] + c["low"]
        gs.sort(key=lambda g: (g.key == blank, -bad(g), -len(g.rows), g.key))
    return gs


def by_last_order(rows: list[AssetRow]) -> list[AssetRow]:
    """마지막 주문: newest first, items without a date at the end (by name)."""
    dated = sorted((r for r in rows if r.last), key=lambda r: r.name.lower())
    dated.sort(key=lambda r: r.last, reverse=True)  # stable: names stay A→Z within a day
    return dated + sorted((r for r in rows if not r.last), key=lambda r: r.name.lower())


def in_group(rows: list[AssetRow], view: str, key: str, order: list[str] | None = None) -> list[AssetRow]:
    if view == "loc" and order is not None:
        from .places import keys
        return sorted((r for r in rows if _fold(key) in {_fold(k) for k in keys(r.location, order)}), key=urgency)
    fk = _fold(key) if view == "loc" else key
    return sorted((r for r in rows if (_fold(r.key(view)) if view == "loc" else r.key(view)) == fk), key=urgency)


def cross(rows: list[AssetRow], kinds=None, places_=None, states=None,
          order: list[str] | None = None) -> list[AssetRow]:
    """Items of any of `kinds` (종류) kept in any of `places_` (위치 keys) in any of `states`
    (None = any): what a 재고 상태 heat cell opens."""
    from .places import keys
    want_k = set(kinds) if kinds else None
    want_p = {_fold(k) for k in places_} if places_ else None
    out = []
    for r in rows:
        if want_k is not None and (r.kind or NO_KIND) not in want_k:
            continue
        if want_p is not None:
            ks = keys(r.location, order) if order is not None else [r.location or NO_LOC]
            if not want_p & {_fold(k) for k in ks}:
                continue
        if states and r.state not in states:
            continue
        out.append(r)
    return sorted(out, key=urgency)


def values(rows: list[AssetRow], what: str) -> list[str]:
    """Existing 분류 or 위치 values, for the inspector's suggestions."""
    seen: dict[str, str] = {}
    for r in rows:
        v = r.kind if what == "kind" else r.location
        if v and _fold(v) not in seen:
            seen[_fold(v)] = v
    return sorted(seen.values())


# ---- who may edit -----------------------------------------------------------------------
def can_edit(owner: str, user: str | None, manager: bool) -> bool:
    """The owner and managers edit; others only read. A shared Mac (no user) edits all."""
    if manager or not user:
        return True
    return user == owner


# ---- writing ----------------------------------------------------------------------------
def set_values(project, item_ids: list[int], what: str, value: str) -> int:
    """Write 분류 ('kind'), 위치 ('loc') or 수량 ('qty') to each item's own file. A file without
    the column gets one ("분류" / "위치"). Returns how many items changed."""
    value = (value or "").strip()
    changed = 0
    fields: dict[int, object] = {}
    for iid in item_ids:
        item = project.item(iid)
        if item is None:
            continue
        cid = item.category_id
        if cid not in fields:
            if what == "kind":
                f = class_field(project, cid)
                if f is None:  # the sheet names were the kinds until now: keep them in the column
                    sheets = len(project.subgroups(cid)) > 1
                    f = project.add_field(cid, "분류")
                    if sheets:
                        for other in project.items(cid):
                            if other.subgroup.strip() and other.id not in item_ids:
                                project.set_value(other.id, f.id, other.subgroup.strip())
            elif what == "loc":
                f = location_field(project, cid) or project.add_field(cid, "위치", role="location")
            else:
                f = project.field_by_role(cid, "quantity") or project.add_field(cid, "수량", "number", "quantity")
            fields[cid] = f
        f = fields[cid]
        if (item.get(f.id) or "").strip() == value:
            continue
        project.set_value(iid, f.id, value)
        changed += 1
    return changed


def missing_columns(project, item_ids: list[int], what: str) -> list[str]:
    """Names of the files that would get a new 분류/위치 column (asked once before writing)."""
    out: list[str] = []
    for cid in {project.item(i).category_id for i in item_ids if project.item(i)}:
        has = class_field(project, cid) if what == "kind" else location_field(project, cid)
        if has is None:
            out.append(project.category(cid).name)
    return sorted(out)


# ---- adding (＋ 자산 추가) ------------------------------------------------------------------
@dataclass
class NewAsset:
    name: str
    company: str = ""
    catalog: str = ""
    kind: str = ""        # personal: 분류
    location: str = ""
    detail: str = ""      # 세부 위치
    quantity: str = ""
    day: str = ""         # yyyy-mm-dd: 구입일 / Purchased / 마지막 주문일
    note: str = ""
    state: str = ""       # a file without a quantity column: STOCK_STATES key ('' = leave)
    extra: dict = field(default_factory=dict)  # field id -> text (the file's other columns)


def _key(text: str) -> str:
    return re.sub(r"[\s\-_./#]", "", (text or "").lower())


def has_quantity(project, category_id: int) -> bool:
    return project.field_by_role(category_id, "quantity") is not None


def company_field(project, category_id: int):
    return _like(project.fields(category_id), COMPANY_NAMES)


def date_field(project, category_id: int):
    """Where a new item's day goes: the 날짜 column set in 파일 열 맞추기, else 구입일 / Purchased
    (date) / 마지막 주문일, the first there is."""
    from . import column_map
    chosen = column_map.confirmed(project, category_id, "date")
    if chosen is not None:
        return chosen or None
    fields = project.fields(category_id)
    return (_named(fields, BOUGHT_NAMES + ("purchased date", "purchased", "구입 날짜"))
            or next((f for f in fields if not f.virtual and f.ftype == "date"), None)
            or last_date_field(project, category_id))


def mapped_fields(project, category_id: int) -> set[int]:
    """Columns the add sheet fills from its own rows (the rest are shown as the file's own)."""
    out = set()
    for f in (project.field_by_role(category_id, "name"), project.field_by_role(category_id, "catalog"),
              project.field_by_role(category_id, "quantity"), company_field(project, category_id),
              location_field(project, category_id), class_field(project, category_id),
              date_field(project, category_id),
              _like(project.fields(category_id), NOTE_NAMES) if _scope(project, category_id) == "personal" else None):
        if f is not None:
            out.add(f.id)
    from .places import detail_field
    det = detail_field(project, category_id)
    if det is not None:
        out.add(det.id)
    return out


def _scope(project, category_id: int) -> str:
    cat = project.category(category_id)
    return cat.scope if cat else ""


def duplicate(project, category_id: int, name: str, catalog: str = ""):
    """The item in this file that is the same thing: same Cat# when one is given, else same name."""
    cat_f = project.field_by_role(category_id, "catalog")
    name_f = project.field_by_role(category_id, "name")
    ck, nk = _key(catalog), _key(name)
    if ck and cat_f is not None:
        for it in project.items(category_id):
            if _key(it.get(cat_f.id)) == ck:
                return it
    if nk:
        for it in project.items(category_id):
            n = it.get(name_f.id) if name_f else project.item_title(it.id)
            if _key(n) == nk:
                return it
    return None


def _number(text: str) -> float | None:
    q, _unit = parse_quantity(text)
    return q


def add_quantity(project, item_id: int, amount: str) -> str:
    """Same item added again: its quantity goes up by `amount` (1 when blank). A file without a
    quantity column marks the item 충분 instead. Returns what the row shows now."""
    item = project.item(item_id)
    qf = project.field_by_role(item.category_id, "quantity")
    add = _number(amount)
    add = 1 if add is None else add
    if qf is None:
        project.update_item(item_id, status="ok")
        return "충분"
    old = item.get(qf.id) or ""
    have = _number(old)
    total = (have or 0) + add
    text = str(int(total)) if float(total).is_integer() else f"{total:g}"
    unit = re.sub(r"^\s*[\d.,]+\s*", "", old).strip() if have is not None else ""
    new = f"{text} {unit}".strip() if unit else text
    project.set_value(item_id, qf.id, new)
    if item.status and item.status != "unknown":
        project.update_item(item_id, status="")  # the count speaks again
    return new


def add_asset(project, category_id: int, subgroup: str, a: NewAsset) -> int:
    """A new row at the bottom of the file's sheet; the folder model writes it to the file."""
    name_f = project.field_by_role(category_id, "name")
    if name_f is None:
        name_f = next((f for f in project.fields(category_id) if not f.virtual), None) \
            or project.add_field(category_id, "Name", role="name")
    values: dict[int, str] = {name_f.id: a.name.strip()}
    for f, v in ((project.field_by_role(category_id, "catalog"), a.catalog),
                 (company_field(project, category_id), a.company),
                 (date_field(project, category_id), a.day),
                 (_like(project.fields(category_id), NOTE_NAMES), a.note)):
        if f is not None and (v or "").strip() and f.id not in values:
            values[f.id] = v.strip()
    for fid, v in (a.extra or {}).items():
        if (v or "").strip() and int(fid) not in values:
            values[int(fid)] = v.strip()
    cat = project.category(category_id)
    if a.catalog.strip() and project.field_by_role(category_id, "catalog") is None and cat.scope == "personal":
        values[project.add_field(category_id, "Cat#", role="catalog").id] = a.catalog.strip()
    iid = project.add_item(category_id, values, subgroup=subgroup or "")
    if a.location.strip() or a.detail.strip():
        from . import places
        order = places.names(project, places.scope_of(project, category_id))
        chosen = places.split(a.location, order)
        if chosen is None:  # not from the list (older callers): written as it is
            set_values(project, [iid], "loc", a.location)
            if a.detail.strip():
                places.set_detail(project, [iid], a.detail)
        else:
            places.set_places(project, [iid], chosen, detail=a.detail)
    if a.kind.strip() and cat.scope == "personal":
        set_values(project, [iid], "kind", a.kind)
    if a.quantity.strip() and (has_quantity(project, category_id) or cat.scope == "personal"):
        set_values(project, [iid], "qty", a.quantity)
    elif a.state and not has_quantity(project, category_id):
        project.update_item(iid, status=a.state)
    return iid


def person_file(project, person: str):
    """The Personal Asset file of `person`, or None."""
    return next((c for c in project.categories("personal") if owner_of(project, c) == person), None)


def make_person_file(project, person: str):
    """A new ‘<이름> 개인 품목’ file with the same columns as the ones made from the order sheet."""
    from .order_items import HEADERS
    cat = project.add_category("personal", f"{person} 개인 품목")
    roles = {"Name (제품명)": "name", "Cat#": "catalog", "Location (위치)": "location"}
    for h in HEADERS:
        project.add_field(cat.id, h, "date" if h == "마지막 주문일" else "text", roles.get(h, ""))
    project.set_meta(f"orderer:{cat.id}", person)
    return cat
