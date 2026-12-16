"""Dashboard-only data views (design system: RowTimeline hig-timeline, HeatGrid hig-heat).

- RowTimeline: a left-right calendar. One row per person or kind, period bars on it, today as a
  red line. Shows *who · when* only, never numbers. 14 days visible (today = fourth column),
  2 weeks before and 4 after drawn too; trackpad/wheel scrolls sideways, ‹ 오늘 › moves by a week.
- HeatGrid: rows × columns of cells holding a count (or a 완료율 %), darker = more to look
  after (orange mixed into the box at 18 · 36 · 58 · 86%), a red dot for 소진 / 기한 지남.

Both are view-only: a click hands the bar's or cell's `target` to whoever listens
(`activated`), which opens the detailed screen. Colours and sizes come from tokens only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QToolTip, QWidget

from .theme import tokens
from .widgets import _px_font

WEEKDAYS = "월화수목금토일"
# one colour per kind (the draft's legend); text in the bar names the kind too
KIND_TOKEN = {"휴가": "indigo", "당번": "teal", "일정": "gray", "스프린트": "accent", "요청": "blue",
              "주문함": "orange", "입고": "green", "예약": "pink", "공통": "purple"}


def _box() -> QColor:
    return tokens.color("region-box")


def _k(kind: str) -> QColor:
    return tokens.color(KIND_TOKEN.get(kind, kind if kind in KIND_TOKEN.values() else "gray"))


def _mixed(kind: str, t: float) -> QColor:
    return tokens.mix(_box(), _k(kind), t)


def _alpha(c: QColor, a: float) -> QColor:
    c = QColor(c)
    c.setAlphaF(c.alphaF() * a)
    return c


def span_label(a: date, b: date) -> str:
    if a == b:
        return f"{a.month}월 {a.day}일"
    if a.month == b.month:
        return f"{a.month}월 {a.day}일–{b.day}일"
    return f"{a.month}월 {a.day}일–{b.month}월 {b.day}일"


# ---- RowTimeline --------------------------------------------------------------------------
from ..core.dash_data import TBar, TRow  # noqa: E402  (the bars and rows a builder makes)


class RowTimeline(QWidget):
    """hig-timeline. Name column 112 (sticky), head 34, bar 22, lane gap 3, row pad 5."""

    activated = Signal(object)
    range_changed = Signal(str)

    NAME_W, HEAD_H, BAR_H, LANE_GAP, PAD, GROUP_H = 112, 34, 22, 3, 5, 22
    VISIBLE, BEFORE, AFTER = 14, 14, 28   # days shown; days drawn before / after the window
    LEAD = 3                              # today is the fourth column
    MAX_LANES = 2                         # a third overlapping bar becomes "+n"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[TRow] = []
        self.today = date.today()
        self.base = self.today - timedelta(days=self.LEAD)   # first visible day at offset 0
        self.offset = 0.0                                    # days scrolled from base (−14 … +14)
        self._layout: list = []      # (kind, rect/y, row, extra)
        self._hits: list[tuple[QRectF, object, str]] = []
        self._hover: object = None
        self._focus = -1
        self.empty_text = ""
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumWidth(self.NAME_W + self.VISIBLE * 24)

    # -- data ------------------------------------------------------------------------------
    def set_rows(self, rows: list[TRow], today: date | None = None) -> None:
        self.rows = list(rows)
        if today is not None and today != self.today:
            self.today = today
            self.base = today - timedelta(days=self.LEAD)
            self.offset = 0.0
        self._relayout()
        self.updateGeometry()
        self.update()
        self.range_changed.emit(self.range_label())

    def first_day(self) -> date:
        return self.base + timedelta(days=round(self.offset))

    def range_label(self) -> str:
        a = self.first_day()
        return span_label(a, a + timedelta(days=self.VISIBLE - 1))

    def step_weeks(self, n: int) -> None:
        self._scroll_to(round(self.offset / 7) * 7 + 7 * n)

    def go_today(self) -> None:
        self._scroll_to(0)

    def _scroll_to(self, off: float) -> None:
        off = max(-self.BEFORE, min(self.AFTER - self.VISIBLE, off))
        if off != self.offset:
            self.offset = off
            self.update()
            self.range_changed.emit(self.range_label())

    # -- geometry --------------------------------------------------------------------------
    def day_w(self) -> float:
        return max(24.0, (self.width() - self.NAME_W) / self.VISIBLE)

    def x_of(self, d: date) -> float:
        return self.NAME_W + ((d - self.base).days - self.offset) * self.day_w()

    @staticmethod
    def _lanes(bars: list[TBar]) -> list[list[TBar]]:
        lanes: list[list[TBar]] = []
        for b in sorted(bars, key=lambda b: (b.start, b.end)):
            for lane in lanes:
                if lane[-1].end < b.start:
                    lane.append(b)
                    break
            else:
                lanes.append([b])
        return lanes

    def _relayout(self) -> None:
        self._layout = []
        y = self.HEAD_H
        prev_group = None
        for row in self.rows:
            if row.group and row.group != prev_group:
                self._layout.append(("group", y, row, None))
                y += self.GROUP_H
            prev_group = row.group or prev_group
            lanes = self._lanes(row.bars)
            shown = lanes[: self.MAX_LANES]
            extra = lanes[self.MAX_LANES:]
            n = max(1, len(shown))
            h = 2 * self.PAD + n * self.BAR_H + (n - 1) * self.LANE_GAP
            self._layout.append(("row", y, row, (shown, extra, h)))
            y += h
        if not self.rows:
            y += 2 * self.PAD + self.BAR_H
        self._height = y + 1

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.NAME_W + self.VISIBLE * 40, getattr(self, "_height", self.HEAD_H + 40))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.NAME_W + self.VISIBLE * 24, getattr(self, "_height", self.HEAD_H + 40))

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, _w: int) -> int:  # noqa: N802
        return getattr(self, "_height", self.HEAD_H + 40)

    # -- painting --------------------------------------------------------------------------
    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        dw = self.day_w()
        box = _box()
        sep = tokens.color("separator")
        first = (self.base - timedelta(days=self.BEFORE))
        n_days = self.BEFORE + self.AFTER
        # weekends
        p.setPen(Qt.NoPen)
        for i in range(n_days):
            d = first + timedelta(days=i)
            x = self.x_of(d)
            if x + dw < self.NAME_W or x > w:
                continue
            if d.weekday() >= 5:
                p.fillRect(QRectF(x, self.HEAD_H, dw, h - self.HEAD_H), tokens.color("fill-quaternary"))
        # head: weekday 11 secondary + date 12/600, today a red 20 circle with white text
        f_wd = _px_font(self.font(), 11, 400)
        f_d = _px_font(self.font(), 12, 600, True)
        for i in range(n_days):
            d = first + timedelta(days=i)
            x = self.x_of(d)
            if x + dw < self.NAME_W or x > w:
                continue
            p.setFont(f_wd)
            p.setPen(tokens.color("label-secondary"))
            p.drawText(QRectF(x, 0, dw, 15), Qt.AlignHCenter | Qt.AlignBottom, WEEKDAYS[d.weekday()])
            r = QRectF(x + dw / 2 - 10, 14, 20, 20)
            p.setFont(f_d)
            if d == self.today:
                p.setPen(Qt.NoPen)
                p.setBrush(tokens.color("red"))
                p.drawEllipse(r)
                p.setPen(tokens.on_color("red"))
            else:
                p.setPen(tokens.color("label") if d.weekday() < 5 else tokens.color("label-secondary"))
            p.drawText(r, Qt.AlignCenter, str(d.day))
        p.setPen(QPen(sep, 1))
        p.drawLine(QPointF(0, self.HEAD_H - 0.5), QPointF(w, self.HEAD_H - 0.5))

        self._hits = []
        f_bar = _px_font(self.font(), 11.5, 500)
        f_pc = _px_font(self.font(), 11.5, 400, True)
        for kind, y, row, extra in self._layout:
            if kind == "group":
                continue
            shown, more, rh = extra
            for li, lane in enumerate(shown):
                by = y + self.PAD + li * (self.BAR_H + self.LANE_GAP)
                for b in lane:
                    self._paint_bar(p, b, by, dw, f_bar, f_pc)
            if more:
                n = sum(len(l) for l in more)
                p.setFont(_px_font(self.font(), 11, 600))
                p.setPen(tokens.color("label-secondary"))
                p.drawText(QRectF(w - 40, y + rh - self.PAD - 14, 36, 14), Qt.AlignRight | Qt.AlignVCenter, f"+{n}")
            p.setPen(QPen(sep, 1))
            p.drawLine(QPointF(0, y + rh - 0.5), QPointF(w, y + rh - 0.5))
        # today line (where now is in today's column)
        now = datetime.now()
        frac = (now.hour * 60 + now.minute) / 1440 if now.date() == self.today else 0.5
        tx = self.x_of(self.today) + frac * dw
        if tx >= self.NAME_W:
            p.setPen(Qt.NoPen)
            p.setBrush(tokens.color("red"))
            p.drawRect(QRectF(tx - 1, self.HEAD_H - 4, 2, h - self.HEAD_H + 4))
        # sticky name column on top of everything that scrolls under it
        p.fillRect(QRectF(0, 0, self.NAME_W, h), box)
        mo = self.first_day()
        p.setFont(_px_font(self.font(), 12, 600))
        p.setPen(tokens.color("label"))
        p.drawText(QRectF(2, 0, self.NAME_W - 8, self.HEAD_H - 6), Qt.AlignLeft | Qt.AlignBottom, f"{mo.month}월")
        f_name = _px_font(self.font(), 12.5, 500)
        f_me = _px_font(self.font(), 12.5, 700)
        f_sub = _px_font(self.font(), 11, 400)
        f_group = _px_font(self.font(), 11, 600)
        for kind, y, row, extra in self._layout:
            if kind == "group":
                p.fillRect(QRectF(0, y, w, self.GROUP_H), box)
                p.setFont(f_group)
                p.setPen(tokens.color("label-secondary"))
                p.drawText(QRectF(2, y, w, self.GROUP_H - 3), Qt.AlignLeft | Qt.AlignBottom, row.group)
                p.setPen(QPen(sep, 1))
                p.drawLine(QPointF(0, y + self.GROUP_H - 0.5), QPointF(w, y + self.GROUP_H - 0.5))
                continue
            rh = extra[2]
            r = QRectF(2, y, self.NAME_W - 10, rh)
            fm = QFontMetrics(f_me if row.me else f_name)
            p.setFont(f_me if row.me else f_name)
            p.setPen(tokens.color("label"))
            name = fm.elidedText(row.label, Qt.ElideRight, int(r.width()))
            p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter, name)
            used = fm.horizontalAdvance(name) + 6
            if row.sub and used < r.width() - 16:
                p.setFont(f_sub)
                p.setPen(tokens.color("label-secondary"))
                sub = QFontMetrics(f_sub).elidedText(row.sub, Qt.ElideRight, int(r.width() - used))
                p.drawText(r.adjusted(used, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, sub)
            if row.target is not None:
                self._hits.append((QRectF(0, y, self.NAME_W, rh), row.target, row.label))
            p.setPen(QPen(sep, 1))
            p.drawLine(QPointF(0, y + rh - 0.5), QPointF(self.NAME_W, y + rh - 0.5))
        if not self.rows and self.empty_text:
            p.setFont(_px_font(self.font(), 12.5, 400))
            p.setPen(tokens.color("label-secondary"))
            p.drawText(QRectF(self.NAME_W, self.HEAD_H, w - self.NAME_W, h - self.HEAD_H), Qt.AlignCenter,
                       self.empty_text)
        # keyboard focus ring
        if self.hasFocus() and 0 <= self._focus < len(self._hits):
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(tokens.color("accent"), 2))
            p.drawRoundedRect(self._hits[self._focus][0].adjusted(-1, -1, 1, 1), 6, 6)
        p.end()

    def _paint_bar(self, p: QPainter, b: TBar, by: float, dw: float, f_bar, f_pc) -> None:
        x0 = self.x_of(b.start)
        x1 = self.x_of(b.end + timedelta(days=1))
        if x1 < self.NAME_W or x0 > self.width():
            return
        cut_l = x0 < self.NAME_W
        cut_r = x1 > self.width()
        r = QRectF(max(x0, self.NAME_W) + 1.5, by, min(x1, self.width()) - max(x0, self.NAME_W) - 3, self.BAR_H)
        if r.width() <= 2:
            return
        hover = self._hover is b
        past = b.end < self.today
        k = _k(b.kind)
        p.save()
        if past:
            p.setOpacity(0.55)
        path = _round_rect(r, 5, not cut_l, not (cut_r or b.open))
        if b.next:
            p.fillPath(path, Qt.transparent)
            p.save()
            p.setClipPath(path)
            p.setPen(QPen(_alpha(k, 0.12), 4))
            step = 8
            xx = r.left() - r.height()
            while xx < r.right():
                p.drawLine(QPointF(xx, r.bottom()), QPointF(xx + r.height(), r.top()))
                xx += step
            p.restore()
            p.strokePath(path, QPen(_alpha(k, 0.55), 1))
        else:
            fill = tokens.mix(_box(), k, 0.32 if hover else 0.20)
            if b.open:
                g = QLinearGradient(r.topLeft(), r.topRight())
                g.setColorAt(0, fill)
                g.setColorAt(0.8, fill)
                g.setColorAt(1, _alpha(fill, 0.0))
                p.fillPath(path, g)
            else:
                p.fillPath(path, fill)
            if b.progress is not None and b.progress > 0:
                pr = QRectF(r.left(), r.top(), r.width() * min(1.0, b.progress), r.height())
                p.save()
                p.setClipPath(path)
                p.fillRect(pr, _alpha(k, 0.38))
                p.restore()
            pen_c = _alpha(k, 0.5)
            if b.open:
                g2 = QLinearGradient(r.topLeft(), r.topRight())
                g2.setColorAt(0, pen_c)
                g2.setColorAt(0.8, pen_c)
                g2.setColorAt(1, _alpha(pen_c, 0.0))
                p.strokePath(path, QPen(g2, 1))
            else:
                p.strokePath(path, QPen(pen_c, 1))
        # text: the label (shifted into view when the bar starts left of the window), % at the end
        days_seen = r.width() / dw
        pad = 6
        text_r = r.adjusted(pad, 0, -(pad + (6 if b.due else 0)), 0)
        if b.progress is not None and days_seen >= 3:
            pc = f"{round(100 * b.progress)}%"
            p.setFont(f_pc)
            p.setPen(tokens.color("label-secondary"))
            pw = QFontMetrics(f_pc).horizontalAdvance(pc)
            p.drawText(text_r, Qt.AlignRight | Qt.AlignVCenter, pc)
            text_r.setRight(text_r.right() - pw - 4)
        if b.text and text_r.width() > 12:
            p.setFont(f_bar)
            p.setPen(tokens.color("label"))
            p.drawText(text_r, Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(f_bar).elidedText(b.text, Qt.ElideRight, int(text_r.width())))
        p.restore()
        if b.due:
            dx = self.x_of(b.due + timedelta(days=1)) - 1.5
            if self.NAME_W < dx < self.width() + 4:
                p.save()
                p.translate(dx, by + self.BAR_H / 2)
                p.rotate(45)
                d = QRectF(-5, -5, 10, 10)
                p.setPen(QPen(_box(), 2))
                p.setBrush(tokens.color("orange" if b.late else "accent"))
                p.drawRoundedRect(d, 2, 2)
                p.restore()
        tip = b.tip or b.text
        self._hits.append((r, b, tip))

    # -- interaction -----------------------------------------------------------------------
    def _hit(self, pos) -> tuple[QRectF, object, str] | None:
        # the name column is painted last but registered after bars: check names first
        for h in reversed(self._hits):
            if h[0].contains(pos):
                return h
        return None

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        h = self._hit(e.position())
        obj = h[1] if h else None
        if obj is not self._hover:
            self._hover = obj
            self.update()
        self.setCursor(Qt.PointingHandCursor if h else Qt.ArrowCursor)
        if h and h[2]:
            QToolTip.showText(e.globalPosition().toPoint(), h[2], self)
        else:
            QToolTip.hideText()

    def leaveEvent(self, _e) -> None:  # noqa: N802
        if self._hover is not None:
            self._hover = None
            self.update()

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() != Qt.LeftButton:
            return
        h = self._hit(e.position())
        if h:
            self._open(h[1])

    def _open(self, obj) -> None:
        target = obj.target if isinstance(obj, TBar) else obj
        if target is not None:
            self.activated.emit(target)

    def wheelEvent(self, e) -> None:  # noqa: N802
        dx = e.pixelDelta().x() or (e.angleDelta().x() / 120 * 40)
        if not dx and e.modifiers() & Qt.ShiftModifier:
            dx = e.pixelDelta().y() or (e.angleDelta().y() / 120 * 40)
        if not dx:
            e.ignore()  # vertical: the page scrolls
            return
        self._scroll_to(self.offset - dx / self.day_w())
        e.accept()

    def keyPressEvent(self, e) -> None:  # noqa: N802
        k = e.key()
        if k in (Qt.Key_Right, Qt.Key_Down) and self._hits:
            self._focus = (self._focus + 1) % len(self._hits)
        elif k in (Qt.Key_Left, Qt.Key_Up) and self._hits:
            self._focus = (self._focus - 1) % len(self._hits)
        elif k in (Qt.Key_Return, Qt.Key_Enter) and 0 <= self._focus < len(self._hits):
            self._open(self._hits[self._focus][1])
        else:
            super().keyPressEvent(e)
            return
        self.update()

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        self.update()


def _round_rect(r: QRectF, rad: float, left: bool, right: bool) -> QPainterPath:
    """A rounded rect whose left / right corners can be square (the bar goes on past the edge)."""
    path = QPainterPath()
    lr = rad if left else 0
    rr = rad if right else 0
    path.moveTo(r.left() + lr, r.top())
    path.lineTo(r.right() - rr, r.top())
    if rr:
        path.arcTo(QRectF(r.right() - 2 * rr, r.top(), 2 * rr, 2 * rr), 90, -90)
    path.lineTo(r.right(), r.bottom() - rr)
    if rr:
        path.arcTo(QRectF(r.right() - 2 * rr, r.bottom() - 2 * rr, 2 * rr, 2 * rr), 0, -90)
    path.lineTo(r.left() + lr, r.bottom())
    if lr:
        path.arcTo(QRectF(r.left(), r.bottom() - 2 * lr, 2 * lr, 2 * lr), 270, -90)
    path.lineTo(r.left(), r.top() + lr)
    if lr:
        path.arcTo(QRectF(r.left(), r.top(), 2 * lr, 2 * lr), 180, -90)
    path.closeSubpath()
    return path


class TimelineNav(QWidget):
    """Header end of a timeline card: the visible range, then a small ‹ 오늘 › capsule (24)."""

    def __init__(self, timeline: RowTimeline, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("space-2"))
        self.label = QLabel(timeline.range_label())
        self.label.setObjectName("muted")
        self.label.setFont(tokens.tabular(self.label.font()))
        lay.addWidget(self.label)
        from .widgets import glass_capsule
        prev, now, nxt = QPushButton("‹"), QPushButton("오늘"), QPushButton("›")
        prev.setToolTip("한 주 앞")
        nxt.setToolTip("한 주 뒤")
        for b in (prev, now, nxt):
            b.setObjectName("toolbarButton")
            b.setFixedHeight(24)
        prev.clicked.connect(lambda: timeline.step_weeks(-1))
        nxt.clicked.connect(lambda: timeline.step_weeks(1))
        now.clicked.connect(timeline.go_today)
        cap = glass_capsule(prev, now, nxt)
        cap.setFixedHeight(28)
        lay.addWidget(cap)
        timeline.range_changed.connect(self.label.setText)


class Legend(QWidget):
    """Always-on legend: a swatch per kind (kind colour 30% on the box, 55% edge) + its name."""

    def __init__(self, kinds: list[str], parent=None):
        super().__init__(parent)
        self.kinds = list(kinds)
        self.setMinimumHeight(16)

    def set_kinds(self, kinds: list[str]) -> None:
        self.kinds = list(kinds)
        self.updateGeometry()
        self.update()

    def _font(self):
        return _px_font(self.font(), 11.5, 400)

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(self._font())
        return QSize(sum(16 + 4 + fm.horizontalAdvance(k) + 14 for k in self.kinds), 16)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = self._font()
        fm = QFontMetrics(f)
        p.setFont(f)
        x = 0.0
        for k in self.kinds:
            r = QRectF(x, 3, 16, 10)
            p.setBrush(_mixed(k, 0.30))
            p.setPen(QPen(_alpha(_k(k), 0.55), 1))
            p.drawRoundedRect(r, 3, 3)
            p.setPen(tokens.color("label-secondary"))
            tw = fm.horizontalAdvance(k)
            p.drawText(QRectF(x + 20, 0, tw + 2, 16), Qt.AlignLeft | Qt.AlignVCenter, k)
            x += 20 + tw + 14
        p.end()


# ---- HeatGrid -----------------------------------------------------------------------------
HEAT_MIX = (0.0, 0.18, 0.36, 0.58, 0.86)


def count_level(n: int) -> int:
    """count: 1 · 2 · 3–4 · 5+ → 1…4 (0 = empty)."""
    return 0 if n <= 0 else 1 if n == 1 else 2 if n == 2 else 3 if n <= 4 else 4


def ratio_level(done: int, total: int) -> int:
    """완료율: 100% unpainted, 75–99 · 50–74 · 25–49 · 0–24% → 1…4 (lower = darker)."""
    if total <= 0 or done >= total:
        return 0
    r = done / total
    return 1 if r >= .75 else 2 if r >= .5 else 3 if r >= .25 else 4


def pct(done: int, total: int) -> str:
    return f"{round(100 * done / total)}%" if total else "—"


@dataclass
class HCell:
    text: str = ""          # "" = empty cell (no text, not clickable)
    level: int = 0          # 0…4
    dot: bool = False       # red: 소진 / 기한 지남
    muted: bool = False     # 100%: text in secondary, unpainted
    tip: str = ""
    target: object = None


@dataclass
class HRow:
    label: str
    cells: list[HCell]
    total: str = ""
    total_sub: str = ""
    target: object = None
    tip: str = ""


class HeatGrid(QWidget):
    """hig-heat: cell 30 tall, min 40 wide, radius 6, gap 3, value 12/600 tabular."""

    activated = Signal(object)

    CELL_H, CELL_MIN, GAP, RAD, HEAD_H, FOOT_H = 30, 40, 3, 6, 20, 18

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cols: list[tuple[str, object]] = []
        self.rows: list[HRow] = []
        self.foot: list[str] | None = None
        self.foot_total = ""
        self.row_w = 110
        self.total_w = 56
        self._hits: list[tuple[QRectF, object, str]] = []
        self._hover = None
        self._focus = -1
        self.empty_text = ""
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def set_data(self, cols: list[tuple[str, object]], rows: list[HRow], foot: list[str] | None = None,
                 foot_total: str = "", row_w: int = 110, total_w: int = 56) -> None:
        self.cols, self.rows, self.foot, self.foot_total = list(cols), list(rows), foot, foot_total
        self.row_w, self.total_w = row_w, total_w
        self._focus = -1
        self.updateGeometry()
        self.update()

    def _height(self) -> int:
        if not self.rows:
            return self.HEAD_H + self.CELL_H
        return self.HEAD_H + len(self.rows) * (self.CELL_H + self.GAP) + (self.FOOT_H + self.GAP if self.foot else 0)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.row_w + self.total_w + max(1, len(self.cols)) * 56, self._height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.row_w + self.total_w + max(1, len(self.cols)) * (self.CELL_MIN + self.GAP), self._height())

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, _w: int) -> int:  # noqa: N802
        return self._height()

    def _cell_w(self) -> float:
        n = max(1, len(self.cols))
        return max(self.CELL_MIN, (self.width() - self.row_w - self.total_w - (n - 1) * self.GAP - 6) / n)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self._hits = []
        cw = self._cell_w()
        x0 = self.row_w
        sec = tokens.color("label-secondary")
        f_ch = _px_font(self.font(), 11, 400)
        f_rh = _px_font(self.font(), 12.5, 500)
        f_val = _px_font(self.font(), 12, 600, True)
        f_ok = _px_font(self.font(), 12, 500, True)
        f_tot = _px_font(self.font(), 12, 700, True)
        f_sub = _px_font(self.font(), 11, 400, True)
        if not self.rows:
            p.setFont(_px_font(self.font(), 12.5, 400))
            p.setPen(sec)
            p.drawText(QRectF(0, 0, self.width(), self._height()), Qt.AlignCenter, self.empty_text)
            p.end()
            return
        # column heads
        p.setFont(f_ch)
        fm = QFontMetrics(f_ch)
        for j, (label, target) in enumerate(self.cols):
            r = QRectF(x0 + j * (cw + self.GAP), 0, cw, self.HEAD_H - 2)
            p.setPen(sec)
            p.drawText(r, Qt.AlignHCenter | Qt.AlignBottom, fm.elidedText(label, Qt.ElideRight, int(cw)))
            if target is not None:
                self._hits.append((r, target, label))
        tx = x0 + len(self.cols) * (cw + self.GAP)
        p.drawText(QRectF(tx, 0, self.total_w, self.HEAD_H - 2), Qt.AlignRight | Qt.AlignBottom, "합계")
        box = _box()
        orange = tokens.color("orange")
        y = self.HEAD_H
        for row in self.rows:
            rr = QRectF(0, y, self.row_w - 8, self.CELL_H)
            p.setFont(f_rh)
            p.setPen(tokens.color("label"))
            p.drawText(rr, Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(f_rh).elidedText(row.label, Qt.ElideRight, int(rr.width())))
            if row.target is not None:
                self._hits.append((rr, row.target, row.tip or row.label))
            for j, c in enumerate(row.cells):
                r = QRectF(x0 + j * (cw + self.GAP), y, cw, self.CELL_H)
                lvl = max(0, min(4, c.level))
                fill = tokens.mix(box, orange, HEAT_MIX[lvl]) if lvl else tokens.color("fill-quaternary")
                p.setPen(Qt.NoPen)
                p.setBrush(fill)
                p.drawRoundedRect(r, self.RAD, self.RAD)
                if c.text:
                    if lvl == 4:
                        p.setPen(QColor("#1d1d1f"))  # 86% orange: dark text reads in both modes
                    else:
                        p.setPen(sec if c.muted else tokens.color("label"))
                    p.setFont(f_ok if c.muted else f_val)
                    p.drawText(r, Qt.AlignCenter, c.text)
                    self._hits.append((r, c, c.tip))
                if c.dot:
                    p.setPen(QPen(box, 1.5))
                    p.setBrush(tokens.color("red"))
                    p.drawEllipse(QRectF(r.right() - 10, r.top() + 4, 6, 6))
                if self._hover is c and c.text:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(tokens.color("accent"), 2))
                    p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), self.RAD + 1, self.RAD + 1)
            tr = QRectF(tx, y, self.total_w, self.CELL_H)
            sub_w = QFontMetrics(f_sub).horizontalAdvance(row.total_sub) + 4 if row.total_sub else 0
            if row.total_sub:
                p.setFont(f_sub)
                p.setPen(sec)
                p.drawText(tr, Qt.AlignRight | Qt.AlignVCenter, row.total_sub)
            p.setFont(f_tot)
            p.setPen(tokens.color("label"))
            p.drawText(tr.adjusted(0, 0, -sub_w, 0), Qt.AlignRight | Qt.AlignVCenter, row.total)
            y += self.CELL_H + self.GAP
        if self.foot:
            p.setFont(f_ch)
            p.setPen(sec)
            p.drawText(QRectF(0, y, self.row_w, self.FOOT_H), Qt.AlignLeft | Qt.AlignVCenter, "합계")
            for j, t in enumerate(self.foot):
                p.drawText(QRectF(x0 + j * (cw + self.GAP), y, cw, self.FOOT_H), Qt.AlignCenter, t)
            p.setFont(f_tot)
            p.setPen(tokens.color("label"))
            p.drawText(QRectF(tx, y, self.total_w, self.FOOT_H), Qt.AlignRight | Qt.AlignVCenter, self.foot_total)
        if self.hasFocus() and 0 <= self._focus < len(self._hits):
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(tokens.color("accent"), 2))
            p.drawRoundedRect(self._hits[self._focus][0].adjusted(-1, -1, 1, 1), self.RAD + 1, self.RAD + 1)
        p.end()

    def _hit(self, pos):
        return next((h for h in self._hits if h[0].contains(pos)), None)

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        h = self._hit(e.position())
        obj = h[1] if h else None
        if obj is not self._hover:
            self._hover = obj
            self.update()
        self.setCursor(Qt.PointingHandCursor if h else Qt.ArrowCursor)
        if h and h[2]:
            QToolTip.showText(e.globalPosition().toPoint(), h[2], self)
        else:
            QToolTip.hideText()

    def leaveEvent(self, _e) -> None:  # noqa: N802
        if self._hover is not None:
            self._hover = None
            self.update()

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton:
            h = self._hit(e.position())
            if h:
                self._open(h[1])

    def _open(self, obj) -> None:
        target = obj.target if isinstance(obj, HCell) else obj
        if target is not None:
            self.activated.emit(target)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        k = e.key()
        if k in (Qt.Key_Right, Qt.Key_Down) and self._hits:
            self._focus = (self._focus + 1) % len(self._hits)
        elif k in (Qt.Key_Left, Qt.Key_Up) and self._hits:
            self._focus = (self._focus - 1) % len(self._hits)
        elif k in (Qt.Key_Return, Qt.Key_Enter) and 0 <= self._focus < len(self._hits):
            self._open(self._hits[self._focus][1])
        else:
            super().keyPressEvent(e)
            return
        self.update()


class HeatScale(QWidget):
    """The four steps as small swatches with words on both ends (‘적음 … 많음’)."""

    def __init__(self, low: str = "적음", high: str = "많음", parent=None):
        super().__init__(parent)
        self.low, self.high = low, high
        self.setFixedHeight(16)

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(_px_font(self.font(), 11.5, 400))
        return QSize(fm.horizontalAdvance(self.low) + fm.horizontalAdvance(self.high) + 4 * 19 + 12, 16)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = _px_font(self.font(), 11.5, 400)
        fm = QFontMetrics(f)
        p.setFont(f)
        p.setPen(tokens.color("label-secondary"))
        lw = fm.horizontalAdvance(self.low)
        p.drawText(QRectF(0, 0, lw + 2, 16), Qt.AlignLeft | Qt.AlignVCenter, self.low)
        x = lw + 6
        p.setPen(Qt.NoPen)
        for t in HEAT_MIX[1:]:
            p.setBrush(tokens.mix(_box(), tokens.color("orange"), t))
            p.drawRoundedRect(QRectF(x, 3, 16, 10), 3, 3)
            x += 19
        p.setPen(tokens.color("label-secondary"))
        p.drawText(QRectF(x + 3, 0, fm.horizontalAdvance(self.high) + 2, 16), Qt.AlignLeft | Qt.AlignVCenter, self.high)
        p.end()
