"""공용 업무 온보딩 (2026-12-08): the guide a newcomer follows for one 업무 (당번 · 마일스톤 · 담당).

    Inspector, every 업무 kind (SettingsPane card, rows 40):
        온보딩
        ╭ 3단계 · 체크 7개            편집… ╮     none:  ╭ 없음        만들기… ╮
        │ 웹앱에 보이기                  (●) │
        ╰──────────────────────────────────╯

    Editing (the canvas looks like the notice compose screen):
        ‹  청소 당번 · 온보딩   임시 저장됨 · 14:02             취소  [저장]
        2단계 / 3                                                  ( ‹ › )
        ╭──────────────────────────────────────────────────────────────╮
        │ 제목 (20/600)                                                 │
        │──────────────────────────────────────────────────────────────│
        │ 내용 (padding 16 / 20, scrolls inside)                        │
        │──────────────────────────────────────────────────────────────│
        │ ⋮⋮ ☐ 장갑 끼기                                            (−) │
        │ ＋ 체크박스 추가                                              │
        ╰──────────────────────────────────────────────────────────────╯
    and the inspector holds the steps (List rows 30: grip, number, title, ☑ n), the 웹앱에 보이기
    switch and, apart at the bottom, ‘온보딩 지우기…’ (hig-delete).

Only the lab head makes or edits one (work.can_edit_onboarding); others get a read-only 보기.
A draft is kept on this Mac while editing (설정 `onboarding_draft`), so neither a sync nor closing
the app loses it. 저장 goes through the work board's one edit path (undoable like other work edits).
"""
from __future__ import annotations

import copy
from datetime import datetime

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QDialog, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QStyle, QStyledItemDelegate, QTextEdit, QVBoxLayout,
    QWidget,
)

from ..core import settings
from ..core import work as W
from .alerts import confirm_delete
from .inset import InsetGroup, inset_title
from .theme import icons, tokens
from .widgets import CurrentStack, InspectorPanel, Switch, glass_capsule

DRAFT_KEY = "onboarding_draft"
DRAG_START = 4


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def steps_to_data(steps: list[W.OnboardingStep]) -> list[dict]:
    return [{"title": s.title, "body": s.body, "checks": list(s.checks)} for s in steps]


def steps_from_data(data) -> list[W.OnboardingStep]:
    out = []
    for d in data or []:
        if isinstance(d, dict):
            out.append(W.OnboardingStep(title=str(d.get("title", "")), body=str(d.get("body", "")),
                                        checks=[str(c) for c in d.get("checks", []) if isinstance(c, str)]))
    return out


def _grip_pixmap():
    from .work_view import _grip_pixmap as grip  # the same ⋮⋮ as the 담당자 chips
    return grip()


# ---- checkbox lines ---------------------------------------------------------------------------
class CheckRow(QWidget):
    """One checkbox line: grip, a 16 checkbox glyph (just a look), a borderless line, a round −."""

    def __init__(self, owner: "CheckList", text: str = "", readonly: bool = False):
        super().__init__()
        self.owner = owner
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(tokens.space("gap-tight"))
        self.grip = QLabel()
        self.grip.setPixmap(_grip_pixmap())
        self.grip.setToolTip("끌어서 순서 바꾸기")
        self.grip.setCursor(Qt.OpenHandCursor)
        self.grip.setVisible(not readonly)
        self.box = QCheckBox()
        self.box.setEnabled(False)
        self.box.setFocusPolicy(Qt.NoFocus)
        self.box.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.edit = QLineEdit(text)
        self.edit.setObjectName("checkLine")
        self.edit.setPlaceholderText("할 일")
        self.edit.setMaxLength(300)
        self.edit.setReadOnly(readonly)
        self.edit.returnPressed.connect(lambda: self.owner.insert_after(self))
        self.edit.textChanged.connect(lambda _t: self.owner.changed.emit())
        self.edit.installEventFilter(self)
        self.minus = QPushButton()
        self.minus.setObjectName("checkRemove")
        icons.set_icon(self.minus, "minus", "체크박스 지우기")
        self.minus.setFixedWidth(tokens.space("check-size"))
        self.minus.setIconSize(QSize(tokens.space("icon-sm"), tokens.space("icon-sm")))
        self.minus.setFocusPolicy(Qt.NoFocus)
        self.minus.clicked.connect(lambda: self.owner.remove(self))
        self.minus.setVisible(not readonly)
        h.addWidget(self.grip)
        h.addWidget(self.box)
        h.addWidget(self.edit, 1)
        h.addWidget(self.minus)
        self.setMinimumHeight(tokens.space("row"))

    def eventFilter(self, obj, e) -> bool:  # noqa: N802
        # ⌫ on an empty line removes it and goes to the line above (the way back from Return)
        if obj is self.edit and e.type() == QEvent.KeyPress and e.key() == Qt.Key_Backspace \
                and not self.edit.text() and not self.edit.isReadOnly():
            self.owner.remove(self, focus_prev=True)
            return True
        return super().eventFilter(obj, e)

    # dragging the row (grip, glyph or the row's edge; the line itself keeps its text selection)
    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton and not self.owner.readonly:
            self.owner.press(self, e.globalPosition().toPoint())
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        self.owner.drag(e.globalPosition().toPoint())
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        self.owner.release()
        super().mouseReleaseEvent(e)


