"""보관 위치: the lab's fixed list of storage places (2026-12-08).

The lab head keeps one ordered list per scope (공용 자산 / 개인 자산) in the shared settings
(``locations``); everyone else can only pick from it. An item's 위치 cell holds the names it
is kept in, joined with " + " in list order ("-80℃ + 4℃"); an empty cell is 위치 미등록.
What used to be written next to the temperature ("2A-2, 2A-20", "김로운 자리") goes to the
file's 세부 위치 column, added right after the 위치 column the first time a standard
location is written there. The place is the 상위 위치 (what dashboards group by); 세부 위치
is the 하위 위치, shown when an item is looked at. An item can be in several places (a stock
in -80℃ and the one in use in 4℃), each with its own 세부 위치: "-80℃: 1A-3; 4℃: 김누리 개인 자리".

classify_location() reads the free text written so far and guesses the standard names by
temperature only (buildings and rooms are ignored); plan() / apply_plan() are the one-time
위치 정리 that the lab head checks in a preview sheet before anything is written.

UI-free: app/ui/places_ui.py draws the settings pane, the picker and the preview.
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from . import people
from . import personal_assets as PA

NO_PLACE = "위치 미등록"
SEP = " + "
DETAIL = "세부 위치"
KEY = "locations"                    # shared setting: {"common": [...], "personal": [...]}
MIGRATED_KEY = "locations_migrated"  # shared setting: the head applied 위치 정리
SCOPES = ("common", "personal")
SCOPE_LABELS = {"common": "공용 자산", "personal": "개인 자산"}
DEFAULTS = {
    "common": ["-80℃", "-20℃", "4℃", "RT", "P3 -20℃", "P3 4℃", "Liquid N2", "P3 Liquid N2"],
    "personal": ["-80℃", "-20℃", "4℃", "RT", "P3 -20℃", "P3 4℃", "Liquid N2"],
}


# ---- the lists -----------------------------------------------------------------------------
def lists(project) -> dict[str, list[str]]:
    """Both lists, the defaults for a scope nobody has set yet."""
    raw = project.setting(KEY) if project is not None else None
    out: dict[str, list[str]] = {}
    for scope in SCOPES:
        got = raw.get(scope) if isinstance(raw, dict) else None
        clean: list[str] = []
        if isinstance(got, list):
            for n in got:
                n = str(n).strip()
                if n and n != NO_PLACE and n not in clean:
                    clean.append(n)
        out[scope] = clean if isinstance(got, list) else list(DEFAULTS[scope])
    return out


def names(project, scope: str) -> list[str]:
    return lists(project)[scope if scope in SCOPES else "personal"]


def save_lists(project, data: dict[str, list[str]]) -> None:
    project.set_setting(KEY, {s: list(data.get(s, DEFAULTS[s])) for s in SCOPES})


def set_names(project, scope: str, new: list[str]) -> None:
    data = lists(project)
    data[scope] = list(new)
    save_lists(project, data)


def is_head(project, user: str | None = None) -> bool:
    """Only the lab head (a manager) edits the lists (2026-12-10: a shared Mac or an unknown user
    no longer counts as the head). A lab with no manager set yet: anyone."""
    members = project.members() if project is not None else []
    if not members or not any(m.get("manager") for m in members):
        return True
    u = people.current_user() if user is None else user
    if not u or u == people.SHARED_USER or people.member(members, u) is None:
        return False
    return people.is_manager(members, u)


def check_name(project, scope: str, name: str, old: str | None = None) -> str:
    """'' when `name` may be added (or `old` renamed to it), else why not."""
    n = (name or "").strip()
    if not n:
        return "이름을 적어 주세요."
    if n == NO_PLACE:
        return f"‘{NO_PLACE}’은 이름으로 쓸 수 없어요."
    if "+" in n:
        return "‘+’는 여러 위치를 잇는 데 쓰여서 이름에 넣을 수 없어요."
    if n != old and n in names(project, scope):
        return "같은 이름의 위치가 이미 있어요."
    return ""


# ---- one cell ----------------------------------------------------------------------------
def split(text: str, order: list[str]) -> list[str] | None:
    """The names of a standard cell in list order; [] for a blank cell; None when the cell
    holds something else (free text written before the list existed)."""
    t = (text or "").strip()
    if not t:
        return []
    parts = [p.strip() for p in t.split("+")]
    if all(p in order for p in parts):
        return sorted(set(parts), key=order.index)
    return None


def join(chosen: list[str], order: list[str]) -> str:
    seen = [n for n in dict.fromkeys(chosen) if n and n != NO_PLACE]
    rank = {n: i for i, n in enumerate(order)}
    return SEP.join(sorted(seen, key=lambda n: (rank.get(n, len(order)), seen.index(n))))


def label(text: str, order: list[str]) -> str:
    """What a picker shows for a cell."""
    parts = split(text, order)
    if parts is None:
        return text.strip()
    return SEP.join(parts) if parts else NO_PLACE


def keys(location: str, order: list[str]) -> list[str]:
    """The 위치별 boxes an item goes in: each standard name, the raw text when it is not
    standard yet, 위치 미등록 when blank."""
    parts = split(location, order)
    if parts is None:
        return [location.strip()]
    return parts or [NO_PLACE]


# ---- reading free text (위치 정리) ----------------------------------------------------------
_DEG = r"(?:\s*(?:[°˚º]\s*[Cc]?|℃|['’′]\s*[Cc]))"
_MINUS = "[-−–]"
_PATTERNS = (
    ("-80", re.compile(rf"(?<![A-Za-z0-9]){_MINUS}\s?80(?!\d){_DEG}?")),
    ("-20", re.compile(rf"(?<![A-Za-z0-9]){_MINUS}\s?20(?!\d){_DEG}?")),
    ("4", re.compile(rf"(?<![-−–\d.,A-Za-z])4{_DEG}")),
    ("RT", re.compile(r"(?<![A-Za-z])RT(?![A-Za-z])|상온|실온", re.I)),
    ("LN2", re.compile(r"liquid\s*n(?:itrogen|2)?(?![A-Za-z])|(?<![A-Za-z])LN2(?![A-Za-z0-9])|액체\s*질소|질소",
                       re.I)),
)
_RT_WORDS = re.compile(r"시약장|인화성")  # mean RT, but stay in 세부 위치
_P3 = re.compile(r"(?<![A-Za-z0-9])P3(?![0-9])", re.I)
_PLAIN = {"-80": "-80℃", "-20": "-20℃", "4": "4℃", "RT": "RT", "LN2": "Liquid N2"}
_P3_NAME = {"-20": "P3 -20℃", "4": "P3 4℃", "LN2": "P3 Liquid N2"}


class Guess(NamedTuple):
    names: list[str]   # standard names, in list order ([] = 위치 미등록)
    reason: str        # why it needs a look ('' = sure)
    detail: str        # the text without the temperature, for 세부 위치

    @property
    def check(self) -> bool:
        return bool(self.reason)


def _found(text: str) -> tuple[list[str], list[tuple[int, int]]]:
    kinds: list[str] = []
    spans: list[tuple[int, int]] = []
    for kind, pat in _PATTERNS:
        for m in pat.finditer(text):
            if kind not in kinds:
                kinds.append(kind)
            spans.append(m.span())
    if _RT_WORDS.search(text) and "RT" not in kinds:
        kinds.append("RT")
    return kinds, spans


def _strip_spans(text: str, spans: list[tuple[int, int]]) -> str:
    out, last = [], 0
    for a, b in sorted(spans):
        if a < last:
            a = last
        out.append(text[last:a])
        last = max(last, b)
    out.append(text[last:])
    s = " ".join(out)
    s = re.sub(r"\s*/\s*", " / ", s)
    s = re.sub(r"(?:\s*/\s*){2,}", " / ", s)
    s = re.sub(r"\(\s*\)", "", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip(" /,·:;-–−_|")


def detail_of(text: str) -> str:
    """The cell without its temperature words ("-80˚C/2A-2" -> "2A-2"). When what is left is
    only a stray number (the 3 of "4˚C-3"), the whole text is kept: nothing is lost."""
    t = (text or "").strip()
    kinds, spans = _found(t)
    if not kinds:
        return t
    if any(k in _P3_NAME for k in kinds):
        spans += [m.span() for m in _P3.finditer(t)]
    rest = _strip_spans(t, spans)
    if rest and re.fullmatch(r"[\d\s.#\-]{1,3}", rest):
        return t
    return rest


def classify_location(text: str, scope: str = "common", sheet_name: str | None = None,
                      order: list[str] | None = None) -> Guess:
    """The standard names a free-text 위치 means, by temperature only.

    -80 / -20 (not inside a rack code like 2A-20) / 4˚C / RT · 시약장 · 인화성 / Liquid
    Nitrogen · LN2 · 질소; with P3 in the text -20, 4 and Liquid N2 are the P3 ones. Two
    temperatures give both places (‘두 곳’). No temperature gives 위치 미등록 (‘확인 필요’
    unless the cell was blank). A blank cell in a file without a 위치 column is read from
    the sheet's name (‘RT 시약장’, ‘인화성 캐비넷’)."""
    order = list(order) if order is not None else list(DEFAULTS.get(scope, DEFAULTS["personal"]))
    t = (text or "").strip()
    src = t
    kinds, _spans = _found(t)
    if not kinds and not t and sheet_name:
        src = sheet_name.strip()
        kinds, _spans = _found(src)
    if not kinds:
        return Guess([], "온도 정보 없음" if t else "", t)
    p3 = bool(_P3.search(src))
    notes: list[str] = []
    chosen: list[str] = []
    for k in kinds:
        n = _P3_NAME.get(k, _PLAIN[k]) if p3 else _PLAIN[k]
        if n not in order:
            plain = _PLAIN[k]
            if plain in order:
                notes.append(f"‘{n}’이 목록에 없어 {plain}로")
                n = plain
            else:
                notes.append(f"‘{n}’이 목록에 없음")
                continue
        elif p3 and k == "-80":
            notes.append("P3 -80℃는 목록에 없어 -80℃로")
        if n not in chosen:
            chosen.append(n)
    chosen.sort(key=order.index)
    if len(chosen) >= 2:
        notes.insert(0, "두 곳")
    if not chosen and t:
        notes.append("확인 필요")
    detail = detail_of(t) if t else ""
    if len(chosen) >= 2 and t:
        detail = _split_detail(t, chosen, order, p3)
    return Guess(chosen, " · ".join(notes), detail)


