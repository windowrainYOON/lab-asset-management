"""마일스톤 → 스프린트 (2026-12-08, draft M1–M5): a 마일스톤 업무 split into sprints like GitHub
milestones (components: RegionLayout canvas + inspector, SegmentedControl, ProgressView linear,
List rows, SettingsPane, Checkbox, Sheet, StatusIndicator plain; Desktop profile, tahoe style).

    canvas, list (M1)                                   inspector
    세포주 구축              [열림 3|닫힘 1] [＋ 다음 스프린트]   업무 · 스프린트 길이 · 첫 시작 · 최종 마감
    ▕1 설계▕2 형질주입▕3 클론│오늘▕4 검증▕  (timeline)         사람
    스프린트 2 · 형질주입  11/24–12/7      ▬▬▬▬▬▭▭ 67%
      ● 마감 1일 지남 · Cas9 넣고 선별까지   열림 2 · 완료 4  [닫기…]

    canvas, one sprint (M2)                             inspector: 이름 · 시작 · 마감 · 목표,
    ‹ 스프린트   스프린트 3 · 클론   [열림 4|완료 1]         선택한 목표 (담당 · 스프린트), 닫기…
    ☐ 96웰 한계 희석               (창)
    ☐ gDNA 뽑기   스프린트 2에서 옮김 (서)
    ＋ 목표

A sprint never closes by itself; 닫기… asks whether its open goals move to the next sprint (M3).
Every drag-free action also has a right-click menu path.
"""
from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QDate, QLocale, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout,
    QWidget,
)

from ..core import work as W
from .alerts import confirm_delete
from .inset import InsetGroup, inset_title
from .theme import icons, tokens
from .widgets import InspectorPanel, Segmented


def _qd(d: date | None) -> QDate:
    d = d or date.today()
    return QDate(d.year, d.month, d.day)


def _pd(q: QDate) -> date:
    return date(q.year(), q.month(), q.day())


def _md(iso: str) -> str:
    d = W._iso(iso)
    return f"{d.month}/{d.day}" if d else ""


def _period(s: W.Sprint) -> str:
    return f"{_md(s.start)} – {_md(s.due)}" if s.start or s.due else ""


def _me() -> str:
    from ..core import people as _people
    return _people.current_user() or ""


def _font(style: str, weight: int | None = None, strike: bool = False) -> QFont:
    st = tokens.type_style(style)
    f = QFont()
    f.setPixelSize(st["size"])
    f.setWeight(QFont.Weight(weight or st["weight"]))
    f.setStrikeOut(strike)
    return f


def _muted(text: str = "") -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("muted")
    return lbl


# ---- edits (all through the 업무 controller: undoable, announced) -------------------------------
class SprintOps:
    def __init__(self, ctrl):
        self.ctrl = ctrl

    def _project(self, pid: str, fn) -> None:
        """fn(project, tasks) -> (project, tasks) for one 마일스톤."""
        def change(ps, ts):
            p = next((x for x in ps if x.id == pid), None)
            if p is None:
                return ps, ts
            q, ts2 = fn(p, ts)
            return [q if x.id == pid else x for x in ps], ts2
        self.ctrl._run(change)

    def migrate(self, pid: str) -> None:
        self._project(pid, W.migrate_milestone)

    def set_fields(self, pid: str, **fields) -> None:
        self._project(pid, lambda p, ts: (W.replace(p, **fields), ts))

    def add_sprint(self, pid: str) -> None:
        self._project(pid, lambda p, ts: (W.add_sprint(p)[0], ts))

    def update(self, pid: str, sid: str, **fields) -> None:
        self._project(pid, lambda p, ts: (W.update_sprint(p, sid, **fields), ts))

    def close(self, pid: str, sid: str, move_open: bool) -> None:
        self._project(pid, lambda p, ts: W.close_sprint(p, ts, sid, move_open))

    def reopen(self, pid: str, sid: str) -> None:
        self._project(pid, lambda p, ts: (W.reopen_sprint(p, sid), ts))

    def delete(self, pid: str, sid: str) -> None:
        self._project(pid, lambda p, ts: W.delete_sprint(p, ts, sid))

    def add_goal(self, pid: str, sid: str, title: str, person: str = "") -> None:
        self._project(pid, lambda p, ts: (p, W.add_goal(p, ts, sid, title, person)))

    def set_done(self, tid: str, done: bool) -> None:
        self.ctrl._run(lambda ps, ts: (ps, W.set_goal_done(ts, tid, done, _me())))

    def move_goal(self, pid: str, tid: str, sid: str) -> None:
        self._project(pid, lambda p, ts: (p, W.move_goal(p, ts, tid, sid)))

    def assign(self, tid: str, person: str) -> None:
        self.ctrl._run(lambda ps, ts: (ps, [W.replace(t, assignee=person) if t.id == tid else t for t in ts]))

    def rename_goal(self, tid: str, title: str) -> None:
        if title.strip():
            self.ctrl._run(lambda ps, ts: (ps, [W.replace(t, title=title.strip()) if t.id == tid else t for t in ts]))

    def delete_goal(self, tid: str) -> None:
        self.ctrl._run(lambda ps, ts: (ps, [t for t in ts if t.id != tid]))