class CheckList(QWidget):
    """The step's checkbox lines, any number; the last line is always ‘＋ 체크박스 추가’.
    Return adds a line below and goes to it; lines move by drag."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.readonly = False
        lay = QVBoxLayout(self)
        pad_v, pad_h = tokens.space("space-2"), tokens.space("margin")
        lay.setContentsMargins(pad_h, pad_v, pad_h, pad_v)
        lay.setSpacing(0)
        self.rows_lay = QVBoxLayout()
        self.rows_lay.setContentsMargins(0, 0, 0, 0)
        self.rows_lay.setSpacing(0)
        lay.addLayout(self.rows_lay)
        self.add_btn = QPushButton("＋ 체크박스 추가")
        self.add_btn.setObjectName("checkAdd")
        self.add_btn.setCursor(Qt.PointingHandCursor)
        self.add_btn.clicked.connect(lambda: self.add_line("", focus=True))
        lay.addWidget(self.add_btn, 0, Qt.AlignLeft)
        self._drag: CheckRow | None = None
        self._press: QPoint | None = None
        self._moved = False

    def rows(self) -> list[CheckRow]:
        return [self.rows_lay.itemAt(i).widget() for i in range(self.rows_lay.count())]

    def lines(self) -> list[str]:
        return [r.edit.text() for r in self.rows()]

    def set_lines(self, lines: list[str], readonly: bool = False) -> None:
        self.readonly = readonly
        for r in self.rows():
            self.rows_lay.removeWidget(r)
            r.hide()
            r.deleteLater()
        for t in lines:
            self.rows_lay.addWidget(CheckRow(self, t, readonly))
        self.add_btn.setVisible(not readonly)

    def add_line(self, text: str = "", index: int | None = None, focus: bool = False) -> CheckRow:
        row = CheckRow(self, text, self.readonly)
        self.rows_lay.insertWidget(self.rows_lay.count() if index is None else index, row)
        if focus:
            if self.isVisible():
                row.show()  # a widget only takes the focus once it is shown
            row.edit.setFocus()
        self.changed.emit()
        return row

    def insert_after(self, row: CheckRow) -> None:
        if self.readonly:
            return
        self.add_line("", self.rows().index(row) + 1, focus=True)

    def remove(self, row: CheckRow, focus_prev: bool = False) -> None:
        rows = self.rows()
        i = rows.index(row)
        self.rows_lay.removeWidget(row)
        row.hide()
        row.deleteLater()
        if focus_prev and i > 0:
            rows[i - 1].edit.setFocus()
            rows[i - 1].edit.end(False)
        self.changed.emit()

    # -- drag to reorder (the row follows the pointer; the others make room) --
    def press(self, row: CheckRow, gpos: QPoint) -> None:
        self._drag, self._press, self._moved = row, gpos, False

    def drag(self, gpos: QPoint) -> None:
        if self._drag is None or self._press is None:
            return
        if not self._moved and (gpos - self._press).manhattanLength() < DRAG_START:
            return
        if not self._moved:
            self._moved = True
            self._drag.setCursor(Qt.ClosedHandCursor)
        y = self.mapFromGlobal(gpos).y()
        others = [r for r in self.rows() if r is not self._drag]
        target = sum(1 for r in others if r.geometry().center().y() < y)
        if self.rows().index(self._drag) != target:
            self.rows_lay.removeWidget(self._drag)
            self.rows_lay.insertWidget(target, self._drag)

    def release(self) -> None:
        if self._drag is not None and self._moved:
            self._drag.unsetCursor()
            self.changed.emit()
        self._drag, self._press, self._moved = None, None, False


# ---- the steps list (inspector while editing) --------------------------------------------------
ROLE_INDEX = Qt.UserRole + 1
ROLE_CHECKS = Qt.UserRole + 2


class _StepDelegate(QStyledItemDelegate):
    """List rows 30: grip ⋮⋮, the number, the title (or ‘제목 없음’ secondary), ‘☑ n’ at the end;
    the chosen row is an accent 16% tint (inset 4, radius list-row)."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):  # noqa: N802
        return QSize(option.rect.width(), tokens.space("row") + 2)

    def paint(self, p, option, index) -> None:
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
        pad = tokens.space("space-2")
        x = r.left() + pad
        right = r.right() - tokens.space("row-pad")
        second = tokens.text("label-secondary", "region-box")
        f = QFont(option.font)
        f.setPixelSize(tokens.type_style("mac-body")["size"])
        fm = QFontMetrics(f)
        if not self.view.readonly:
            pm = _grip_pixmap()
            ph = pm.height() / pm.devicePixelRatio()
            p.drawPixmap(int(x), int(r.top() + (r.height() - ph) / 2), pm)
            x += int(pm.width() / pm.devicePixelRatio()) + tokens.space("gap-tight")
        p.setFont(tokens.tabular(f))
        p.setPen(second)
        num = f"{index.row() + 1}"
        nw = fm.horizontalAdvance("00")
        p.drawText(QRectF(x, r.top(), nw, r.height()), Qt.AlignVCenter | Qt.AlignLeft, num)
        x += nw + tokens.space("gap-tight")
        n = int(index.data(ROLE_CHECKS) or 0)
        trail = f"☑ {n}" if n else ""
        tw = fm.horizontalAdvance(trail) if trail else 0
        if trail:
            p.setFont(f)
            p.drawText(QRectF(right - tw, r.top(), tw, r.height()), Qt.AlignVCenter | Qt.AlignRight, trail)
        title = index.data(Qt.DisplayRole) or ""
        tf = QFont(f)
        tf.setWeight(QFont.Weight(600 if selected else 400))
        p.setFont(tf)
        p.setPen(tokens.color("label") if title else second)
        avail = max(0, right - x - (tw + tokens.space("gap-tight") if trail else 0))
        text = QFontMetrics(tf).elidedText(title or "제목 없음", Qt.ElideRight, int(avail))
        p.drawText(QRectF(x, r.top(), avail, r.height()), Qt.AlignVCenter | Qt.AlignLeft, text)
        p.restore()


