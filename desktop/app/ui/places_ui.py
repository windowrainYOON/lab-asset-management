"""보관 위치 (2026-12-08): the picker, the settings pane and the one-time 위치 정리 preview.

    PlacePicker      [-80℃ + 4℃      ⌄]   a pop-up button; the menu has a check per place of
                     ✓ -80℃                the item's scope (several allowed, the menu stays open
                       -20℃                while you tick), a separator, 위치 미등록 (clears) and,
                     ✓ 4℃ …                for the lab head, 위치 관리… (opens PlacesDialog)
                     ─────────
                     위치 미등록
                     위치 관리…

    PlacesDialog     설정 → 보관 위치: [공용 자산 | 개인 자산], the list (name · item count, drag
                     to reorder), ＋ 위치 추가 · 이름 바꾸기… · 삭제…, 위치 정리…. Read-only with a
                     note for everyone but the lab head.

    CleanupDialog    위치 정리 미리보기: one row per distinct old 위치 text: 원래 값 → 새 위치
                     (a PlacePicker, editable) · 품목 수 · 확인할 점; [모두 | 위치 미등록만 |
                     확인 필요]; 나중에 / 적용 (backs up first).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QLineEdit, QWidget,
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QListWidgetItem, QMenu,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ..core import places
from ..core import settings as app_settings
from .inset import InsetGroup, inset_title
from .table_model import compact_rows
from .theme import icons, tokens
from .widgets import ListView, Segmented

OFFERED_KEY = "locations_cleanup_offered"  # this Mac showed the preview once (settings.json)
files_provider = None  # set by the main window: () -> {category id: the file's copy on this Mac}
MANAGE = "__manage__"


def _note(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("sectionFooter")
    lab.setWordWrap(True)
    return lab


class _StayOpenMenu(QMenu):
    """Ticking a place keeps the menu open, so several can be chosen in one go."""

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        a = self.activeAction()
        if a is not None and a.isCheckable() and a.isEnabled():
            a.trigger()
            return
        super().mouseReleaseEvent(e)


class PlacePicker(QPushButton):
    """A pop-up button for an item's 위치: only the lab's places (multi-select).
    `edited(list)` is sent when the menu closes with a different choice."""
    edited = Signal(list)
    manage_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.order: list[str] = []
        self.chosen: list[str] = []
        self.raw = ""          # a cell not standard yet (shown as it is until something is ticked)
        self.mixed = False     # several items with different places
        self.manage = False    # the lab head: 위치 관리… at the end
        self._menu = _StayOpenMenu(self)
        self._menu.aboutToShow.connect(self._fill)
        self._menu.aboutToHide.connect(self._closed)
        self.setMenu(self._menu)
        self._before: list[str] | None = None
        self._show()

    def set_places(self, order: list[str], manage: bool = False) -> None:
        self.order = list(order)
        self.manage = manage
        self._show()

    def set_text_value(self, text: str | None) -> None:
        """A cell's text (None: several items that differ)."""
        self.mixed = text is None
        parts = places.split(text or "", self.order) if text is not None else []
        self.raw = (text or "").strip() if parts is None else ""
        self.chosen = parts or []
        self._show()

    def value(self) -> list[str]:
        return list(self.chosen)

    def text_value(self) -> str:
        return places.join(self.chosen, self.order)

    def _show(self) -> None:
        if self.mixed:
            t = "여러 값"
        elif self.raw:
            t = self.raw
        else:
            t = places.SEP.join(self.chosen) if self.chosen else places.NO_PLACE
        self.setText(t)
        self.setToolTip(f"목록에 없는 값: {self.raw}\n목록에서 골라 주세요." if self.raw else t)

    def _fill(self) -> None:
        self._before = None if (self.mixed or self.raw) else list(self.chosen)
        m = self._menu
        m.clear()
        for n in self.order:
            a = m.addAction(n)
            a.setCheckable(True)
            a.setChecked(n in self.chosen and not self.mixed)
            a.toggled.connect(lambda on, n=n: self._tick(n, on))
        m.addSeparator()
        none = m.addAction(places.NO_PLACE)
        none.triggered.connect(self._clear)
        if self.manage:
            m.addSeparator()
            m.addAction("위치 관리…").triggered.connect(self.manage_requested.emit)

    def _tick(self, name: str, on: bool) -> None:
        if self.mixed or self.raw:
            self.chosen, self.mixed, self.raw = [], False, ""
        if on and name not in self.chosen:
            self.chosen.append(name)
        elif not on and name in self.chosen:
            self.chosen.remove(name)
        self.chosen.sort(key=lambda n: self.order.index(n) if n in self.order else len(self.order))
        self._show()

    def _clear(self) -> None:
        self.chosen, self.mixed, self.raw = [], False, ""
        self._before = self._before if self._before is not None else ["?"]
        self._show()

    def _closed(self) -> None:
        if self.mixed or self.raw:
            return
        if self._before is None or self._before != self.chosen:
            self.edited.emit(list(self.chosen))
        self._before = list(self.chosen)


