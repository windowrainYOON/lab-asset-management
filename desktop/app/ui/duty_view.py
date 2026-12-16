"""당번 inspector (2026-12-04 draft v8): the 방식 card and the 순번 boxes beside the month
calendar (components: SettingsPane, SegmentedControl, NumberInput + Stepper, Select, Card,
List rows 28, DragDrop, StatusIndicator plain; Desktop profile, tahoe style).

    방식                                   순번                      ＋ 사람
    ╭ 단위   [주|날짜|필요할 때] ╮         ╭ ⋮⋮ 2      ● 지금  11/30–12/6 ╮
    │ 주기        [ 1 주마다 ▴▾] │         │ ⋮⋮ (나) 나        ✓ 12/4    12/21–27 │
    │ 한 번에     [ 2 명    ▴▾] │         │ ⋮⋮ (박) 박서준                        │
    ╰───────────────────────────╯         ╰──────────────────────────────────────╯
                                           ↺ 3번 다음은 1번

The boxes run top → bottom in turn order. A box holds `per_turn` people. Drag a person to another
box (a full box swaps the two), or a box by its number grip to another place: the turn on now
stays, the turns after it are laid out again. Every drag has a menu path (right click) and a
keyboard path (Space on a focused row, ↑ ↓, Space)."""
from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QDate, QLocale, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox, QDateEdit, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from ..core import work as W
from .inset import InsetGroup, inset_title
from .theme import icons, tokens
from .widgets import InspectorPanel, Segmented

DRAG_START = 4
REPEATS = [("daily", "매일"), ("weekdays", "평일"), ("every", "N일마다"), ("monthly", "매달")]


def _font(style: str, weight: int | None = None) -> QFont:
    st = tokens.type_style(style)
    f = QFont()
    f.setPixelSize(st["size"])
    f.setWeight(QFont.Weight(weight or st["weight"]))
    return f


def md(d: date) -> str:
    return f"{d.month}/{d.day}"


def span_text(p: W.WorkProject, t: W.WorkTask) -> str:
    s = W.turn_span(p, t)
    if s is None:
        return ""
    a, b = s
    if p.unit == "week":
        return f"{md(a)}–{b.day if a.month == b.month else md(b)}"
    if p.unit == "date":
        return f"{md(a)} {'월화수목금토일'[a.weekday()]}"
    return md(a)


