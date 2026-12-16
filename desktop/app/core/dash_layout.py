"""Dashboard card layouts (나의 오늘 · 연구실, 2026-12-16).

A layout is a list of cards in order: {"key", "w" (1–3 columns), "h" (1–3 rows), "hidden"}.
Each person keeps their own, in the shared settings file (setting "dash_layout":
{person: {page: [cards]}}), so the same person sees the same layout on any Mac.
"""
from __future__ import annotations

SETTING = "dash_layout"
MAX_W = MAX_H = 3


def merge(defaults: list[dict], saved: list[dict] | None) -> list[dict]:
    """The saved layout with unknown cards dropped and new cards (not saved yet) added at the end."""
    known = {d["key"]: d for d in defaults}
    out, seen = [], set()
    for s in saved or []:
        k = s.get("key") if isinstance(s, dict) else None
        if k in known and k not in seen:
            seen.add(k)
            out.append({"key": k, "w": _clamp(s.get("w"), known[k]["w"], MAX_W),
                        "h": _clamp(s.get("h"), known[k]["h"], MAX_H), "hidden": bool(s.get("hidden"))})
    out += [{"key": d["key"], "w": d["w"], "h": d["h"], "hidden": bool(d.get("hidden"))}
            for d in defaults if d["key"] not in seen]
    return out


def _clamp(v, default: int, top: int) -> int:
    return max(1, min(top, v)) if isinstance(v, int) else default


def pack(cards: list[tuple[str, int, int]], cols: int) -> dict[str, tuple[int, int, int, int]]:
    """Place (key, w, h) in order on a `cols`-wide grid, each in the first free spot that fits
    (CSS grid-auto-flow: dense). Returns key -> (row, col, w, h); w is cut down to cols."""
    taken: set[tuple[int, int]] = set()
    out = {}
    for key, w, h in cards:
        w = min(w, cols)
        r = 0
        while True:
            spot = next((c for c in range(cols - w + 1)
                         if all((r + i, c + j) not in taken for i in range(h) for j in range(w))), None)
            if spot is not None:
                break
            r += 1
        for i in range(h):
            for j in range(w):
                taken.add((r + i, spot + j))
        out[key] = (r, spot, w, h)
    return out


def load(project, person: str, page: str) -> list[dict] | None:
    data = project.setting(SETTING, {}) if project is not None else {}
    v = (data or {}).get(person, {}).get(page) if isinstance(data, dict) else None
    return v if isinstance(v, list) else None


def save(project, person: str, page: str, cards: list[dict] | None) -> None:
    """cards None: back to the default layout (the person's entry for the page is removed)."""
    if project is None:
        return
    data = dict(project.setting(SETTING, {}) or {})
    mine = dict(data.get(person) or {})
    if cards is None:
        mine.pop(page, None)
    else:
        mine[page] = cards
    data[person] = mine
    project.set_setting(SETTING, data)