class StepList(QListWidget):
    """The steps in order: click picks one, drag reorders, right click 복제 · 삭제."""
    picked = Signal(int)
    moved = Signal(list)          # the new order, as old indexes
    duplicate = Signal(int)
    delete = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.readonly = False
        self.setObjectName("listView")
        self.setFrameShape(QFrame.NoFrame)
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setItemDelegate(_StepDelegate(self))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.currentRowChanged.connect(lambda r: r >= 0 and self.picked.emit(r))

    def set_readonly(self, on: bool) -> None:
        self.readonly = on
        self.setDragDropMode(QAbstractItemView.NoDragDrop if on else QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)

    def set_steps(self, steps: list[W.OnboardingStep], current: int) -> None:
        self.blockSignals(True)
        self.clear()
        for i, s in enumerate(steps):
            it = QListWidgetItem(s.title)
            it.setData(ROLE_INDEX, i)
            it.setData(ROLE_CHECKS, len([c for c in s.checks if c.strip()]))
            it.setToolTip(s.title or "제목 없음")
            self.addItem(it)
        self.setCurrentRow(current)
        self.blockSignals(False)
        self.setFixedHeight(max(1, self.count()) * (tokens.space("row") + 2) + 2)

    def update_step(self, i: int, s: W.OnboardingStep) -> None:
        it = self.item(i)
        if it is not None:
            it.setText(s.title)
            it.setData(ROLE_CHECKS, len([c for c in s.checks if c.strip()]))

    def dropEvent(self, e) -> None:  # noqa: N802
        super().dropEvent(e)
        order = [self.item(i).data(ROLE_INDEX) for i in range(self.count())]
        if order != sorted(order):
            self.moved.emit(order)

    def _menu(self, pos) -> None:
        it = self.itemAt(pos)
        if it is None or self.readonly:
            return
        i = self.row(it)
        menu = QMenu(self)
        menu.addAction("복제", lambda: self.duplicate.emit(i))
        menu.addAction("삭제", lambda: self.delete.emit(i))
        menu.exec(self.viewport().mapToGlobal(pos))


