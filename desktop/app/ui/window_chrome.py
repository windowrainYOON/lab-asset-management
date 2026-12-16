"""The main window's frame on macOS: translucent backgrounds and the title bar (설정 → 화면 모양).

Design system (Apple HIG, desktop / tahoe): materials.md, components/Material, Toolbar and
RegionLayout (띄운 상자 + 유리).

- Translucency: an NSVisualEffectView with the sidebar material (behind-window blending)
  sits under Qt's view; the window base (= the sidebar face) is left unpainted so the
  desktop shows through, blurred. With "boxes_glass" (B안, default) the canvas, inspector
  and search boxes are painted with alpha too, so the material shows through them.
  An inactive window goes opaque (the view follows the window state), and macOS
  "Reduce transparency" makes the material opaque on its own; then the boxes go opaque too.
- Title bar: hidden (full-size content view, transparent title bar, no title text). The
  traffic lights sit in the window's top row, 52 tall, centered at y 26 (the macOS spot for
  a window with a toolbar; RegionLayout 「신호등 위치」), and the sidebar gets a title row
  there with the sidebar toggle at its end. That row, the page title row's empty part and
  the gap above the boxes drag the window; a double-click does what the Mac's title-bar
  double-click setting says. There is no search band any more (search is in the sidebar).
- No bottom status bar by default (Toolbar/Layout: nothing at the window's bottom edge):
  the sync state is a dot at the end of the sidebar's app-name row (its tooltip says when;
  an error shows a red ! and the error in the row's second line), messages show as a toast.

Everything AppKit is done through PyObjC and is guarded: without PyObjC, on other
systems, or if a call fails, the window keeps the stock title bar and the opaque look.
"""
from __future__ import annotations

import subprocess
import sys

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QLabel, QWidget

from ..core import chrome_prefs
from .theme import tokens

# AppKit constants
_FULL_SIZE_CONTENT = 1 << 15          # NSWindowStyleMaskFullSizeContentView
_MATERIAL_SIDEBAR = 7                 # NSVisualEffectMaterialSidebar
_BEHIND_WINDOW = 0                    # NSVisualEffectBlendingModeBehindWindow
_FOLLOWS_WINDOW, _ACTIVE = 0, 1       # NSVisualEffectState
_BELOW = -1                           # NSWindowBelow
_SIZABLE = 2 | 16                     # NSViewWidthSizable | NSViewHeightSizable
_LIGHTS_GAP = 20                      # traffic light pitch (close → minimize → zoom), manual fallback only
_TOOLBAR_ID = "AssetManagerChrome"    # the empty NSToolbar that makes macOS lay out a toolbar window
_TOOLBAR_UNIFIED = 3                  # NSWindowToolbarStyleUnified
_TOOLBAR_AUTOMATIC = 0                # NSWindowToolbarStyleAutomatic

TITLE_ROW_EDGE = 52                   # window y above which a press on the base may drag (the top row)


def top_row_center() -> int:
    """The traffic lights' vertical center: the middle of the window's 52-tall top row (y 26)."""
    return tokens.space("bar-height") // 2


band_center = top_row_center  # older name


def _cocoa() -> bool:
    from PySide6.QtGui import QGuiApplication
    return QGuiApplication.instance() is not None and QGuiApplication.platformName() == "cocoa"


class SyncLabel(QLabel):
    """The status bar's sync label; tells the chrome when its text changes."""
    text_changed = Signal(str)

    def setText(self, text: str) -> None:  # noqa: N802 (Qt name)
        super().setText(text)
        self.text_changed.emit(text)


