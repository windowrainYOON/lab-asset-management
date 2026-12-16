"""Window look on macOS (설정 → 화면 모양): translucent backgrounds and the title bar.

Kept per Mac in the local settings file under "window_chrome". The defaults are the
user's choice of 2026-11-14 ("B안"): the sidebar and the canvas / inspector boxes are
all translucent, the title bar is hidden with the traffic lights in the window's top row
(center y 26, the macOS spot; the search band is gone since 2026-11-27, search lives in the
sidebar), and the bottom status bar is off.
"""
from __future__ import annotations

from . import settings

KEY = "window_chrome"

DEFAULTS: dict = {
    "glass": True,             # translucent window base (sidebar material, blends with the desktop)
    "sidebar_level": "normal",  # how much of the desktop shows through the sidebar: less / normal / more
    "boxes_glass": True,       # the canvas, inspector and search boxes are translucent too (B안)
    "boxes_level": "normal",
    "inactive_opaque": True,   # an inactive window goes opaque, like other Mac apps
    "hide_titlebar": True,     # no gray title bar: the content runs to the window's top edge
    "lights": "band",          # traffic lights centered on the window's 52-tall top row ("band") or the stock title bar spot ("default")
    "band_drag": True,         # drag the window by the empty part of the page title row
    "statusbar": False,        # the bottom status bar (off: sync state under the app name, messages as a toast)
}

LEVELS = {"less": "적게", "normal": "기본", "more": "많이"}
LIGHTS = {"band": "맨 위 줄 가운데 (툴바 창)", "default": "맥 제목 막대 위치"}

# How opaque each face is over the desktop, by level ("more" shows the most desktop).
# Sidebar: region-base laid over the macOS sidebar material.
# Boxes: RegionLayout boxes + glass (design system: canvas 55 %, inspector 80 %).
SIDEBAR_TINT = {"more": 0.0, "normal": 0.35, "less": 0.65}
CANVAS_ALPHA = {"more": 0.35, "normal": 0.55, "less": 0.75}
BOX_ALPHA = {"more": 0.65, "normal": 0.80, "less": 0.90}


def clean(data: dict | None) -> dict:
    """Defaults merged with what is stored; unknown keys and bad values are dropped."""
    out = dict(DEFAULTS)
    for k, v in (data or {}).items():
        if k not in DEFAULTS:
            continue
        d = DEFAULTS[k]
        if isinstance(d, bool):
            if isinstance(v, bool):
                out[k] = v
        elif k in ("sidebar_level", "boxes_level"):
            if v in LEVELS:
                out[k] = v
        elif k == "lights":
            if v in LIGHTS:
                out[k] = v
    return out


def load() -> dict:
    return clean(settings.load_settings().get(KEY))


def save(prefs: dict) -> dict:
    prefs = clean(prefs)
    data = settings.load_settings()
    data[KEY] = prefs
    settings.save_settings(data)
    return prefs


def reset() -> dict:
    return save(DEFAULTS)