class PlaceDetails(QWidget):
    """세부 위치, one field per chosen place: a stock in -80℃ and the one in use in 4℃ each
    say where exactly. One place: one field. `edited({place: text})` on each change
    ('' = the text that belongs to all places)."""
    edited = Signal(dict)
    HINT = "칸 번호, 자리 등 (예: 2A-2, 김누리 개인 자리)"

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("gap-tight"))
        self.title = inset_title(places.DETAIL)
        lay.addWidget(self.title)
        self.holder = QVBoxLayout()
        self.holder.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self.holder)
        self.group: InsetGroup | None = None
        self.fields: dict[str, QLineEdit] = {}
        self.chosen: list[str] = []
        self.set_places([], {})

    def set_places(self, chosen: list[str], subs: dict[str, str], editable: bool = True,
                   mixed: bool = False) -> None:
        self.chosen = list(chosen)
        if self.group is not None:
            self.group.setParent(None)
            self.group.deleteLater()
        self.group = InsetGroup()
        self.fields = {}
        if mixed:
            e = QLineEdit()
            e.setPlaceholderText("여러 값 · 품목을 하나만 고르면 고칠 수 있어요")
            e.setEnabled(False)
            self.group.add_row("모두", e, expand=True)
        elif len(chosen) <= 1:
            key = chosen[0] if chosen else ""
            e = QLineEdit(places.format_detail(subs, chosen))
            self.fields[key] = e
            self.group.add_row(key or places.NO_PLACE, e, expand=True)
        else:
            keys = ([""] if subs.get("") else []) + list(chosen)
            for k in keys:
                e = QLineEdit(subs.get(k, ""))
                self.fields[k] = e
                self.group.add_row(k or "모든 위치", e, expand=True)
        for k, e in self.fields.items():
            e.setPlaceholderText(self.HINT)
            e.setEnabled(editable)
            e.editingFinished.connect(lambda k=k, e=e: self._done(k, e))
        labels = [row.label for row in self.group.rows if row.label is not None]
        cap = 5 * tokens.space("control-md")
        w = max(2 * tokens.space("control-md"), min(cap, max((lb.sizeHint().width() for lb in labels), default=0)))
        for lb in labels:
            lb.setFixedWidth(w)
            lb.setToolTip(lb.text())
        self.holder.addWidget(self.group)
        self.title.setText(places.DETAIL if len(chosen) <= 1 else f"{places.DETAIL} (위치마다)")

    def value(self) -> dict[str, str]:
        out = {k: e.text().strip() for k, e in self.fields.items()}
        if len(self.chosen) == 1:
            out[""] = ""  # the one field holds everything
        return out

    def text(self) -> str:
        return places.format_detail(self.value(), self.chosen)

    def _done(self, key: str, e: QLineEdit) -> None:
        if e.isModified():
            e.setModified(False)
            out = {key: e.text().strip()}
            if len(self.chosen) == 1:
                out[""] = ""
            self.edited.emit(out)