class OnboardingSide(QWidget):
    """The inspector while editing: 단계 (List) · 온보딩 (웹앱에 보이기) · 온보딩 지우기…"""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("gap-group"))
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(inset_title("단계"))
        head.addStretch(1)
        self.add_btn = icons.set_icon(QPushButton("단계"), "plus", "단계 더하기")
        self.add_btn.setObjectName("plain")
        head.addWidget(self.add_btn)
        lay.addLayout(head)
        self.steps = StepList()
        lay.addWidget(self.steps)
        self.note = QLabel("줄을 끌어 순서를 바꿔요.")
        self.note.setObjectName("footnote")
        self.note.setContentsMargins(tokens.space("row-pad"), 0, 0, 0)
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.card_title = inset_title("온보딩")
        lay.addWidget(self.card_title)
        self.card = InsetGroup()
        self.visible = Switch()
        self.visible.setToolTip("끄면 웹앱에 이 온보딩이 나오지 않아요")
        self.visible.setChecked(True)
        self.card.add_row("웹앱에 보이기", self.visible)
        lay.addWidget(self.card)
        # 2026-12-10: onboarding is always shown (web + Mac); the switch is gone from the screen
        self.card_title.setVisible(False)
        self.card.setVisible(False)
        lay.addStretch(1)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, tokens.space("gap-section"), 0, 0)
        self.delete_btn = icons.set_icon(QPushButton("온보딩 지우기…"), "trash")
        self.delete_btn.setObjectName("destructive")
        bottom.addWidget(self.delete_btn)  # hig-delete: leading, apart from the safe actions
        bottom.addStretch(1)
        lay.addLayout(bottom)

    def set_readonly(self, on: bool) -> None:
        self.steps.set_readonly(on)
        for w in (self.add_btn, self.note, self.card_title, self.card, self.delete_btn):
            w.setVisible(not on)