class HudToast(QLabel):
    """A short message over the top of the canvas box (Material: hud), instead of the status bar."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("hudToast")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(False)
        self.hide()
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.hide)
        parent.installEventFilter(self)
        self.restyle()

    def restyle(self) -> None:
        hud = tokens.color("gray-6", "dark")
        pad_v, pad_h = tokens.space("space-1") + 2, tokens.space("space-3")
        self.setStyleSheet(
            f"#hudToast {{ background: {tokens.css(hud, 0.86)}; color: {tokens.css(tokens.color('label', 'dark'))};"
            f" border-radius: {tokens.radius('field') + 2}px; padding: {pad_v}px {pad_h}px;"
            f" font-size: {tokens.type_style('mac-callout')['size']}px; }}")

    def show_message(self, text: str, msec: int = 3200) -> None:
        text = (text or "").strip()
        if not text:
            return
        fm = self.fontMetrics()
        room = max(200, self.parentWidget().width() - 2 * tokens.space("margin"))
        self.setText(fm.elidedText(text, Qt.ElideMiddle, room - 2 * tokens.space("space-3")))
        self.setToolTip(text)
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        self._timer.start(msec)

    def _place(self) -> None:
        p = self.parentWidget()
        y = tokens.space("bar-height") + tokens.space("space-2")  # under the canvas header
        self.move(max(0, (p.width() - self.width()) // 2), y)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize and self.isVisible():
            self._place()
        return False


class MacWindow:
    """NSWindow tweaks through PyObjC. `ok` is False when they are not available."""

    def __init__(self, widget: QWidget):
        self.widget = widget
        self.ok = False
        self.effect = None
        self._lights_saved = None
        self._lights_moved = False
        self.toolbar = None       # the empty NSToolbar while it is attached
        self.toolbar_on = False   # v6: macOS itself draws the lights and the corner of a toolbar window
        if sys.platform != "darwin" or not _cocoa():
            return  # offscreen / other platforms: winId() is not an NSView
        try:
            import objc  # noqa: F401
            import AppKit  # noqa: F401
        except Exception:
            return
        self.ok = True

    # -- handles --------------------------------------------------------------
    def _view(self):
        if not _cocoa():
            raise RuntimeError("not a Cocoa window")
        import objc
        return objc.objc_object(c_void_p=int(self.widget.winId()))

    def _window(self):
        return self._view().window()

    def reduce_transparency(self) -> bool:
        if not self.ok:
            return False
        try:
            import AppKit
            return bool(AppKit.NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceTransparency())
        except Exception:
            return False

    # -- appearance -------------------------------------------------------------
    def set_appearance(self, dark: bool | None) -> None:
        """Match the window (material, traffic lights) to the app's light / dark choice."""
        try:
            import AppKit
            win = self._window()
            name = None if dark is None else ("NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua")
            win.setAppearance_(AppKit.NSAppearance.appearanceNamed_(name) if name else None)
        except Exception:
            pass

    # -- translucency -------------------------------------------------------------
    def set_glass(self, on: bool, follow_state: bool) -> bool:
        try:
            import AppKit
            view = self._view()
            win = view.window()
            if on:
                if self.effect is None:
                    host = view.superview()
                    ev = AppKit.NSVisualEffectView.alloc().initWithFrame_(host.bounds())
                    ev.setAutoresizingMask_(_SIZABLE)
                    ev.setMaterial_(_MATERIAL_SIDEBAR)
                    ev.setBlendingMode_(_BEHIND_WINDOW)
                    host.addSubview_positioned_relativeTo_(ev, _BELOW, view)
                    self.effect = ev
                self.effect.setState_(_FOLLOWS_WINDOW if follow_state else _ACTIVE)
                self.effect.setHidden_(False)
                win.setOpaque_(False)
                win.setBackgroundColor_(AppKit.NSColor.clearColor())
            elif self.effect is not None:
                self.effect.setHidden_(True)
            return True
        except Exception:
            self.effect = None
            return False

    # -- title bar ------------------------------------------------------------------
    def set_titlebar_hidden(self, hidden: bool, toolbar: bool = True) -> bool:
        """Hide the title bar (full-size content, transparent, no title). With `toolbar` an empty
        NSToolbar in the unified style is attached as well (v6), so macOS Tahoe lays the window
        out as a native toolbar window: traffic lights at their toolbar size and spot (≈14 pt,
        pitch ≈23, first centre ≈x25 y26) and the larger toolbar-window corner radius."""
        try:
            win = self._window()
            mask = win.styleMask()
            win.setStyleMask_((mask | _FULL_SIZE_CONTENT) if hidden else (mask & ~_FULL_SIZE_CONTENT))
            win.setTitlebarAppearsTransparent_(hidden)
            win.setTitleVisibility_(1 if hidden else 0)  # NSWindowTitleHidden / Visible
            try:
                win.setTitlebarSeparatorStyle_(1 if hidden else 0)  # none / automatic (macOS 11+)
            except Exception:
                pass
            if hidden and toolbar:
                self.attach_toolbar(win)
            else:
                self.remove_toolbar(win)
            self.clear_titlebar_background(hidden)
            return True
        except Exception:
            return False

    def attach_toolbar(self, win=None) -> bool:
        """An empty toolbar (no items, no baseline) in the unified style; False if it failed."""
        try:
            import AppKit
            win = win or self._window()
            if self.toolbar is None:
                tb = AppKit.NSToolbar.alloc().initWithIdentifier_(_TOOLBAR_ID)
                for sel, val in (("setShowsBaselineSeparator_", False), ("setAllowsUserCustomization_", False),
                                 ("setAutosavesConfiguration_", False), ("setDisplayMode_", 2)):  # icon only
                    try:
                        getattr(tb, sel)(val)
                    except Exception:
                        pass
                self.toolbar = tb
            if win.toolbar() is not self.toolbar:
                win.setToolbar_(self.toolbar)
            try:
                win.setToolbarStyle_(_TOOLBAR_UNIFIED)
            except Exception:
                pass
            self.toolbar_on = win.toolbar() is not None
            return self.toolbar_on
        except Exception:
            self.toolbar_on = False
            return False

    def remove_toolbar(self, win=None) -> None:
        try:
            win = win or self._window()
            if win.toolbar() is not None:
                win.setToolbar_(None)
            try:
                win.setToolbarStyle_(_TOOLBAR_AUTOMATIC)
            except Exception:
                pass
        except Exception:
            pass
        self.toolbar_on = False

    def clear_titlebar_background(self, hidden: bool = True) -> None:
        """Sidebar-top v5: macOS still lays its own title-bar face (a background / material view
        inside NSTitlebarView) behind the traffic-light row, one tone off the sidebar under it.
        With the title bar hidden that face is switched off, so the window's own surface (sidebar
        material or region-base) runs in one piece from the window's top edge. v6: the toolbar
        view inside NSTitlebarView may bring its own background / material too; those go as well."""
        try:
            win = self._window()
            btn = win.standardWindowButton_(0)
            if btn is None:
                return
            bar = btn.superview()  # NSTitlebarView
            if bar is None:
                return

            def walk(view, depth):
                for v in list(view.subviews()):
                    name = str(v.className())
                    if "Background" in name or name == "NSVisualEffectView" or "Separator" in name:
                        v.setHidden_(hidden)
                    elif depth < 4 and "Button" not in name:
                        walk(v, depth + 1)
                    if hidden and "Toolbar" in name:
                        v.setWantsLayer_(True)
                        if v.layer() is not None:
                            v.layer().setBackgroundColor_(None)

            walk(bar, 0)
            if hidden:
                bar.setWantsLayer_(True)
                if bar.layer() is not None:
                    bar.layer().setBackgroundColor_(None)
        except Exception:
            pass

    def lights_frames(self) -> list[tuple[float, float, float]]:
        """(centre x, centre y from the window's top, width) of close, minimize, zoom; [] if unknown."""
        try:
            win = self._window()
            h = win.frame().size.height
            out = []
            for b in self._buttons(win):
                r = b.convertRect_toView_(b.bounds(), None)
                out.append((r.origin.x + r.size.width / 2, h - (r.origin.y + r.size.height / 2), r.size.width))
            return out
        except Exception:
            return []

    def _buttons(self, win):
        return [win.standardWindowButton_(i) for i in (0, 1, 2)]  # close, miniaturize, zoom

    def place_lights(self, center_y: int | None, x0: int) -> None:
        """Center the traffic lights at center_y from the window's top (None: put them back)."""
        try:
            win = self._window()
            buttons = self._buttons(win)
            if any(b is None for b in buttons):
                return
            container = buttons[0].superview().superview()  # NSTitlebarContainerView
            if self._lights_saved is None:
                f = container.frame()
                self._lights_saved = (f.size.height, [(b.frame().origin.x, b.frame().origin.y) for b in buttons])
            wf = win.frame()
            if center_y is None:
                h, origins = self._lights_saved
                f = container.frame()
                container.setFrame_(((f.origin.x, wf.size.height - h), (f.size.width, h)))
                for b, o in zip(buttons, origins):
                    b.setFrameOrigin_(o)
                self._lights_moved = False
                return
            bh = buttons[0].frame().size.height
            h = 2 * center_y  # a container this tall centers the lights at center_y either way up
            f = container.frame()
            container.setFrame_(((f.origin.x, wf.size.height - h), (f.size.width, h)))
            for i, b in enumerate(buttons):
                b.setFrameOrigin_((x0 + i * _LIGHTS_GAP, (h - bh) / 2))
            self._lights_moved = True
            self.clear_titlebar_background(True)
        except Exception:
            pass

    def native_lights(self) -> None:
        """Toolbar on: leave the lights where macOS puts them. If they were moved by hand before,
        put them back and let AppKit lay the title bar out again (re-attach the toolbar)."""
        if not self._lights_moved:
            return
        self.place_lights(None, 0)
        self._lights_saved = None
        try:
            win = self._window()
            win.setToolbar_(None)
            win.setToolbar_(self.toolbar)
            win.setToolbarStyle_(_TOOLBAR_UNIFIED)
        except Exception:
            pass
        self.clear_titlebar_background(True)

    def lights_width(self) -> int:
        """Room for the lights at the window's start: up to the zoom button's end + space-2."""
        lights = self.lights_frames() if self.ok else []
        if len(lights) == 3 and lights[2][2] > 0:
            cx, _cy, wd = lights[2]
            return round(cx + wd / 2) + tokens.space("space-2")
        return 3 * _LIGHTS_GAP + tokens.space("margin") + tokens.space("space-2")

    def lights_center_y(self) -> float | None:
        lights = self.lights_frames() if self.ok else []
        return lights[0][1] if lights else None

    def double_click(self) -> None:
        """What the Mac does on a title-bar double-click (System Settings → Desktop & Dock)."""
        action = "Maximize"
        try:
            out = subprocess.run(["defaults", "read", "-g", "AppleActionOnDoubleClick"],
                                 capture_output=True, text=True, timeout=2).stdout.strip()
            if out:
                action = out
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            win = self._window()
            if action == "Minimize":
                win.performMiniaturize_(None)
            elif action != "None":
                win.performZoom_(None)
        except Exception:
            pass