# ---- 설정 → 보관 위치 ---------------------------------------------------------------------------
class PlacesDialog(QDialog):
    """The lab's places per scope. Every change is saved at once (SettingsPane)."""
    changed = Signal()

    def __init__(self, project, parent=None, scope: str = "common", files=None):
        super().__init__(parent)
        self.project = project
        self.scope = scope if scope in places.SCOPES else "common"
        self.files = files or files_provider  # () -> {category id: path}, for the 위치 정리 backup
        self.head = places.is_head(project)
        self.setWindowTitle("보관 위치")
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        m = tokens.space("margin")
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(tokens.space("space-2"))

        top = QHBoxLayout()
        self.switch = Segmented([(s, places.SCOPE_LABELS[s]) for s in places.SCOPES])
        self.switch.changed.connect(self.set_scope)
        top.addWidget(self.switch)
        top.addStretch(1)
        lay.addLayout(top)

        lay.addWidget(inset_title("위치 목록"))
        self.list = ListView("row")
        self.list.setObjectName("insetGroup")
        self.list.setDragDropMode(QAbstractItemView.InternalMove if self.head else QAbstractItemView.NoDragDrop)
        self.list.setDefaultDropAction(Qt.MoveAction)
        self.list.model().rowsMoved.connect(lambda *_a: self._moved())
        self.list.currentRowChanged.connect(lambda _r: self._update_buttons())
        self.list.itemDoubleClicked.connect(lambda _it: self.rename())
        lay.addWidget(self.list, 1)

        row = QHBoxLayout()
        row.setSpacing(tokens.space("space-2"))
        self.add_btn = icons.set_icon(QPushButton("위치 추가"), "plus")
        self.add_btn.clicked.connect(self.add)
        self.rename_btn = QPushButton("이름 바꾸기…")
        self.rename_btn.clicked.connect(self.rename)
        self.remove_btn = QPushButton("삭제…")
        self.remove_btn.clicked.connect(self.remove)
        for b in (self.add_btn, self.rename_btn, self.remove_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.hint = _note("끌어서 순서를 바꿉니다. 이 순서대로 위치 메뉴와 자산 관리의 위치별 상자가 놓입니다. "
                          f"‘{places.NO_PLACE}’은 위치가 비어 있는 품목이며 늘 맨 끝에 있습니다."
                          if self.head else
                          "랩장만 바꿀 수 있어요. 필요한 위치가 없으면 랩장에게 말해 주세요.")
        lay.addWidget(self.hint)

        bottom = QHBoxLayout()
        self.cleanup_btn = QPushButton("위치 정리…")
        self.cleanup_btn.setToolTip("예전에 자유롭게 적은 위치를 목록의 이름으로 바꾸기 (미리보기 후 적용)")
        self.cleanup_btn.clicked.connect(self.cleanup)
        self.cleanup_btn.setVisible(self.head)
        bottom.addWidget(self.cleanup_btn)
        bottom.addStretch(1)
        done = QPushButton("완료")
        done.setObjectName("primary")
        done.setDefault(True)
        done.clicked.connect(self.accept)
        bottom.addWidget(done)
        lay.addLayout(bottom)
        self.switch.set_current(self.scope)
        self.refresh()

    # ---- list ----------------------------------------------------------------------------
    def set_scope(self, scope: str) -> None:
        self.scope = scope
        self.refresh()

    def refresh(self, keep: str | None = None) -> None:
        cur = keep or (self.list.currentItem().data(Qt.UserRole) if self.list.currentItem() else None)
        counts = places.counts(self.project, self.scope)
        self.list.blockSignals(True)
        self.list.clear()
        for n in places.names(self.project, self.scope) + [places.NO_PLACE]:
            it = self.list.add_row(n, trail=f"{counts.get(n, 0):,}개", data=n)
            if n == places.NO_PLACE:
                it.setFlags(Qt.ItemIsEnabled)  # fixed: not picked, dragged or renamed
                it.setForeground(tokens.text("label-secondary"))
            elif not self.head:
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            else:
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled)
            it.setToolTip(f"{n} · {counts.get(n, 0)}개")
        self.list.blockSignals(False)
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == cur and cur != places.NO_PLACE:
                self.list.setCurrentRow(i)
        self._update_buttons()

    def _current(self) -> str | None:
        it = self.list.currentItem()
        n = it.data(Qt.UserRole) if it is not None else None
        return n if n and n != places.NO_PLACE else None

    def _update_buttons(self) -> None:
        for b in (self.add_btn, self.rename_btn, self.remove_btn):
            b.setEnabled(self.head)
        self.rename_btn.setEnabled(self.head and self._current() is not None)
        self.remove_btn.setEnabled(self.head and self._current() is not None)

    def _moved(self) -> None:
        order = [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]
        order = [n for n in order if n != places.NO_PLACE]
        if self.head and order != places.names(self.project, self.scope):
            places.set_names(self.project, self.scope, order)
            self.changed.emit()
        self.refresh()  # 위치 미등록 back at the end

    # ---- edits ---------------------------------------------------------------------------
    def _ask_name(self, title: str, text: str = "", old: str | None = None) -> str | None:
        while True:
            name, ok = QInputDialog.getText(self, title, "위치 이름 (예: -80℃, P3 4℃)", text=text)
            if not ok:
                return None
            why = places.check_name(self.project, self.scope, name, old)
            if not why:
                return name.strip()
            QMessageBox.information(self, title, why)
            text = name

    def add(self) -> None:
        if not self.head:
            return
        name = self._ask_name("위치 추가")
        if name and places.add(self.project, self.scope, name):
            self.changed.emit()
            self.refresh(keep=name)

    def rename(self) -> None:
        old = self._current()
        if not self.head or old is None:
            return
        new = self._ask_name("이름 바꾸기", old, old)
        if not new or new == old:
            return
        n = places.counts(self.project, self.scope).get(old, 0)
        if n:
            ok = QMessageBox.question(
                self, "이름 바꾸기",
                f"‘{old}’을 ‘{new}’로 바꿉니다.\n이 위치에 있는 {n:,}개 품목의 위치 칸도 함께 바뀝니다.")
            if ok != QMessageBox.Yes:
                return
        places.rename(self.project, self.scope, old, new)
        self.changed.emit()
        self.refresh(keep=new)

    def remove(self) -> None:
        name = self._current()
        if not self.head or name is None:
            return
        n = places.counts(self.project, self.scope).get(name, 0)
        target = None
        if n:
            others = [x for x in places.names(self.project, self.scope) if x != name] + [places.NO_PLACE]
            choice, ok = QInputDialog.getItem(
                self, "위치 삭제", f"‘{name}’에 있는 {n:,}개 품목을 어디로 옮길까요?", others, 0, False)
            if not ok:
                return
            target = None if choice == places.NO_PLACE else choice
        else:
            ok = QMessageBox.question(self, "위치 삭제", f"‘{name}’을 목록에서 뺄까요?")
            if ok != QMessageBox.Yes:
                return
        places.remove(self.project, self.scope, name, target)
        self.changed.emit()
        self.refresh()

    def cleanup(self) -> None:
        if not self.head:
            return
        dlg = CleanupDialog(self.project, self, files=self.files)
        if dlg.exec():
            self.changed.emit()
        self.refresh()


