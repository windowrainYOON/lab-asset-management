"""파일 열 맞추기 (설정 → 열 맞추기…, approved 2026-12-10).

For each stock file: whether it goes into 자산 관리 · 대시보드, and which column is 이름 · 위치 ·
날짜 · 수량 · 재고 유무 · Cat# · 담당자. Every pop-up shows three example values of the column it
points at. The app fills in its guesses first (tag ‘짐작’), so most of the time a look and 완료
is enough; 완료 keeps every file's choice for the whole lab (core/column_map.save).

Q1 a file nobody matched is in when 2+ of 이름 · 위치 · 수량 are found (‘확인 필요’);
Q2 a 위치 column whose values look like stock numbers gets a warning, never a block;
Q3 only the lab head changes it, others look.
Personal 개인 품목 files with the same columns are one row and are matched together.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QSplitter, QVBoxLayout, QWidget)

from ..core import column_map as CM
from ..core import settings as app_settings
from .theme import tokens
from .widgets import Switch, fit_select, status_dot

OFFERED_KEY = "column_map_offered"  # local: files already offered to this Mac's head
STATUS_DOT = {"ok": "green", "check": "orange", "off": "gray"}
STATUS_TEXT = {"ok": "맞춤", "check": "확인 필요", "off": "자산 관리에서 뺌"}


def _muted(text: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("muted")
    lab.setWordWrap(True)
    return lab


class _Entry:
    """One row of the list: a common file, or the personal files that share their columns."""

    def __init__(self, project, cats: list, scope: str):
        self.project, self.cats, self.scope = project, list(cats), scope
        first = cats[0]
        self.headers = [f.name for f in CM.real_fields(project, first.id)]
        e = CM.entry(project, first)
        g = CM.guessed(project, first.id)
        self.include = (e.get("include") if e is not None and "include" in e
                        else CM.default_include(project, first.id))
        self.roles: dict[str, str] = {}
        self.confirmed = bool(e and e.get("confirmed"))
        for role, _l in CM.ROLES:
            if self.confirmed and role in (e.get("roles") or {}):
                self.roles[role] = str(e["roles"][role] or "")
            else:
                f = g.get(role)
                self.roles[role] = f.name if f is not None else ""
        self.touched = False

    @property
    def title(self) -> str:
        if len(self.cats) > 1:
            return f"개인 품목 파일 {len(self.cats)}개"
        return self.cats[0].name

    def field(self, name: str):
        cid = self.cats[0].id
        return next((f for f in CM.real_fields(self.project, cid) if f.name == name), None)

    def status(self) -> str:
        if not self.include:
            return "off"
        if not self.confirmed and not self.touched:
            return "check"
        loc = self.field(self.roles.get("location", ""))
        if loc is not None and not CM.place_values_ok(self.project, self.cats[0].id, loc):
            return "check"
        return "ok"


def entries(project) -> list[_Entry]:
    out = []
    for c in project.categories("common"):
        if c.kind == "managed":
            out.append(_Entry(project, [c], "common"))
    groups: dict[tuple, list] = {}
    for c in project.categories("personal"):
        groups.setdefault(CM.signature(project, c.id), []).append(c)
    for cats in groups.values():
        out.append(_Entry(project, cats, "personal"))
    return out


class ColumnMapDialog(QDialog):
    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project
        self.head = CM.can_edit(project)
        self.items = entries(project)
        self.cur: _Entry | None = None
        self.setWindowTitle("파일 열 맞추기")
        self.setMinimumSize(860, 560)
        lay = QVBoxLayout(self)
        m = tokens.space("margin")
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(tokens.space("space-2"))
        title = QLabel("파일 열 맞추기")
        title.setObjectName("sectionTitle")
        lay.addWidget(title)
        self.summary = _muted()
        lay.addWidget(self.summary)
        lay.addWidget(_muted("왼쪽 점: 초록 = 맞춤, 주황 = 확인 필요(짐작했거나 값이 이상함), 회색 = 자산 관리에서 뺌. "
                             "앱이 먼저 짐작해 채워 두었으니 훑어보고 완료를 누르면 됩니다."
                             if self.head else
                             "열 맞추기는 연구실 전체에 적용되어 랩장만 바꿀 수 있어요. 여기서는 보기만 합니다."))

        split = QSplitter(Qt.Horizontal)
        self.list = QListWidget()
        self.list.setObjectName("insetGroup")
        self.list.currentRowChanged.connect(self._show)
        split.addWidget(self.list)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(tokens.space("space-4"), 0, 0, 0)
        rl.setSpacing(tokens.space("space-2"))
        self.file_title = QLabel()
        self.file_title.setObjectName("sectionTitle")
        rl.addWidget(self.file_title)
        self.file_sub = _muted()
        rl.addWidget(self.file_sub)
        inc = QHBoxLayout()
        inc.addWidget(QLabel("자산 관리 · 대시보드에 넣기"))
        inc.addStretch(1)
        self.include = Switch()
        self.include.toggled.connect(self._include_changed)
        inc.addWidget(self.include)
        rl.addLayout(inc)
        form = QFormLayout()
        form.setHorizontalSpacing(tokens.space("space-3"))
        form.setVerticalSpacing(tokens.space("space-2"))
        self.pops: dict[str, QComboBox] = {}
        self.samples: dict[str, QLabel] = {}
        self.tags: dict[str, QLabel] = {}
        for role, label in CM.ROLES:
            row = QHBoxLayout()
            box = QComboBox()
            box.activated.connect(lambda _i, r=role: self._role_changed(r))
            fit_select(box)
            box.setMinimumWidth(200)
            self.pops[role] = box
            row.addWidget(box)
            tag = QLabel()
            tag.setObjectName("muted")
            self.tags[role] = tag
            row.addWidget(tag)
            sample = _muted()
            sample.setWordWrap(False)
            self.samples[role] = sample
            row.addWidget(sample, 1)
            form.addRow(label, row)
        rl.addLayout(form)
        self.warn = QLabel()
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet(f"color: {tokens.css(tokens.text('orange'))}")
        rl.addWidget(self.warn)
        rl.addStretch(1)
        split.addWidget(right)
        split.setSizes([280, 580])
        lay.addWidget(split, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        later = QPushButton("나중에" if self.head else "닫기")
        later.clicked.connect(self.reject)
        bottom.addWidget(later)
        self.done_btn = QPushButton("완료")
        self.done_btn.setObjectName("primary")
        self.done_btn.setDefault(True)
        self.done_btn.clicked.connect(self.finish)
        self.done_btn.setVisible(self.head)
        bottom.addWidget(self.done_btn)
        lay.addLayout(bottom)
        self._fill_list()
        if self.items:
            first_check = next((i for i, e in enumerate(self.items) if e.status() == "check"), 0)
            self.list.setCurrentRow(first_check)

    # ---- list --------------------------------------------------------------------------------
    def _fill_list(self) -> None:
        cur = self.list.currentRow()
        self.list.blockSignals(True)
        self.list.clear()
        for e in self.items:
            it = QListWidgetItem(e.title)
            st = e.status()
            it.setIcon(status_dot(STATUS_DOT[st]))
            it.setToolTip(f"{'Common Asset' if e.scope == 'common' else 'Personal Asset'} · {STATUS_TEXT[st]}")
            self.list.addItem(it)
        self.list.blockSignals(False)
        if 0 <= cur < self.list.count():
            self.list.setCurrentRow(cur)
        n_c = sum(1 for e in self.items if e.scope == "common")
        n_p = sum(len(e.cats) for e in self.items if e.scope == "personal")
        n_chk = sum(1 for e in self.items if e.status() == "check")
        self.summary.setText(f"Common Asset {n_c}개 · Personal Asset {n_p}개 · 확인이 필요한 파일 {n_chk}개")

    def _refresh_dot(self) -> None:
        r = self.list.currentRow()
        if self.cur is None or r < 0:
            return
        st = self.cur.status()
        self.list.item(r).setIcon(status_dot(STATUS_DOT[st]))
        n_chk = sum(1 for e in self.items if e.status() == "check")
        text = self.summary.text().rsplit("·", 1)[0]
        self.summary.setText(f"{text}· 확인이 필요한 파일 {n_chk}개")

    # ---- one file -----------------------------------------------------------------------------
    def _show(self, row: int) -> None:
        self.cur = self.items[row] if 0 <= row < len(self.items) else None
        e = self.cur
        if e is None:
            return
        self.file_title.setText(e.title)
        self.file_sub.setText(("같은 열을 가진 파일을 한 번에 맞춥니다: " + ", ".join(c.name for c in e.cats[:4])
                               + (" …" if len(e.cats) > 4 else "")) if len(e.cats) > 1 else
                              ("Common Asset" if e.scope == "common" else "Personal Asset"))
        self.include.blockSignals(True)
        self.include.setChecked(bool(e.include))
        self.include.setEnabled(self.head)
        self.include.blockSignals(False)
        for role, _l in CM.ROLES:
            box = self.pops[role]
            box.blockSignals(True)
            box.clear()
            box.addItem("없음", "")
            for h in e.headers:
                box.addItem(h, h)
            box.setCurrentIndex(max(0, box.findData(e.roles.get(role, ""))))
            box.setEnabled(self.head and e.include)
            box.blockSignals(False)
            box.currentIndexChanged.emit(box.currentIndex())  # fit_select: refit
            self._update_role(role)
        self._update_warn()

    def _update_role(self, role: str) -> None:
        e = self.cur
        f = e.field(e.roles.get(role, "")) if e else None
        vals = CM.samples(self.project, e.cats[0].id, f) if f is not None else []
        self.samples[role].setText(" · ".join(vals) if vals else ("값 없음" if f is not None else ""))
        self.samples[role].setToolTip(" · ".join(vals))
        self.tags[role].setText("" if f is None else ("확인" if (e.confirmed or e.touched) else "짐작"))

    def _update_warn(self) -> None:
        e = self.cur
        loc = e.field(e.roles.get("location", "")) if e else None
        bad = loc is not None and e.include and not CM.place_values_ok(self.project, e.cats[0].id, loc)
        self.warn.setText(f"‘{loc.name}’ 값이 대부분 번호처럼 보여요(예: "
                          f"{', '.join(CM.samples(self.project, e.cats[0].id, loc, 2))}). 위치 열이 맞는지 "
                          "확인해 주세요. 맞으면 그대로 두어도 됩니다." if bad else "")
        self.warn.setVisible(bad)

    def _role_changed(self, role: str) -> None:
        e = self.cur
        if e is None:
            return
        e.roles[role] = self.pops[role].currentData() or ""
        e.touched = True
        for r, _l in CM.ROLES:
            self._update_role(r)
        self._update_warn()
        self._refresh_dot()

    def _include_changed(self, on: bool) -> None:
        if self.cur is None:
            return
        self.cur.include = on
        self.cur.touched = True
        for box in self.pops.values():
            box.setEnabled(self.head and on)
        self._update_warn()
        self._refresh_dot()

    # ---- save ---------------------------------------------------------------------------------
    def finish(self) -> None:
        """완료: every file's choice (the guesses shown, or what was changed) for the whole lab."""
        if not self.head:
            self.reject()
            return
        for e in self.items:
            for c in e.cats:
                CM.save(self.project, c, e.include, e.roles)
        self.accept()


def offer(parent, project) -> bool:
    """At launch, to the lab head only: open the sheet while some file was never matched, once
    for each new set of files. Returns True when something was saved."""
    try:
        if project is None or not project.members() or not CM.can_edit(project):
            return False  # no members yet: the lab is not set up (also a fresh test folder)
        cats = [c for c in project.categories("common") if c.kind == "managed"] + project.categories("personal")
        todo = sorted(c.name for c in CM.unmatched(project, cats))
        if not todo:
            return False
        data = app_settings.load_settings()
        seen = set(data.get(OFFERED_KEY) or [])
        if set(todo) <= seen:
            return False
        data[OFFERED_KEY] = sorted(seen | set(todo))
        app_settings.save_settings(data)
    except Exception:  # noqa: BLE001  never block opening the app
        return False
    return bool(ColumnMapDialog(project, parent).exec())
