"""＋ 자산 추가: a sheet on the 자산 관리 page that writes a new row into the inventory file itself.

    공용 자산 추가                               개인 자산 추가
    넣을 곳   [Reagents › Enzymes  ⌄]            주인     [윤가온 (나)  ⌄]
    이름      [Puromycin|          ]             이름     [TMRM|        ]
              ┌ Puromycin · Gibco A1113803  지난 주문 26.10.02 ┐   suggestions: past orders,
              └ Puromycin · Sigma P8833     기타 › 품목        ┘   then stock (주문 화면과 같음)
    회사 · Cat# · 위치 · 수량 (or 재고 상태)    회사 · Cat# · 분류 · 위치 · 수량 · 구입일 · 비고
    ── Reagents › Enzymes에만 있는 칸 ──
    Condition · Remarks …
    ● 같은 Cat#가 이 파일에 이미 있어요 … [✓ 수량 더하기]          [취소] [추가]

The same item (Cat#, else name) in the target file is not added twice: its quantity goes up
(the user's choice, 2026-12-04); unticking 수량 더하기 adds a new row anyway.
"""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QFrame, QPushButton, QVBoxLayout, QWidget,
)

from ..core import personal_assets as PA
from ..core import places
from ..core.models import STOCK_STATES
from .inset import InsetGroup, inset_title
from .places_ui import PlaceDetails, PlacePicker
from .theme import tokens

STATE_CHOICES = [("ok", "충분"), ("low", "부족"), ("out", "소진"), ("", "미확인")]