# ---- 위치 정리 미리보기 -------------------------------------------------------------------------
FILTERS = [("all", "모두"), ("unplaced", "위치 미등록만"), ("check", "확인 필요")]
C_SCOPE, C_ORIG, C_NEW, C_COUNT, C_WHY = range(5)


def backup_dir() -> Path:
    return app_settings.user_data_dir() / "backups" / f"위치 정리 {datetime.now():%Y%m%d-%H%M%S}"


class CleanupDialog(QDialog):
    """Old 위치 text → the lab's places, checked by the lab head before anything is written."""

    def __init__(self, project, parent=None, files=None, rows: list | None = None):
        super().__init__(parent)
        self.project = project
        self.files = files or files_provider
        self.rows = rows if rows is not None else places.plan(project)
        self.filter = "all"
        self.backup: Path | None = None
        self.changed_count = 0
        self.setWindowTitle("위치 정리 미리보기")
        self.setMinimumSize(760, 520)
        lay = QVBoxLayout(self)
        m = tokens.space("margin")
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(tokens.space("space-2"))
        title = QLabel("위치 정리 미리보기")
        title.setObjectName("sectionTitle")
        lay.addWidget(title)
        lay.addWidget(_note(
            "예전에 적은 위치를 보관 위치 목록의 이름으로 바꿉니다. 온도만 보고 골랐고, 나머지 글자"
            f"(칸 번호, 자리 등)는 ‘{places.DETAIL}’ 칸으로 옮겨 둡니다. 새 위치를 눌러 고칠 수 있고, "
            "두 곳을 고르면 둘 다 기록됩니다. 적용하기 전에 바뀌는 파일을 백업합니다."))
        top = QHBoxLayout()
        self.switch = Segmented(FILTERS)
        self.switch.changed.connect(self.set_filter)
        top.addWidget(self.switch)
        top.addStretch(1)
        self.summary = QLabel()
        self.summary.setObjectName("muted")
        top.addWidget(self.summary)
        lay.addLayout(top)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["구분", "원래 값", "새 위치", "품목 수", "확인할 점"])
        compact_rows(self.table, numeric=(C_COUNT,))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(C_ORIG, QHeaderView.Stretch)
        hh.setSectionResizeMode(C_WHY, QHeaderView.Stretch)
        lay.addWidget(self.table, 1)

        bottom = QHBoxLayout()
        bottom.addWidget(_note("나중에 하려면 설정 → 보관 위치 → 위치 정리…에서 다시 열 수 있어요."), 1)
        later = QPushButton("나중에")
        later.clicked.connect(self.reject)
        self.apply_btn = QPushButton("적용")
        self.apply_btn.setObjectName("primary")
        self.apply_btn.setDefault(True)
        self.apply_btn.clicked.connect(self.apply)
        bottom.addWidget(later)
        bottom.addWidget(self.apply_btn)
        lay.addLayout(bottom)
        self.switch.set_current("all")
        self._fill()

    def set_filter(self, key: str) -> None:
        self.filter = key
        self._fill()

    def _visible(self, r) -> bool:
        return self.filter == "all" or (self.filter == "unplaced" and r.unplaced) or (self.filter == "check" and r.check)

    def _fill(self) -> None:
        shown = [r for r in self.rows if self._visible(r)]
        self.table.setRowCount(0)
        self.table.setRowCount(len(shown))
        for i, r in enumerate(shown):
            cells = [places.SCOPE_LABELS[r.scope], r.shown, "", f"{len(r.items):,}", r.guess.reason]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                if c == C_COUNT:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if c == C_ORIG and r.guess.detail and r.names:
                    it.setToolTip(f"{places.DETAIL}에 남길 글자: {r.detail() or '없음'}")
                if c == C_WHY and r.check:
                    it.setForeground(tokens.text("orange"))
                self.table.setItem(i, c, it)
            p = PlacePicker()
            order = places.names(self.project, r.scope)
            p.set_places(order)
            p.set_text_value(places.join(r.names, order))
            p.edited.connect(lambda names, r=r: self._edited(r, names))
            self.table.setCellWidget(i, C_NEW, p)
        self.table.resizeColumnToContents(C_SCOPE)
        self.table.setColumnWidth(C_NEW, max(180, self.table.columnWidth(C_NEW)))
        self.table.resizeColumnToContents(C_COUNT)
        self._summary()

    def _summary(self) -> None:
        items = sum(len(r.items) for r in self.rows)
        self.summary.setText(f"값 {len(self.rows):,}가지 · 품목 {items:,}개 · "
                             f"위치 미등록 {sum(len(r.items) for r in self.rows if r.unplaced):,}개 · "
                             f"확인 필요 {sum(1 for r in self.rows if r.check):,}가지")
        self.apply_btn.setEnabled(bool(self.rows))

    def _edited(self, row, names: list[str]) -> None:
        row.names = list(names)  # the row stays where it is until the filter is picked again
        self._summary()

    def apply(self) -> None:
        n = sum(len(r.items) for r in self.rows if r.names or r.original)
        ok = QMessageBox.question(
            self, "위치 정리",
            f"{n:,}개 품목의 위치를 바꿉니다. 바뀌는 파일은 먼저 백업합니다.\n계속할까요?")
        if ok != QMessageBox.Yes:
            return
        files = {}
        try:
            files = self.files() if callable(self.files) else (self.files or {})
        except Exception:  # noqa: BLE001  the JSON record is still written
            files = {}
        try:
            self.changed_count, self.backup = places.apply_plan(self.project, self.rows, backup_dir(), files)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "위치 정리", f"적용하지 못했습니다.\n{exc}")
            return
        QMessageBox.information(self, "위치 정리",
                                f"{self.changed_count:,}개 품목의 위치를 정리했습니다.\n백업: {self.backup}")
        self.accept()


def offer_cleanup(parent, project, files=None) -> bool:
    """At launch: show the preview once to the lab head while old 위치 text is left.
    Returns True when something was written."""
    try:
        if project is None or not places.is_head(project):
            return False
        data = app_settings.load_settings()
        if data.get(OFFERED_KEY) or not places.needs_cleanup(project):
            return False
        data[OFFERED_KEY] = True
        app_settings.save_settings(data)
    except Exception:  # noqa: BLE001  never block opening the app
        return False
    return bool(CleanupDialog(project, parent, files=files).exec())