def _split_detail(text: str, chosen: list[str], order: list[str], p3: bool) -> str:
    """Two places in one cell ("-80˚C 2D-4/ RT 시약장"): each '/' part goes with the place it
    names, a part naming none with the place before it -> "-80℃: 2D-4; RT: 시약장"."""
    subs: dict[str, str] = {}
    cur = ""
    for seg in re.split(r"\s*/\s*", text):
        kinds, _ = _found(seg)
        here = []
        for k in kinds:
            n = _P3_NAME.get(k, _PLAIN[k]) if p3 else _PLAIN[k]
            n = n if n in chosen else _PLAIN[k]
            if n in chosen and n not in here:
                here.append(n)
        rest = detail_of(seg) if kinds else seg.strip()
        if len(here) == 1:
            cur = here[0]
        elif len(here) > 1:
            cur = ""
        if rest:
            subs[cur] = f"{subs[cur]} / {rest}" if subs.get(cur) else rest
    return format_detail(subs, [n for n in order if n in chosen])


# ---- the 세부 위치 column -------------------------------------------------------------------
def _fold(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


def detail_field(project, category_id: int):
    """This file's 세부 위치 column, or None."""
    return next((f for f in project.fields(category_id) if not f.virtual and _fold(f.name) == _fold(DETAIL)), None)


def ensure_detail_field(project, category_id: int):
    """세부 위치, added right after the 위치 column (in the app's column order; the file gets
    it at the end of its sheet, like every column the app adds)."""
    f = detail_field(project, category_id)
    if f is not None:
        return f
    loc = PA.location_field(project, category_id)
    f = project.add_field(category_id, DETAIL)
    if loc is not None:
        ids = [x.id for x in project.fields(category_id) if x.id != f.id]
        ids.insert(ids.index(loc.id) + 1 if loc.id in ids else len(ids), f.id)
        project.reorder_fields(ids)
    return project.field(f.id)


def detail_value(project, item_id: int) -> str:
    item = project.item(item_id)
    f = detail_field(project, item.category_id) if item else None
    return (item.get(f.id) or "").strip() if f is not None else ""


def scope_of(project, category_id: int) -> str:
    cat = project.category(category_id)
    return cat.scope if cat is not None and cat.scope in SCOPES else "personal"


def _merge_detail(old: str, add: str) -> str:
    old, add = (old or "").strip(), (add or "").strip()
    if not add or _fold(add) in _fold(old):
        return old
    return f"{old} / {add}" if old else add


# ---- 세부 위치 per place -------------------------------------------------------------------
# One place: the cell is the text as it is ("2A-2, 2A-20"). Several places with different
# 세부 위치 (a stock in -80℃ and the one in use in 4℃): each is written after its place's name,
# "-80℃: 2A-2; 4℃: 김누리 개인 자리". Text before the first name belongs to all of them.
DETAIL_SEP = "; "


def parse_detail(text: str, chosen: list[str]) -> dict[str, str]:
    """{place: 세부 위치}; key '' holds text that belongs to no one place."""
    t = (text or "").strip()
    if not t:
        return {}
    if chosen:
        alt = "|".join(re.escape(n) for n in sorted(set(chosen), key=len, reverse=True))
        ms = list(re.finditer(rf"(?:^|;\s*)({alt})\s*:\s*", t))
        if ms:
            out: dict[str, str] = {}
            head = t[:ms[0].start()].strip(" ;")
            if head:
                out[""] = head
            for i, m in enumerate(ms):
                end = ms[i + 1].start() if i + 1 < len(ms) else len(t)
                v = t[m.end():end].strip(" ;")
                if v:
                    out[m.group(1)] = _merge_detail(out.get(m.group(1), ""), v)
            return out
        if len(set(chosen)) == 1:
            return {chosen[0]: t}
    return {"": t}


def format_detail(subs: dict[str, str], chosen: list[str]) -> str:
    """The 세부 위치 cell for `chosen` places (subs of places not chosen are dropped)."""
    common = (subs.get("") or "").strip()
    if not chosen:
        rest = [v.strip() for k, v in subs.items() if k and (v or "").strip()]
        return DETAIL_SEP.join(([common] if common else []) + rest)
    vals = {n: (subs.get(n) or "").strip() for n in chosen}
    filled = [v for v in vals.values() if v]
    if len(chosen) == 1 or (len(filled) == len(chosen) and len(set(filled)) == 1):
        one = filled[0] if filled else ""
        return _merge_detail(common, one) if common else one
    parts = [f"{n}: {vals[n]}" for n in chosen if vals[n]]
    return DETAIL_SEP.join(([common] if common else []) + parts)


def describe(location: str, detail: str, order: list[str]) -> list[tuple[str, str]]:
    """[(place, 세부 위치)] for showing an item: each place with its own 세부 위치 ('' place:
    text that belongs to all, or a cell not on the list yet)."""
    parts = split(location, order)
    if parts is None:
        return [(location.strip(), (detail or "").strip())]
    subs = parse_detail(detail, parts)
    out = [(n, subs.get(n, "")) for n in parts]
    if subs.get(""):
        if len(parts) == 1:
            out = [(parts[0], _merge_detail(subs[""], out[0][1]))]
        else:
            out.append(("", subs[""]))
    return out or ([(NO_PLACE, subs.get("", ""))] if subs.get("") else [])


def describe_text(location: str, detail: str, order: list[str]) -> str:
    """'-80℃ · 2A-2  /  4℃ · 김누리 개인 자리' (a table cell)."""
    out = []
    for n, sub in describe(location, detail, order):
        out.append(" · ".join(x for x in (n, sub) if x))
    return "  /  ".join(out)


def item_places(project, item_id: int) -> tuple[list[str], dict[str, str]]:
    """(places, {place: 세부 위치}) of one item; places [] when blank or not standard yet."""
    item = project.item(item_id)
    if item is None:
        return [], {}
    order = names(project, scope_of(project, item.category_id))
    loc = PA.location_field(project, item.category_id)
    parts = split((item.get(loc.id) if loc else "") or "", order) or []
    return parts, parse_detail(detail_value(project, item_id), parts)


# ---- writing --------------------------------------------------------------------------------
def set_places(project, item_ids: list[int], chosen: list[str], detail: str | dict | None = None) -> int:
    """Write the chosen places to each item's 위치 column (one is added when the file has
    none) and keep 세부 위치 in step: each remaining place keeps its own 세부 위치, a place
    taken off drops its own. `detail` is added to it (a str, labelled or not), or with a dict
    {place: text} replaces those places' 세부 위치. Free text being replaced is kept in 세부
    위치 (without its temperature). Returns how many items changed."""
    order_of = {s: names(project, s) for s in SCOPES}
    changed = 0
    for iid in item_ids:
        item = project.item(iid)
        if item is None:
            continue
        cid = item.category_id
        order = order_of[scope_of(project, cid)]
        new_parts = [n for n in order if n in chosen]
        value = join(new_parts, order)
        loc = PA.location_field(project, cid)
        if loc is None:
            if not value and not detail:
                continue
            loc = project.add_field(cid, "위치", role="location")
            item = project.item(iid)
        old = (item.get(loc.id) or "").strip()
        old_parts = split(old, order)
        det = detail_field(project, cid)
        have = ((item.get(det.id) if det else "") or "").strip()
        subs = parse_detail(have, old_parts or [])
        if old_parts and len(old_parts) == 1 and len(new_parts) == 1 and old_parts != new_parts:
            subs[new_parts[0]] = subs.pop(old_parts[0], "")   # moved: its 세부 위치 goes along
        if old and old_parts is None and old != value:          # free text written before the list
            keep = (classify_location(old, scope_of(project, cid), order=order).detail
                    if new_parts and classify_location(old, scope_of(project, cid), order=order).names == new_parts
                    else detail_of(old) if new_parts else old)
            for k, v in parse_detail(keep, new_parts).items():
                subs[k] = _merge_detail(subs.get(k, ""), v)
        if isinstance(detail, dict):
            for k, v in detail.items():
                subs[k] = (v or "").strip()
        elif detail:
            for k, v in parse_detail(detail, new_parts).items():
                subs[k] = _merge_detail(subs.get(k, ""), v)
        new_det = format_detail(subs, new_parts)
        did = False
        if new_det != have and (det is not None or new_det):
            det = det or ensure_detail_field(project, cid)
            project.set_value(iid, det.id, new_det)
            did = True
        elif value and det is None:
            ensure_detail_field(project, cid)
        if old != value:
            project.set_value(iid, loc.id, value)
            did = True
        changed += did
    return changed


def set_place_details(project, item_id: int, subs: dict[str, str]) -> int:
    """Replace the 세부 위치 of some of an item's places ({place: text}, '' = for all)."""
    parts, _ = item_places(project, item_id)
    return set_places(project, [item_id], parts, detail=dict(subs))


def set_detail(project, item_ids: list[int], text: str) -> int:
    """Replace 세부 위치 as one text (the column is added when the file has none)."""
    text = (text or "").strip()
    changed = 0
    for iid in item_ids:
        item = project.item(iid)
        if item is None:
            continue
        f = detail_field(project, item.category_id)
        if f is None:
            if not text:
                continue
            f = ensure_detail_field(project, item.category_id)
            item = project.item(iid)
        if (item.get(f.id) or "").strip() != text:
            project.set_value(iid, f.id, text)
            changed += 1
    return changed


def _scope_items(project, scope: str):
    for cat in PA.categories(project, scope):
        loc = PA.location_field(project, cat.id)
        for item in project.items(cat.id):
            yield cat, loc, item


def counts(project, scope: str) -> dict[str, int]:
    """Items per name of the list (and NO_PLACE); an item kept in two places counts in both."""
    order = names(project, scope)
    out = {n: 0 for n in order}
    out[NO_PLACE] = 0
    for _cat, loc, item in _scope_items(project, scope):
        raw = (item.get(loc.id) if loc else "") or ""
        parts = split(raw, order)
        if parts is None:
            continue
        for n in parts or [NO_PLACE]:
            out[n] += 1
    return out


def _rewrite(project, scope: str, old_name: str, new_name: str | None) -> int:
    """Every cell using `old_name`: renamed to `new_name` (its 세부 위치 label too), or, with
    None, taken off (its 세부 위치 kept as text for the item). Returns how many changed."""
    order = names(project, scope)
    after = [new_name if n == old_name else n for n in order if n != old_name or new_name]
    after = list(dict.fromkeys(after))
    changed = 0
    for cat, loc, item in _scope_items(project, scope):
        if loc is None:
            continue
        raw = (item.get(loc.id) or "").strip()
        parts = split(raw, order)
        if not parts or old_name not in parts:
            continue
        det = detail_field(project, cat.id)
        have = ((item.get(det.id) if det else "") or "").strip()
        subs = parse_detail(have, parts)
        moved = subs.pop(old_name, "")
        new_parts = [new_name if p == old_name else p for p in parts if p != old_name or new_name]
        new_parts = [n for n in after if n in new_parts]
        key = new_name if new_name else ""
        if moved:
            subs[key] = _merge_detail(subs.get(key, ""), moved)
        value = join(new_parts, after)
        new_det = format_detail(subs, new_parts)
        if det is not None and new_det != have:
            project.set_value(item.id, det.id, new_det)
        if value != raw:
            project.set_value(item.id, loc.id, value)
            changed += 1
    return changed


def rename(project, scope: str, old: str, new: str) -> int:
    """Rename a place everywhere: the list and every item cell using it."""
    new = new.strip()
    order = names(project, scope)
    if old not in order or check_name(project, scope, new, old):
        return 0
    n = _rewrite(project, scope, old, new)
    set_names(project, scope, [new if x == old else x for x in order])
    return n


def remove(project, scope: str, name: str, move_to: str | None = None) -> int:
    """Take a place off the list; its items go to `move_to` (None / NO_PLACE: 위치 미등록)."""
    order = names(project, scope)
    if name not in order:
        return 0
    target = move_to if move_to in order and move_to != name else None
    n = _rewrite(project, scope, name, target)
    set_names(project, scope, [x for x in order if x != name])
    return n


def add(project, scope: str, name: str) -> bool:
    if check_name(project, scope, name):
        return False
    set_names(project, scope, names(project, scope) + [name.strip()])
    return True


# ---- 위치 정리 (one time) --------------------------------------------------------------------
@dataclass
class PlanRow:
    scope: str
    original: str              # the cell as written ('' = blank)
    sheet: str                 # the sheet the guess came from (file without a 위치 column)
    guess: Guess
    items: list[int] = field(default_factory=list)
    names: list[str] = field(default_factory=list)  # what will be written (editable)

    @property
    def unplaced(self) -> bool:
        return not self.names

    @property
    def check(self) -> bool:
        return self.guess.check

    @property
    def shown(self) -> str:
        if self.original:
            return self.original
        return f"(비어 있음 · 시트 ‘{self.sheet}’)" if self.sheet else "(비어 있음)"

    def detail(self) -> str:
        """What goes to 세부 위치: the guess's leftover when the head kept the guess, else the
        whole original (nothing is lost)."""
        return self.guess.detail if self.names == self.guess.names else self.original


def plan(project) -> list[PlanRow]:
    """One row per distinct 위치 text per scope; cells already holding list names are left alone."""
    rows: dict[tuple, PlanRow] = {}
    for scope in SCOPES:
        order = names(project, scope)
        for cat, loc, item in _scope_items(project, scope):
            raw = ((item.get(loc.id) if loc else "") or "").strip()
            if raw and split(raw, order) is not None:
                continue
            sheet = ""
            if loc is None and item.subgroup.strip() and classify_location("", scope, item.subgroup, order).names:
                sheet = item.subgroup.strip()
            key = (scope, raw, sheet)
            row = rows.get(key)
            if row is None:
                g = classify_location(raw, scope, sheet or None, order)
                row = rows[key] = PlanRow(scope, raw, sheet, g, names=list(g.names))
            row.items.append(item.id)
    out = list(rows.values())
    out.sort(key=lambda r: (SCOPES.index(r.scope), not r.original and not r.sheet, -len(r.items), r.original))
    return out


def backup(project, rows: list[PlanRow], dest: Path, files: dict[int, Path] | None = None) -> Path:
    """Before 위치 정리 writes anything: every touched item's 위치 / 세부 위치 as they are, in
    a JSON file, plus a copy of each touched file the app has (`files`: category id -> path)."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    record, cats = [], set()
    for row in rows:
        for iid in row.items:
            item = project.item(iid)
            if item is None:
                continue
            cats.add(item.category_id)
            cat = project.category(item.category_id)
            loc = PA.location_field(project, item.category_id)
            det = detail_field(project, item.category_id)
            record.append({"file": cat.name if cat else "", "sheet": item.subgroup, "item_id": iid,
                           "name": project.item_title(iid),
                           "위치": (item.get(loc.id) if loc else "") or "",
                           "세부 위치": (item.get(det.id) if det else "") or "",
                           "새 위치": join(row.names, names(project, row.scope))})
    (dest / "위치 정리 전.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    for cid in sorted(cats):
        src = (files or {}).get(cid)
        if src is not None and Path(src).exists():
            cat = project.category(cid)
            name = re.sub(r'[\\/:*?"<>|]', "_", cat.name if cat else str(cid))
            shutil.copy2(src, dest / f"{name}{Path(src).suffix}")
    return dest


def apply_plan(project, rows: list[PlanRow], backup_dir: Path, files: dict[int, Path] | None = None
               ) -> tuple[int, Path]:
    """Back up, then write each row's names to 위치 and the rest of the text to 세부 위치.
    Rows that change nothing (blank and still 위치 미등록) are skipped. Marks the lab as done."""
    todo = [r for r in rows if r.names or r.original]
    where = backup(project, todo, backup_dir, files)
    changed = 0
    for r in todo:
        changed += set_places(project, r.items, r.names, detail=r.detail())
    project.set_setting(MIGRATED_KEY, True)
    return changed, where


def needs_cleanup(project) -> bool:
    """Show the 위치 정리 preview: not applied yet and some cell is free text."""
    if project is None or project.setting(MIGRATED_KEY):
        return False
    return any(r.original or r.sheet for r in plan(project))
