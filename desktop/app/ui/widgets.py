"""Small shared controls drawn to the design system (tahoe style, Desktop profile)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QStackedWidget, QWidget,
)

from .theme import tokens


def glass_capsule(*buttons: QPushButton) -> QFrame:
    """A floating toolbar capsule (tahoe hig-glass-capsule): 34 tall, the buttons inside are
    transparent and 8 shorter (26); icon-only ones are round."""
    cap = QFrame()
    cap.setObjectName("glassCapsule")
    lay = QHBoxLayout(cap)
    inner = tokens.space("tahoe-toolbar-item") - tokens.space("space-2")
    pad = (tokens.space("tahoe-toolbar-item") - inner) // 2
    lay.setContentsMargins(pad, 0, pad, 0)
    lay.setSpacing(0)
    for b in buttons:
        if not b.text():
            b.setFixedWidth(inner)
        lay.addWidget(b)
    return cap


class Segmented(QFrame):
    """SegmentedControl in a glass capsule: a view switch (일 · 주 · 월 · 년), never navigation.
    The chosen segment is a raised pill with 600 text (bundle.css .hig-segmented)."""

    changed = Signal(str)

    def __init__(self, items: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self.setObjectName("glassCapsule")
        lay = QHBoxLayout(self)
        inner = tokens.space("tahoe-toolbar-item") - tokens.space("space-2")
        pad = (tokens.space("tahoe-toolbar-item") - inner) // 2
        lay.setContentsMargins(pad, 0, pad, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for key, label in items:
            b = QPushButton(label)
            b.setObjectName("segment")
            b.setCheckable(True)
            b.setMinimumWidth(2 * tokens.space("control-md"))
            b.clicked.connect(lambda _=False, k=key: self.changed.emit(k))
            self.group.addButton(b)
            self.buttons[key] = b
            lay.addWidget(b)

    def set_current(self, key: str) -> None:
        self.buttons[key].setChecked(True)


class Switch(QAbstractButton):
    """macOS switch (components/Toggle, Desktop): 38 x 22 track, accent when on, white knob.
    Use it for a change that applies at once (here: 종일 on/off)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)

    def sizeHint(self) -> QSize:
        return QSize(tokens.space("switch-width"), tokens.space("switch-height"))

    def paintEvent(self, _e) -> None:
        w, h = tokens.space("switch-width"), tokens.space("switch-height")
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(tokens.opacity("opacity-disabled"))
        y = (self.height() - h) / 2
        track = QRectF(0, y, w, h)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(tokens.fill_for_text("accent")) if self.isChecked() else tokens.color("fill-secondary"))
        p.drawRoundedRect(track, h / 2, h / 2)
        inset = 2  # bundle.css: the knob sits 2px inside the track
        d = h - 2 * inset
        x = w - inset - d if self.isChecked() else inset
        p.setBrush(QColor("white"))
        p.drawEllipse(QRectF(x, y + inset, d, d))
        if self.hasFocus():  # focus ring (Desktop)
            ring = tokens.color("accent")
            ring.setAlphaF(0.45)
            pen = p.pen()
            pen.setColor(ring)
            pen.setWidth(tokens.space("tahoe-focus-ring"))
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(track.adjusted(-1, -1, 1, 1), h / 2 + 1, h / 2 + 1)


class InspectorPanel(QWidget):
    """A page's inspector, shown in the window's inspector box while the page is open.
    The page says whether it wants the box with set_wanted() (never hide the panel itself)."""
    wanted_changed = Signal()

    def __init__(self, wanted: bool = True):
        super().__init__()
        self.wanted = wanted

    def set_wanted(self, on: bool) -> None:
        if on != self.wanted:
            self.wanted = on
            self.wanted_changed.emit()


class CurrentStack(QStackedWidget):
    """A QStackedWidget that asks for the size of the page on show only. The plain one takes the
    largest page's minimum (QStackedLayout), so one long page (a 20-person 당번 순번 list) made the
    window itself grow taller on every page. Window size never follows content (RegionLayout:
    the boxes adapt; only the inspector, and canvases that cannot fit, scroll)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.currentChanged.connect(lambda _i: self.updateGeometry())

    def sizeHint(self) -> QSize:
        w = self.currentWidget()
        return w.sizeHint() if w is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        w = self.currentWidget()
        if w is None:
            return QSize(0, 0)
        return w.minimumSizeHint().expandedTo(w.minimumSize())

    def hasHeightForWidth(self) -> bool:
        w = self.currentWidget()
        return w is not None and w.hasHeightForWidth()

    def heightForWidth(self, width: int) -> int:
        w = self.currentWidget()
        return w.heightForWidth(width) if w is not None else -1


class InspectorBox(QFrame):
    """components/RegionLayout, 띄운 상자 style: the inspector box beside the canvas box
    (region-box, the brightest face; radius 16 and a 1px region-box-edge border in QSS).
    Inner padding is the margin (20); the panels inside paint nothing. Hidden on pages
    without an inspector, so the canvas box takes the width."""

    def __init__(self):
        super().__init__()
        self.setObjectName("inspectorBox")
        from PySide6.QtWidgets import QScrollArea, QVBoxLayout
        lay = QVBoxLayout(self)
        m = tokens.space("margin")
        lay.setContentsMargins(m, m, m, m)
        # the inspector scrolls (vertical only) instead of stretching the window when its
        # content is long; the box keeps the window's height
        self.scroll = QScrollArea()
        self.scroll.setObjectName("inspectorScroll")  # paints nothing: no box on the box
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.stack = CurrentStack()
        self.scroll.setWidget(self.stack)
        lay.addWidget(self.scroll)
        self.panels: dict[int, InspectorPanel] = {}
        self.page = None
        self.setVisible(False)

    def add(self, page: QWidget, panel: InspectorPanel) -> None:
        self.panels[id(page)] = panel
        self.stack.addWidget(panel)
        panel.wanted_changed.connect(lambda: self.show_for(self.page))

    def show_for(self, page) -> None:
        self.page = page
        panel = self.panels.get(id(page))
        if panel is not None:
            if self.stack.currentWidget() is not panel:
                self.scroll.verticalScrollBar().setValue(0)
            self.stack.setCurrentWidget(panel)
            m = self.layout().contentsMargins()
            need = max(panel.minimumWidth(), panel.minimumSizeHint().width())
            from PySide6.QtWidgets import QStyle
            st = self.style()  # room for a scroll bar unless it overlays (macOS default)
            sb = 0 if st.styleHint(QStyle.SH_ScrollBar_Transient) else st.pixelMetric(QStyle.PM_ScrollBarExtent)
            self.setMinimumWidth(need + m.left() + m.right() + sb)
            self.setMaximumWidth(panel.maximumWidth() + m.left() + m.right()
                                 if panel.maximumWidth() < 10_000 else 16_777_215)
        self.setVisible(panel is not None and panel.wanted)
        fit = getattr(self, "fitted", None)
        if fit is not None:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, fit)


class CountBadge(QLabel):
    """components/Badge (Desktop): a red capsule 16 tall (min 16 wide, round), 11px 600
    tabular digits in white, over the top-end corner of a button; hidden at 0, 99+ above.
    It lives on `host` (an ancestor that does not clip it) and follows the button."""

    def __init__(self, target: QWidget, host: QWidget):
        super().__init__(host)
        self.target = target
        self.setObjectName("countBadge")
        self.setAlignment(Qt.AlignCenter)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        f = tokens.tabular(self.font())
        f.setPixelSize(tokens.type_style("mac-subheadline")["size"])  # 11
        f.setWeight(QFont.Weight(600))
        self.setFont(f)
        self.setFixedHeight(tokens.space("icon-md"))  # 16
        self.setMinimumWidth(tokens.space("icon-md"))
        for w in (target, target.parentWidget()):
            if w is not None:
                w.installEventFilter(self)
        self.set_count(0)

    def set_count(self, n: int) -> None:
        self.setText("99+" if n > 99 else str(n))
        self.adjustSize()
        self.setVisible(n > 0 and self.target.isVisible())
        self._place()

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        if event.type() in (QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.LayoutRequest):
            self._place()
        return False

    def _place(self) -> None:
        t = self.target
        if t.parentWidget() is None:
            return
        corner = t.mapTo(self.parentWidget(), t.rect().topRight())
        h = self.height()
        x = corner.x() - self.width() + h // 2  # its centre sits near the button's corner
        y = max(0, corner.y() - h // 2 + 2)
        self.move(x, y)
        self.raise_()


def fit_select(combo) -> None:
    """Select (no box): the control is as wide as the chosen value, so the value sits right
    against its select-cap; the popup still fits the longest choice."""
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QSizePolicy, QStyle, QStyleOptionComboBox

    def fit(*_):
        combo.ensurePolished()  # use the stylesheet font, not the default one
        fm = QFontMetrics(combo.font())
        need = fm.horizontalAdvance(combo.currentText()) + 2
        if combo.count() and not combo.itemIcon(combo.currentIndex()).isNull():
            need += combo.iconSize().width() + tokens.space("space-1")  # a calendar's color dot
        w = need + 3 * tokens.space("space-1") + tokens.space("select-cap")
        # the style decides how much of the control the value may use; grow by what it holds back
        opt = QStyleOptionComboBox()
        combo.initStyleOption(opt)
        opt.rect = QRect(0, 0, w, max(combo.height(), tokens.space("control-md")))
        field = combo.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, combo)
        combo.setFixedWidth(w + max(0, need - field.width()))
        view = combo.view()
        longest = max((fm.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())), default=0)
        view.setMinimumWidth(longest + 3 * tokens.space("control-pad"))

    combo.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    combo.currentIndexChanged.connect(fit)
    # items often arrive with the combo's signals blocked; fit again once the value is set
    later = lambda *_: QTimer.singleShot(0, combo, fit)  # noqa: E731
    combo.model().rowsInserted.connect(later)
    combo.model().modelReset.connect(later)
    combo.model().rowsRemoved.connect(later)
    fit()


class FlowLayout(QLayout):
    """Lays its widgets out in rows and wraps them, like text (chips)."""

    def __init__(self, parent=None, spacing: int | None = None):
        super().__init__(parent)
        self._items = []
        gap = tokens.space("gap-tight") if spacing is None else spacing
        self.setSpacing(gap)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, w: int) -> int:
        return self._lay(QRectF(0, 0, w, 0).toRect(), True)

    def setGeometry(self, rect) -> None:
        super().setGeometry(rect)
        self._lay(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        return s

    def _lay(self, rect, test: bool) -> int:
        x, y, line = rect.x(), rect.y(), 0
        gap = self.spacing()
        for it in self._items:
            hint = it.sizeHint()
            if x + hint.width() > rect.right() + 1 and line > 0:
                x, y, line = rect.x(), y + line + gap, 0
            if not test:
                from PySide6.QtCore import QRect, QPoint
                it.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + gap
            line = max(line, hint.height())
        return y + line - rect.y()


class ElidedLabel(QLabel):
    """One line that ends in … when it does not fit (the full text is the tooltip)."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setMinimumWidth(1)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 (Qt name)
        self._full = text or ""
        self.setToolTip(self._full)
        self._elide()

    def text(self) -> str:  # the full text, not the elided one
        return self._full

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.ElideRight, max(1, self.width()))
        QLabel.setText(self, shown)

    def sizeHint(self):  # noqa: N802
        s = super().sizeHint()
        return QSize(min(s.width(), self.fontMetrics().horizontalAdvance(self._full) + 2), s.height())