def _muted(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("sectionFooter")
    lab.setWordWrap(True)
    return lab


def _dotted(day: str) -> str:
    return day[2:].replace("-", ".") if day else ""


class AddAssetDialog(QDialog):
    """scope 'common': pick a file › sheet; 'personal': pick the owner (only managers may pick
    someone else). `prefill` may hold place=(cid, sheet), owner, kind, location."""

    def __init__(self, parent, project, scope: str, user: str | None, manager: bool,
                 prefill: dict | None = None, order_sources=None):
        super().__init__(parent)
        self.project = project
        self.scope = scope
        self.user, self.manager = user, manager
        self.order_sources = order_sources or (lambda: (None, None))
        self.result_item: int | None = None
        self.merged = False
        self._sugs = []
        self._extra: dict[int, QLineEdit] = {}
        pre = prefill or {}
        self.setWindowTitle("자산 추가")
        self.setModal(True)

        lay = QVBoxLayout(self)
        m = tokens.space("margin")
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(tokens.space("space-2"))
        title = QLabel("공용 자산 추가" if scope == "common" else "개인 자산 추가")
        title.setObjectName("sectionTitle")
        lay.addWidget(title)
        lay.addWidget(_muted("넣을 곳의 맨 아래 줄에 저장되고, Common Asset 목록에도 바로 보입니다."
                             if scope == "common" else
                             "주인의 개인 품목 파일 맨 아래 줄에 저장되고, Personal Asset 목록에도 바로 보입니다."))

        top = InsetGroup()
        self.place = QComboBox()
        if scope == "common":
            for cat in PA.categories(project, "common"):
                sheets = project.subgroups(cat.id) or [""]
                for sh in sheets:
                    label = f"{cat.name} › {sh}" if sh else cat.name
                    self.place.addItem(label, f"{cat.id}\t{sh}")  # Qt keeps a str as it is
            want = pre.get("place")
            if want is not None:
                i = self.place.findData(f"{want[0]}\t{want[1]}")
                if i >= 0:
                    self.place.setCurrentIndex(i)
            top.add_row("넣을 곳", self.place, expand=True)
        else:
            names = PA.owners(project, "personal")
            for mbr in project.members():
                n = (mbr.get("name") or "").strip()
                if n and n not in names:
                    names.append(n)
            if user and user not in names:
                names.insert(0, user)
            for n in names:
                if manager or not user or n == user:
                    has = PA.person_file(project, n) is not None
                    self.place.addItem(f"{n}{' (나)' if n == user else ''}{'' if has else ' · 새 파일'}", n)
            i = self.place.findData(pre.get("owner") or user)
            self.place.setCurrentIndex(max(0, i))
            self.place.setEnabled(self.place.count() > 1)
            top.add_row("주인", self.place, expand=True)
        self.place.currentIndexChanged.connect(lambda _i: self._place_changed())
        self.name = QLineEdit()
        self.name.setPlaceholderText("이름 또는 Cat# (지난 주문과 재고에서 찾기)")
        self.name.textEdited.connect(self._typed)
        self.name.textChanged.connect(lambda _t: self._check_dup())
        self.name.installEventFilter(self)
        top.add_row("이름", self.name, expand=True)
        lay.addWidget(top)

        self.sug_list = QListWidget()
        self.sug_list.setVisible(False)
        self.sug_list.setFocusPolicy(Qt.NoFocus)
        self.sug_list.itemClicked.connect(lambda it: self._fill(self.sug_list.row(it)))
        lay.addWidget(self.sug_list)
        self.sug_hint = _muted("↑↓ 고르기 · Return 채우기 · Esc 새 품목으로 적기")
        self.sug_hint.setVisible(False)
        lay.addWidget(self.sug_hint)

        g = InsetGroup()
        self.company = QLineEdit()
        self.catalog = QLineEdit()
        self.catalog.textChanged.connect(lambda _t: self._check_dup())
        self.kind = QComboBox()
        self.kind.setEditable(True)
        self.kind.setInsertPolicy(QComboBox.NoInsert)
        self.location = PlacePicker()  # only the lab's 보관 위치 (several allowed)
        self.location.manage_requested.connect(self._manage_places)
        self.location.edited.connect(lambda _names: self._places_picked())
        self.detail = PlaceDetails()  # 세부 위치, one per chosen place
        self.qty = QLineEdit("1")
        self.state = QComboBox()
        for k, label in STATE_CHOICES:
            self.state.addItem(label, k)
        self.day = QLineEdit(date.today().isoformat())
        self.day.setPlaceholderText("yyyy-mm-dd")
        self.note = QLineEdit()
        g.add_row("회사", self.company, expand=True)
        g.add_row("Cat#", self.catalog, expand=True)
        self.kind_row = g.add_row("분류", self.kind, expand=True)
        g.add_row("위치", self.location, expand=True)
        self.qty_row = g.add_row("수량", self.qty, expand=True)
        self.state_row = g.add_row("재고 상태", self.state, expand=True)
        self.day_row = g.add_row("구입일", self.day, expand=True)
        self.note_row = g.add_row("비고", self.note, expand=True)
        lay.addWidget(g)
        lay.addWidget(self.detail)
        self.kind_row.setVisible(scope == "personal")
        self.note_row.setVisible(scope == "personal")

        self.extra_title = inset_title("")
        lay.addWidget(self.extra_title)
        self.extra_box = QWidget()
        self.extra_lay = QVBoxLayout(self.extra_box)
        self.extra_lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.extra_box)

        self.dup_box = QFrame()
        self.dup_box.setObjectName("card")
        dl = QVBoxLayout(self.dup_box)
        p = tokens.space("card-pad")
        dl.setContentsMargins(p, p, p, p)
        self.dup_text = QLabel()
        self.dup_text.setWordWrap(True)
        dl.addWidget(self.dup_text)
        self.merge = QCheckBox("수량 더하기 (새 줄을 만들지 않음)")
        self.merge.setChecked(True)
        self.merge.toggled.connect(lambda _on: self._update_ok())
        dl.addWidget(self.merge)
        self.dup_box.setVisible(False)
        lay.addWidget(self.dup_box)
        self.state_hint = _muted("이 파일에는 수량 열이 없어서, 재고 상태는 목록 화면과 같이 앱 설정에 저장됩니다.")
        lay.addWidget(self.state_hint)

        row = QHBoxLayout()
        self.where = _muted("")
        row.addWidget(self.where, 1)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton("추가")
        self.ok.setObjectName("primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept_add)
        row.addWidget(cancel)
        row.addWidget(self.ok)
        lay.addLayout(row)

        if pre.get("kind"):
            self.kind.setCurrentText(pre["kind"])
        self._pre_loc = pre.get("location", "")
        self._place_changed()
        # from an order that arrived (주문 › 입고됨 › 재고에 더하기…, 2026-12-10)
        for key, box in (("company", self.company), ("catalog", self.catalog), ("qty", self.qty)):
            if pre.get(key):
                box.setText(str(pre[key]))
        if pre.get("name"):
            self.name.setText(pre["name"])
        self.setMinimumWidth(520)
        self.name.setFocus()

    # ---- the target ----------------------------------------------------------------------
    def target(self) -> tuple[int | None, str]:
        """(category id, sheet) the row goes to; personal without a file yet: (None, '')."""
        data = self.place.currentData()
        if self.scope == "common":
            if not data:
                return None, ""
            cid, sheet = data.split("\t", 1)
            return int(cid), sheet
        cat = PA.person_file(self.project, data) if data else None
        if cat is None:
            return None, ""
        subs = self.project.subgroups(cat.id)
        return cat.id, (subs[0] if subs else "")

    def _place_changed(self) -> None:
        cid, sheet = self.target()
        rows = PA.collect(self.project, scope=self.scope)
        order = places.names(self.project, self.scope)
        loc = self.location.text_value() if self.location.order else self._pre_loc
        self.location.set_places(order, manage=places.is_head(self.project))
        self.location.set_text_value(loc if places.split(loc, order) is not None else "")
        self._places_picked()
        if self.scope == "personal":
            kind = self.kind.currentText()
            self.kind.clear()
            self.kind.addItems(PA.values(rows, "kind"))
            self.kind.setCurrentText(kind)
        has_qty = cid is None or self.scope == "personal" or PA.has_quantity(self.project, cid)
        self.qty_row.setVisible(has_qty)
        self.state_row.setVisible(not has_qty)
        self.state_hint.setVisible(not has_qty)
        self.state.setCurrentIndex(0)
        df = PA.date_field(self.project, cid) if cid is not None else None
        self.day_row.setVisible(cid is None or df is not None)
        if df is not None:
            self.day_row.findChild(QLabel).setText(df.name if self.scope == "common" else "구입일")
        # the file's own columns (common only: personal files all have the same ones)
        while self.extra_lay.count():
            w = self.extra_lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self._extra = {}
        extra = []
        if self.scope == "common" and cid is not None:
            used = PA.mapped_fields(self.project, cid)
            extra = [f for f in self.project.fields(cid) if not f.virtual and f.id not in used]
        if extra:
            grp = InsetGroup()
            for f in extra:
                e = QLineEdit()
                e.setPlaceholderText("비워 두기")
                if f.role == "owner" and self.user:
                    e.setText(self.user)
                grp.add_row(f.name, e, expand=True)
                self._extra[f.id] = e
            self.extra_lay.addWidget(grp)
            self.extra_title.setText(f"{self.place.currentText()}에만 있는 칸")
        self.extra_title.setVisible(bool(extra))
        self.extra_box.setVisible(bool(extra))
        self._align_labels()
        if self.scope == "common":
            self.where.setText(f"{self.place.currentText()} 맨 아래 줄에 저장")
        else:
            who = self.place.currentData() or ""
            self.where.setText(f"{who} 개인 품목 맨 아래 줄에 저장" if cid is not None else
                               f"‘{who} 개인 품목’ 파일을 Personal Asset 폴더에 새로 만들고 저장")
        self._check_dup()
        self.adjustSize()

    def _places_picked(self) -> None:
        """One 세부 위치 field per chosen place, keeping what was typed."""
        typed = self.detail.value() if self.detail.chosen or self.detail.fields else {}
        if len(self.detail.chosen) == 1 and len(self.location.value()) != 1:
            typed = {self.detail.chosen[0]: typed.get(self.detail.chosen[0], "")}
        elif len(self.detail.chosen) != 1 and len(self.location.value()) == 1 and typed.get(""):
            typed = {self.location.value()[0]: typed[""]}
        self.detail.set_places(self.location.value(), typed)
        self._align_labels()

    def _manage_places(self) -> None:
        """위치 관리… (the lab head): the 보관 위치 pane, then the menu again with its changes."""
        from . import places_ui
        places_ui.PlacesDialog(self.project, self, scope=self.scope).exec()
        order = places.names(self.project, self.scope)
        keep = [n for n in self.location.value() if n in order]
        self.location.set_places(order, manage=True)
        self.location.set_text_value(places.join(keep, order))

    def _align_labels(self) -> None:
        """One label column for every group, as wide as the longest header (a file's own
        columns can be long: ‘Species Reactivity’), at most 5 control heights."""
        labels = []
        for grp in self.findChildren(InsetGroup):
            for row in grp.rows:
                lab = row.findChild(QLabel)
                if lab is not None:
                    labels.append(lab)
        if not labels:
            return
        cap = 5 * tokens.space("control-md")
        w = max(2 * tokens.space("control-md"), min(cap, max(lab.sizeHint().width() for lab in labels)))
        for lab in labels:
            lab.setFixedWidth(w)
            lab.setToolTip(lab.text())

    # ---- suggestions (지난 주문, then stock) -----------------------------------------------
    def _typed(self, text: str) -> None:
        from ..core import order_history
        index, board = self.order_sources()
        try:
            self._sugs = order_history.suggestions(text, index, board, self.project)
        except Exception:  # noqa: BLE001  suggestions are a help, never a blocker
            self._sugs = []
        self.sug_list.clear()
        for s in self._sugs:
            where = (f"지난 주문 {_dotted(s.last_date)}" if s.source == "order" and s.last_date else
                     (s.category or "재고") + (f" · {s.stock}" if s.stock else ""))
            head = " · ".join(x for x in (s.name, " ".join(y for y in (s.company, s.catalog) if y)) if x)
            QListWidgetItem(f"{head}    {where}", self.sug_list)
        show = bool(self._sugs)
        self.sug_list.setVisible(show)
        self.sug_hint.setVisible(show)
        if show:
            self.sug_list.setCurrentRow(0)
            row_h = self.sug_list.sizeHintForRow(0)
            self.sug_list.setFixedHeight(row_h * min(len(self._sugs), 5) + 4)
        self.adjustSize()

    def _fill(self, i: int) -> None:
        if not 0 <= i < len(self._sugs):
            return
        s = self._sugs[i]
        self.name.setText(s.name)
        self.company.setText(s.company)
        self.catalog.setText(s.catalog)
        if s.source == "order" and s.last_date and not self.day.text().strip():
            self.day.setText(s.last_date)
        self._close_list()
        self.location.setFocus()

    def _close_list(self) -> None:
        self.sug_list.setVisible(False)
        self.sug_hint.setVisible(False)
        self._sugs = []
        self.adjustSize()

    def eventFilter(self, obj, e) -> bool:  # noqa: N802
        if obj is self.name and e.type() == QEvent.KeyPress and self.sug_list.isVisible():
            k = e.key()
            if k in (Qt.Key_Down, Qt.Key_Up):
                r = self.sug_list.currentRow() + (1 if k == Qt.Key_Down else -1)
                self.sug_list.setCurrentRow(max(0, min(r, self.sug_list.count() - 1)))
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                self._fill(self.sug_list.currentRow())
                return True
            if k == Qt.Key_Escape:
                self._close_list()
                return True
        return super().eventFilter(obj, e)

    # ---- the same item already there -----------------------------------------------------
    def _dup(self):
        cid, _sheet = self.target()
        if cid is None or not self.name.text().strip():
            return None
        return PA.duplicate(self.project, cid, self.name.text(), self.catalog.text())

    def _check_dup(self) -> None:
        it = self._dup()
        self.dup_box.setVisible(it is not None)
        if it is not None:
            rows = {r.item_id: r for r in PA.collect(self.project, scope=self.scope)}
            r = rows.get(it.id)
            cf = self.project.field_by_role(it.category_id, "catalog")
            same_cat = bool(self.catalog.text().strip()) and cf is not None and \
                PA._key(it.get(cf.id)) == PA._key(self.catalog.text())
            how = "같은 Cat#" if same_cat else "같은 이름"
            detail = ""
            if r is not None:
                detail = " · ".join(x for x in (r.name, r.location, f"수량 {r.quantity}" if r.quantity else "",
                                               PA.STATE_LABELS[r.state]) if x)
            self.dup_text.setText(f"{how}의 품목이 이 파일에 이미 있어요.\n{detail}")
        self._update_ok()

    def _update_ok(self) -> None:
        merging = self.dup_box.isVisibleTo(self) and self.merge.isChecked()
        self.ok.setText("수량 더하기" if merging else "추가")

    # ---- save ----------------------------------------------------------------------------
    def asset(self) -> PA.NewAsset:
        cid, _sheet = self.target()
        has_qty = self.qty_row.isVisibleTo(self)
        return PA.NewAsset(
            name=self.name.text().strip(), company=self.company.text().strip(),
            catalog=self.catalog.text().strip(),
            kind=self.kind.currentText().strip() if self.scope == "personal" else "",
            location=self.location.text_value(), detail=self.detail.text().strip(),
            quantity=self.qty.text().strip() if has_qty else "",
            day=self.day.text().strip() if self.day_row.isVisibleTo(self) else "",
            note=self.note.text().strip() if self.scope == "personal" else "",
            state=(self.state.currentData() or "") if not has_qty else "",
            extra={fid: e.text() for fid, e in self._extra.items()})

    def accept_add(self) -> None:
        a = self.asset()
        if not a.name:
            self.name.setFocus()
            self.name.setPlaceholderText("이름을 적어 주세요")
            return
        dup = self._dup()
        if dup is not None and self.merge.isChecked():
            PA.add_quantity(self.project, dup.id, a.quantity or "1")
            self.result_item, self.merged = dup.id, True
            self.accept()
            return
        cid, sheet = self.target()
        if cid is None:  # a person without a file yet
            cat = PA.make_person_file(self.project, self.place.currentData())
            cid, sheet = cat.id, ""
        self.result_item = PA.add_asset(self.project, cid, sheet, a)
        self.accept()


__all__ = ["AddAssetDialog", "STOCK_STATES"]
