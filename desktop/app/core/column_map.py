"""파일 열 맞추기: which column of each file is 이름, 위치, 날짜 … as the person set it.

Stored in the overlay settings under ``column_map``::

    {"<file name>": {"include": true, "roles": {"location": "보관 위치", "date": ""}}}

A role set to "" means "this file has no such column" (so nothing is guessed). A role that is
not in the map is still guessed. The sheet that writes this comes later; readers already
honour it so a guess never overrides a choice.
"""
from __future__ import annotations

KEY = "column_map"


def _entry(project, category_id: int) -> dict | None:
    if project is None or not hasattr(project, "setting"):
        return None
    try:
        raw = project.setting(KEY)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(raw, dict):
        return None
    cat = next((c for c in project.categories() if c.id == category_id), None)
    if cat is None:
        return None
    got = raw.get(cat.name)
    return got if isinstance(got, dict) else None


def included(project, category_id: int) -> bool | None:
    """True/False when the person chose whether the file is a stock list, else None."""
    e = _entry(project, category_id)
    if e is None or "include" not in e:
        return None
    return bool(e["include"])


def confirmed(project, category_id: int, role: str):
    """The chosen field, False when the person said "없음", None when not chosen."""
    e = _entry(project, category_id)
    roles = e.get("roles") if e else None
    if not isinstance(roles, dict) or role not in roles:
        return None
    name = str(roles[role] or "").strip()
    if not name:
        return False
    return next((f for f in project.fields(category_id) if not f.virtual and f.name == name), False)


# ---- 파일 열 맞추기 (the sheet: app/ui/colmap_ui.py) ---------------------------------------------
ROLES = [("name", "이름"), ("location", "위치"), ("date", "날짜"), ("quantity", "수량"),
         ("stock_flag", "재고 유무"), ("catalog", "Cat#"), ("owner", "담당자")]
ROLE_LABELS = dict(ROLES)
NONE = ""  # "없음": the file has no such column


def _all(project) -> dict:
    raw = project.setting(KEY) if project is not None else None
    return dict(raw) if isinstance(raw, dict) else {}


def entry(project, category) -> dict | None:
    got = _all(project).get(category.name)
    return got if isinstance(got, dict) else None


def real_fields(project, category_id: int) -> list:
    return [f for f in project.fields(category_id) if not f.virtual]


def samples(project, category_id: int, field, n: int = 3) -> list[str]:
    """Up to n different filled values of a column, from the top of the file."""
    if field is None:
        return []
    out: list[str] = []
    for it in project.items(category_id):
        v = str(it.get(field.id) or "").strip()
        if v and v not in out:
            out.append(v)
            if len(out) >= n:
                break
    return out


def guessed(project, category_id: int) -> dict[str, object]:
    """{role: field or None}: what the app reads now (a choice when there is one, else the guess)."""
    from . import personal_assets as PA
    out: dict[str, object] = {}
    for role, _l in ROLES:
        if role == "location":
            out[role] = PA.location_field(project, category_id)
        elif role == "date":
            f = project.field_by_role(category_id, "date")
            out[role] = f if f is not None else PA.date_field(project, category_id)
        else:
            out[role] = project.field_by_role(category_id, role)
    return out


def default_include(project, category_id: int) -> bool:
    """Q1 (2026-12-10): a file nobody matched yet is in 자산 관리 when two or more of 이름 · 위치 ·
    수량 (재고 유무 counts as 수량) are found; it is marked ‘확인 필요’ either way."""
    g = guessed(project, category_id)
    found = sum(1 for r in ("name", "location") if g.get(r) is not None)
    found += 1 if (g.get("quantity") is not None or g.get("stock_flag") is not None) else 0
    return found >= 2


def status(project, category) -> str:
    """'ok' (맞춤) · 'check' (아직 짐작, or 위치 values that are not places) · 'off' (뺌)."""
    e = entry(project, category)
    if e is not None and e.get("include") is False:
        return "off"
    if e is None or not e.get("confirmed"):
        return "check" if default_include(project, category.id) else "off"
    loc = confirmed(project, category.id, "location")
    if loc and not place_values_ok(project, category.id, loc):
        return "check"
    return "ok"


def place_values_ok(project, category_id: int, field) -> bool:
    """Q2: warn (never block) when most 위치 values look like stock numbers, not places."""
    from . import personal_assets as PA
    vals = [it.get(field.id) for it in project.items(category_id)[:200]]
    return PA.place_like(vals)


def signature(project, category_id: int) -> tuple:
    """Files with the same columns (the personal 개인 품목 files) are matched together."""
    return tuple(f.name.strip().lower() for f in real_fields(project, category_id))


def can_edit(project, user: str | None = None) -> bool:
    """Q3: the lab head (a manager) matches columns; others only look (places.is_head: a shared Mac is not the head)."""
    from . import places
    return places.is_head(project, user)


def save(project, category, include: bool, roles: dict[str, str]) -> None:
    """Keep the choice for the whole lab (the folder's 설정 file) and set the columns' roles so
    every reader (자산 관리, 대시보드, 주문 …) uses exactly these columns."""
    data = _all(project)
    data[category.name] = {"include": bool(include), "confirmed": True,
                           "roles": {r: str(roles.get(r, NONE) or NONE) for r, _l in ROLES}}
    project.set_setting(KEY, data)
    fields = real_fields(project, category.id)
    by_name = {f.name: f for f in fields}
    for role, _l in ROLES:
        want = by_name.get(str(roles.get(role) or ""))
        for f in fields:
            if f.role == role and (want is None or f.id != want.id):
                project.update_field(f.id, role="")
        if want is not None and want.role != role:
            project.update_field(want.id, role=role)


def unmatched(project, categories) -> list:
    """Files nobody matched yet (new files show up here)."""
    return [c for c in categories if not (entry(project, c) or {}).get("confirmed")]