class PeoplePicker(QWidget):
    """사람 (several): a token per chosen person (✕ takes them out) and a ＋ button that opens
    the member list with check marks. Nobody chosen = the lab's (전체 미팅)."""

    changed = Signal()

    def __init__(self, parent=None, empty_text: str = "전체 미팅 (담당자 없음)", compact: bool = False,
                 inline_add: bool = True):
        super().__init__(parent)
        self.inline_add = inline_add  # False: the caller puts add_btn ("＋ 추가") at its row's end
        self._names: list[str] = []
        self._choices: list[str] = []
        self._color = lambda n: tokens.raw("accent")
        self._single = False
        self.empty_text = empty_text
        self.compact = compact
        self.flow = FlowLayout(self, spacing=tokens.space("gap-tight"))
        from PySide6.QtWidgets import QToolButton
        self.add_btn = QToolButton()
        self.add_btn.setObjectName("peopleAdd")
        self.add_btn.setToolTip("사람 고르기 · 여러 명을 고를 수 있습니다")
        self.add_btn.setAutoRaise(True)
        if inline_add:
            self.add_btn.setText("＋")
            self.add_btn.setFixedSize(tokens.space("control-sm"), tokens.space("control-sm"))
        else:
            self.add_btn.setText("＋ 추가")
            self.add_btn.setProperty("label", True)
            self.add_btn.setFixedHeight(tokens.space("control-sm"))
        self.add_btn.clicked.connect(self._open_menu)
        self._render()

    # ---- data ---------------------------------------------------------------------------
    def set_choices(self, names: list[str], color=None) -> None:
        self._choices = [n for n in names if n]
        if color is not None:
            self._color = color
        self._render()

    def set_single(self, on: bool) -> None:
        """One person only (휴가 is counted per person); extra names stay but are flagged."""
        self._single = on

    def set_people(self, names: list[str]) -> None:
        out = []
        for n in names:
            n = (n or "").strip()
            if n and n not in out:
                out.append(n)
        if out != self._names:
            self._names = out
            self._render()

    def people(self) -> list[str]:
        return list(self._names)

    def toggle(self, name: str) -> None:
        if name in self._names:
            self._names.remove(name)
        else:
            self._names.append(name)
        self._render()
        self.changed.emit()

    def clear_people(self) -> None:
        if self._names:
            self._names = []
            self._render()
            self.changed.emit()

    # ---- view -----------------------------------------------------------------------------
    def _render(self) -> None:
        while self.flow.count():
            it = self.flow.takeAt(0)
            w = it.widget()
            if w is not None and w is not self.add_btn:
                w.deleteLater()
        for n in self._names:
            self.flow.addWidget(self._token(n))
        if not self._names:
            lab = QLabel(self.empty_text)
            lab.setObjectName("muted")
            self.flow.addWidget(lab)
        if self.inline_add:
            self.flow.addWidget(self.add_btn)
        self.updateGeometry()

    def _token(self, name: str) -> QWidget:
        from PySide6.QtWidgets import QToolButton
        t = QFrame()
        t.setObjectName("personToken")
        h = QHBoxLayout(t)
        h.setContentsMargins(tokens.space("space-2"), 3, 3, 3)
        h.setSpacing(tokens.space("space-1") + 2)
        dot = QLabel()
        d = tokens.space("space-2")
        dot.setFixedSize(d, d)
        dot.setStyleSheet(f"background:{self._color(name)};border-radius:{d // 2}px")
        h.addWidget(dot)
        lab = QLabel(name + ("" if name in self._choices or not self._choices else " (구성원 아님)"))
        h.addWidget(lab)
        x = QToolButton()
        x.setObjectName("tokenRemove")
        x.setText("✕")
        x.setAutoRaise(True)
        x.setFixedSize(tokens.space("space-4"), tokens.space("space-4"))
        x.setToolTip(f"{name} 빼기")
        x.clicked.connect(lambda _=False, n=name: self.toggle(n))
        h.addWidget(x)
        return t

    def _open_menu(self) -> None:
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        for n in self._choices + [n for n in self._names if n not in self._choices]:
            a = menu.addAction(n)
            a.setCheckable(True)
            a.setChecked(n in self._names)
            a.triggered.connect(lambda _=False, n=n: self.toggle(n))
        if self._choices:
            menu.addSeparator()
        menu.addAction("모두 빼기 (전체 미팅)", self.clear_people).setEnabled(bool(self._names))
        menu.exec(self.add_btn.mapToGlobal(self.add_btn.rect().bottomLeft()))

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, w: int) -> int:  # noqa: N802
        return self.flow.heightForWidth(w)


