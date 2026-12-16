"""통합 검색: inventory items plus every other record (주문 요청 · 주문 기록 · 장비 예약 · 공지 ·
업무 · 일정 · 예산). Records open read-only in the inspector; ‘열기’ goes to their tab."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QScrollArea, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from ..core.models import SCOPE_LABELS, state_label
from ..core.project import Project
from ..core.services.record_search import RecordHit, search_records
from ..core.services.search import parse_query, search
from .inset import InsetGroup, inset_title, value_label
from .table_model import state_dot
from .theme import tokens
from .widgets import InspectorPanel

HELP = ("검색 예시:  BamHI   ·   HeLa vials<2   ·   cat:plasmid state:소진   ·   "
        "location:-80   ·   scope:personal   ·   \"pcDNA3.1 Flag\"   ·   재고 말고도 주문 요청, 주문 기록, "
        "장비 예약, 공지, 업무, 일정, 예산 장부까지 찾습니다 (필터를 쓰면 재고만)")

REC = Qt.UserRole + 1

# oligo and plasmid stock: listed in their own section at the bottom of the results
SEQ_WORDS = ("oligo", "올리고", "primer", "프라이머", "plasmid", "플라스미드")
SEQ_SECTION = "올리고 · 플라스미드"


def is_seq_category(name: str) -> bool:
    """An oligo / primer / plasmid category (by its name)."""
    low = (name or "").lower()
    return any(w in low for w in SEQ_WORDS)


@dataclass
class PlasmidHit(RecordHit):
    """A Sequence Map plasmid map matched by name (from the cached summaries only)."""
    group_label: str = ""
    tab_key: str = ""     # "seq:common" / "seq:personal"

    @property
    def group(self) -> str:
        return self.group_label

    @property
    def tab(self) -> str:
        return self.tab_key


def _plasmid_hit(key: str, label: str, s) -> PlasmidHit:
    length = getattr(s, "length", 0) or 0
    circular = getattr(s, "circular", True)
    form = "원형" if circular else "선형"
    singles = list(getattr(s, "singles", []) or [])
    oligos = list(getattr(s, "oligos", []) or [])
    parts = []
    if length:
        parts.append(f"{length:,} bp")
    parts.append(form)
    if getattr(s, "cutting", None):
        parts.append(f"단일 절단 {len(singles)}")
    fields = [("길이", f"{length:,} bp" if length else ""), ("형태", form),
              ("feature 수", str(getattr(s, "features", "") or "")),
              ("단일 절단 효소", ", ".join(singles)), ("결합 올리고", ", ".join(oligos))]
    return PlasmidHit("plasmid", s.name, " · ".join(parts), [(k, v) for k, v in fields if v],
                      getattr(s, "key", s.name), "", f"{label} Plasmid (서열 지도)", key)


def search_plasmids(entries, text: str) -> list[PlasmidHit]:
    """Plasmid maps whose name holds every free word of the query (case ignored).
    Inventory-only filters leave them out, like the other records."""
    q = parse_query(text)
    if q.filters or q.state or q.category or q.scope or not q.terms:
        return []
    words = [t.lower() for t in q.terms]
    out = []
    for key, label, s in entries or []:
        name = (getattr(s, "name", "") or "").lower()
        if all(w in name for w in words):
            out.append(_plasmid_hit(key, label, s))
    out.sort(key=lambda h: (h.tab_key, h.title.lower()))
    return out


class RecordInspector(QWidget):
    """Read-only view of one record hit."""
    open_record = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hit: RecordHit | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*[tokens.space("row-pad")] * 4)
        self.kind = QLabel()
        self.kind.setObjectName("muted")
        lay.addWidget(self.kind)
        self.title = inset_title("")
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        lay.addWidget(self.scroll, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.open_btn = QPushButton("열기")
        self.open_btn.setDefault(True)
        self.open_btn.clicked.connect(lambda: self.hit and self.open_record.emit(self.hit))
        row.addWidget(self.open_btn)
        lay.addLayout(row)

    def show_hit(self, hit: RecordHit) -> None:
        self.hit = hit
        self.kind.setText(hit.group + " · 읽기 전용")
        self.title.setText(hit.title)
        group = InsetGroup()
        for k, v in hit.fields:
            lab = value_label(v)
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lab.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            group.add_row(k, lab, expand=True)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(group)
        hl.addStretch(1)
        self.scroll.setWidget(holder)
        self.open_btn.setVisible(bool(hit.tab))
        if hit.kind == "plasmid":
            self.open_btn.setText("플라스미드 탭에서 열기")
        else:
            self.open_btn.setText(f"{hit.group} 탭에서 열기" if hit.tab else "열기")


class SearchPage(QWidget):
    """The 검색 screen the sidebar's search field switches to (RegionLayout 「검색」): the
    filters sit in the row under the title — 종류 (with counts), 범위 (전체 or one category,
    preset to the list that was open), 시트 and 재고 상태 for inventory."""
    open_item = Signal(int, int)
    open_record = Signal(object)  # RecordHit

    def __init__(self, project: Project, parent=None):
        super().__init__(parent)
        self.project = project
        self.sources = lambda: {}
        # Sequence Map plasmids: [(tab key, "Common"/"Personal", PlasmidSummary)], cached data only
        self.plasmids = lambda: []
        self.text = ""
        self.hits: list = []
        self.records: list = []
        self.plasmid_hits: list = []
        self.kind = ""          # "" = 전체, "stock" = 재고, "seq" = 올리고·플라스미드, else a record kind
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*[tokens.space("margin")] * 4)  # window margin 20
        lay.setSpacing(tokens.space("space-2"))
        from .widgets import PageHeader
        self.header = PageHeader("검색")
        self.title = self.header  # setText = the meta ("‘품목’ 12건"); the L1 stays 검색
        lay.addWidget(self.header)
        # filters (a flow row: wraps when the canvas is narrow, never clipped)
        from .widgets import FlowLayout, fit_select
        self.filters = QWidget()
        fl = FlowLayout(self.filters, spacing=tokens.space("space-2"))
        self._flow = fl
        self.kind_holder = QWidget()
        self._kind_lay = QHBoxLayout(self.kind_holder)
        self._kind_lay.setContentsMargins(0, 0, 0, 0)
        self.kind_switch = None
        fl.addWidget(self.kind_holder)
        from PySide6.QtWidgets import QComboBox
        self.scope = QComboBox()
        self.scope.setToolTip("범위: 전체 또는 카테고리 하나")
        self.sheet = QComboBox()
        self.sheet.setToolTip("시트")
        self.state = QComboBox()
        self.state.setToolTip("재고 상태")
        self.state.addItem("모든 재고 상태", "")
        for k, label in (("ok", "충분 · 보유"), ("soon", "주문 임박"), ("low", "부족"), ("out", "소진 · 없음"),
                         ("unknown", "모름")):
            self.state.addItem(label, k)
        for c in (self.scope, self.sheet, self.state):
            try:
                fit_select(c)
            except Exception:  # noqa: BLE001
                pass
            fl.addWidget(c)
        self.scope.currentIndexChanged.connect(self._scope_changed)
        self.sheet.currentIndexChanged.connect(lambda _: self._render())
        self.state.currentIndexChanged.connect(lambda _: self._render())
        lay.addWidget(self.filters)
        hint = QLabel(HELP)
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["이름", "상태", "내용"])
        self.tree.setColumnWidth(0, 320)
        self.tree.setColumnWidth(1, 90)
        self.tree.itemActivated.connect(self._activated)
        self.tree.currentItemChanged.connect(self._selected)
        lay.addWidget(self.tree, 1)

        self.inspector_panel = InspectorPanel(wanted=False)
        il = QVBoxLayout(self.inspector_panel)
        il.setContentsMargins(0, 0, 0, 0)
        self.inspector = RecordInspector(self)
        self.inspector.open_record.connect(self.open_record)
        il.addWidget(self.inspector)
        self.inspector_panel.setMinimumWidth(320)
        self.inspector_panel.setMaximumWidth(380)

    def set_project(self, project: Project) -> None:
        self.project = project
        self.tree.clear()
        self.inspector_panel.set_wanted(False)

    def _group(self, label: str, under: QTreeWidgetItem | None = None) -> QTreeWidgetItem:
        parent = QTreeWidgetItem([label, "", ""])
        f = parent.font(0)
        f.setBold(True)
        parent.setFont(0, f)
        if under is not None:
            under.addChild(parent)
        else:
            self.tree.addTopLevelItem(parent)
        return parent

    def _section(self, label: str, spacer: bool = True) -> QTreeWidgetItem:
        """A section header (not selectable), after an empty spacer row."""
        if spacer:
            gap = QTreeWidgetItem(["", "", ""])
            gap.setFlags(Qt.NoItemFlags)
            gap.setData(0, Qt.UserRole + 2, "spacer")
            self.tree.addTopLevelItem(gap)
        head = QTreeWidgetItem([label, "", ""])
        f = head.font(0)
        f.setBold(True)
        head.setFont(0, f)
        head.setForeground(0, QBrush(tokens.color("label-secondary")))
        head.setFlags(Qt.ItemIsEnabled)
        head.setData(0, Qt.UserRole + 2, "section")
        self.tree.addTopLevelItem(head)
        return head

    # ---- running and filtering -------------------------------------------------------------
    def _fill_scope(self, category_id: int | None) -> None:
        self.scope.blockSignals(True)
        self.scope.clear()
        self.scope.addItem("범위: 전체", None)
        for c in self.project.categories():
            self.scope.addItem(f"범위: {c.name}", c.id)
        i = self.scope.findData(category_id) if category_id is not None else 0
        self.scope.setCurrentIndex(max(0, i))
        self.scope.blockSignals(False)
        self._fill_sheets()

    def _fill_sheets(self) -> None:
        cid = self.scope.currentData()
        self.sheet.blockSignals(True)
        self.sheet.clear()
        self.sheet.addItem("모든 시트", None)
        groups = self.project.subgroups(cid) if cid is not None else []
        for g in groups:
            self.sheet.addItem(g, g)
        self.sheet.setVisible(len(groups) > 1)
        self.sheet.blockSignals(False)

    def _scope_changed(self, _i: int) -> None:
        self._fill_sheets()
        self._render()

    def run(self, text: str, category_id: int | None = None, keep_scope: bool = False) -> int:
        """Search everything for text. category_id presets 범위 (the list that was open)."""
        if not keep_scope or self.scope.count() == 0:
            self._fill_scope(category_id)
        self.text = text
        self.hits = search(self.project, text, limit=1000)
        try:
            self.records = search_records(self.sources() or {}, text)
        except Exception:  # noqa: BLE001 - a broken record file must not break inventory search
            self.records = []
        try:
            self.plasmid_hits = search_plasmids(self.plasmids() or [], text)
        except Exception:  # noqa: BLE001 - a broken index must not break the search
            self.plasmid_hits = []
        return self._render()

    def _kinds(self, hits, records, plasmids=(), split: bool = True) -> list[tuple[str, str]]:
        seq = [h for h in hits if is_seq_category(h.category.name)] if split else []
        stock = len(hits) - len(seq)
        out = [("", f"전체 {len(hits) + len(records) + len(plasmids)}")]
        if stock:
            out.append(("stock", f"재고 {stock}"))
        seen: dict[str, tuple[str, int]] = {}
        for r in records:
            g, n = seen.get(r.kind, (r.group, 0))
            seen[r.kind] = (g, n + 1)
        out += [(k, f"{g} {n}") for k, (g, n) in seen.items()]
        if seq or plasmids:
            out.append(("seq", f"올리고·플라스미드 {len(seq) + len(plasmids)}"))
        return out

    def _set_kinds(self, items: list[tuple[str, str]]) -> None:
        from .widgets import Segmented
        if self.kind_switch is not None:
            self.kind_switch.hide()
            self.kind_switch.setParent(None)
            self.kind_switch.deleteLater()
        if self.kind not in dict(items):
            self.kind = ""
        self.kind_switch = Segmented(items)
        self.kind_switch.set_current(self.kind)
        self.kind_switch.changed.connect(self._kind_changed)
        self._kind_lay.addWidget(self.kind_switch)

    def _kind_changed(self, key: str) -> None:
        self.kind = key
        self._render(rebuild_kinds=False)

    def _render(self, rebuild_kinds: bool = True) -> int:
        cid = self.scope.currentData()
        sheet = self.sheet.currentData() if self.sheet.isVisible() else None
        state = self.state.currentData() or ""
        hits = [h for h in self.hits if (cid is None or h.category.id == cid)
                and (not sheet or h.item.subgroup == sheet) and (not state or h.state == state)]
        # records are not inventory: a category scope, a sheet or a stock state leaves them out
        records = [] if (cid is not None or sheet or state) else list(self.records)
        # Sequence Map plasmids are not inventory either
        plasmids = [] if (cid is not None or sheet or state) else list(self.plasmid_hits)
        split = cid is None  # one category chosen: no 올리고·플라스미드 section
        if rebuild_kinds:
            self._set_kinds(self._kinds(hits, records, plasmids, split))
        seq_hits = [h for h in hits if is_seq_category(h.category.name)] if split else []
        hits = [h for h in hits if not (split and is_seq_category(h.category.name))]
        if self.kind == "stock":
            records, seq_hits, plasmids = [], [], []
        elif self.kind == "seq":
            hits, records = [], []
        elif self.kind:
            hits, seq_hits, plasmids = [], [], []
            records = [r for r in records if r.kind == self.kind]
        more = " (재고는 상위 200개)" if max(len(hits), len(seq_hits)) > 200 else ""
        self.tree.clear()
        self.inspector_panel.set_wanted(False)
        groups: dict[object, QTreeWidgetItem] = {}

        def add_hits(items, under=None):
            for h in items[:200]:
                parent = groups.get(h.category.id)
                if parent is None:
                    label = f"{SCOPE_LABELS[h.category.scope]} / {h.category.name}"
                    parent = groups[h.category.id] = self._group(label, under)
                label = h.title + (f"  ·  {h.item.subgroup}" if h.item.subgroup else "")
                node = QTreeWidgetItem([label, state_label(h.state, h.category.kind), h.snippet])
                node.setIcon(1, state_dot(h.state))
                node.setData(0, Qt.UserRole, (h.category.id, h.item.id))
                parent.addChild(node)

        add_hits(hits)
        for r in records:
            parent = groups.get(r.kind)
            if parent is None:
                parent = groups[r.kind] = self._group(r.group)
            st = next((v for k, v in r.fields if k == "상태"), "")
            node = QTreeWidgetItem([r.title, st, r.summary])
            node.setData(0, REC, r)
            parent.addChild(node)
        if seq_hits or plasmids:
            section = self._section(f"{SEQ_SECTION}  ({len(seq_hits) + len(plasmids)})",
                                    spacer=self.tree.topLevelItemCount() > 0)
            add_hits(seq_hits, section)
            for r in plasmids:
                gkey = ("plasmid", r.tab_key)
                parent = groups.get(gkey)
                if parent is None:
                    parent = groups[gkey] = self._group(r.group, section)
                node = QTreeWidgetItem([r.title, "", r.summary])
                node.setData(0, REC, r)
                parent.addChild(node)
            section.setExpanded(True)
        for parent in groups.values():
            parent.setText(0, f"{parent.text(0)}  ({parent.childCount()})")
            parent.setExpanded(True)
        total = len(hits) + len(seq_hits) + len(records) + len(plasmids)
        self.title.setText(f"‘{self.text}’ {total}건{more}")
        return total

    def _selected(self, node: QTreeWidgetItem | None, _prev=None) -> None:
        rec = node.data(0, REC) if node is not None else None
        if rec is not None:
            self.inspector.show_hit(rec)
            self.inspector_panel.set_wanted(True)
        else:
            self.inspector_panel.set_wanted(False)

    def _activated(self, node: QTreeWidgetItem, _col: int) -> None:
        data = node.data(0, Qt.UserRole)
        if data:
            self.open_item.emit(*data)
            return
        rec = node.data(0, REC)
        if rec is not None and rec.tab:
            self.open_record.emit(rec)