# ---- the editor (canvas) ----------------------------------------------------------------------
class OnboardingEditor(QWidget):
    """Writes one 업무's onboarding. `closed` after 저장 / 취소; `save` and `delete_all` carry
    the 업무 id (the page sends them through the work controller)."""
    closed = Signal()
    save = Signal(str, list, bool)   # 업무 id, steps, 웹앱에 보이기
    delete_all = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pid = ""
        self.name = ""
        self.readonly = False
        self.steps: list[W.OnboardingStep] = [W.OnboardingStep()]
        self.original: tuple[list[W.OnboardingStep], bool] = ([], True)
        self.had_guide = False
        self.index = 0
        self._loading = False
        self.side = OnboardingSide()
        self._build()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(800)
        self._timer.timeout.connect(self.save_draft)
        s = self.side
        s.add_btn.clicked.connect(self.add_step)
        s.steps.picked.connect(self.go)
        s.steps.moved.connect(self._reordered)
        s.steps.duplicate.connect(self.duplicate_step)
        s.steps.delete.connect(self.delete_step)
        s.visible.toggled.connect(lambda _on: self._changed())
        s.delete_btn.clicked.connect(self._delete_all)

    @staticmethod
    def _hairline() -> QFrame:
        line = QFrame()
        line.setObjectName("hairline")
        line.setFixedHeight(1)
        return line

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("gap-group"))
        head = QHBoxLayout()
        back = icons.set_icon(QPushButton(), "chevron.left", "업무로 돌아가기")
        back.clicked.connect(self.cancel)
        self.w_title = QLabel()
        self.w_title.setObjectName("pageTitle")
        self.w_saved = QLabel()
        self.w_saved.setObjectName("muted")
        self.cancel_btn = QPushButton("취소")
        self.cancel_btn.clicked.connect(self.cancel)
        self.save_btn = QPushButton("저장")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.commit)
        head.addWidget(back)
        head.addWidget(self.w_title)
        head.addWidget(self.w_saved)
        head.addStretch(1)
        head.addWidget(self.cancel_btn)
        head.addWidget(self.save_btn)
        lay.addLayout(head)
        nav = QHBoxLayout()
        self.step_label = QLabel()
        self.step_label.setObjectName("stepCount")
        self.prev_btn = icons.set_icon(QPushButton(), "chevron.left", "이전 단계")
        self.next_btn = icons.set_icon(QPushButton(), "chevron.right", "다음 단계")
        self.prev_btn.clicked.connect(lambda: self.go(self.index - 1))
        self.next_btn.clicked.connect(lambda: self.go(self.index + 1))
        nav.addWidget(self.step_label)
        nav.addStretch(1)
        nav.addWidget(glass_capsule(self.prev_btn, self.next_btn))  # ‹ › in one capsule
        lay.addLayout(nav)
        self.box = QFrame()
        self.box.setObjectName("composeBox")
        bl = QVBoxLayout(self.box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("제목")
        self.title_edit.setObjectName("composeTitle")
        self.title_edit.setMaxLength(200)
        bl.addWidget(self.title_edit)
        bl.addWidget(self._hairline())
        self.body_edit = QTextEdit()
        self.body_edit.setPlaceholderText("내용")
        self.body_edit.setObjectName("composeBody")
        self.body_edit.setAcceptRichText(False)
        self.body_edit.document().setDocumentMargin(0)
        pad_v, pad_h = tokens.space("space-4"), tokens.space("margin")  # 16 top/bottom, 20 sides
        self.body_edit.setViewportMargins(pad_h, pad_v, pad_h, pad_v)
        self.body_edit.setMinimumHeight(4 * tokens.space("settings-row"))
        bl.addWidget(self.body_edit, 1)
        bl.addWidget(self._hairline())
        self.checks = CheckList()
        self.check_scroll = QScrollArea()
        self.check_scroll.setObjectName("checkScroll")
        self.check_scroll.setWidgetResizable(True)
        self.check_scroll.setFrameShape(QFrame.NoFrame)
        self.check_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.check_scroll.setWidget(self.checks)
        bl.addWidget(self.check_scroll)
        lay.addWidget(self.box, 1)
        self.title_edit.textChanged.connect(lambda _t: self._edited())
        self.body_edit.textChanged.connect(self._edited)
        self.checks.changed.connect(self._edited)

    # -- in --
    def open(self, project: W.WorkProject, readonly: bool = False) -> None:
        self.pid, self.name, self.readonly = project.id, project.name, readonly
        self.had_guide = bool(project.guide)
        self.original = (copy.deepcopy(project.guide), project.guide_visible)
        steps = copy.deepcopy(project.guide) or [W.OnboardingStep()]
        visible = project.guide_visible
        note = ""
        d = settings.load_settings().get(DRAFT_KEY)
        if not readonly and isinstance(d, dict) and d.get("pid") == project.id:
            ds = steps_from_data(d.get("steps"))
            if ds and (ds, bool(d.get("visible", True))) != self.original:
                steps, visible = ds, bool(d.get("visible", True))
                note = "쓰던 온보딩을 이어서 써요 · 임시 저장 " + str(d.get("saved", ""))[11:16]
        self.steps = steps
        self.index = 0
        self.w_title.setText(f"{project.name} · 온보딩")
        self.w_saved.setText(note)
        self.save_btn.setVisible(not readonly)
        self.cancel_btn.setText("닫기" if readonly else "취소")
        for w in (self.title_edit,):
            w.setReadOnly(readonly)
        self.body_edit.setReadOnly(readonly)
        self.side.set_readonly(readonly)
        self.side.visible.blockSignals(True)
        self.side.visible.setChecked(visible)
        self.side.visible.blockSignals(False)
        self.side.delete_btn.setVisible(not readonly and self.had_guide)
        self._load_step()
        if not readonly:
            self.title_edit.setFocus()

    def _load_step(self) -> None:
        self._loading = True
        s = self.steps[self.index]
        self.title_edit.setText(s.title)
        self.body_edit.setPlainText(s.body)
        self.checks.set_lines(s.checks, self.readonly)
        self._loading = False
        n = len(self.steps)
        self.step_label.setText(f"{self.index + 1}단계 / {n}")
        self.prev_btn.setEnabled(self.index > 0)
        self.next_btn.setEnabled(self.index < n - 1)
        self.side.steps.set_steps(self.steps, self.index)
        self._fit_checks()

    def _fit_checks(self) -> None:
        """The checkbox lines take what they need, up to half the box; then they scroll."""
        self.checks.adjustSize()
        need = self.checks.sizeHint().height()
        room = max(3 * tokens.space("row"), self.box.height() // 2) if self.box.height() > 0 else need
        self.check_scroll.setFixedHeight(min(need, room))

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._fit_checks()

    # -- out --
    def current(self) -> W.OnboardingStep:
        return W.OnboardingStep(title=self.title_edit.text(), body=self.body_edit.toPlainText(),
                                checks=self.checks.lines())

    def visible(self) -> bool:
        return True   # always shown since 2026-12-10

    def _edited(self) -> None:
        if self._loading:
            return
        self.steps[self.index] = self.current()
        self.side.steps.update_step(self.index, self.steps[self.index])
        self.side.steps.viewport().update()
        QTimer.singleShot(0, self._fit_checks)
        self._changed()

    def _changed(self) -> None:
        if not self.readonly:
            self._timer.start()

    def dirty(self) -> bool:
        if self.readonly:
            return False
        steps = [s for s in self.steps if s.title.strip() or s.body.strip() or any(c.strip() for c in s.checks)]
        return (steps, self.visible()) != self.original

    def go(self, i: int) -> None:
        if not 0 <= i < len(self.steps) or i == self.index and self.side.steps.currentRow() == i:
            return
        self.index = i
        self._load_step()

    def add_step(self) -> None:
        self.steps.insert(self.index + 1, W.OnboardingStep())
        self.index += 1
        self._load_step()
        self.title_edit.setFocus()
        self._changed()

    def duplicate_step(self, i: int) -> None:
        self.steps.insert(i + 1, copy.deepcopy(self.steps[i]))
        self.index = i + 1
        self._load_step()
        self._changed()

    def delete_step(self, i: int) -> None:
        del self.steps[i]
        if not self.steps:
            self.steps = [W.OnboardingStep()]
        self.index = min(i, len(self.steps) - 1)
        self._load_step()
        self._changed()

    def _reordered(self, order: list[int]) -> None:
        cur = self.steps[self.index]
        self.steps = [self.steps[i] for i in order]
        self.index = next(i for i, s in enumerate(self.steps) if s is cur)
        self._load_step()
        self._changed()

    # -- the draft kept on this Mac --
    def save_draft(self) -> None:
        if self.readonly or not self.pid:
            return
        data = settings.load_settings()
        if self.dirty():
            stamp = _now()
            data[DRAFT_KEY] = {"pid": self.pid, "steps": steps_to_data(self.steps), "visible": self.visible(),
                               "saved": stamp}
            self.w_saved.setText("임시 저장됨 · " + stamp[11:16])
        else:
            data.pop(DRAFT_KEY, None)
            self.w_saved.setText("")
        settings.save_settings(data)

    def drop_draft(self) -> None:
        self._timer.stop()
        data = settings.load_settings()
        d = data.get(DRAFT_KEY)
        if isinstance(d, dict) and d.get("pid") == self.pid:
            data.pop(DRAFT_KEY, None)
            settings.save_settings(data)

    # -- actions --
    def cancel(self) -> None:
        if self.dirty():
            box = QMessageBox(QMessageBox.Question, "온보딩", "바꾼 내용을 버릴까요?")
            box.setInformativeText("임시 저장해 두면 다음에 이 업무의 온보딩을 열 때 이어서 쓸 수 있어요.")
            keep = box.addButton("임시 저장하고 닫기", QMessageBox.AcceptRole)
            drop = box.addButton("버리기", QMessageBox.DestructiveRole)
            stay = box.addButton("계속 쓰기", QMessageBox.RejectRole)
            box.setDefaultButton(stay)
            box.exec()
            if box.clickedButton() is keep:
                self.save_draft()
            elif box.clickedButton() is drop:
                self.drop_draft()
            else:
                return
        else:
            self.drop_draft()
        self.closed.emit()

    def commit(self) -> None:
        if self.readonly:
            return
        steps = copy.deepcopy(self.steps)
        untitled = [i for i, s in enumerate(steps) if not s.title.strip()
                    and (s.body.strip() or any(c.strip() for c in s.checks))]
        if untitled:
            r = QMessageBox.question(self, "온보딩", f"제목 없는 단계 {len(untitled)}개는 저장되지 않아요. 그래도 저장할까요?",
                                     QMessageBox.Save | QMessageBox.Cancel, QMessageBox.Cancel)
            if r != QMessageBox.Save:
                self.go(untitled[0])
                self.title_edit.setFocus()
                return
        self._timer.stop()
        self.save.emit(self.pid, W.clean_steps(steps), self.visible())
        self.drop_draft()
        self.closed.emit()

    def _delete_all(self) -> None:
        if confirm_delete(self, "온보딩 지우기", f"‘{self.name}’의 온보딩을 지울까요? 단계 {len(self.steps)}개가 "
                          "모두 지워져요.", "지우기") != QMessageBox.Yes:
            return
        self._timer.stop()
        self.delete_all.emit(self.pid)
        self.drop_draft()
        self.closed.emit()


# ---- the inspector card (every 업무 kind) ------------------------------------------------------
class OnboardingCard(QWidget):
    """온보딩 card: '없음' + 만들기… / 'n단계 · 체크 m개' + 편집… (보기… for everyone else),
    then 함께 체크 (this round's shared checks, n/m) with 체크하기… for everyone (2026-12-10)."""
    open_editor = Signal(bool)      # read-only?
    open_checks = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("gap-group"))
        lay.addWidget(inset_title("온보딩"))
        self.card = InsetGroup()
        self.summary = QLabel("없음")
        self.btn = QPushButton("만들기…")
        self.btn.setObjectName("plain")
        self.btn.clicked.connect(lambda: self.open_editor.emit(not self.can_edit))
        self.row = self.card.add_row(self.summary, self.btn)
        self.progress = QLabel("함께 체크")
        self.check_btn = QPushButton("체크하기…")
        self.check_btn.setObjectName("plain")
        self.check_btn.setToolTip("누구나 어떤 순서로든 체크해요. 칸을 다 채우면 다음 차례를 위해 비워져요.")
        self.check_btn.clicked.connect(self.open_checks.emit)
        self.switch_row = self.card.add_row(self.progress, self.check_btn)
        lay.addWidget(self.card)
        self.can_edit = True
        self._loading = False

    def set_project(self, p: W.WorkProject | None, can_edit: bool, state: W.GuideState | None = None) -> None:
        self.can_edit = can_edit
        steps = p.guide if p is not None else []
        has = bool(steps)
        self.summary.setText(W.onboarding_summary(steps) if has else "없음")
        self.summary.setObjectName("" if has else "muted")
        self.summary.style().unpolish(self.summary)
        self.summary.style().polish(self.summary)
        self.btn.setText(("편집…" if has else "만들기…") if can_edit else "보기…")
        self.btn.setVisible(can_edit or has)
        if state is not None and has:
            self.progress.setText(f"함께 체크 · {state.round}회차 {state.filled}/{state.total}"
                                  + (f" · 지난 회차 {state.last_done[5:10].replace('-', '/')} 완료" if state.last_done else ""))
        self.switch_row.setVisible(has)
        self.card.restripe()


class WorkInspector(InspectorPanel):
    """The 업무 tab's inspector: the 당번 cards (rotations) and the 온보딩 card for every kind;
    while an onboarding is written, its steps instead."""

    def __init__(self, duty: InspectorPanel, side: OnboardingSide):
        super().__init__(wanted=False)
        self.duty = duty
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = CurrentStack()
        lay.addWidget(self.stack)
        normal = QWidget()
        nl = QVBoxLayout(normal)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(tokens.space("gap-section"))
        duty.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        nl.addWidget(duty)
        self.card = OnboardingCard()
        nl.addWidget(self.card)
        nl.addStretch(1)
        self.stack.addWidget(normal)
        self.stack.addWidget(side)
        duty.setVisible(duty.wanted)
        duty.wanted_changed.connect(lambda: duty.setVisible(duty.wanted))

    def set_project(self, p: W.WorkProject | None, can_edit: bool, state: W.GuideState | None = None) -> None:
        self.card.set_project(p, can_edit, state)
        self.set_wanted(p is not None or self.editing())

    def set_editing(self, on: bool) -> None:
        self.stack.setCurrentIndex(1 if on else 0)
        if on:
            self.set_wanted(True)

    def editing(self) -> bool:
        return self.stack.currentIndex() == 1


# ---- 온보딩 함께 체크 (2026-12-10) ------------------------------------------------------------
class GuideCheckDialog(QDialog):
    """The shared onboarding checklist on the Mac: one step a page, every box shows who checked it
    and when; anyone checks any box in any order, only the checker unchecks. Filling the last box
    ends the round (the next starts empty). A shared Mac asks who is checking, once per opening."""

    def __init__(self, ctrl, project: W.WorkProject, parent=None):
        super().__init__(parent)
        from ..core import people
        self.ctrl, self.p = ctrl, project
        self.filled = False
        self.who = people.me()
        self.setWindowTitle(f"{project.name} · 온보딩")
        self.setMinimumSize(460, 420)
        lay = QVBoxLayout(self)
        m = tokens.space("margin")
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(tokens.space("gap-tight"))
        self.k = QLabel()
        self.k.setObjectName("muted")
        lay.addWidget(self.k)
        self.title = QLabel()
        self.title.setObjectName("sectionTitle")
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.body = QLabel()
        self.body.setWordWrap(True)
        lay.addWidget(self.body)
        self.group = InsetGroup()
        lay.addWidget(self.group)
        note = QLabel("누가 체크했는지 모두에게 보여요(웹앱도 같이). 내가 누른 칸만 풀 수 있어요.")
        note.setObjectName("footnote")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)
        row = QHBoxLayout()
        self.prev = QPushButton("이전")
        self.next = QPushButton("다음")
        self.next.setObjectName("primary")
        self.prev.clicked.connect(lambda: self._go(-1))
        self.next.clicked.connect(lambda: self._go(1))
        row.addWidget(self.prev)
        row.addStretch(1)
        row.addWidget(self.next)
        lay.addLayout(row)
        st = ctrl.guide_state(project.id)
        self.index = 0
        for i in range(len(project.guide)):
            if st is None or any((i + 1, j + 1) not in st.checks for j in range(max(1, len(project.guide[i].checks)))):
                self.index = i
                break
        self._draw()

    def _boxes(self, i: int) -> list[str]:
        return self.p.guide[i].checks or ["읽었어요"]

    def _go(self, d: int) -> None:
        if d > 0 and self.index >= len(self.p.guide) - 1:
            self.accept()
            return
        self.index = max(0, min(len(self.p.guide) - 1, self.index + d))
        self._draw()

    def _draw(self) -> None:
        st = self.ctrl.guide_state(self.p.id) or W.GuideState()
        s = self.p.guide[self.index]
        self.k.setText(f"{self.index + 1} / {len(self.p.guide)} · {st.round}회차 함께 {st.filled}/{st.total}")
        self.title.setText(s.title)
        self.body.setText(s.body)
        self.body.setVisible(bool(s.body.strip()))
        while self.group.rows:
            r = self.group.rows.pop()
            r.hide()
            r.setParent(None)
            r.deleteLater()
        for j, text in enumerate(self._boxes(self.index)):
            c = st.checks.get((self.index + 1, j + 1))
            box = QCheckBox(text)
            box.setChecked(c is not None)
            mine = c is not None and c.who.strip().lower() == (self.who or "").strip().lower()
            box.setEnabled(c is None or mine)
            who = QLabel(f"{'나' if mine else c.who} · {c.at[5:16].replace('-', '/')}" if c is not None else "")
            who.setObjectName("muted")
            box.toggled.connect(lambda on, j=j: self._toggle(j + 1, on))
            self.group.add_row(box, who)
        self.prev.setEnabled(self.index > 0)
        self.next.setText("닫기" if self.index >= len(self.p.guide) - 1 else "다음")

    def _toggle(self, box: int, on: bool) -> None:
        if not self.who:
            from PySide6.QtWidgets import QInputDialog
            proj = getattr(getattr(self.ctrl, "parent_widget", None), "project", None)
            names = [mm.get("name") for mm in (proj.members() if proj is not None else []) if mm.get("name")]
            if names:
                name, ok = QInputDialog.getItem(self, "온보딩", "누가 체크하나요?", names, 0, False)
                self.who = name if ok else ""
            if not self.who:
                self._draw()
                return
        full = self.ctrl.check_guide(self.p.id, self.index + 1, box, self.who, on)
        if full:
            self.filled = True
            QMessageBox.information(self, "온보딩", f"‘{self.p.name}’ 온보딩 칸을 다 채웠어요. 다음 차례에는 처음부터 다시 체크해요.")
            self.accept()
            return
        self._draw()