# ---- shared page pieces (design system: PageLayout, Card, List, StatusIndicator, EmptyState) ----
# Screens only assemble these; the look lives here and in base.qss, once.

class PageHeader(QWidget):
    """PageLayout title block: L1 title (22/700) and a meta line (12 secondary, where the data
    lives at its end) at the top-left of the canvas, page actions at the row's end (one
    prominent at most), and a second row for filters and view switches (hidden while empty).
    The global capsules are not here: they sit at the window's top-right (RegionLayout 전역 아이콘)."""

    _all: "list[PageHeader]" = []
    place = ""  # 위치 이름, shown at the end of every page's meta

    def __init__(self, title: str = "", meta: str = "", parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QVBoxLayout
        self.setObjectName("pageHeader")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(tokens.space("space-3"))
        row = QHBoxLayout()
        row.setSpacing(tokens.space("space-2"))
        self.title = QLabel(title)
        self.title.setObjectName("pageTitle")
        self.meta = ElidedLabel()
        self.meta.setObjectName("pageMeta")
        row.addWidget(self.title, 0, Qt.AlignBaseline)
        row.addSpacing(tokens.space("space-1"))
        row.addWidget(self.meta, 1, Qt.AlignBaseline)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(tokens.space("space-2"))
        row.addLayout(self.actions)
        v.addLayout(row)
        self.filters = QWidget()
        self.filter_row = QHBoxLayout(self.filters)
        self.filter_row.setContentsMargins(0, 0, 0, 0)
        self.filter_row.setSpacing(tokens.space("space-2"))
        self.filter_row.addStretch(1)
        self.filters.setVisible(False)
        v.addWidget(self.filters)
        self._meta = meta
        self._show_meta()
        PageHeader._all.append(self)
        self.destroyed.connect(lambda *_a, me=self: PageHeader._all.remove(me) if me in PageHeader._all else None)

    def set_title(self, text: str) -> None:
        self.title.setText(text)

    def set_meta(self, text: str) -> None:
        self._meta = text or ""
        self._show_meta()

    # a page's old `self.sub` label can be the header itself: setText / text = the meta
    def setText(self, text: str) -> None:  # noqa: N802
        self.set_meta(text)

    def text(self) -> str:
        return self._meta

    def _show_meta(self) -> None:
        self.meta.setText(" · ".join(p for p in (self._meta, PageHeader.place) if p))

    def add_action(self, w: QWidget) -> QWidget:
        self.actions.addWidget(w)
        return w

    def add_filter(self, w: QWidget) -> QWidget:
        """Second row, from the start: filters, segments, date steppers."""
        self.filter_row.insertWidget(self.filter_row.count() - 1, w)
        self.filters.setVisible(True)
        return w

    @classmethod
    def set_place(cls, text: str) -> None:
        cls.place = text or ""
        for h in list(cls._all):
            try:
                h._show_meta()
            except RuntimeError:  # deleted on the C++ side
                cls._all.remove(h)


class EmptyState(QWidget):
    """EmptyState: a symbol, one title line, one line of help and at most one button, centred
    with its middle at 40% of the area's height."""

    def __init__(self, symbol: str = "tray", title: str = "", text: str = "", action: str = "", parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QVBoxLayout
        from .theme import icons
        self.setObjectName("emptyState")
        v = QVBoxLayout(self)
        v.setContentsMargins(tokens.space("margin"), tokens.space("space-4"), tokens.space("margin"),
                             tokens.space("space-4"))
        v.setSpacing(tokens.space("space-2"))
        v.addStretch(2)
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignCenter)
        self._symbol = symbol
        self.icon.setPixmap(icons.pixmap(symbol, tokens.text("label-tertiary", "region-box", large=True),
                                         size=tokens.space("space-6") if _has("space-6") else 24))
        v.addWidget(self.icon)
        self.title = QLabel(title)
        self.title.setObjectName("emptyTitle")
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setWordWrap(True)
        v.addWidget(self.title)
        self.text = QLabel(text)
        self.text.setObjectName("emptyText")
        self.text.setAlignment(Qt.AlignCenter)
        self.text.setWordWrap(True)
        self.text.setVisible(bool(text))
        v.addWidget(self.text)
        self.button = QPushButton(action)
        self.button.setVisible(bool(action))
        v.addWidget(self.button, 0, Qt.AlignHCenter)
        v.addStretch(3)

    def set(self, title: str, text: str = "", action: str | None = None, symbol: str | None = None) -> None:
        self.title.setText(title)
        self.text.setText(text)
        self.text.setVisible(bool(text))
        if action is not None:
            self.button.setText(action)
            self.button.setVisible(bool(action))
        if symbol and symbol != self._symbol:
            from .theme import icons
            self._symbol = symbol
            self.icon.setPixmap(icons.pixmap(symbol, tokens.text("label-tertiary", "region-box", large=True),
                                             size=24))


def _has(space_name: str) -> bool:
    try:
        tokens.space(space_name)
        return True
    except Exception:  # noqa: BLE001
        return False


class Card(QFrame):
    """Card + SectionHeader: a header row (title 15/600, a count in secondary next to it and
    one plain '모두 보기' at the end), then the body. The content is pinned to the top: when
    a neighbour in the same row is taller, the spare height goes below the content, never
    between the header and the table. An EmptyState replaces the body while there is nothing."""

    action = Signal()

    def __init__(self, title: str = "", action_text: str = "", fill: bool = False, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QStackedWidget, QVBoxLayout
        self.setObjectName("card")
        outer = QVBoxLayout(self)
        pad = tokens.space("card-pad")
        outer.setContentsMargins(pad, pad, pad, pad)
        outer.setSpacing(tokens.space("space-3"))
        head = QHBoxLayout()
        head.setSpacing(tokens.space("space-2"))
        self.title = QLabel(title)
        self.title.setObjectName("sectionTitle")
        self.count = QLabel()
        self.count.setObjectName("cardCount")
        self.count.setFont(tokens.tabular(self.count.font()))
        self.count.setVisible(False)
        head.addWidget(self.title)
        head.addWidget(self.count)
        head.addStretch(1)
        self.head = head
        self.action_btn = QPushButton(action_text)
        self.action_btn.setObjectName("plain")
        self.action_btn.setVisible(bool(action_text))
        self.action_btn.clicked.connect(self.action.emit)
        head.addWidget(self.action_btn)
        self.header = QWidget()
        self.header.setLayout(head)
        head.setContentsMargins(0, 0, 0, 0)
        self.header.setVisible(bool(title or action_text))
        outer.addWidget(self.header)
        self.content = QWidget()
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(tokens.space("space-2"))
        self.empty = EmptyState()
        self.empty.setVisible(False)
        outer.addWidget(self.content, 1 if fill else 0)
        outer.addWidget(self.empty, 1 if fill else 0)
        if not fill:
            outer.addStretch(1)  # pinned to the top

    def add(self, w: QWidget, stretch: int = 0) -> QWidget:
        self.body.addWidget(w, stretch)
        return w

    def add_header_widget(self, w: QWidget) -> QWidget:
        """Extra controls at the header's end, before the plain action."""
        self.head.insertWidget(self.head.count() - 1, w)
        self.header.setVisible(True)
        return w

    def set_title(self, text: str) -> None:
        self.title.setText(text)
        self.header.setVisible(True)

    def set_count(self, n: int | str | None) -> None:
        self.count.setText("" if n is None else (f"{n:,}" if isinstance(n, int) else str(n)))
        self.count.setVisible(n is not None and str(n) != "")

    def set_empty(self, on: bool, title: str = "", text: str = "", action: str | None = None,
                  symbol: str | None = None) -> None:
        if on:
            self.empty.set(title, text, action if action is not None else "", symbol)
        self.empty.setVisible(on)
        self.content.setVisible(not on)


class StatTile(QFrame):
    """Card variant 수치 (StatTile): a label (12 secondary, with a status dot when the number is
    a state), the value (22/600 tabular) and a footnote. No value shows as '—'."""

    def __init__(self, label: str, state: str | None = None, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QVBoxLayout
        self.setObjectName("card")
        self.setProperty("tile", True)
        lay = QVBoxLayout(self)
        pad = tokens.space("card-pad")
        lay.setContentsMargins(pad, pad - 2, pad, pad - 2)
        lay.setSpacing(tokens.space("space-1"))
        head = QHBoxLayout()
        head.setSpacing(tokens.space("gap-tight"))
        self.state = state
        self.dot = QLabel()
        self.dot.setVisible(bool(state))
        head.addWidget(self.dot)
        self.label = QLabel(label)
        self.label.setObjectName("tileLabel")
        head.addWidget(self.label, 1)
        lay.addLayout(head)
        self.value = QLabel("—")
        self.value.setObjectName("tileValue")
        self.value.setFont(tokens.tabular(self.value.font()))
        lay.addWidget(self.value)
        self.sub = QLabel("")
        self.sub.setObjectName("tileNote")
        self.sub.setWordWrap(True)
        lay.addWidget(self.sub)
        self.title = self.label  # older name (KpiCard)

    def set(self, value: str | None, sub: str = "") -> None:
        if self.state:
            from .table_model import state_dot
            self.dot.setPixmap(state_dot(self.state).pixmap(tokens.space("icon-sm")))
        self.value.setText(value if value not in (None, "") else "—")
        self.sub.setText(sub)
        self.sub.setVisible(bool(sub))

    def set_label(self, text: str) -> None:
        self.label.setText(text)


def status_color(name: str) -> QColor:
    """Status colors (StatusIndicator): gray idle, blue/orange working, green done, red problem."""
    return tokens.color(name)


class StatusLabel(QWidget):
    """StatusIndicator: a color dot and the word in `label` color (the color is never the only cue)."""

    def __init__(self, text: str = "", color: str = "gray", parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(tokens.space("gap-tight"))
        self.dot = QLabel()
        self.text = QLabel(text)
        self.text.setObjectName("statusText")
        h.addWidget(self.dot)
        h.addWidget(self.text)
        h.addStretch(1)
        self.set(text, color)

    def set(self, text: str, color: str = "gray") -> None:
        self.text.setText(text)
        self.dot.setPixmap(status_dot(color).pixmap(tokens.space("icon-sm")))


_STATUS_DOTS: dict = {}


def status_dot(color: str):
    """A QIcon dot in a named system color (for table cells and list rows)."""
    key = (color, tokens.theme())
    if key not in _STATUS_DOTS:
        from .table_model import _dot
        _STATUS_DOTS[key] = _dot(tokens.color(color), tokens.space("space-2"), tokens.space("icon-sm"))
    return _STATUS_DOTS[key]


def status_item(text: str, color: str):
    """A table cell that shows StatusIndicator: dot icon + the word in label color."""
    from PySide6.QtWidgets import QTableWidgetItem
    it = QTableWidgetItem(text)
    it.setIcon(status_dot(color))
    return it


# ---- List (Desktop): rows 28 · two lines 40 · three lines ------------------------------------
ROLE_META = Qt.UserRole + 11      # second line (12 secondary)
ROLE_PREVIEW = Qt.UserRole + 12   # third line (12 secondary, one line, …)
ROLE_TRAIL = Qt.UserRole + 13     # at the end of the first line (tabular, secondary)
ROLE_PIN = Qt.UserRole + 14       # pinned: an orange pin symbol before the title


def _list_delegate_cls():
    from PySide6.QtWidgets import QStyle, QStyledItemDelegate

    class ListDelegate(QStyledItemDelegate):
        """Paints List rows: highlight inset 4 with radius 5, hover 6%, selection accent 16% with
        the title in 600; text padded row-pad (10); no separators."""

        def __init__(self, view):
            super().__init__(view)
            self.view = view

        def sizeHint(self, option, index):
            return QSize(option.rect.width(), self.view.row_height())

        def paint(self, p, option, index):
            from PySide6.QtCore import QRect
            from PySide6.QtGui import QFontMetrics
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            inset = tokens.space("space-1")
            r = option.rect.adjusted(inset, 1, -inset, -1)
            selected = bool(option.state & QStyle.State_Selected)
            hover = bool(option.state & QStyle.State_MouseOver)
            if selected or hover:
                p.setPen(Qt.NoPen)
                p.setBrush(tokens.selection() if selected else tokens.hover())
                rad = tokens.radius("list-row")
                p.drawRoundedRect(QRectF(r), rad, rad)
            pad = tokens.space("row-pad")
            x = r.left() + pad
            right = r.right() - pad
            icon = index.data(Qt.DecorationRole)
            pin = bool(index.data(ROLE_PIN))
            label = tokens.color("label")
            face = "region-box"
            second = tokens.text("label-secondary", face)
            title_font = QFont(option.font)
            title_font.setPixelSize(tokens.type_style("mac-body")["size"])
            title_font.setWeight(QFont.Weight(600 if (selected or self.view.variant == "three") else 400))
            small = QFont(option.font)
            small.setPixelSize(tokens.type_style("mac-callout")["size"])
            lines = {"row": 1, "two": 2, "three": 3}[self.view.variant]
            fm_t, fm_s = QFontMetrics(title_font), QFontMetrics(small)
            content_h = fm_t.height() + (lines - 1) * (fm_s.height() + 2)
            y = r.top() + (r.height() - content_h) // 2
            isz = tokens.space("icon-md")
            if icon is not None and not (hasattr(icon, "isNull") and icon.isNull()):
                from PySide6.QtGui import QIcon
                ic = icon if isinstance(icon, QIcon) else QIcon(icon)
                ic.paint(p, QRect(x, y + (fm_t.height() - isz) // 2, isz, isz))
                x += isz + tokens.space("gap-tight")
            trail = index.data(ROLE_TRAIL) or ""
            if trail:
                f = tokens.tabular(QFont(small))
                p.setFont(f)
                p.setPen(second)
                tw = QFontMetrics(f).horizontalAdvance(trail)
                p.drawText(QRect(right - tw, y, tw, fm_t.height()), Qt.AlignVCenter | Qt.AlignRight, trail)
                right -= tw + tokens.space("space-2")
            lines_x = x  # the second and third lines start under the title, not under the pin
            if pin:
                from .theme import icons
                pm = icons.pixmap("pin.fill", tokens.color("orange"), size=tokens.space("icon-sm"))
                p.drawPixmap(x, y + (fm_t.height() - tokens.space("icon-sm")) // 2, pm)
                x += tokens.space("icon-sm") + tokens.space("space-1")
            p.setFont(title_font)
            p.setPen(label)
            title = str(index.data(Qt.DisplayRole) or "")
            p.drawText(QRect(x, y, right - x, fm_t.height()), Qt.AlignVCenter | Qt.AlignLeft,
                       fm_t.elidedText(title, Qt.ElideRight, max(0, right - x)))
            full_right = r.right() - pad
            yy = y + fm_t.height() + 2
            p.setFont(small)
            p.setPen(second)
            for role in (ROLE_META, ROLE_PREVIEW)[: lines - 1]:
                t = str(index.data(role) or "").replace("\n", " ")
                p.drawText(QRect(lines_x, yy, full_right - lines_x, fm_s.height()), Qt.AlignVCenter | Qt.AlignLeft,
                           fm_s.elidedText(t, Qt.ElideRight, max(0, full_right - lines_x)))
                yy += fm_s.height() + 2
            p.restore()

    return ListDelegate


class ListView(__import__("PySide6.QtWidgets", fromlist=["QListWidget"]).QListWidget):
    """components/List (Desktop). variant 'row' = one line 28, 'two' = title + meta 40,
    'three' = title + meta + a one-line preview with 10 above and below.
    Items: text = title, ROLE_META / ROLE_PREVIEW / ROLE_TRAIL / ROLE_PIN, an icon (16) if any."""

    HEIGHTS = {"row": "row", "two": "settings-row"}

    def __init__(self, variant: str = "row", parent=None):
        super().__init__(parent)
        self.variant = variant
        self.setObjectName("listView")
        self.setFrameShape(QFrame.NoFrame)
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setItemDelegate(_list_delegate_cls()(self))
        self.setVerticalScrollMode(self.ScrollMode.ScrollPerPixel)

    def row_height(self) -> int:
        if self.variant == "three":
            from PySide6.QtGui import QFontMetrics
            t = QFont(self.font())
            t.setPixelSize(tokens.type_style("mac-body")["size"])
            s = QFont(self.font())
            s.setPixelSize(tokens.type_style("mac-callout")["size"])
            return QFontMetrics(t).height() + 2 * (QFontMetrics(s).height() + 2) + 2 * tokens.space("row-pad")
        return tokens.space(self.HEIGHTS[self.variant])

    def add_row(self, title: str, meta: str = "", preview: str = "", trail: str = "", data=None,
                icon=None, pinned: bool = False):
        from PySide6.QtWidgets import QListWidgetItem
        it = QListWidgetItem(title)
        it.setData(ROLE_META, meta)
        it.setData(ROLE_PREVIEW, preview)
        it.setData(ROLE_TRAIL, trail)
        it.setData(ROLE_PIN, pinned)
        if icon is not None:
            it.setIcon(icon)
        if data is not None:
            it.setData(Qt.UserRole, data)
        tip = " · ".join(x for x in (title, meta) if x)
        it.setToolTip(tip)
        self.addItem(it)
        return it

    def fit_height(self, rows: int | None = None) -> None:
        """As tall as its rows (a list inside a card that should not scroll)."""
        n = self.count() if rows is None else rows
        self.setFixedHeight(max(1, n) * self.row_height() + 2)


# ---- 주문 세 갈래 (design system: UnitDots · MonthDots · StageTrack · Ring · LaneBoard) -------------
# Drawn with theme tokens only; the screens hand in plain data and never subclass these.
def _px_font(base: QFont, px: float, weight: int = 400, tabular_digits: bool = False) -> QFont:
    f = tokens.tabular(base) if tabular_digits else QFont(base)
    f.setPixelSize(int(round(px)))
    f.setWeight(QFont.Weight(weight))
    return f


class UnitDots(QWidget):
    """UnitDots: one dot per thing. items = [(color token or None, faded, fresh)]: a token fills
    the dot (faded = 35%, e.g. 입고 7일), None draws an empty place (a 1.5 label-tertiary line
    inside the dot), fresh = a thin ring outside. Diameter 7 (md) / 10 (lg), gap 3; wraps."""

    SIZES = {"md": 7, "lg": 10}
    GAP = 3

    def __init__(self, items=None, size: str = "md", parent=None):
        super().__init__(parent)
        self.d = self.SIZES.get(size, 7)
        self.items: list[tuple] = []
        self.unit = "개"
        self.set_items(items or [])

    def set_items(self, items, tooltip: str | None = None) -> None:
        self.items = [tuple(it) + (False,) * (3 - len(tuple(it))) if isinstance(it, (tuple, list)) else (it, False, False)
                      for it in items]
        self.setToolTip(tooltip if tooltip is not None else f"{len(self.items)}{self.unit}")
        self.setVisible(bool(self.items))
        self.updateGeometry()
        self.update()

    def _step(self) -> int:
        return self.d + self.GAP

    def _cols(self, width: int) -> int:
        return max(1, (max(width, self.d) + self.GAP) // self._step())

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, w: int) -> int:  # noqa: N802
        rows = max(1, -(-len(self.items) // self._cols(w)))
        return rows * self._step() - self.GAP + 2

    def sizeHint(self) -> QSize:  # noqa: N802
        n = max(1, len(self.items))
        return QSize(min(n, 30) * self._step() - self.GAP + 2, self.heightForWidth(min(n, 30) * self._step()))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.d + 2, self.d + 2)

    def paintEvent(self, _e) -> None:  # noqa: N802
        from PySide6.QtGui import QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cols = self._cols(self.width() - 2)
        for i, (tok, faded, fresh) in enumerate(self.items):
            x = 1 + (i % cols) * self._step()
            y = 1 + (i // cols) * self._step()
            r = QRectF(x, y, self.d, self.d)
            if tok:
                c = tokens.color(tok)
                if faded:
                    c.setAlphaF(c.alphaF() * 0.35)
                p.setPen(Qt.NoPen)
                p.setBrush(c)
                p.drawEllipse(r)
                if fresh:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(tokens.color(tok), 1))
                    p.drawEllipse(r.adjusted(-1.5, -1.5, 1.5, 1.5))
            else:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(tokens.color("label-tertiary"), 1.5))
                p.drawEllipse(r.adjusted(0.75, 0.75, -0.75, -0.75))
        p.end()


class MonthDots(QWidget):
    """MonthDots: a month as 7 columns (월…일) of 12px dots, gap 5, weekday heads 10px.
    marks: {day: 'in' | 'late' | 'away' | 'off'}; 출근 green, 지각 orange, 휴가·출장 indigo empty
    circle, 오늘 an accent ring, 주말/쉬는 날 ('off') clear, days still to come (and no mark) fill."""

    D, GAP, HEAD = 12, 5, 10
    HEADS = "월화수목금토일"

    def __init__(self, year: int, month: int, marks: dict | None = None, today=None, parent=None):
        super().__init__(parent)
        self.set_month(year, month, marks or {}, today)

    def set_month(self, year: int, month: int, marks: dict, today=None) -> None:
        import calendar
        from datetime import date as _date
        self.year, self.month, self.marks = year, month, dict(marks)
        self.today = today or _date.today()
        self.first_col = _date(year, month, 1).weekday()
        self.days = calendar.monthrange(year, month)[1]
        self.rows = -(-(self.first_col + self.days) // 7)
        self.setFixedSize(self.sizeHint())
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        step = self.D + self.GAP
        return QSize(7 * step - self.GAP + 2, self.HEAD + self.GAP + self.rows * step - self.GAP + 2)

    def paintEvent(self, _e) -> None:  # noqa: N802
        from datetime import date as _date
        from PySide6.QtGui import QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        step = self.D + self.GAP
        p.setFont(_px_font(self.font(), self.HEAD, 500))
        p.setPen(tokens.color("label-secondary"))
        for i, h in enumerate(self.HEADS):
            p.drawText(QRectF(1 + i * step - 2, 0, self.D + 4, self.HEAD + 2), Qt.AlignCenter, h)
        top = self.HEAD + self.GAP + 1
        for day in range(1, self.days + 1):
            k = self.first_col + day - 1
            r = QRectF(1 + (k % 7) * step, top + (k // 7) * step, self.D, self.D)
            mark = self.marks.get(day, "")
            d = _date(self.year, self.month, day)
            p.setPen(Qt.NoPen)
            if mark == "in":
                p.setBrush(tokens.color("green"))
                p.drawEllipse(r)
            elif mark == "late":
                p.setBrush(tokens.color("orange"))
                p.drawEllipse(r)
            elif mark == "away":
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(tokens.color("indigo"), 1.5))
                p.drawEllipse(r.adjusted(0.75, 0.75, -0.75, -0.75))
            elif mark != "off":
                p.setBrush(tokens.color("fill"))
                p.drawEllipse(r)
            if d == self.today:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(tokens.color("accent"), 1.5))
                p.drawEllipse(r.adjusted(-2, -2, 2, 2))
        p.end()


STAGES = ("요청", "주문함", "입고됨")
STAGE_TOKEN = {"요청": "blue", "주문함": "orange", "입고됨": "green"}


class StageTrack(QWidget):
    """StageTrack: 요청 · 주문함 · 입고됨 as three 7px dots joined by 9×1.5 lines (39 wide);
    up to the current stage in that stage's color, the rest fill. 취소: all fill."""

    DOT, LINE, H = 7, 9, 1.5
    WIDTH = 3 * 7 + 2 * 9

    def __init__(self, state: str = "요청", parent=None):
        super().__init__(parent)
        self.setFixedSize(self.WIDTH, self.DOT + 2)
        self.set_state(state)

    def set_state(self, state: str) -> None:
        self.state = state
        self.setToolTip(state)
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        at = STAGES.index(self.state) if self.state in STAGES else -1
        on = tokens.color(STAGE_TOKEN.get(self.state, "gray"))
        off = tokens.color("fill")
        y = 1
        for i in range(3):
            x = i * (self.DOT + self.LINE)
            p.setBrush(on if i <= at else off)
            p.drawEllipse(QRectF(x, y, self.DOT, self.DOT))
            if i < 2:
                p.setBrush(on if i + 1 <= at else off)
                p.drawRect(QRectF(x + self.DOT, y + (self.DOT - self.H) / 2, self.LINE, self.H))
        p.end()


class Ring(QWidget):
    """Ring: a 5px round-capped arc on a fill track; accent (warning: orange); text 12/700 inside."""

    STROKE = 5

    def __init__(self, value: float = 0, maximum: float = 1, text: str = "", warning: bool = False,
                 diameter: int = 40, parent=None):
        super().__init__(parent)
        self.setFixedSize(diameter, diameter)
        self.set_value(value, maximum, text, warning)

    def set_value(self, value: float, maximum: float, text: str = "", warning: bool = False) -> None:
        self.value, self.maximum, self.text, self.warning = value, maximum, text, warning
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        from PySide6.QtGui import QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self.STROKE
        r = QRectF(s / 2, s / 2, self.width() - s, self.height() - s)
        p.setPen(QPen(tokens.color("fill"), s, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(r)
        frac = max(0.0, min(1.0, (self.value / self.maximum) if self.maximum else 0.0))
        if frac > 0:
            p.setPen(QPen(tokens.color("orange" if self.warning else "accent"), s, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(r, 90 * 16, -int(round(frac * 360 * 16)))
        p.setPen(tokens.color("label"))
        p.setFont(_px_font(self.font(), 12, 700, True))
        p.drawText(self.rect(), Qt.AlignCenter, self.text)
        p.end()


# ---- 출퇴근 통계 (2026-12-16): WeekBars · TimeBands · YearGrid --------------------------------
HOUR_ALPHA = (0.0, 0.3, 0.55, 0.8, 1.0)  # attendance.hours_level 0…4 → accent strength


class WeekBars(QWidget):
    """WeekBars: one accent bar per week, value (hours) 10 above, label 10 below; the last bar
    may be 'partial' (the week still running) at 35%. bars = [(label, minutes, partial)]."""

    LABEL = 14

    def __init__(self, height: int = 120, parent=None):
        super().__init__(parent)
        self.bars: list[tuple[str, int, bool]] = []
        self.setMinimumHeight(height)

    def set_bars(self, bars) -> None:
        self.bars = [tuple(b) for b in bars]
        self.setToolTip("\n".join(f"{b[0]} 주 · {b[1] / 60:.1f}시간" + (" (진행 중)" if b[2] else "")
                                  for b in self.bars))
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(max(1, len(self.bars)) * 34, self.minimumHeight())

    def paintEvent(self, _e) -> None:  # noqa: N802
        if not self.bars:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n = len(self.bars)
        slot = self.width() / n
        top, base = self.LABEL, self.height() - self.LABEL
        hi = max(max(b[1] for b in self.bars), 60 * 40)
        f = _px_font(self.font(), 10, 400, True)
        p.setFont(f)
        sec = tokens.color("label-secondary")
        p.setPen(tokens.color("separator"))
        p.drawLine(0, int(base) + 1, self.width(), int(base) + 1)
        for i, (label, mins, partial) in enumerate(self.bars):
            bw = min(26.0, slot * 0.6)
            x = i * slot + (slot - bw) / 2
            h = (base - top - 2) * mins / hi
            c = tokens.color("accent")
            if partial:
                c.setAlphaF(0.35)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            if h > 0:
                p.drawRoundedRect(QRectF(x, base - h, bw, h), 3, 3)
            p.setPen(sec)
            p.drawText(QRectF(i * slot, base - h - self.LABEL, slot, self.LABEL), Qt.AlignHCenter | Qt.AlignBottom,
                       f"{mins / 60:.0f}" if mins else "")
            p.drawText(QRectF(i * slot, base + 2, slot, self.LABEL), Qt.AlignHCenter | Qt.AlignTop, label)
        p.end()


class TimeBands(QWidget):
    """TimeBands: one row per day, a bar from clock-in to clock-out on a 06:00 → 03:00 (next day)
    axis; on time accent, late orange, still open (근무 중 / 퇴근 없음) a dashed outline, 휴가 a fill
    across. A dashed line marks the late deadline. rows = [(day, start, end, kind, text)] with
    start/end in minutes after midnight (end may pass 1440); kind ontime | late | open | away | none."""

    A0, SPAN = 360, 1260
    ROW, GAP, HEAD, DAY_W, TEXT_W = 16, 5, 14, 56, 150

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[tuple] = []
        self.deadline: int | None = None
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().Policy.Fixed)

    def set_rows(self, rows, deadline: int | None = None) -> None:
        self.rows, self.deadline = list(rows), deadline
        self.setFixedHeight(self.sizeHint().height())
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(480, self.HEAD + max(1, len(self.rows)) * (self.ROW + self.GAP))

    def _x(self, minutes: float, x0: float, w: float) -> float:
        return x0 + max(0.0, min(1.0, (minutes - self.A0) / self.SPAN)) * w

    def paintEvent(self, _e) -> None:  # noqa: N802
        from PySide6.QtGui import QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        x0 = self.DAY_W + 8
        w = max(40.0, self.width() - x0 - self.TEXT_W - 8)
        sec = tokens.color("label-secondary")
        p.setFont(_px_font(self.font(), 10, 400, True))
        p.setPen(sec)
        for h in range(6, 28, 3):
            x = self._x(h * 60, x0, w)
            p.drawText(QRectF(x - 14, 0, 28, self.HEAD - 2), Qt.AlignCenter, f"{h % 24:02d}")
        f_row = _px_font(self.font(), 12, 400, True)
        y = self.HEAD
        for day, start, end, kind, text in self.rows:
            p.setFont(f_row)
            p.setPen(sec)
            p.drawText(QRectF(0, y, self.DAY_W, self.ROW), Qt.AlignLeft | Qt.AlignVCenter, day)
            track = QRectF(x0, y, w, self.ROW)
            p.setPen(Qt.NoPen)
            p.setBrush(tokens.color("fill-tertiary"))
            p.drawRoundedRect(track, 4, 4)
            col = tokens.color("orange" if kind == "late" else "accent")
            if kind == "away":
                p.setBrush(tokens.color("fill-secondary"))
                p.drawRoundedRect(track, 4, 4)
            elif start is not None:
                a = self._x(start, x0, w)
                b = self._x(end, x0, w) if end is not None else a + 8
                r = QRectF(a, y, max(4.0, b - a), self.ROW)
                if kind == "open":
                    pen = QPen(col, 1.5, Qt.DashLine)
                    p.setPen(pen)
                    p.setBrush(Qt.NoBrush)
                    p.drawRoundedRect(r.adjusted(0.75, 0.75, -0.75, -0.75), 4, 4)
                else:
                    p.setBrush(col)
                    p.drawRoundedRect(r, 4, 4)
            if self.deadline is not None:
                x = self._x(self.deadline, x0, w)
                p.setPen(QPen(tokens.color("label-tertiary"), 1, Qt.DashLine))
                p.drawLine(int(x), int(y) - 2, int(x), int(y + self.ROW) + 2)
            p.setPen(tokens.color("orange") if kind == "late" else (sec if kind in ("away", "none") else tokens.color("label")))
            p.drawText(QRectF(x0 + w + 8, y, self.TEXT_W, self.ROW), Qt.AlignLeft | Qt.AlignVCenter, text)
            y += self.ROW + self.GAP
        p.end()


class YearGrid(QWidget):
    """YearGrid: 53 weeks × 7 days (월…일), one rounded square a day, colored by work hours
    (attendance.hours_level → accent strength); 휴가 etc. fill with a tertiary line, a clock-in
    without clock-out a dashed accent outline, days to come left blank. Month names on top,
    월·수·금 on the left; a hover shows the day."""

    GAP, LEFT, TOP = 2, 18, 13

    def __init__(self, parent=None):
        super().__init__(parent)
        from datetime import date as _date
        self.first = _date.today()
        self.today = _date.today()
        self.days: dict = {}
        self.setMouseTracking(True)

    def set_days(self, first, days: dict, today) -> None:
        self.first, self.days, self.today = first, dict(days), today
        self.updateGeometry()
        self.update()

    def _cell(self, w: int | None = None) -> int:
        w = self.width() if w is None else w
        return max(7, min(13, (w - self.LEFT) // 53 - self.GAP))

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, w: int) -> int:  # noqa: N802
        return self.TOP + 7 * (self._cell(w) + self.GAP)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.LEFT + 53 * 12, self.heightForWidth(self.LEFT + 53 * 12))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.LEFT + 53 * 9, self.heightForWidth(self.LEFT + 53 * 9))

    def _date(self, col: int, row: int):
        from datetime import timedelta as _td
        return self.first + _td(days=col * 7 + row)

    def paintEvent(self, _e) -> None:  # noqa: N802
        from PySide6.QtGui import QPen
        from ..core.attendance import hours_level
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = self._cell()
        step = c + self.GAP
        sec = tokens.color("label-secondary")
        p.setFont(_px_font(self.font(), 9, 400))
        p.setPen(sec)
        for row, name in ((0, "월"), (2, "수"), (4, "금")):
            p.drawText(QRectF(0, self.TOP + row * step, self.LEFT - 2, c), Qt.AlignLeft | Qt.AlignVCenter, name)
        last_month = None
        for col in range(53):
            d0 = self._date(col, 0)
            if d0.month != last_month:
                p.setPen(sec)
                p.drawText(QRectF(self.LEFT + col * step, 0, 40, self.TOP - 2), Qt.AlignLeft | Qt.AlignBottom,
                           f"{d0.month}월")
                last_month = d0.month
            for row in range(7):
                d = self._date(col, row)
                if d > self.today:
                    continue
                r = QRectF(self.LEFT + col * step, self.TOP + row * step, c, c)
                v = self.days.get(d)
                if v == "open":
                    p.setPen(QPen(tokens.color("accent"), 1.2, Qt.DashLine))
                    p.setBrush(Qt.NoBrush)
                    p.drawRoundedRect(r.adjusted(0.6, 0.6, -0.6, -0.6), 2, 2)
                    continue
                if v == "away":
                    p.setPen(QPen(tokens.color("label-tertiary"), 1.2))
                    p.setBrush(tokens.color("fill-secondary"))
                    p.drawRoundedRect(r.adjusted(0.6, 0.6, -0.6, -0.6), 2, 2)
                    continue
                lvl = hours_level(v if isinstance(v, int) else None)
                if lvl:
                    col_c = tokens.color("accent")
                    col_c.setAlphaF(HOUR_ALPHA[lvl])
                else:
                    col_c = tokens.color("fill-tertiary")
                p.setPen(Qt.NoPen)
                p.setBrush(col_c)
                p.drawRoundedRect(r, 2, 2)
                if d == self.today:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(tokens.color("label"), 1))
                    p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), 3, 3)
        p.end()

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        from PySide6.QtWidgets import QToolTip
        from ..core.attendance import hours_text
        step = self._cell() + self.GAP
        pos = e.position()
        col, row = int((pos.x() - self.LEFT) // step), int((pos.y() - self.TOP) // step)
        if not (0 <= col < 53 and 0 <= row < 7) or self._date(col, row) > self.today:
            QToolTip.hideText()
            return
        d = self._date(col, row)
        v = self.days.get(d)
        what = {"open": "퇴근 기록 없음", "away": "휴가 · 출장"}.get(v) if isinstance(v, str) else (
            hours_text(v) if v else "기록 없음")
        QToolTip.showText(e.globalPosition().toPoint(),
                          f"{d.month}월 {d.day}일 ({'월화수목금토일'[d.weekday()]}) · {what}", self)


class HourScale(QWidget):
    """The legend under YearGrid: 없음 · 8시간 미만 · 8–9.5 · 9.5–11 · 11시간 이상 · 휴가."""

    ITEMS = ((0, "없음"), (1, "8시간 미만"), (2, "8–9.5"), (3, "9.5–11"), (4, "11시간 이상"), ("away", "휴가"))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(14)

    def sizeHint(self) -> QSize:  # noqa: N802
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(_px_font(self.font(), 11, 400))
        return QSize(sum(10 + 4 + fm.horizontalAdvance(t) + 10 for _k, t in self.ITEMS), 14)

    def paintEvent(self, _e) -> None:  # noqa: N802
        from PySide6.QtGui import QFontMetrics, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = _px_font(self.font(), 11, 400)
        fm = QFontMetrics(f)
        p.setFont(f)
        x = 0.0
        for k, t in self.ITEMS:
            r = QRectF(x, 2, 10, 10)
            if k == "away":
                p.setPen(QPen(tokens.color("label-tertiary"), 1.2))
                p.setBrush(tokens.color("fill-secondary"))
            elif k:
                c = tokens.color("accent")
                c.setAlphaF(HOUR_ALPHA[k])
                p.setPen(Qt.NoPen)
                p.setBrush(c)
            else:
                p.setPen(Qt.NoPen)
                p.setBrush(tokens.color("fill-tertiary"))
            p.drawRoundedRect(r, 2, 2)
            p.setPen(tokens.color("label-secondary"))
            tw = fm.horizontalAdvance(t)
            p.drawText(QRectF(x + 14, 0, tw + 2, 14), Qt.AlignLeft | Qt.AlignVCenter, t)
            x += 14 + tw + 10
        p.end()


class _LaneRow(QWidget):
    """One order in a lane: name 12.5/500 + StageTrack at the end; then '<요청자> 요청 · 11/7 주문'
    (11 secondary) + 'n일째' at the end (red 600 when warn)."""
    clicked = Signal(str)

    def __init__(self, row: dict, parent=None):
        from PySide6.QtWidgets import QVBoxLayout
        super().__init__(parent)
        self.rid = row.get("id", "")
        self.setCursor(Qt.PointingHandCursor)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(1)
        top = QHBoxLayout()
        top.setSpacing(tokens.space("space-2"))
        name = ElidedLabel(row.get("title", ""))
        name.setFont(_px_font(self.font(), 12.5, 500))
        name.setStyleSheet(f"color: {tokens.css(tokens.color('label'))};")
        top.addWidget(name, 1)
        top.addWidget(StageTrack(row.get("state", "요청")), 0, Qt.AlignVCenter)
        v.addLayout(top)
        bottom = QHBoxLayout()
        bottom.setSpacing(tokens.space("space-2"))
        sub = ElidedLabel(row.get("sub", ""))
        sub.setFont(_px_font(self.font(), 11))
        sub.setStyleSheet(f"color: {tokens.css(tokens.text('label-secondary', 'region-box'))};")
        bottom.addWidget(sub, 1)
        trail = QLabel(row.get("trail", ""))
        warn = bool(row.get("warn"))
        trail.setFont(_px_font(self.font(), 11, 600 if warn else 400, True))
        trail.setStyleSheet(f"color: {tokens.css(tokens.text('red' if warn else 'label-secondary', 'region-box'))};")
        bottom.addWidget(trail)
        v.addLayout(bottom)
        self.setToolTip(row.get("tooltip", ""))

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.rid)
            e.accept()
            return
        super().mouseReleaseEvent(e)


class LaneColumn(QFrame):
    """One lane: head (icon 16 + title 13/600), the big number 28/700 tabular + an 11px memo,
    UnitDots, up to `rows` orders and '외 N건'. 0 → the number in label-tertiary + one empty line.
    Clicking the column toggles it (accent 10% fill)."""
    clicked = Signal(str)
    open_order = Signal(str)

    def __init__(self, group: dict, rows: int = 3, parent=None):
        from PySide6.QtWidgets import QVBoxLayout
        from .theme import icons
        super().__init__(parent)
        self.key = group.get("key", "")
        self.selected = False
        self.setObjectName("laneColumn")
        self.setCursor(Qt.PointingHandCursor)
        v = QVBoxLayout(self)
        v.setContentsMargins(tokens.space("space-3"), tokens.space("space-2"), tokens.space("space-3"),
                             tokens.space("space-2"))
        v.setSpacing(tokens.space("space-2"))
        head = QHBoxLayout()
        head.setSpacing(tokens.space("gap-tight"))
        ic = QLabel()
        ic.setPixmap(icons.pixmap(group.get("icon", "tray"), tokens.text("label-secondary", "region-box"), size=16))
        head.addWidget(ic)
        title = ElidedLabel(group.get("title", ""))
        title.setFont(_px_font(self.font(), 13, 600))
        title.setStyleSheet(f"color: {tokens.css(tokens.color('label'))};")
        head.addWidget(title, 1)
        v.addLayout(head)
        count = int(group.get("count", 0))
        num_row = QHBoxLayout()
        num_row.setSpacing(tokens.space("space-2"))
        self.number = QLabel(str(count))
        self.number.setFont(_px_font(self.font(), 28, 700, True))
        self.number.setStyleSheet(f"color: {tokens.css(tokens.color('label' if count else 'label-tertiary'))};")
        num_row.addWidget(self.number, 0, Qt.AlignBottom)
        memo = QLabel(group.get("memo", ""))
        memo_warn = bool(group.get("memo_warn"))
        memo.setFont(_px_font(self.font(), 11, 600 if memo_warn else 400))
        memo.setStyleSheet(f"color: {tokens.css(tokens.text('red' if memo_warn else 'label-secondary', 'region-box'))};")
        memo.setVisible(bool(group.get("memo")))
        num_row.addWidget(memo, 0, Qt.AlignBottom)
        num_row.addStretch(1)
        v.addLayout(num_row)
        self.dots = UnitDots(group.get("dots", []))
        self.dots.set_items(group.get("dots", []), group.get("dots_tip"))
        v.addWidget(self.dots)
        items = list(group.get("rows", []))
        for r in items[:rows]:
            w = _LaneRow(r)
            w.clicked.connect(self.open_order.emit)
            v.addWidget(w)
        if len(items) > rows:
            more = QLabel(f"외 {len(items) - rows}건")
            more.setFont(_px_font(self.font(), 11))
            more.setStyleSheet(f"color: {tokens.css(tokens.text('label-secondary', 'region-box'))};")
            v.addWidget(more)
        if not count and not items:
            empty = QLabel(group.get("empty", "없습니다"))
            empty.setFont(_px_font(self.font(), 11))
            empty.setWordWrap(True)
            empty.setStyleSheet(f"color: {tokens.css(tokens.text('label-secondary', 'region-box'))};")
            v.addWidget(empty)
        v.addStretch(1)
        self.set_selected(False)

    def set_selected(self, on: bool) -> None:
        self.selected = on
        bg = tokens.css(tokens.tint("accent", 0.10)) if on else "transparent"
        self.setStyleSheet(f"#laneColumn {{ background: {bg}; border: none; border-radius: {tokens.radius('field')}px; }}")

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.key)
            return
        super().mouseReleaseEvent(e)


class LaneBoard(QFrame):
    """LaneBoard: one box with three lanes (진행 중 · 내 요청 · 들어온 요청) split by 1px separators,
    padding 14/16. variant 'board' draws its own box; 'card' sits inside a dashboard card.
    groups: [{key, title, icon, count, memo, memo_warn, dots, dots_tip, rows, empty}].
    lane_clicked(key) toggles a lane (lane_clicked('') when it is let go); open_order(id) for a row."""
    lane_clicked = Signal(str)
    open_order = Signal(str)

    def __init__(self, groups=None, variant: str = "board", rows: int = 3, parent=None):
        super().__init__(parent)
        self.variant, self.rows = variant, rows
        self.selected = ""
        self.columns: dict[str, LaneColumn] = {}
        self.setObjectName("laneBoard")
        self.lay = QHBoxLayout(self)
        if variant == "board":
            self.lay.setContentsMargins(16, 14, 16, 14)
            self.setStyleSheet(f"#laneBoard {{ background: {tokens.css(tokens.color('region-box'))}; "
                               f"border: 1px solid {tokens.css(tokens.color('separator'))}; "
                               f"border-radius: {tokens.radius('group')}px; }}")
        else:
            self.lay.setContentsMargins(0, 0, 0, 0)
            self.setStyleSheet("#laneBoard { background: transparent; border: none; }")
        self.lay.setSpacing(tokens.space("space-2"))
        self.set_groups(groups or [])

    def set_groups(self, groups) -> None:
        while self.lay.count():
            w = self.lay.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.columns = {}
        for i, g in enumerate(groups):
            if i:
                sep = QFrame()
                sep.setFixedWidth(1)
                sep.setStyleSheet(f"background: {tokens.css(tokens.color('separator'))}; border: none;")
                self.lay.addWidget(sep)
            col = LaneColumn(g, self.rows)
            col.clicked.connect(self._clicked)
            col.open_order.connect(self.open_order.emit)
            self.columns[col.key] = col
            self.lay.addWidget(col, 1)
        if self.selected not in self.columns:
            self.selected = ""
        for k, c in self.columns.items():
            c.set_selected(k == self.selected)

    def select(self, key: str) -> None:
        self.selected = key if key in self.columns else ""
        for k, c in self.columns.items():
            c.set_selected(k == self.selected)

    def _clicked(self, key: str) -> None:
        self.select("" if key == self.selected else key)
        self.lane_clicked.emit(self.selected)