class WindowChrome(QObject):
    """Owns the frame settings of one MainWindow. Create it before the sidebar is built
    (it makes `brand_dot`), then call `install()` once the window is laid out."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.mac = MacWindow(window)
        self.prefs = chrome_prefs.load()
        self.toast: HudToast | None = None
        self._drag_hosts: list[QWidget] = []
        self._installed = False
        self._shown = False
        # at the end of the sidebar's app-name row: the sync state while the status bar is off
        window.brand_dot = QLabel()
        window.brand_dot.setObjectName("brandDot")
        window.brand_dot.setAlignment(Qt.AlignCenter)
        window.brand_dot.setFixedSize(tokens.space("icon-sm") + 2, tokens.space("icon-sm") + 2)
        window.brand_dot.hide()
        self._place_text = ""   # the row's second line while there is no error
        if self.mac.ok:
            # translucent top-level: Qt leaves unpainted pixels clear for the material below
            window.setAttribute(Qt.WA_TranslucentBackground, True)
            # Qt 6.9+ pads a full-size-content window by the title bar's safe area (28, or 52
            # with the toolbar): the content must start at the window's top edge instead
            safe = getattr(Qt, "WA_ContentsMarginsRespectsSafeArea", None)
            if safe is not None:
                window.setAttribute(safe, False)

    @property
    def available(self) -> bool:
        return self.mac.ok

    # -- set up ------------------------------------------------------------------
    def install(self) -> None:
        w = self.window
        w.splitter.setObjectName("windowSplit")
        holder = w.box_split.parentWidget()
        self._holder = holder
        self.toast = HudToast(w.findChild(QWidget, "mainArea"))
        w.statusBar().messageChanged.connect(self._status_message)
        w.sync_label.text_changed.connect(self._sync_changed)
        self._drag_hosts = [w.content_header, w.sidebar.title_row, holder, w.centralWidget()]
        for host in self._drag_hosts:
            host.installEventFilter(self)
        w.installEventFilter(self)
        from .theme import notifier
        notifier.changed.connect(self.restyle)
        self._installed = True
        self.apply(self.prefs, save=False)

    # -- settings ------------------------------------------------------------------
    def set_prefs(self, prefs: dict) -> None:
        self.apply(prefs, save=True)

    def apply(self, prefs: dict, save: bool = True) -> None:
        self.prefs = chrome_prefs.save(prefs) if save else chrome_prefs.clean(prefs)
        if not self._installed:
            return
        p = self.prefs
        w = self.window
        hidden = self.mac.ok and p["hide_titlebar"]
        # the title row ends at the top row's bottom (52): the sidebar panel's own inset is above it
        self._set_title_row(hidden)
        w.statusBar().setVisible(p["statusbar"])
        w.brand_dot.setVisible(not p["statusbar"] and bool(w.brand_dot.toolTip()))
        self._update_holder()
        if self._shown:
            self._apply_native()
        self.restyle()

    def toggle_center(self) -> float:
        """Where the sidebar toggle's centre goes (window y): the real lights' centre when the
        window can say, else the top row's middle (26)."""
        cy = self.mac.lights_center_y() if (self.mac.ok and self._shown) else None
        return cy if cy and 8 < cy < tokens.space("bar-height") else float(top_row_center())

    def _set_title_row(self, hidden: bool) -> None:
        w = self.window
        inset = tokens.space("tahoe-inset")
        w.sidebar.set_title_row(hidden, tokens.space("bar-height") - inset,
                                center=self.toggle_center() - inset)

    def glass_on(self) -> bool:
        return self.mac.ok and self.prefs["glass"] and not self.mac.reduce_transparency()

    def _apply_native(self) -> None:
        if not self.mac.ok:
            return
        p = self.prefs
        from . import theme
        mode, _ = theme.appearance()
        self.mac.set_appearance(None if mode == "system" else tokens.is_dark())
        self.mac.set_glass(p["glass"], p["inactive_opaque"])
        if not self.window.isFullScreen():  # full screen manages its own title bar
            self.mac.set_titlebar_hidden(p["hide_titlebar"], toolbar=p["lights"] == "band")
        self._place_lights()
        if p["hide_titlebar"]:
            self._set_title_row(True)   # the toggle on the lights' measured line
            self._update_holder()

    def _place_lights(self) -> None:
        if not self.mac.ok or self.window.isFullScreen():
            return
        p = self.prefs
        if p["hide_titlebar"] and p["lights"] == "band" and self.mac.toolbar_on:
            self.mac.native_lights()  # v6: macOS places them (toolbar window)
        elif p["hide_titlebar"] and p["lights"] == "band":
            self.mac.place_lights(top_row_center(), tokens.space("margin"))  # fallback: no toolbar
        else:
            self.mac.place_lights(None, 0)

    def _update_holder(self) -> None:
        """Sidebar hidden: the boxes keep the same gap (10) at both sides, and only the top row
        (global bar) leaves room for the traffic lights, with the toggle right after them."""
        w = self.window
        gap = tokens.space("region-box-gap")
        start = lane = 0
        if w.sidebar.isHidden():
            start = gap
            if self.mac.ok and self.prefs["hide_titlebar"]:
                lane = max(0, self.mac.lights_width() - gap)  # the bar itself starts at the gap
        self._holder.layout().setContentsMargins(start, 0, gap, gap)  # the global bar is the top 52
        w.global_bar.layout().setContentsMargins(lane, 0, 0, 0)

    def sidebar_toggled(self) -> None:
        self._update_holder()

    # -- look ----------------------------------------------------------------------
    def stylesheet(self) -> str:
        """Window-level overrides of base.qss for the translucent faces (empty when opaque)."""
        if not self.glass_on():
            return ""
        p = self.prefs
        high = tokens.theme().endswith("-ic")  # increased contrast: never more see-through than "less"
        side = max(chrome_prefs.SIDEBAR_TINT[p["sidebar_level"]], chrome_prefs.SIDEBAR_TINT["less"] if high else 0)
        base = tokens.color("region-base")
        rules = [
            f"QMainWindow, #windowBack {{ background: {tokens.css(base, side) if side else 'transparent'}; }}",
            "#windowSplit::handle, #boxSplit::handle { background: transparent; }",
            "QStatusBar { background: transparent; }",
        ]
        if p["boxes_glass"]:
            level = "less" if high else p["boxes_level"]
            canvas = tokens.css(tokens.color("region-canvas"), chrome_prefs.CANVAS_ALPHA[level])
            box = tokens.css(tokens.color("region-box"), chrome_prefs.BOX_ALPHA[level])
            well = tokens.css(tokens.color("label"), 0.06)  # fields and capsules on a translucent box
            rules += [
                f"#mainArea {{ background: {canvas}; }}",
                f"#inspectorBox {{ background: {box}; }}",
                f"#globalBar #glassCapsule {{ background: {well}; }}",
            ]
        return "\n".join(rules)

    def restyle(self) -> None:
        if not self._installed:
            return
        self.window.setStyleSheet(self.stylesheet())
        if self.toast is not None:
            self.toast.restyle()
        if self._shown:
            self._apply_native()

    # -- status --------------------------------------------------------------------
    def _status_message(self, text: str) -> None:
        if not self.prefs["statusbar"] and self.toast is not None and text:
            self.toast.show_message(text)

    @staticmethod
    def is_error(text: str) -> bool:
        return any(k in (text or "") for k in ("⚠", "못", "오류", "실패", "error"))

    def _sync_changed(self, text: str) -> None:
        """A green dot (or a red ! on an error) at the end of the app-name row; the text is its
        tooltip. An error also takes the row's second line (never color alone)."""
        w = self.window
        dot = w.brand_dot
        err = self.is_error(text)
        sub = getattr(w, "toolbar_subtitle", None)
        if sub is not None:
            if err:
                if not self._place_text:
                    self._place_text = sub.text()
                sub.setText(text.replace("☁", "").strip())
                sub.setProperty("error", True)
            elif self._place_text:
                sub.setText(self._place_text)
                self._place_text = ""
                sub.setProperty("error", False)
            sub.style().unpolish(sub)
            sub.style().polish(sub)
        dot.setText("!" if err else "●")
        dot.setProperty("error", err)
        dot.style().unpolish(dot)
        dot.style().polish(dot)
        dot.setToolTip(text.replace("☁", "").strip())
        dot.setAccessibleName("동기화 오류" if err else "동기화 상태")
        dot.setVisible(not self.prefs["statusbar"] and bool(text))

    # -- events ----------------------------------------------------------------------
    def _draggable(self, obj, event) -> bool:
        w = self.window
        if not (self.mac.ok and self.prefs["hide_titlebar"]):
            return False
        if obj is w.content_header:
            return True  # the window's top row (global icons at its end): drag like a title bar
        y = obj.mapTo(w, event.position().toPoint()).y()
        if obj is w.sidebar.title_row:
            return True
        return y < TITLE_ROW_EDGE  # the gap above the boxes, or the window base at the top

    def eventFilter(self, obj, event):
        t = event.type()
        w = self.window
        if obj is w:
            if t == QEvent.Show and not self._shown:
                self._shown = True
                QTimer.singleShot(0, self._apply_native)
            elif t == QEvent.Resize and self._shown:
                QTimer.singleShot(0, self._place_lights)
            elif t == QEvent.WindowStateChange and self._shown:
                QTimer.singleShot(0, self._apply_native)  # Qt may reset the style mask
            elif t == QEvent.ActivationChange and self._shown:
                self._place_lights()
            return False
        if obj in self._drag_hosts:
            if t == QEvent.MouseButtonPress and event.button() == Qt.LeftButton and self._draggable(obj, event):
                handle = w.windowHandle()
                if handle is not None and handle.startSystemMove():
                    return True
            elif t == QEvent.MouseButtonDblClick and event.button() == Qt.LeftButton \
                    and self._draggable(obj, event):
                self.mac.double_click()
                return True
        return False