# ---- small painted pieces -------------------------------------------------------------------------
class ProgressLine(QWidget):
    """ProgressView (linear): a 6-tall track, the done share in green."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.value = 0.0
        self.setFixedHeight(6)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_value(self, v: float) -> None:
        self.value = max(0.0, min(1.0, v))
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        r = QRectF(self.rect())
        p.setBrush(tokens.color("fill-secondary"))
        p.drawRoundedRect(r, 3, 3)
        if self.value > 0:
            p.setBrush(tokens.color("green"))
            p.drawRoundedRect(QRectF(r.left(), r.top(), max(6.0, r.width() * self.value), r.height()), 3, 3)


class StatusText(QWidget):
    """StatusIndicator (plain): an 8 dot in the state's color, then plain label text."""
    COLORS = {"now": "accent", "late": "orange", "soon": "label-tertiary", "closed": "green"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind, self.text = "now", ""
        self.setFont(_font("mac-footnote"))

    def set_state(self, kind: str, text: str) -> None:
        self.kind, self.text = kind, text
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        return QSize(fm.horizontalAdvance(self.text) + 14, fm.height() + 2)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        h = self.height()
        if self.kind == "closed":
            p.setPen(tokens.text("green"))
            p.drawText(QRectF(0, 0, 12, h), Qt.AlignVCenter | Qt.AlignLeft, "✓")
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(tokens.color(self.COLORS.get(self.kind, "accent")))
            p.drawEllipse(QRectF(0, h / 2 - 4, 8, 8))
        p.setPen(tokens.text("label"))
        p.drawText(QRectF(14, 0, self.width() - 14, h), Qt.AlignVCenter | Qt.AlignLeft, self.text)


class Timeline(QWidget):
    """The 업무's whole span cut into its sprints: each cell filled by its progress (green when
    closed), an overdue open one outlined orange, today as a red line."""
    picked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cells: list[tuple[W.Sprint, float]] = []
        self.setFixedHeight(48)
        self.setFont(_font("mac-footnote", 600))

    def set_cells(self, cells: list[tuple[W.Sprint, float]]) -> None:
        self.cells = cells
        self.setToolTip("칸을 누르면 그 스프린트가 열려요")
        self.update()

    def _span(self):
        days = [d for s, _v in self.cells for d in (s.start_day, s.due_day) if d]
        return (min(days), max(days)) if days else (None, None)

    def _rects(self):
        a, b = self._span()
        if a is None:
            return []
        total = max(1, (b - a).days + 1)
        w = self.width()
        out = []
        for s, v in self.cells:
            s0, s1 = s.start_day or a, s.due_day or b
            x0 = w * (s0 - a).days / total
            x1 = w * ((s1 - a).days + 1) / total
            out.append((s, v, QRectF(x0 + 1, 12, max(4.0, x1 - x0 - 2), 26)))
        return out

    def mousePressEvent(self, e) -> None:
        for s, _v, r in self._rects():
            if r.contains(e.position()):
                self.picked.emit(s.id)
                return

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        today = date.today()
        for s, v, r in self._rects():
            path = QPainterPath()
            path.addRoundedRect(r, 6, 6)
            p.setPen(Qt.NoPen)
            p.setBrush(tokens.color("fill-secondary"))
            p.drawPath(path)
            p.save()
            p.setClipPath(path)
            p.setBrush(tokens.tint("green" if s.closed else "accent", 0.28))
            p.drawRect(QRectF(r.left(), r.top(), r.width() * v, r.height()))
            p.restore()
            kind, _t = W.sprint_state(s, today)
            if kind == "late":
                p.setPen(QPen(tokens.color("orange"), 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r.adjusted(0.75, 0.75, -0.75, -0.75), 6, 6)
            p.setPen(tokens.text("label"))
            txt = f"{s.no} · {s.name}" if s.name else str(s.no)
            p.drawText(r.adjusted(8, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       p.fontMetrics().elidedText(txt, Qt.ElideRight, int(r.width() - 12)))
        a, b = self._span()
        if a is not None and a <= today <= b:
            total = max(1, (b - a).days + 1)
            x = self.width() * ((today - a).days + 0.5) / total
            p.setPen(Qt.NoPen)
            p.setBrush(tokens.color("red"))
            p.drawRoundedRect(QRectF(x - 1, 8, 2, 34), 1, 1)
            p.setPen(tokens.text("red"))
            p.setFont(_font("mac-caption-2", 700))
            p.drawText(QRectF(x - 20, -1, 40, 12), Qt.AlignCenter, "오늘")


# ---- M1: the sprint list ------------------------------------------------------------------------
class SprintRow(QFrame):
    """One sprint in the list: name · dates · status · 목표 line; progress, numbers, 닫기…"""
    opened = Signal(str)
    close_clicked = Signal(str)
    menu = Signal(str, object)

    def __init__(self, s: W.Sprint, done: int, total: int, people: list[str], current: bool):
        super().__init__()
        self.sid = s.id
        self.setObjectName("insetGroup")
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("current", current)
        if current:
            self.setAutoFillBackground(True)
            pal = self.palette()
            pal.setColor(self.backgroundRole(), tokens.tint("accent", 0.10))
            self.setPalette(pal)
        pad = tokens.space("row-pad")
        h = QHBoxLayout(self)
        h.setContentsMargins(pad, tokens.space("space-3"), pad, tokens.space("space-3"))
        h.setSpacing(tokens.space("gap-section"))
        left = QVBoxLayout()
        left.setSpacing(tokens.space("space-1"))
        top = QHBoxLayout()
        name = QLabel(s.title)
        name.setFont(_font("mac-headline"))
        top.addWidget(name)
        top.addWidget(_muted(_period(s)))
        top.addStretch(1)
        left.addLayout(top)
        meta = QHBoxLayout()
        st = StatusText()
        kind, text = W.sprint_state(s)
        st.set_state(kind, text + (" · 지금" if current and kind == "now" else ""))
        meta.addWidget(st)
        if people:
            meta.addWidget(_muted(", ".join(people)))
        meta.addStretch(1)
        left.addLayout(meta)
        if s.goal:
            g = _muted(s.goal)
            g.setWordWrap(True)
            left.addWidget(g)
        h.addLayout(left, 3)
        right = QVBoxLayout()
        right.setSpacing(tokens.space("space-2"))
        bar = ProgressLine()
        bar.set_value(done / total if total else 0)
        right.addWidget(bar)
        nums = QLabel(f"<b>{W.percent(done, total)}%</b> 완료 · <b>{total - done}</b> 열림 · <b>{done}</b> 완료")
        nums.setObjectName("muted")
        nums.setFont(tokens.tabular(nums.font()))
        right.addWidget(nums)
        if not s.closed and kind in ("late", "now"):
            row = QHBoxLayout()
            row.addStretch(1)
            b = QPushButton("닫기…")
            b.clicked.connect(lambda: self.close_clicked.emit(self.sid))
            row.addWidget(b)
            right.addLayout(row)
        right.addStretch(1)
        h.addLayout(right, 2)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.opened.emit(self.sid)

    def contextMenuEvent(self, e) -> None:
        self.menu.emit(self.sid, e.globalPos())


# ---- M2: one goal row ---------------------------------------------------------------------------
class GoalRow(QFrame):
    toggled = Signal(str, bool)
    picked = Signal(str)
    menu = Signal(str, object)

    def __init__(self, t: W.WorkTask, me: str, selected: bool, closed: bool):
        super().__init__()
        self.tid = t.id
        self.setObjectName("insetRow")
        self.setMinimumHeight(tokens.space("row-compact") + tokens.space("space-2"))
        if selected:
            self.setAutoFillBackground(True)
            pal = self.palette()
            pal.setColor(self.backgroundRole(), tokens.selection())
            self.setPalette(pal)
        h = QHBoxLayout(self)
        pad = tokens.space("row-pad")
        h.setContentsMargins(pad, 0, pad, 0)
        h.setSpacing(tokens.space("gap-tight"))
        self.box = QCheckBox()
        self.box.setChecked(t.done)
        self.box.setEnabled(not closed)
        self.box.setAccessibleName(f"{t.title} 완료")
        self.box.toggled.connect(lambda on: self.toggled.emit(self.tid, on))
        h.addWidget(self.box)
        title = QLabel(t.title)
        title.setFont(_font("mac-body", strike=t.done))
        if t.done:
            title.setObjectName("muted")
        title.setWordWrap(True)
        h.addWidget(title, 1)
        if t.moved_from and not t.done:
            mv = QLabel(f"{t.moved_from}에서 옮김")
            mv.setFont(_font("mac-footnote"))
            pal = mv.palette()
            pal.setColor(mv.foregroundRole(), tokens.text("orange"))
            mv.setPalette(pal)
            h.addWidget(mv)
        if t.done and t.done_by:
            h.addWidget(_muted("✓ " + t.done_by))
        who = QLabel(", ".join(t.people) or "")
        who.setObjectName("muted" if me not in t.people else "")
        if me and me in t.people:
            who.setFont(_font("mac-body", 600))
        h.addWidget(who)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.picked.emit(self.tid)

    def contextMenuEvent(self, e) -> None:
        self.menu.emit(self.tid, e.globalPos())


class CloseDialog(QDialog):
    """M3: 스프린트 n을 닫을까요? Open goals move to the next sprint (default) or stay."""

    def __init__(self, parent, s: W.Sprint, tasks: list[W.WorkTask], next_label: str):
        super().__init__(parent)
        self.setWindowTitle(f"{s.label} 닫기")
        lay = QVBoxLayout(self)
        lay.setSpacing(tokens.space("gap-group"))
        done, total = W.progress(tasks, s.id)
        head = QLabel(f"{s.label}를 닫을까요?")
        head.setFont(_font("mac-headline"))
        lay.addWidget(head)
        open_ = [t for t in W.goals_of(tasks, s.id) if not t.done]
        lay.addWidget(_muted(f"목표 {total}개 중 {done}개 완료." + (f" 열린 목표 {len(open_)}개:" if open_ else "")))
        if open_:
            g = InsetGroup()
            for t in open_[:8]:
                g.add_row(t.title, _muted(", ".join(t.people)))
            if len(open_) > 8:
                g.add_row(f"그 밖에 {len(open_) - 8}개")
            lay.addWidget(g)
            self.move = QRadioButton(f"{next_label}으로 옮기기")
            self.stay = QRadioButton("그대로 두고 닫기")
            self.move.setChecked(True)
            grp = QButtonGroup(self)
            for b, note in ((self.move, f"열린 목표 {len(open_)}개가 {next_label}에 들어갑니다."),
                            (self.stay, f"목표는 {s.label}에 열린 채로 남습니다.")):
                grp.addButton(b)
                lay.addWidget(b)
                n = _muted(note)
                n.setContentsMargins(tokens.space("space-6"), 0, 0, 0)
                lay.addWidget(n)
        else:
            self.move = None
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("닫기")
        ok.setObjectName("primary")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def move_open(self) -> bool:
        return bool(self.move is not None and self.move.isChecked())


# ---- the canvas -----------------------------------------------------------------------------------
class SprintCanvas(QWidget):
    """The 업무 tab's canvas for a 마일스톤: the sprint list (M1) or one sprint's goals (M2)."""
    selection = Signal()  # the open sprint or the picked goal changed (inspector follows)

    def __init__(self, ctrl, parent=None):
        super().__init__(parent)
        self.ctrl = ctrl
        self.ops = SprintOps(ctrl)
        self.pid = ""
        self.sid = ""        # the sprint open in M2 ("" = the list)
        self.tid = ""        # the picked goal
        self.show_closed = False
        self.show_done = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("gap-group"))
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)

        # M1
        listp = QWidget()
        ll = QVBoxLayout(listp)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(tokens.space("gap-group"))
        bar = QHBoxLayout()
        bar.addWidget(inset_title("스프린트"))
        bar.addStretch(1)
        self.seg = Segmented([("open", "열림"), ("closed", "닫힘")])
        self.seg.changed.connect(self._seg)
        bar.addWidget(self.seg)
        self.add_btn = icons.set_icon(QPushButton("다음 스프린트"), "plus", "앞 스프린트 마감 다음 날부터 새 스프린트")
        self.add_btn.setObjectName("primary")
        self.add_btn.clicked.connect(lambda: self.ops.add_sprint(self.pid))
        bar.addWidget(self.add_btn)
        ll.addLayout(bar)
        self.timeline = Timeline()
        self.timeline.picked.connect(self.open_sprint)
        ll.addWidget(self.timeline)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(tokens.space("space-2"))
        ll.addLayout(self.rows)
        self.list_empty = _muted("")
        self.list_empty.setWordWrap(True)
        ll.addWidget(self.list_empty)
        ll.addStretch(1)
        self.stack.addWidget(listp)

        # M2
        det = QWidget()
        dl = QVBoxLayout(det)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(tokens.space("gap-group"))
        top = QHBoxLayout()
        self.back = icons.set_icon(QPushButton("스프린트"), "chevron.left", "스프린트 목록으로")
        self.back.clicked.connect(lambda: self.open_sprint(""))
        top.addWidget(self.back)
        self.d_title = QLabel()
        self.d_title.setObjectName("sectionTitle")
        top.addWidget(self.d_title, 1)
        self.gseg = Segmented([("open", "열림"), ("done", "완료")])
        self.gseg.changed.connect(self._gseg)
        top.addWidget(self.gseg)
        dl.addLayout(top)
        summary = InsetGroup()
        sw = QWidget()
        sl = QVBoxLayout(sw)
        sl.setContentsMargins(0, tokens.space("space-3"), 0, tokens.space("space-3"))
        sl.setSpacing(tokens.space("space-2"))
        srow = QHBoxLayout()
        self.d_state = StatusText()
        srow.addWidget(self.d_state)
        srow.addStretch(1)
        self.d_nums = QLabel()
        self.d_nums.setFont(tokens.tabular(self.d_nums.font()))
        srow.addWidget(self.d_nums)
        sl.addLayout(srow)
        self.d_bar = ProgressLine()
        sl.addWidget(self.d_bar)
        self.d_goal = _muted()
        self.d_goal.setWordWrap(True)
        sl.addWidget(self.d_goal)
        summary._lay.addWidget(sw)
        dl.addWidget(summary)
        self.goals = InsetGroup()
        self.goal_rows = QVBoxLayout()
        self.goal_rows.setSpacing(0)
        self.goals._lay.addLayout(self.goal_rows)
        self.new_goal = QLineEdit()
        self.new_goal.setPlaceholderText("＋ 목표 (Return으로 추가)")
        self.new_goal.setProperty("inset", True)
        self.new_goal.returnPressed.connect(self._add_goal)
        self.goals._lay.addWidget(self.new_goal)
        dl.addWidget(self.goals)
        self.d_foot = _muted()
        self.d_foot.setWordWrap(True)
        dl.addWidget(self.d_foot)
        dl.addStretch(1)
        self.stack.addWidget(det)

    # -- state --
    def project(self) -> W.WorkProject | None:
        return self.ctrl.project(self.pid)

    def sprint(self) -> W.Sprint | None:
        p = self.project()
        return W.sprint_of(p, self.sid) if p and self.sid else None

    def set_project(self, pid: str) -> None:
        if pid != self.pid:
            self.pid, self.sid, self.tid = pid, "", ""
        self.refresh()

    def open_sprint(self, sid: str) -> None:
        self.sid, self.tid = sid, ""
        self.show_done = False
        self.refresh()
        self.selection.emit()

    def pick_goal(self, tid: str) -> None:
        self.tid = "" if tid == self.tid else tid
        self.refresh()
        self.selection.emit()

    def _seg(self, k: str) -> None:
        self.show_closed = k == "closed"
        self.refresh()

    def _gseg(self, k: str) -> None:
        self.show_done = k == "done"
        self.refresh()

    @staticmethod
    def _clear(lay) -> None:
        while lay.count():
            it = lay.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()

    def refresh(self) -> None:
        p = self.project()
        if p is None:
            return
        tasks = self.ctrl.tasks(p.id)
        if self.sid and self.sprint() is None:
            self.sid, self.tid = "", ""
        if not self.sid:
            self._refresh_list(p, tasks)
            self.stack.setCurrentIndex(0)
        else:
            self._refresh_sprint(p, tasks, self.sprint())
            self.stack.setCurrentIndex(1)

    def _refresh_list(self, p: W.WorkProject, tasks: list[W.WorkTask]) -> None:
        ss = W.sprints_of(p)
        n_closed = sum(1 for s in ss if s.closed)
        self.seg.buttons["open"].setText(f"열림 {len(ss) - n_closed}")
        self.seg.buttons["closed"].setText(f"닫힘 {n_closed}")
        self.seg.set_current("closed" if self.show_closed else "open")
        self.timeline.set_cells([(s, (lambda d, t: d / t if t else 0)(*W.progress(tasks, s.id))) for s in ss])
        self.timeline.setVisible(bool(ss))
        self._clear(self.rows)
        cur = W.current_sprint(p)
        shown = [s for s in ss if s.closed == self.show_closed]
        if self.show_closed:
            shown.reverse()  # newest closed first
        for s in shown:
            done, total = W.progress(tasks, s.id)
            people = sorted({n for t in W.goals_of(tasks, s.id) for n in t.people})
            row = SprintRow(s, done, total, people, current=cur is not None and s.id == cur.id)
            row.opened.connect(self.open_sprint)
            row.close_clicked.connect(self.close_sprint)
            row.menu.connect(self._sprint_menu)
            self.rows.addWidget(row)
        self.list_empty.setVisible(not shown)
        self.list_empty.setText("닫힌 스프린트가 없어요." if self.show_closed else
                                "열린 스프린트가 없어요. ＋ 다음 스프린트로 만들어요.")

    def _refresh_sprint(self, p: W.WorkProject, tasks: list[W.WorkTask], s: W.Sprint) -> None:
        goals = W.goals_of(tasks, s.id)
        done, total = W.progress(tasks, s.id)
        self.d_title.setText(s.title)
        self.gseg.buttons["open"].setText(f"열림 {total - done}")
        self.gseg.buttons["done"].setText(f"완료 {done}")
        self.gseg.set_current("done" if self.show_done else "open")
        kind, text = W.sprint_state(s)
        self.d_state.set_state(kind, (f"{_md(s.due)} 마감 · " if s.due and kind != "closed" else "") + text)
        self.d_nums.setText(f"<b>{W.percent(done, total)}%</b> · <b>{total - done}</b> 열림 · <b>{done}</b> 완료")
        self.d_bar.set_value(done / total if total else 0)
        self.d_goal.setText(s.goal or "목표 한 줄은 인스펙터에서 적어요.")
        self._clear(self.goal_rows)
        me = _me()
        for t in [g for g in goals if g.done == self.show_done]:
            row = GoalRow(t, me, t.id == self.tid, s.closed)
            row.toggled.connect(self.ops.set_done)
            row.picked.connect(self.pick_goal)
            row.menu.connect(self._goal_menu)
            row.setProperty("sep", self.goal_rows.count() > 0)
            self.goal_rows.addWidget(row)
        self.new_goal.setVisible(not s.closed and not self.show_done)
        other = [g for g in goals if g.done != self.show_done]
        self.d_foot.setText("" if not other else
                            (f"완료 {len(other)} · " + ", ".join(g.title for g in other[:3]) + (" …" if len(other) > 3 else ""))
                            if not self.show_done else f"열림 {len(other)}")
        if not goals:
            self.d_foot.setText("아직 목표가 없어요. 아래 줄에 적고 Return을 눌러요.")

    # -- actions --
    def _add_goal(self) -> None:
        if self.sid and self.new_goal.text().strip():
            self.ops.add_goal(self.pid, self.sid, self.new_goal.text())
            self.new_goal.clear()
            self.new_goal.setFocus()

    def close_sprint(self, sid: str) -> None:
        p = self.project()
        s = W.sprint_of(p, sid) if p else None
        if s is None:
            return
        later = [x for x in W.sprints_of(p) if not x.closed and x.id != sid and (x.start or "") >= (s.start or "")]
        nxt = later[0].label if later else f"새 스프린트 {max(x.no for x in p.sprints) + 1}"
        dlg = CloseDialog(self, s, self.ctrl.tasks(p.id), nxt)
        if dlg.exec():
            self.ops.close(p.id, sid, dlg.move_open())

    def delete_sprint(self, sid: str) -> None:
        p = self.project()
        s = W.sprint_of(p, sid) if p else None
        if s is None:
            return
        n = len(W.goals_of(self.ctrl.tasks(p.id), sid))
        if confirm_delete(self, "스프린트 삭제", f"{s.title}과 목표 {n}개를 삭제할까요?") == QMessageBox.Yes:
            if self.sid == sid:
                self.sid = ""
            self.ops.delete(p.id, sid)

    def _sprint_menu(self, sid: str, pos) -> None:
        p = self.project()
        s = W.sprint_of(p, sid) if p else None
        if s is None:
            return
        m = QMenu(self)
        m.addAction("열기", lambda: self.open_sprint(sid))
        if s.closed:
            m.addAction("다시 열기", lambda: self.ops.reopen(p.id, sid))
        else:
            m.addAction("닫기…", lambda: self.close_sprint(sid))
        m.addSeparator()
        m.addAction("삭제…", lambda: self.delete_sprint(sid))
        m.exec(pos)

    def _goal_menu(self, tid: str, pos) -> None:
        p = self.project()
        t = self.ctrl.task(tid)
        if p is None or t is None:
            return
        m = QMenu(self)
        m.addAction("완료 취소" if t.done else "완료", lambda: self.ops.set_done(tid, not t.done))
        who = m.addMenu("담당자")
        who.addAction("없음", lambda: self.ops.assign(tid, ""))
        for n in p.members:
            a = who.addAction(n, lambda n=n: self.ops.assign(tid, n))
            a.setCheckable(True)
            a.setChecked(n in t.people)
        mv = m.addMenu("다른 스프린트로 옮기기")
        for s in W.sprints_of(p):
            if s.id != t.sprint_id and not s.closed:
                mv.addAction(s.title, lambda s=s: self.ops.move_goal(p.id, tid, s.id))
        mv.setEnabled(bool(mv.actions()))
        m.addAction("이름 바꾸기…", lambda: self._rename(t))
        m.addSeparator()
        m.addAction("삭제", lambda: self.ops.delete_goal(tid))
        m.exec(pos)

    def _rename(self, t: W.WorkTask) -> None:
        from PySide6.QtWidgets import QInputDialog
        text, ok = QInputDialog.getText(self, "목표 이름", "이름", text=t.title)
        if ok:
            self.ops.rename_goal(t.id, text)


# ---- the inspector ---------------------------------------------------------------------------------
class SprintInspector(QWidget):
    """Inside the 업무 inspector while a 마일스톤 is open: the 업무's sprint settings and people
    (list), or the open sprint's fields, the picked goal and 닫기… (one sprint)."""
    edit_people = Signal()

    def __init__(self, canvas: SprintCanvas, parent=None):
        super().__init__(parent)
        self.canvas = canvas
        self.ops = canvas.ops
        self._busy = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("gap-group"))
        loc = QLocale(QLocale.Korean, QLocale.SouthKorea)

        def dateedit():
            d = QDateEdit()
            d.setCalendarPopup(True)
            d.setDisplayFormat("yyyy. M. d.")
            d.setLocale(loc)
            return d

        # list mode
        self.list_box = QWidget()
        ll = QVBoxLayout(self.list_box)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(tokens.space("gap-group"))
        ll.addWidget(inset_title("스프린트"))
        g = InsetGroup()
        self.weeks = QSpinBox()
        self.weeks.setRange(1, 12)
        self.weeks.setSuffix(" 주")
        self.weeks.setToolTip("＋ 다음 스프린트가 만드는 스프린트의 길이")
        self.weeks.valueChanged.connect(lambda v: self._set(every=v))
        g.add_row("길이", self.weeks)
        self.first = dateedit()
        self.first.setToolTip("첫 스프린트가 없을 때 이날부터 시작해요")
        self.first.dateChanged.connect(lambda q: self._set(start=_pd(q).isoformat()))
        g.add_row("첫 시작", self.first)
        self.final = dateedit()
        self.final.setSpecialValueText("없음")
        self.final.setMinimumDate(QDate(2000, 1, 1))
        self.final.dateChanged.connect(self._final_changed)
        g.add_row("최종 마감", self.final)
        ll.addWidget(g)
        self.summary = _muted()
        self.summary.setWordWrap(True)
        self.summary.setContentsMargins(tokens.space("row-pad"), 0, 0, 0)
        ll.addWidget(self.summary)
        ph = QHBoxLayout()
        ph.addWidget(inset_title("사람"))
        ph.addStretch(1)
        pe = QPushButton("편집…")
        pe.setObjectName("plain")
        pe.clicked.connect(self.edit_people)
        ph.addWidget(pe)
        ll.addLayout(ph)
        self.people = InsetGroup()
        ll.addWidget(self.people)
        lay.addWidget(self.list_box)

        # sprint mode
        self.sprint_box = QWidget()
        sl = QVBoxLayout(self.sprint_box)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(tokens.space("gap-group"))
        self.s_head = inset_title("")
        sl.addWidget(self.s_head)
        sg = InsetGroup()
        self.s_name = QLineEdit()
        self.s_name.setPlaceholderText("예: 단일 클론 확보")
        self.s_name.editingFinished.connect(lambda: self._sprint(name=self.s_name.text().strip()))
        sg.add_row("이름", self.s_name)
        self.s_start = dateedit()
        self.s_start.dateChanged.connect(lambda q: self._sprint(start=_pd(q).isoformat()))
        sg.add_row("시작", self.s_start)
        self.s_due = dateedit()
        self.s_due.dateChanged.connect(lambda q: self._sprint(due=_pd(q).isoformat()))
        sg.add_row("마감", self.s_due)
        sl.addWidget(sg)
        self.s_warn = _muted()
        self.s_warn.setWordWrap(True)
        sl.addWidget(self.s_warn)
        sl.addWidget(inset_title("목표"))
        self.s_goal = QPlainTextEdit()
        self.s_goal.setPlaceholderText("이 스프린트에서 이룰 것 한 줄")
        self.s_goal.setFixedHeight(3 * tokens.space("row-compact"))
        self.s_goal.installEventFilter(self)
        sl.addWidget(self.s_goal)
        self.g_head = inset_title("선택한 목표")
        sl.addWidget(self.g_head)
        gg = InsetGroup()
        self.g_who = QComboBox()
        self.g_who.activated.connect(self._who)
        gg.add_row("담당", self.g_who)
        self.g_where = QComboBox()
        self.g_where.activated.connect(self._where)
        gg.add_row("스프린트", self.g_where)
        self.g_group = gg
        sl.addWidget(gg)
        acts = QHBoxLayout()
        self.s_del = QPushButton()
        self.s_del.setObjectName("destructive")
        self.s_del.setProperty("iconOnly", True)
        icons.set_icon(self.s_del, "trash", "스프린트 삭제…")
        self.s_del.clicked.connect(lambda: self.canvas.delete_sprint(self.canvas.sid))
        acts.addWidget(self.s_del)  # Delete leading, apart from the safe action
        acts.addStretch(1)
        self.s_close = QPushButton("스프린트 닫기…")
        self.s_close.clicked.connect(self._close_or_reopen)
        acts.addWidget(self.s_close)
        sl.addLayout(acts)
        lay.addWidget(self.sprint_box)
        canvas.selection.connect(self.refresh)
        canvas.ctrl.changed.connect(self.refresh)

    def eventFilter(self, obj, ev) -> bool:
        from PySide6.QtCore import QEvent
        if obj is self.s_goal and ev.type() == QEvent.FocusOut:
            self._sprint(goal=self.s_goal.toPlainText().strip())
        return super().eventFilter(obj, ev)

    # -- edits (ignored while the fields are being filled in) --
    def _set(self, **fields) -> None:
        p = self.canvas.project()
        if self._busy or p is None:
            return
        if any(getattr(p, k) != v for k, v in fields.items()):
            self.ops.set_fields(p.id, **fields)

    def _final_changed(self, q: QDate) -> None:
        self._set(final_due="" if q == self.final.minimumDate() else _pd(q).isoformat())

    def _sprint(self, **fields) -> None:
        s = self.canvas.sprint()
        if self._busy or s is None:
            return
        if any(getattr(s, k) != v for k, v in fields.items()):
            self.ops.update(self.canvas.pid, s.id, **fields)

    def _who(self, i: int) -> None:
        if self.canvas.tid:
            self.ops.assign(self.canvas.tid, self.g_who.itemData(i) or "")

    def _where(self, i: int) -> None:
        sid = self.g_where.itemData(i)
        if self.canvas.tid and sid:
            self.ops.move_goal(self.canvas.pid, self.canvas.tid, sid)

    def _close_or_reopen(self) -> None:
        s = self.canvas.sprint()
        if s is None:
            return
        if s.closed:
            self.ops.reopen(self.canvas.pid, s.id)
        else:
            self.canvas.close_sprint(s.id)

    # -- showing --
    def refresh(self) -> None:
        p = self.canvas.project()
        if p is None or p.kind != "milestone":
            return
        self._busy = True
        try:
            s = self.canvas.sprint()
            self.list_box.setVisible(s is None)
            self.sprint_box.setVisible(s is not None)
            tasks = self.canvas.ctrl.tasks(p.id)
            if s is None:
                self.weeks.setValue(p.sprint_weeks)
                self.first.setDate(_qd(W._iso(p.start)))
                self.final.setDate(_qd(W._iso(p.final_due)) if p.final_due else self.final.minimumDate())
                goals = [t for t in tasks if t.sprint_id]
                done = sum(1 for t in goals if t.done)
                self.summary.setText(f"{len(p.sprints)}개 스프린트 · 전체 목표 {len(goals)}개 중 {done}개 완료 "
                                     f"({W.percent(done, len(goals))}%)")
                for r in list(self.people.rows):
                    r.deleteLater()
                self.people.rows = []
                me = _me()
                for n in p.members or ["사람 없음 · 편집…으로 더해요"]:
                    self.people.add_row(n, _muted("나" if n == me else ""))
                return
            self.s_head.setText(s.label)
            if not self.s_name.hasFocus():
                self.s_name.setText(s.name)
            self.s_start.setDate(_qd(s.start_day))
            self.s_due.setDate(_qd(s.due_day))
            others = [x for x in p.sprints if x.id != s.id and x.start_day and x.due_day and s.start_day and s.due_day
                      and x.start_day <= s.due_day and s.start_day <= x.due_day]
            self.s_warn.setVisible(bool(others) or (s.due_day is not None and s.start_day is not None and s.due_day < s.start_day))
            self.s_warn.setText("마감이 시작보다 앞이에요." if s.due_day and s.start_day and s.due_day < s.start_day
                                else "기간이 " + ", ".join(x.label for x in others) + "와 겹쳐요.")
            if not self.s_goal.hasFocus():
                self.s_goal.setPlainText(s.goal)
            for w in (self.s_name, self.s_start, self.s_due, self.s_goal):
                w.setEnabled(not s.closed)
            self.s_close.setText("다시 열기" if s.closed else "스프린트 닫기…")
            t = self.canvas.ctrl.task(self.canvas.tid) if self.canvas.tid else None
            self.g_head.setVisible(t is not None)
            self.g_group.setVisible(t is not None)
            if t is not None:
                self.g_who.clear()
                self.g_who.addItem("없음", "")
                for n in p.members:
                    self.g_who.addItem(n, n)
                self.g_who.setCurrentIndex(max(0, self.g_who.findData(t.people[0] if t.people else "")))
                self.g_where.clear()
                for x in W.sprints_of(p):
                    if not x.closed or x.id == t.sprint_id:
                        self.g_where.addItem(x.title, x.id)
                self.g_where.setCurrentIndex(max(0, self.g_where.findData(t.sprint_id)))
        finally:
            self._busy = False