# ---- the 순번 boxes (one painted widget: the drag shows a lifted copy, no OS drag) --------------
class TurnList(QWidget):
    person_moved = Signal(str, int, str)   # person, target box, before (a name in that box or "")
    group_moved = Signal(int, int)         # box from, box to
    checked = Signal(str, str, bool)       # task id, person, on
    take_over = Signal(str)                # person
    remove_person = Signal(str)

    ROW = 28

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.project: W.WorkProject | None = None
        self.tasks: list[W.WorkTask] = []
        self.me = ""
        self._items: list[dict] = []      # layout: cards and rows with their rects
        self._buttons: list[tuple[QRectF, callable]] = []
        self._press = None                # (pos, kind, payload)
        self._drag = None                 # {"kind", "payload", "pos", "target"}
        self._focus = None                # keyboard: ("person", name) or ("group", i)
        self._lifted = False

    # -- data --
    def set_data(self, project: W.WorkProject | None, tasks: list[W.WorkTask], me: str = "") -> None:
        self.project, self.tasks, self.me = project, tasks, me
        self._relayout()

    def _cur(self):
        return W.current_next(self.tasks, self.project.id)[0] if self.project else None

    def group_info(self, i: int, g: list[str]) -> dict:
        """Status, the next dates and each person's check for box i."""
        p = self.project
        cur = self._cur()
        open_ = [t for t in W.of_project(self.tasks, p.id) if not t.done]
        mine = [t for t in open_ if t.people and t.people[0] in g]
        done = [t for t in W.of_project(self.tasks, p.id) if t.done and t.people and t.people[0] in g]
        now = cur is not None and bool(cur.people) and cur.people[0] in g
        info = {"now": now, "task": cur if now else None, "dates": [], "checks": {}, "note": "", "next": False}
        if now:
            info["checks"] = cur.checks()
        if p.unit == "asneeded":
            nxt = W.next_group(p, cur) if cur else []
            info["next"] = bool(nxt) and g == nxt and not now
            if now and cur.day:
                days = (date.today() - cur.day).days + 1
                info["note"] = f"{md(cur.day)}부터 {days}일째"
            elif info["next"]:
                info["note"] = "다음"
            elif done:
                last = done[-1]
                end = W._iso(last.done_at)
                info["note"] = f"{md(last.day)} → {md(end)}" if last.day and end else ""
        else:
            info["dates"] = [span_text(p, t) for t in mine[:2]]
        return info

    def _relayout(self) -> None:
        self._items = []
        p = self.project
        y = 0.0
        if p is None:
            self.setFixedHeight(1)
            self.update()
            return
        groups = p.groups()
        gap = tokens.space("space-3")
        for i, g in enumerate(groups):
            info = self.group_info(i, g)
            head = QRectF(0, y, self.width(), self.ROW)
            rows = []
            ry = y + self.ROW
            for name in g:
                rows.append((name, QRectF(0, ry, self.width(), self.ROW)))
                ry += self.ROW
            card = QRectF(0, y, self.width(), ry - y + tokens.space("space-1"))
            self._items.append({"i": i, "group": g, "card": card, "head": head, "rows": rows, "info": info})
            y = card.bottom() + gap
        y += self.ROW  # ↺ footer
        self.setFixedHeight(int(max(self.ROW, y)))
        self.update()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._relayout()

    def sizeHint(self) -> QSize:
        return QSize(280, self.height())

    # -- painting --
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self._buttons = []
        if self.project is None:
            return
        drag = self._drag if self._lifted else None
        for it in self._items:
            lifted_group = drag and drag["kind"] == "group" and drag["payload"] == it["i"]
            p.setOpacity(0.35 if lifted_group else 1.0)
            self._paint_card(p, it, drag)
            p.setOpacity(1.0)
        # ↺ footer
        n = len(self._items)
        if n:
            last = self._items[-1]["card"].bottom() + tokens.space("space-3")
            p.setFont(_font("mac-footnote"))
            p.setPen(tokens.text("label-secondary", "region-box"))
            text = "필요할 때 완료하면 다음 순번으로 넘어가요" if self.project.unit == "asneeded" else f"↺ {n}번 다음은 1번"
            p.drawText(QRectF(tokens.space("space-2"), last, self.width(), self.ROW), Qt.AlignLeft | Qt.AlignVCenter, text)
        if drag:
            self._paint_target(p, drag)
            self._paint_lifted(p, drag)
        p.end()

    def _paint_card(self, p: QPainter, it: dict, drag) -> None:
        bg = tokens.color("region-box")
        card = it["card"]
        info = it["info"]
        rad = tokens.radius("group")
        fill = tokens.mix(bg, tokens.color("label"), 0.05)
        if info["now"]:
            fill = tokens.mix(bg, tokens.color("accent"), 0.16)
        path = QPainterPath()
        path.addRoundedRect(card, rad, rad)
        p.fillPath(path, fill)
        if drag and drag.get("target", {}).get("card") == it["i"]:
            p.fillPath(path, tokens.tint("accent", 0.08))
            p.setPen(QPen(tokens.color("accent"), 2))
            p.drawPath(path)
        pad = tokens.space("row-pad")
        head = it["head"]
        label = tokens.color("label")
        sec = tokens.text("label-secondary", "region-box")
        # header: grip · number · (status) ………… dates
        self._grip(p, QRectF(head.left() + pad - 4, head.top(), 12, head.height()))
        p.setFont(_font("mac-body", 600))
        p.setPen(label)
        p.drawText(QRectF(head.left() + pad + 12, head.top(), 28, head.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   str(it["i"] + 1))
        x = head.left() + pad + 40
        if info["now"]:
            x = self._status(p, x, head, "지금", "accent")
        elif info.get("next"):
            x = self._status(p, x, head, "다음", "gray")
        right = head.right() - pad
        p.setFont(tokens.tabular(_font("mac-callout")))
        p.setPen(sec)
        if info["dates"]:
            txt = "  ·  ".join(info["dates"])
            p.drawText(QRectF(x, head.top(), right - x, head.height()), Qt.AlignRight | Qt.AlignVCenter, txt)
        elif info["note"] and not info["now"] and not info.get("next"):
            p.drawText(QRectF(x, head.top(), right - x, head.height()), Qt.AlignRight | Qt.AlignVCenter, info["note"])
        elif info["note"] and info["now"]:
            p.drawText(QRectF(x, head.top(), right - x, head.height()), Qt.AlignRight | Qt.AlignVCenter, info["note"])
        # people rows
        for name, r in it["rows"]:
            lifted = drag and drag["kind"] == "person" and drag["payload"] == name
            p.setOpacity(0.35 if lifted else p.opacity())
            tgt = drag and drag.get("target", {}).get("swap") == name
            if tgt:
                rr = r.adjusted(4, 1, -4, -1)
                pp = QPainterPath()
                pp.addRoundedRect(rr, tokens.radius("value"), tokens.radius("value"))
                p.fillPath(pp, tokens.tint("accent", 0.08))
                p.setPen(QPen(tokens.color("accent"), 2))
                p.drawPath(pp)
            focus = self._focus == ("person", name) and self.hasFocus()
            if focus:
                rr = r.adjusted(4, 1, -4, -1)
                p.setPen(QPen(tokens.color("accent"), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(rr, tokens.radius("value"), tokens.radius("value"))
            self._grip(p, QRectF(r.left() + pad - 4, r.top(), 12, r.height()))
            # avatar: first letter in a 20 circle
            av = QRectF(r.left() + pad + 14, r.center().y() - 10, 20, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(tokens.mix(bg, tokens.color("label"), 0.12))
            p.drawEllipse(av)
            p.setPen(label)
            p.setFont(_font("mac-footnote", 600))
            p.drawText(av, Qt.AlignCenter, name[:1])
            nx = av.right() + tokens.space("space-2")
            p.setFont(_font("mac-body", 600 if name == self.me else None))
            p.drawText(QRectF(nx, r.top(), r.width() / 2, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       "나" if name == self.me else name)
            end = r.right() - pad
            # trailing: ✓ date, or the as-needed buttons
            ck = info["checks"].get(name) if info["now"] else None
            if ck is not None and ck != "" or (ck == "" and name in info["checks"]):
                d = W._iso(ck) if ck else None
                p.setFont(tokens.tabular(_font("mac-callout")))
                p.setPen(label)
                p.drawText(QRectF(nx, r.top(), end - nx, r.height()), Qt.AlignRight | Qt.AlignVCenter,
                           "✓ " + (md(d) if d else "완료"))
            elif info["now"] and self.project.unit == "asneeded" and info["task"] is not None:
                t = info["task"]
                end = self._button(p, end, r, "완료", "tinted", lambda t=t, n=name: self.checked.emit(t.id, n, True))
            elif info.get("next") and self.project.unit == "asneeded" and name == self.me:
                self._button(p, end, r, "이어받기", "gray", lambda n=name: self.take_over.emit(n))
            p.setOpacity(1.0)

    def _status(self, p, x, head, text, color) -> float:
        d = tokens.space("space-2")
        p.setPen(Qt.NoPen)
        p.setBrush(tokens.color(color))
        p.drawEllipse(QRectF(x, head.center().y() - d / 2, d, d))
        p.setPen(tokens.color("label"))
        p.setFont(_font("mac-callout"))
        w = QFontMetrics(p.font()).horizontalAdvance(text)
        p.drawText(QRectF(x + d + 4, head.top(), w + 2, head.height()), Qt.AlignLeft | Qt.AlignVCenter, text)
        return x + d + 4 + w + tokens.space("space-3")

    def _button(self, p, end, r, text, style, fn) -> float:
        f = _font("mac-callout", 600 if style == "tinted" else None)
        w = QFontMetrics(f).horizontalAdvance(text) + 2 * tokens.space("space-2")
        h = 20
        rect = QRectF(end - w, r.center().y() - h / 2, w, h)
        path = QPainterPath()
        path.addRoundedRect(rect, h / 2, h / 2)
        if style == "tinted":
            p.fillPath(path, tokens.tint("accent", 0.16))
            p.setPen(tokens.text("accent", "region-box"))
        else:
            p.fillPath(path, tokens.mix(tokens.color("region-box"), tokens.color("label"), 0.10))
            p.setPen(tokens.color("label"))
        p.setFont(f)
        p.drawText(rect, Qt.AlignCenter, text)
        self._buttons.append((rect, fn))
        return rect.left() - tokens.space("space-2")

    def _grip(self, p: QPainter, r: QRectF) -> None:
        p.setPen(Qt.NoPen)
        p.setBrush(tokens.text("label-secondary", "region-box"))
        cx, cy = r.center().x(), r.center().y()
        for dx in (-2, 2):
            for dy in (-4, 0, 4):
                p.drawEllipse(QPointF(cx + dx, cy + dy), 1.1, 1.1)

    def _paint_target(self, p: QPainter, drag) -> None:
        tg = drag.get("target") or {}
        if "line" in tg:  # 2px insertion line with a 6 circle at its start
            y = tg["line"]
            c = tokens.color("accent")
            p.setPen(QPen(c, 2))
            p.drawLine(QPointF(8, y), QPointF(self.width() - 4, y))
            p.setPen(QPen(c, 2))
            p.setBrush(tokens.color("region-box"))
            p.drawEllipse(QPointF(5, y), 3, 3)

    def _paint_lifted(self, p: QPainter, drag) -> None:
        """The lifted copy: 1.02× with a floating shadow, following the pointer."""
        src = drag["rect"]
        dy = drag["pos"].y() - drag["start"].y()
        r = QRectF(src.left(), src.top() + dy, src.width(), src.height())
        c = r.center()
        r = QRectF(c.x() - r.width() * 1.02 / 2, c.y() - r.height() * 1.02 / 2, r.width() * 1.02, r.height() * 1.02)
        for k, a in ((6, 0.06), (3, 0.08)):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, int(255 * a)))
            p.drawRoundedRect(r.adjusted(-k / 2, 0, k / 2, k), tokens.radius("group") + 2, tokens.radius("group") + 2)
        path = QPainterPath()
        path.addRoundedRect(r, tokens.radius("value"), tokens.radius("value"))
        p.fillPath(path, tokens.color("region-box"))
        p.setPen(QPen(tokens.color("separator"), 1))
        p.drawPath(path)
        p.setPen(tokens.color("label"))
        p.setFont(_font("mac-body", 600))
        label = drag["label"]
        p.drawText(r.adjusted(tokens.space("row-pad") + 14, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, label)

    # -- hit tests --
    def _at(self, pos: QPointF):
        for it in self._items:
            if it["head"].contains(pos):
                return ("group", it["i"], it["head"])
            for name, r in it["rows"]:
                if r.contains(pos):
                    return ("person", name, r)
            if it["card"].contains(pos):
                return ("card", it["i"], it["card"])
        return None

    def _target(self, pos: QPointF, drag) -> dict:
        if drag["kind"] == "group":
            # the line between boxes nearest the pointer
            best, idx = None, 0
            gap = tokens.space("space-3") / 2
            edges = [(it["card"].top() - gap, it["i"]) for it in self._items]
            if self._items:
                edges.append((self._items[-1]["card"].bottom() + gap, len(self._items)))
            for y, i in edges:
                d = abs(pos.y() - y)
                if best is None or d < best:
                    best, idx = d, i
            y = next((e[0] for e in edges if e[1] == idx), 0)
            return {"line": y, "dst": idx}
        name = drag["payload"]
        p = self.project
        k = max(1, p.per_turn)
        for it in self._items:
            if not it["card"].adjusted(0, -6, 0, 6).contains(pos):
                continue
            g = it["group"]
            same = name in g
            if not same and len(g) >= k:
                hit = next((n for n, r in it["rows"] if r.contains(pos)), g[-1])
                return {"card": None, "swap": hit, "box": it["i"], "before": hit}
            # insertion line before the row under the pointer (or at the end)
            for n, r in it["rows"]:
                if pos.y() < r.center().y():
                    return {"line": r.top(), "box": it["i"], "before": n}
            last = it["rows"][-1][1] if it["rows"] else it["head"]
            return {"line": last.bottom(), "box": it["i"], "before": ""}
        return {}

    # -- mouse --
    def mousePressEvent(self, e) -> None:
        pos = e.position()
        for rect, fn in self._buttons:
            if rect.contains(pos):
                fn()
                return
        hit = self._at(pos)
        if hit and e.button() == Qt.LeftButton and hit[0] in ("group", "person"):
            self._press = (pos, hit)
            self._focus = (hit[0], hit[1])
            self.update()

    def mouseMoveEvent(self, e) -> None:
        pos = e.position()
        hover_btn = any(r.contains(pos) for r, _ in self._buttons)
        hit = self._at(pos)
        self.setCursor(Qt.PointingHandCursor if hover_btn else Qt.OpenHandCursor
                       if hit and hit[0] in ("group", "person") else Qt.ArrowCursor)
        if self._drag is None and self._press is not None:
            if (pos - self._press[0]).manhattanLength() < DRAG_START:
                return
            start, (kind, payload, rect) = self._press
            if kind == "group":
                it = self._items[payload]
                rect = it["card"]
                label = f"{payload + 1} · " + ", ".join(it["group"])
            else:
                label = payload
            self._drag = {"kind": kind, "payload": payload, "start": start, "pos": pos, "rect": rect, "label": label}
            self._lifted = True
            self.setCursor(Qt.ClosedHandCursor)
        if self._drag is not None:
            self._drag["pos"] = pos
            self._drag["target"] = self._target(pos, self._drag)
            self.update()

    def mouseReleaseEvent(self, e) -> None:
        drag, self._drag, self._press, self._lifted = self._drag, None, None, False
        self.update()
        if drag is None:
            return
        tg = drag.get("target") or {}
        if drag["kind"] == "group" and "dst" in tg:
            src, dst = drag["payload"], tg["dst"]
            if dst > src:
                dst -= 1
            if dst != src:
                self.group_moved.emit(src, dst)
        elif drag["kind"] == "person" and "box" in tg:
            if tg.get("before") != drag["payload"]:
                self.person_moved.emit(drag["payload"], tg["box"], tg.get("before", ""))

    def contextMenuEvent(self, e) -> None:
        hit = self._at(QPointF(e.pos()))
        if not hit or self.project is None:
            return
        menu = QMenu(self)
        groups = self.project.groups()
        if hit[0] in ("group", "card"):
            i = hit[1]
            menu.addAction("위로", lambda: self.group_moved.emit(i, i - 1)).setEnabled(i > 0)
            menu.addAction("아래로", lambda: self.group_moved.emit(i, i + 1)).setEnabled(i < len(groups) - 1)
            menu.addAction("맨 위로", lambda: self.group_moved.emit(i, 0)).setEnabled(i > 0)
            menu.addAction("맨 아래로", lambda: self.group_moved.emit(i, len(groups) - 1)).setEnabled(i < len(groups) - 1)
        else:
            name = hit[1]
            gi = self.project.group_of(name)
            g = groups[gi]
            j = g.index(name)
            menu.addAction("위로", lambda: self.person_moved.emit(name, gi, g[j - 1])).setEnabled(j > 0)
            menu.addAction("아래로", lambda: self.person_moved.emit(name, gi, g[j + 2] if j + 2 < len(g) else "")
                           ).setEnabled(j < len(g) - 1)
            sub = menu.addMenu("다른 순번으로")
            for k in range(len(groups)):
                if k != gi:
                    sub.addAction(f"{k + 1}번 ({', '.join(groups[k])})", lambda k=k: self.person_moved.emit(name, k, ""))
            info = next((it["info"] for it in self._items if it["i"] == gi), {})
            t = info.get("task")
            if t is not None:
                menu.addSeparator()
                done = name in t.checks()
                menu.addAction("완료 취소" if done else "완료", lambda: self.checked.emit(t.id, name, not done))
            menu.addSeparator()
            menu.addAction("순번에서 빼기", lambda: self.remove_person.emit(name))
        menu.exec(e.globalPos())

    # -- keyboard path: Space lifts the focused row, ↑ ↓ moves it, Space puts it down --
    def keyPressEvent(self, e) -> None:
        if self.project is None or self._focus is None:
            return super().keyPressEvent(e)
        kind, key = self._focus
        if e.key() in (Qt.Key_Up, Qt.Key_Down):
            step = -1 if e.key() == Qt.Key_Up else 1
            groups = self.project.groups()
            if kind == "group":
                dst = max(0, min(len(groups) - 1, key + step))
                if dst != key:
                    self.group_moved.emit(key, dst)
                    self._focus = ("group", dst)
            else:
                order = [n for g in groups for n in g]
                i = order.index(key)
                j = i + step
                if 0 <= j < len(order):
                    other = order[j]
                    gi, gj = self.project.group_of(key), self.project.group_of(other)
                    self.person_moved.emit(key, gj, other if step < 0 or gi != gj else
                                           (order[j + 1] if j + 1 < len(order) and self.project.group_of(order[j + 1]) == gj else ""))
            return
        super().keyPressEvent(e)


# ---- the inspector: 방식 + 순번 -------------------------------------------------------------
class DutyInspector(InspectorPanel):
    """Shown in the window's inspector box while a 당번 is open in the 업무 tab."""
    changed = Signal(object)          # a new WorkProject (방식 or 순번 changed)
    checked = Signal(str, str, bool)
    take_over = Signal(str, str)      # project id, person
    add_person = Signal(str)
    restart = Signal(str, object)     # project id, the new 시작 date

    def __init__(self, parent=None):
        super().__init__(wanted=False)
        self.project: W.WorkProject | None = None
        self.lab_members: list[str] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("gap-group"))
        lay.addWidget(inset_title("방식"))
        self.card = InsetGroup()
        # 시작 (F1): picking a day lays the 당번 out again from it, 순번 1 first
        self.start = QDateEdit()
        self.start.setCalendarPopup(True)
        self.start.setDisplayFormat("M/d (ddd)")
        self.start.setLocale(QLocale(QLocale.Korean, QLocale.SouthKorea))
        self.start.setToolTip("이날부터 순번 1번이 다시 시작해요. 완료한 차례는 그대로예요.")
        self.start.dateChanged.connect(self._start_changed)
        self.start.editingFinished.connect(lambda: self._start_changed(None))
        self._shown_start: date | None = None
        self.start_row = self.card.add_row("시작", self.start)
        self.unit = Segmented([("week", "주"), ("date", "날짜"), ("asneeded", "필요할 때")])
        self.unit.changed.connect(self._unit_changed)
        self.unit_row = self.card.add_row("단위", self.unit)
        self.weeks = QSpinBox()
        self.weeks.setRange(1, 12)
        self.weeks.setSuffix(" 주마다")
        self.weeks.valueChanged.connect(self._emit)
        self.weeks_row = self.card.add_row("주기", self.weeks)
        self.repeat = QComboBox()
        for k, v in REPEATS:
            self.repeat.addItem(v, k)
        self.repeat.currentIndexChanged.connect(self._emit)
        self.repeat_row = self.card.add_row("반복", self.repeat)
        self.days = QSpinBox()
        self.days.setRange(2, 60)
        self.days.setSuffix(" 일마다")
        self.days.valueChanged.connect(self._emit)
        self.days_row = self.card.add_row("간격", self.days)
        self.per_turn = QSpinBox()
        self.per_turn.setRange(1, 1)
        self.per_turn.setSuffix(" 명")
        self.per_turn.valueChanged.connect(self._emit)
        self.per_row = self.card.add_row("한 번에", self.per_turn)
        lay.addWidget(self.card)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(inset_title("순번"))
        head.addStretch(1)
        self.add_btn = icons.set_icon(QPushButton("사람"), "plus", "순번에 사람 더하기")
        self.add_btn.setObjectName("plain")
        self.add_btn.clicked.connect(self._add_menu)
        head.addWidget(self.add_btn)
        lay.addLayout(head)
        self.turns = TurnList()
        self.turns.person_moved.connect(self._person_moved)
        self.turns.group_moved.connect(self._group_moved)
        self.turns.checked.connect(self.checked)
        self.turns.take_over.connect(lambda n: self.take_over.emit(self.project.id, n) if self.project else None)
        self.turns.remove_person.connect(self._remove)
        lay.addWidget(self.turns)
        self.empty = QLabel("＋ 사람으로 순번을 만들어요.")
        self.empty.setObjectName("muted")
        self.empty.setWordWrap(True)
        lay.addWidget(self.empty)
        lay.addStretch(1)
        self._loading = False

    # -- in --
    def set_data(self, project: W.WorkProject | None, tasks: list[W.WorkTask], lab_members: list[str], me: str) -> None:
        self.project = project
        self.lab_members = lab_members
        self.set_wanted(project is not None and project.kind == "rotation")
        if project is None or project.kind != "rotation":
            self.turns.set_data(None, [])
            return
        self._loading = True
        open_ = [t for t in tasks if not t.done and t.day is not None]
        first = min((t.day for t in open_), default=None) or W._iso(project.start) or date.today()
        self.start.setDate(QDate(first.year, first.month, first.day))
        self._shown_start = first
        self.unit.set_current(project.unit)
        self.weeks.setValue(project.step if project.unit == "week" else 1)
        rep = "every" if project.freq in ("daily", "alternate") and project.step > 1 else project.freq
        i = self.repeat.findData(rep if rep in dict(REPEATS) else "daily")
        self.repeat.setCurrentIndex(max(0, i))
        self.days.setValue(max(2, project.step) if rep == "every" else 2)
        self.per_turn.setRange(1, max(1, len(project.members)))
        self.per_turn.setValue(max(1, min(project.per_turn, len(project.members) or 1)))
        self._loading = False
        self._rows()
        self.turns.set_data(project, tasks, me)
        self.empty.setVisible(not project.members)

    def _rows(self) -> None:
        u = self.unit_key()
        self.card.rows  # noqa: B018
        self.start_row.setVisible(u != "asneeded")
        self.weeks_row.setVisible(u == "week")
        self.repeat_row.setVisible(u == "date")
        self.days_row.setVisible(u == "date" and self.repeat.currentData() == "every")
        # separators follow the visible rows
        first = True
        for r in self.card.rows:
            if r.isVisible() or r is self.unit_row:
                r.setProperty("sep", not first)
                r.style().unpolish(r)
                r.style().polish(r)
                first = False

    def _start_changed(self, _qd=None) -> None:
        """A day picked in the popup applies at once; typed digits wait for 편집 끝 (return/focus out)."""
        if self._loading or self.project is None:
            return
        if _qd is not None and not self.start.calendarWidget().isVisible() and self.start.hasFocus():
            return
        qd = self.start.date()
        d = date(qd.year(), qd.month(), qd.day())
        if d != self._shown_start:
            self._shown_start = d
            self.restart.emit(self.project.id, d)

    def unit_key(self) -> str:
        return next((k for k, b in self.unit.buttons.items() if b.isChecked()), "week")

    def _unit_changed(self, _k: str) -> None:
        self._rows()
        self._emit()

    # -- out --
    def result(self) -> W.WorkProject | None:
        from dataclasses import replace
        p = self.project
        if p is None:
            return None
        u = self.unit_key()
        if u == "week":
            freq, every = "weekly", self.weeks.value()
        elif u == "asneeded":
            freq, every = "asneeded", 1
        else:
            rep = self.repeat.currentData()
            freq, every = ("daily", self.days.value()) if rep == "every" else (rep, 1)
        return replace(p, freq=freq, every=every, per_turn=self.per_turn.value())

    def _emit(self, *_a) -> None:
        if self._loading or self.project is None:
            return
        self._rows()
        q = self.result()
        if (q.freq, q.every, q.per_turn) != (self.project.freq, self.project.every, self.project.per_turn):
            self.changed.emit(q)

    def _person_moved(self, person: str, box: int, before: str) -> None:
        if self.project is not None:
            self.changed.emit(W.move_person(self.project, person, box, before or None))

    def _group_moved(self, src: int, dst: int) -> None:
        if self.project is not None:
            self.changed.emit(W.move_group(self.project, src, dst))

    def _remove(self, name: str) -> None:
        from dataclasses import replace
        if self.project is not None:
            self.changed.emit(replace(self.project, members=[m for m in self.project.members if m != name]))

    def _add_menu(self) -> None:
        if self.project is None:
            return
        from dataclasses import replace
        menu = QMenu(self)
        left = [m for m in self.lab_members if m not in self.project.members]
        for m in left:
            menu.addAction(m, lambda m=m: self.changed.emit(replace(self.project, members=self.project.members + [m])))
        if not left:
            a = menu.addAction("더할 구성원이 없어요")
            a.setEnabled(False)
        menu.addSeparator()
        menu.addAction("이름 직접 적기…", self._add_typed)
        menu.exec(self.add_btn.mapToGlobal(self.add_btn.rect().bottomLeft()))

    def _add_typed(self) -> None:
        from dataclasses import replace
        from PySide6.QtWidgets import QInputDialog
        text, ok = QInputDialog.getText(self, "순번에 사람 더하기", "이름")
        name = text.strip()
        if ok and name and self.project is not None and name not in self.project.members:
            self.changed.emit(replace(self.project, members=self.project.members + [name]))
