"""웹앱 '재고 찾기' 목록 (2026-12-10). Apps Script can't read the stock .xlsx files, so the desktop
app writes a small JSON index next to the settings file ("Asset Manager 재고 색인.json") and keeps
its Drive id in the shared settings (webapp.stock_index). The web app reads it and shows common
items + the asking person's own personal items only.

    {"version": 1, "made": "YYYY-MM-DD HH:MM", "items": [
        {"name", "scope": "common"|"personal", "owner", "file", "qty", "unit", "location",
         "cat", "maker", "low", "out"}]}
"""
from __future__ import annotations

import json
import tempfile
from datetime import datetime
from pathlib import Path

INDEX_NAME = "Asset Manager 재고 색인.json"
KEY = "webapp"          # shared settings key (the same record as the web app's password)
ID_KEY = "stock_index"
MADE_KEY = "stock_index_made"
MAX_ITEMS = 20000


def build(project, now: datetime | None = None) -> dict:
    """The index from the files the app has read (common stock files + every personal file)."""
    from . import personal_assets as PA
    from .services.inventory import parse_quantity
    items = []
    for scope in ("common", "personal"):
        try:
            rows = PA.collect(project, scope=scope)
        except Exception:  # noqa: BLE001  a file the readers don't understand: leave it out
            rows = []
        for r in rows:
            if not r.name:
                continue
            cat = project.category(r.category_id) if hasattr(project, "category") else None
            q, unit = parse_quantity(r.quantity)
            maker = cat_no = ""
            item = project.item(r.item_id)
            if item is not None:
                cf = PA.company_field(project, r.category_id)
                maker = (item.get(cf.id) if cf else "").strip()
                kf = project.field_by_role(r.category_id, "catalog")
                cat_no = (item.get(kf.id) if kf else "").strip()
            loc = r.location + (f" · {r.detail}" if r.detail else "")
            items.append({
                "name": r.name, "scope": scope, "owner": r.owner if scope == "personal" else "",
                "file": (cat.name if cat is not None else r.kind) or "",
                "qty": (str(int(q)) if q is not None and float(q).is_integer() else str(q)) if q is not None else r.quantity,
                "unit": unit or "", "location": loc, "cat": cat_no, "maker": maker,
                "low": r.state == "low", "out": r.state == "out",
            })
            if len(items) >= MAX_ITEMS:
                break
    return {"version": 1, "made": (now or datetime.now()).strftime("%Y-%m-%d %H:%M"), "items": items}


def last_made(project) -> str:
    rec = project.setting(KEY) if hasattr(project, "setting") else None
    return str((rec or {}).get(MADE_KEY, "")) if isinstance(rec, dict) else ""


def export(project, remote, notify: bool = True) -> str:
    """Write the index to Drive (update the file kept in the settings, or make one) and keep its
    id and time in the shared settings. Returns the file id."""
    data = build(project)
    rec = project.setting(KEY)
    rec = dict(rec) if isinstance(rec, dict) else {}
    fid = str(rec.get(ID_KEY) or "")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / INDEX_NAME
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        rf = None
        if fid:
            try:
                rf = remote.update(fid, path)
            except Exception:  # noqa: BLE001  deleted or moved: make a new one
                rf = None
        if rf is None:
            rf = remote.upload_new(INDEX_NAME, path)
    if rec.get(ID_KEY) != rf.id or rec.get(MADE_KEY) != data["made"]:
        rec[ID_KEY], rec[MADE_KEY] = rf.id, data["made"]
        project.set_setting(KEY, rec, notify=notify)
    return rf.id