# ---- dashboard (M4) ---------------------------------------------------------------------------------
class SprintSection(QFrame):
    """Dashboard 업무 box companion: for each open, started sprint with goals of mine, my open
    goals (check = done). Hidden when there are none. D-day and progress are on the 연구실 2주
    timeline's sprint bars since 2026-12-09, so they are not repeated here."""
    open_project = Signal(str)

    def __init__(self, ctrl):
        super().__init__()
        self.ctrl = ctrl
        self.ops = SprintOps(ctrl)
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*[tokens.space("card-pad")] * 4)
        lay.setSpacing(tokens.space("gap-group"))
        head = QHBoxLayout()
        self.title = QLabel("스프린트")
        self.title.setObjectName("sectionTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        lay.addLayout(head)
        self.body = QVBoxLayout()
        self.body.setSpacing(tokens.space("gap-group"))
        lay.addLayout(self.body)
        ctrl.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        SprintCanvas._clear(self.body)
        me = _me()
        tasks = self.ctrl.tasks()
        shown = 0
        for p in self.ctrl.projects():
            if p.kind != "milestone":
                continue
            for s in W.open_sprints(p):
                goals = W.goals_of(tasks, s.id)
                mine = [t for t in goals if me and me in t.people and not t.done]
                if not mine:
                    continue
                shown += 1
                done, total = W.progress(tasks, s.id)
                g = InsetGroup()
                hw = QWidget()
                hl = QVBoxLayout(hw)
                hl.setContentsMargins(0, tokens.space("space-3"), 0, tokens.space("space-3"))
                hl.setSpacing(tokens.space("space-2"))
                top = QHBoxLayout()
                name = QPushButton(f"{p.name} · {s.title}")
                name.setObjectName("plain")
                name.clicked.connect(lambda _=False, pid=p.id: self.open_project.emit(pid))
                top.addWidget(name)
                top.addStretch(1)
                top.addWidget(_muted(f"내 목표 {len(mine)}"))
                hl.addLayout(top)
                g._lay.addWidget(hw)
                for t in mine:
                    box = QCheckBox(t.title)
                    box.toggled.connect(lambda on, tid=t.id: self.ops.set_done(tid, on))
                    g.add_widget(box)
                self.body.addWidget(g)
        self.title.setText("스프린트 · 내 목표" if shown else "스프린트")
        self.setVisible(bool(shown))
