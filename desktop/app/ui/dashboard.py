"""Main dashboard: the briefing (공용 only), then this scope's 자산 관리 area (AssetsPage, embedded).

Until 2026-12-08 chips switched between 재고 관리 (managed), 재고 현황 (status) and 자산 관리.
Only 자산 관리 is shown now; KindSection and its helpers are kept so the old areas can be
brought back, and an old saved ``dashboard_kind`` setting is ignored.
"""
from __future__ import annotations

from datetime import date

from PySide6.QtCharts import (
    QBarCategoryAxis, QBarSet, QChart, QChartView, QHorizontalStackedBarSeries, QLegend, QPieSeries,
    QValueAxis,
)
from PySide6.QtCore import QMargins, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QListWidget, QMessageBox, QPushButton, QScrollArea, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..core import people
from ..core import settings as app_settings
from ..core.nav_tabs import ASSETS_LABEL
from ..core.models import CATEGORY_KINDS, KIND_DESCRIPTIONS, SCOPE_LABELS, SCOPES, state_label
from ..core.project import Project
from ..core.services.inventory import Report, build_report


def hidden_categories(project) -> set[int]:
    """Lists hidden in the sidebar are left off the dashboards too."""
    from ..core import nav_tabs
    hidden = nav_tabs.hidden_tabs()
    return {t.category_id for sec in nav_tabs.all_sections(project) for t in sec.tabs
            if t.key in hidden and t.category_id}
from .assets_view import AssetsPage
from .table_model import STATE_COLORS, compact_rows, numeric_cell, state_dot
from .theme import icons, tokens
from .widgets import Card, ListView, PageHeader, Segmented, StatTile

KIND_KEY = "dashboard_kind"  # the chip the user had open, kept in the local settings (personal: + _personal)
AREAS = {**CATEGORY_KINDS, "assets": ASSETS_LABEL}

HISTORY_LABELS = {"value": "수정", "item": "상태", "item_add": "추가", "item_delete": "삭제",
                  "import": "가져오기", "category_add": "카테고리"}
CARD_COLUMNS = 4
# components/Chart: contiguous fills are split by a 2px gap in the surface color, and
# series differ by marker shape as well as color (circle, diamond, square, triangle).
SEGMENT_GAP = 2
LEGEND_SHAPES = [QLegend.MarkerShapeCircle, QLegend.MarkerShapeRotatedRectangle,
                 QLegend.MarkerShapeRectangle, QLegend.MarkerShapeTriangle, QLegend.MarkerShapeStar]

# States drawn for each kind, in legend order. "low" counts as 보유 for status categories.
KIND_STATES = {
    "managed": ["ok", "soon", "low", "out", "unknown"],
    "status": ["ok", "out", "unknown"],
}


def _card() -> QFrame:
    f = QFrame()
    f.setObjectName("card")
    return f


def _when(ts: str) -> str:
    """'오늘 15:20', '어제 09:10' or '11/28 15:20' (end of a history row, tabular)."""
    from datetime import date, timedelta
    ts = (ts or "").replace("T", " ")
    day, _, clock = ts.partition(" ")
    clock = clock[:5]
    try:
        d = date.fromisoformat(day[:10])
    except ValueError:
        return ts[:16]
    today = date.today()
    if d == today:
        return f"오늘 {clock}"
    if d == today - timedelta(days=1):
        return f"어제 {clock}"
    return f"{d.month}/{d.day} {clock}" if d.year == today.year else f"{d.isoformat()} {clock}"


def _counts(summary, kind: str) -> dict[str, int]:
    c = dict(summary.counts)
    if kind == "status":
        c["ok"] += c.pop("low") + c.pop("soon")
    return c


class KpiCard(StatTile):
    """The dashboard's numbers are StatTiles (Card 수치), the same tile as 출퇴근 기록's."""


class CategoryCard(QFrame):
    clicked = Signal(int)

    def __init__(self, summary, kind: str):
        super().__init__()
        self.setObjectName("card")
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("interactive", True)  # Card: hover darkens 8%
        self.category_id = summary.category.id
        counts = _counts(summary, kind)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(*[tokens.space("card-pad")] * 4)
        chart = QChart()
        series = QPieSeries()
        series.setHoleSize(0.58)
        series.setPieSize(0.95)
        for state in KIND_STATES[kind]:
            if counts[state]:
                sl = series.append(state_label(state, kind), counts[state])
                sl.setColor(STATE_COLORS[state])
                sl.setBorderColor(tokens.color("region-box"))  # card surface
                sl.setBorderWidth(SEGMENT_GAP)
        if summary.total == 0:
            sl = series.append("비어 있음", 1)
            sl.setColor(tokens.color("gray-5"))
        chart.addSeries(series)
        chart.legend().hide()
        chart.setBackgroundVisible(False)
        chart.setMargins(QMargins(0, 0, 0, 0))
        chart.layout().setContentsMargins(0, 0, 0, 0)
        view = QChartView(chart)
        view.setRenderHint(QPainter.Antialiasing)
        view.setFixedSize(92, 92)
        view.setStyleSheet("background: transparent;")
        view.setAttribute(Qt.WA_TransparentForMouseEvents)
        view.setAccessibleName(f"{summary.category.name} 상태 비율 도넛 차트")
        lay.addWidget(view)
        text = QVBoxLayout()
        name = QLabel(summary.category.name)
        name.setObjectName("cardTitle")
        name.setWordWrap(True)
        total = QLabel(f"{summary.total}")
        total.setObjectName("cardValue")
        if kind == "managed":
            line = f"임박 {counts['soon']} · 부족 {counts['low']} · 소진 {counts['out']}"
            if summary.tracked:
                note = f"주문 필요 {summary.shortage_ratio * 100:.0f}%"
            else:
                note = "수량 컬럼 미지정"
        else:
            line = f"보유 {counts['ok']} · 없음 {counts['out']}"
            note = f"미확인 {counts['unknown']}" if counts["unknown"] else "모두 확인됨"
        nb = " · ".join(part.replace(" ", "\u00a0") for part in line.split(" · "))  # wrap between counts only
        detail = QLabel(f"{nb}\n{note}")
        detail.setObjectName("muted")
        detail.setWordWrap(True)  # narrow windows wrap the counts instead of scrolling sideways
        self.setAccessibleName(f"{summary.category.name}, 전체 {summary.total}개, {line}, {note}")
        self.setToolTip("눌러서 이 파일 열기")
        text.addWidget(name)
        text.addWidget(total)
        text.addWidget(detail)
        text.addStretch(1)
        lay.addLayout(text, 1)

    def mouseReleaseEvent(self, event):
        self.clicked.emit(self.category_id)
        super().mouseReleaseEvent(event)


class KindSection(QWidget):
    """KPI row, category cards and an attention list for one category type."""
    open_category = Signal(int)
    open_item = Signal(int, int)
    add_to_cart = Signal(list)  # item ids ticked in the list

    def __init__(self, kind: str):
        super().__init__()
        self.kind = kind
        self.report: Report | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(tokens.space("gap-group"))

        head = QHBoxLayout()
        title = QLabel(f"{CATEGORY_KINDS[kind]} 품목")
        title.setObjectName("sectionHeader")
        desc = QLabel(KIND_DESCRIPTIONS[kind])
        desc.setObjectName("muted")
        head.addWidget(title)
        head.addSpacing(tokens.space("gap-group"))
        head.addWidget(desc, 1)
        root.addLayout(head)

        kpis = QHBoxLayout()
        if kind == "managed":
            specs = [("total", "전체 항목", None), ("ok", "충분", "ok"), ("soon", "주문 임박", "soon"),
                     ("low", "부족", "low"), ("out", "소진", "out")]
        else:
            specs = [("total", "전체 항목", None), ("ok", "보유", "ok"), ("out", "없음", "out"),
                     ("unknown", "미확인", "unknown")]
        self.kpis: dict[str, KpiCard] = {}
        for key, label, color_state in specs:
            card = KpiCard(label, color_state if color_state and color_state != "unknown" else None)
            self.kpis[key] = card
            kpis.addWidget(card)
        root.addLayout(kpis)

        self.cards = QGridLayout()
        self.cards.setSpacing(tokens.space("gap-group"))
        root.addLayout(self.cards)

        lower = QHBoxLayout()
        lower.setSpacing(tokens.space("gap-group"))
        if kind == "managed":
            chart_card = _card()
            cl = QVBoxLayout(chart_card)
            cl.setContentsMargins(*[tokens.space("card-pad")] * 4)
            # title = the takeaway as a number, subtitle = range and context (components/Chart)
            th = QHBoxLayout()
            tv = QVBoxLayout()
            tv.setSpacing(0)
            self.chart_title = QLabel()
            self.chart_title.setObjectName("sectionTitle")
            self.chart_sub = QLabel()
            self.chart_sub.setObjectName("muted")
            self.chart_sub.setWordWrap(True)
            tv.addWidget(self.chart_title)
            tv.addWidget(self.chart_sub)
            th.addLayout(tv, 1)
            self.chart_toggle = QPushButton("표로 보기")
            self.chart_toggle.setObjectName("plain")
            self.chart_toggle.setCheckable(True)
            self.chart_toggle.setToolTip("같은 데이터를 표로 봅니다")
            self.chart_toggle.toggled.connect(self._toggle_chart)
            th.addWidget(self.chart_toggle, 0, Qt.AlignTop)
            cl.addLayout(th)
            self.chart_stack = QStackedWidget()
            self.bar_view = QChartView()
            self.bar_view.setRenderHint(QPainter.Antialiasing)
            self.bar_view.setStyleSheet("background: transparent; border: none;")
            self.bar_view.setMinimumHeight(260)
            self.chart_stack.addWidget(self.bar_view)
            self.bar_table = QTableWidget()
            self.bar_table.verticalHeader().setVisible(False)
            self.bar_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            self.bar_table.setSelectionBehavior(QAbstractItemView.SelectRows)
            self.chart_stack.addWidget(self.bar_table)
            cl.addWidget(self.chart_stack)
            lower.addWidget(chart_card, 1)
        else:
            self.bar_view = None

        list_card = _card()
        ll = QVBoxLayout(list_card)
        ll.setContentsMargins(*[tokens.space("card-pad")] * 4)
        lh = QHBoxLayout()
        lh.setSpacing(tokens.space("gap-tight"))
        self.list_title = QLabel()
        self.list_title.setObjectName("sectionTitle")
        lh.addWidget(self.list_title, 1)
        self.check_all_btn = QPushButton("모두 선택")
        self.check_all_btn.setObjectName("plain")
        self.check_all_btn.setToolTip("목록의 항목을 모두 체크하거나 모두 해제합니다")
        self.check_all_btn.clicked.connect(self._check_all)
        self.cart_btn = QPushButton("장바구니에 담기")
        self.cart_btn.setObjectName("primary")
        self.cart_btn.setToolTip("체크한 항목을 한 번에 장바구니에 담습니다")
        self.cart_btn.clicked.connect(self._cart_checked)
        lh.addWidget(self.check_all_btn)
        lh.addWidget(self.cart_btn)
        ll.addLayout(lh)
        self.list_sub = QLabel()
        self.list_sub.setObjectName("muted")
        self.list_sub.setWordWrap(True)
        ll.addWidget(self.list_sub)
        # column 0 is the checkbox (components/Checkbox: 16, accent when on)
        if kind == "managed":
            headers = ["", "상태", "이름", "카테고리", "수량 / 기준", "위치"]
        else:
            headers = ["", "상태", "이름", "카테고리", "그룹", "위치"]
        self.table = QTableWidget(0, len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        hh = self.table.horizontalHeader()
        for c in range(1, len(headers)):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)  # 이름 takes what is left
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.horizontalHeader().resizeSection(0, tokens.space("check-size") + 2 * tokens.space("row-pad"))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(260)
        compact_rows(self.table, numeric=(4,) if kind == "managed" else ())
        self.table.cellDoubleClicked.connect(self._row_clicked)
        self.table.itemChanged.connect(self._checks_changed)
        ll.addWidget(self.table)
        lower.addWidget(list_card, 1)
        root.addLayout(lower)

    def refresh(self, project: Project, scope: str | None) -> Report:
        rep = build_report(project, scope, self.kind, hidden_categories(project))
        self.report = rep
        total = rep.total_items
        if self.kind == "managed":
            tracked = total - rep.count("unknown")
            self.kpis["total"].set(f"{total:,}", f"카테고리 {len(rep.summaries)}개 · 수량 추적 {tracked:,}개")
            for key in ("ok", "soon", "low", "out"):
                n = rep.count(key)
                self.kpis[key].set(f"{n:,}", f"추적 항목의 {n / tracked * 100:.0f}%" if tracked else "")
        else:
            have = rep.count("ok") + rep.count("low") + rep.count("soon")
            self.kpis["total"].set(f"{total:,}", f"카테고리 {len(rep.summaries)}개")
            for key, n in (("ok", have), ("out", rep.count("out")), ("unknown", rep.count("unknown"))):
                self.kpis[key].set(f"{n:,}", f"전체의 {n / total * 100:.0f}%" if total else "")

        while self.cards.count():
            w = self.cards.takeAt(0).widget()
            if w:
                w.setParent(None)
                w.deleteLater()
        for i, s in enumerate(rep.summaries):
            card = CategoryCard(s, self.kind)
            card.clicked.connect(self.open_category.emit)
            self.cards.addWidget(card, i // CARD_COLUMNS, i % CARD_COLUMNS)
        if self.bar_view is not None:
            self._draw_bars(rep)
        self._fill_table(rep)
        return rep

    def _fill_table(self, rep: Report) -> None:
        if self.kind == "managed":
            rows = rep.shortages
            self.list_title.setText(f"주문이 필요한 항목 {len(rows):,}개")
            self.list_sub.setText("임박 + 부족 + 소진 · 체크한 항목을 한 번에 장바구니에 담을 수 있어요")
        else:
            rows = [r for r in rep.shortages if r.info.state == "out"]
            self.list_title.setText(f"보유하지 않은 항목 {len(rows):,}개")
            self.list_sub.setText("없음 · 체크한 항목을 한 번에 장바구니에 담을 수 있어요")
        # a reload keeps what was ticked, so a background refresh never loses the picks
        keep = set(self.checked_ids())
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for r in rows[:500]:
            row = self.table.rowCount()
            self.table.insertRow(row)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            chk.setCheckState(Qt.Checked if r.item_id in keep else Qt.Unchecked)
            chk.setData(Qt.UserRole, (r.category.id, r.item_id))
            chk.setToolTip("체크하면 ‘장바구니에 담기’로 함께 담깁니다")
            self.table.setItem(row, 0, chk)
            st = QTableWidgetItem(state_label(r.info.state, self.kind))
            st.setIcon(state_dot(r.info.state))
            self.table.setItem(row, 1, st)
            self.table.setItem(row, 2, QTableWidgetItem(r.name))
            if self.kind == "managed":
                self.table.setItem(row, 3, QTableWidgetItem(
                    r.category.name + (f" / {r.subgroup}" if r.subgroup else "")))
                qty = "-" if r.info.quantity is None else f"{r.info.quantity:g}{r.info.unit} / {r.info.threshold:g}"
                self.table.setItem(row, 4, numeric_cell(qty))
            else:
                self.table.setItem(row, 3, QTableWidgetItem(r.category.name))
                self.table.setItem(row, 4, QTableWidgetItem(r.subgroup))
            self.table.setItem(row, 5, QTableWidgetItem(r.location))
        self.table.blockSignals(False)
        self.table.resizeColumnToContents(1)
        self._checks_changed()

    # ---- checkboxes and the cart -------------------------------------------
    def checked_ids(self) -> list[int]:
        out = []
        for row in range(self.table.rowCount()):
            it = self.table.item(row, 0)
            if it is not None and it.checkState() == Qt.Checked:
                out.append(it.data(Qt.UserRole)[1])
        return out

    def _checks_changed(self, *_):
        n, total = len(self.checked_ids()), self.table.rowCount()
        self.cart_btn.setText(f"장바구니에 담기 ({n})" if n else "장바구니에 담기")
        self.cart_btn.setEnabled(bool(n))
        self.check_all_btn.setEnabled(bool(total))
        self.check_all_btn.setText("모두 해제" if total and n == total else "모두 선택")

    def _check_all(self) -> None:
        total = self.table.rowCount()
        state = Qt.Unchecked if total and len(self.checked_ids()) == total else Qt.Checked
        self.table.blockSignals(True)
        for row in range(total):
            self.table.item(row, 0).setCheckState(state)
        self.table.blockSignals(False)
        self._checks_changed()

    def _cart_checked(self) -> None:
        ids = self.checked_ids()
        if not ids:
            return
        self.add_to_cart.emit(ids)
        self.table.blockSignals(True)  # 담은 항목은 체크를 풉니다
        for row in range(self.table.rowCount()):
            self.table.item(row, 0).setCheckState(Qt.Unchecked)
        self.table.blockSignals(False)
        self._checks_changed()

    def _toggle_chart(self, as_table: bool) -> None:
        self.chart_stack.setCurrentIndex(1 if as_table else 0)
        self.chart_toggle.setText("차트로 보기" if as_table else "표로 보기")

    def _draw_bars(self, rep: Report) -> None:
        """Stacked bars per category (components/Chart).

        The marks keep the state colors (they mean 충분/부족/소진), with a legend whose
        markers also differ in shape, a takeaway title, and the same numbers as a table.
        """
        states = KIND_STATES[self.kind]
        need_states = [s for s in states if s in ("soon", "low", "out")]
        need = {s.category.name: sum(s.counts[k] for k in need_states) for s in rep.summaries}
        total_need = sum(need.values())
        top = max(need, key=need.get) if need else ""
        self.chart_title.setText(f"주문이 필요한 항목 {total_need:,}개")
        sub = f"카테고리 {len(rep.summaries)}개의 상태별 항목 수"
        if total_need:
            sub += f" · 가장 많은 곳: {top} {need[top]:,}개"
        self.chart_sub.setText(sub)

        surface = tokens.color("region-box")  # card surface, for the gaps
        chart = QChart()
        chart.setAnimationOptions(QChart.NoAnimation)
        series = QHorizontalStackedBarSeries()
        # Horizontal bars run bottom-up; reverse so the first category is on top.
        summaries = list(reversed(rep.summaries))
        names = [s.category.name for s in summaries]
        for state in states:
            bs = QBarSet(state_label(state, self.kind))
            bs.setColor(STATE_COLORS[state])
            bs.setPen(QPen(surface, SEGMENT_GAP))
            for s in summaries:
                bs.append(s.counts[state])
            series.append(bs)
        series.setBarWidth(0.6)
        chart.addSeries(series)

        tick_font = QFont(self.font())
        tick_font.setPixelSize(tokens.type_style("mac-footnote")["size"])
        axis_y = QBarCategoryAxis()  # category names are data labels: label color
        axis_y.append(names)
        axis_y.setLabelsColor(tokens.color("label"))
        axis_y.setGridLineVisible(False)
        axis_y.setLinePenColor(tokens.color("label-tertiary"))
        chart.addAxis(axis_y, Qt.AlignLeft)
        series.attachAxis(axis_y)
        axis_x = QValueAxis()  # bars start at 0, familiar steps
        axis_x.setRange(0, max([s.total for s in summaries] + [1]))
        axis_x.applyNiceNumbers()
        axis_x.setLabelFormat("%d")
        axis_x.setLabelsFont(tick_font)
        axis_x.setLabelsColor(tokens.text("label-secondary", "region-box"))
        axis_x.setGridLineColor(tokens.color("separator"))
        axis_x.setLineVisible(False)
        chart.addAxis(axis_x, Qt.AlignBottom)
        series.attachAxis(axis_x)

        legend = chart.legend()  # always shown for 2+ series
        legend.setAlignment(Qt.AlignBottom)
        legend.setLabelColor(tokens.color("label"))
        for marker, shape in zip(legend.markers(series), LEGEND_SHAPES):
            marker.setShape(shape)
        chart.setBackgroundVisible(False)
        chart.setPlotAreaBackgroundVisible(False)
        chart.setMargins(QMargins(0, 0, 0, 0))
        self.bar_view.setChart(chart)
        self.bar_view.setMinimumHeight(max(260, 46 * len(names) + 90))
        self.bar_view.setAccessibleName("카테고리별 재고 상태 가로 누적 막대 차트")
        self.bar_view.setAccessibleDescription(
            f"세로축은 카테고리 {len(names)}개, 가로축은 항목 수(0부터 {int(axis_x.max())}까지), "
            f"막대는 상태별로 나뉩니다. {sub}.")

        # the same data as a table ("표로 보기")
        heads = ["카테고리"] + [state_label(st, self.kind) for st in states] + ["합계"]
        t = self.bar_table
        t.clear()
        t.setColumnCount(len(heads))
        t.setHorizontalHeaderLabels(heads)
        compact_rows(t, numeric=tuple(range(1, len(heads))))
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        t.setRowCount(len(rep.summaries))
        for row, s in enumerate(rep.summaries):
            t.setItem(row, 0, QTableWidgetItem(s.category.name))
            for col, st in enumerate(states, start=1):
                t.setItem(row, col, numeric_cell(f"{s.counts[st]:,}"))
            t.setItem(row, len(heads) - 1, numeric_cell(f"{s.total:,}"))

    def _row_clicked(self, row: int, col: int) -> None:
        if col == 0:  # double-clicking the checkbox only ticks it
            return
        cat_id, item_id = self.table.item(row, 0).data(Qt.UserRole)
        self.open_item.emit(cat_id, item_id)


class DashboardPage(QWidget):
    open_category = Signal(int)
    open_item = Signal(int, int)  # category id, item id
    add_to_cart = Signal(list)    # item ids
    add_category_requested = Signal()
    open_target = Signal(object)  # a timeline bar or heat cell (core/dash_data targets)

    TITLES = {"common": "공용 대시보드", "personal": "개인 품목 대시보드", None: "대시보드"}

    def __init__(self, project: Project, parent=None, scope: str | None = None, work=None,
                 briefing: bool = True):
        super().__init__(parent)
        self.project = project
        self.scope: str | None = scope
        self.work = work
        # 공용 자산 관리 (sidebar, 2026-12-09): the common dashboard's 자산 관리 area alone, no briefing
        self.briefing = briefing and scope != "personal"
        self.events: list = []
        self._events_day: date | None = None
        self._loader = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        self.scroll = scroll
        body = QWidget()
        body.setObjectName("pageBody")
        scroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(*[tokens.space("margin")] * 4)  # window margin 20
        root.setSpacing(tokens.space("gap-section"))  # 24 between sections

        self.header = PageHeader(self.TITLES.get(scope, "대시보드") if self.briefing or scope != "common"
                                 else "공용 자산 관리",
                                 {"common": "Common Asset의 모든 파일", "personal": "Personal Asset의 모든 파일"}
                                 .get(scope, "") if self.briefing or scope != "common" else "Common Asset의 재고 파일")
        self.scope_group = QButtonGroup(self)
        if scope is None:  # the old all-in-one dashboard keeps its scope switch
            for key, label in [(None, "전체")] + SCOPES:
                b = QPushButton(label)
                b.setCheckable(True)
                b.setObjectName("segment")
                b.setProperty("scope", key)
                self.scope_group.addButton(b)
                self.header.add_filter(b)
                if key is None:
                    b.setChecked(True)
            self.scope_group.buttonClicked.connect(self._scope_clicked)
        root.addWidget(self.header)

        # 장비 예약 | 진행 중인 주문: two boxes side by side on the common dashboard
        from .orders_view import OrderCard
        from .reservation_view import ReservationCard
        self.reservation_card = ReservationCard()
        self.order_card = OrderCard()
        self.reservation_card.setVisible(False)
        self.order_card.setVisible(False)
        # 연구실 브리핑 카드: 사람마다 옮기기 · 숨기기 · 크기 (CardBoard, 2026-12-16)
        self.board = None
        if self.briefing:
            from .card_board import CardBoard
            self.board = CardBoard("lab")
            self.header.add_action(self.board.bar)
            self.board.add_card("res", "장비 예약", self.reservation_card, 2, 2)
            self.board.add_card("orders", "진행 중인 주문", self.order_card, 1, 2)
        from .budget_view import LabFeeCard
        from .notices_view import NoticeCard
        self.notice_card = NoticeCard()
        self.notice_card.setVisible(False)
        self.fee_card = LabFeeCard()  # 랩비 회차: who has paid the newest round
        if self.briefing:  # notices and 랩비 are shown on the common dashboard only
            self.board.add_card("notices", "공지", self.notice_card, 2, 1)
            self.board.add_card("fee", "랩비 회차", self.fee_card, 1, 1)
        # 연구실 2주 (RowTimeline) and 업무 진행 (HeatGrid, 완료율): the briefing's two views (2026-12-09)
        from .dash_viz import LAB_KINDS, StockHeatCard, TimelineCard, WorkHeatCard
        self.lab_timeline = self.work_heat = None
        if self.briefing:
            self.lab_timeline = TimelineCard("연구실 2주", "", LAB_KINDS)
            self.lab_timeline.open_target.connect(self.open_target)
            self.board.add_card("timeline", "연구실 2주", self.lab_timeline, 3, 2)
            if work is not None:
                self.work_heat = WorkHeatCard()
                self.work_heat.open_target.connect(self.open_target)
                self.board.add_card("work_heat", "업무 진행", self.work_heat, 3, 2)
        # 업무: one box per project (this turn, 업무 완료) on the common dashboard
        self.work_section = None
        self.sprint_section = None
        if work is not None and self.briefing:
            from .work_view import WorkSection
            self.work_section = WorkSection(work)
            self.board.add_card("work", "업무", self.work_section, 3, 2)
            from .sprint_view import SprintSection  # 마일스톤 스프린트: my open goals (2026-12-08)
            self.sprint_section = SprintSection(work)
            self.sprint_section.open_project.connect(self.work_section.open_project)
            self.board.add_card("sprint", "스프린트", self.sprint_section, 3, 1)
        # 재고 상태 (종류 × 보관 위치) above the common 자산 관리 boxes: a way into a filtered list
        self.stock_heat = None
        if scope == "common":
            self.stock_heat = StockHeatCard()
            self.stock_heat.open_target.connect(self._stock_clicked)
            if self.board is not None:
                self.board.add_card("stock", "재고 상태", self.stock_heat, 3, 2)
            else:
                root.addWidget(self.stock_heat)

        # the rest of the page is the 자산 관리 area only (no chips; any saved dashboard_kind is ignored)
        self.kind = "assets"
        self.assets = AssetsPage(project, embedded=True)
        self.assets.open_item.connect(self.open_item.emit)
        self.assets.add_to_cart.connect(self.add_to_cart.emit)
        self.assets.stack.currentChanged.connect(self._assets_turned)
        self._boxes_at: int | None = None  # where the page was scrolled to before a box was opened
        if self.board is not None:  # 자산 관리 stays at the bottom: it can only be hidden
            self.board.add_pinned("assets", "자산 관리", self.assets)
            root.addWidget(self.board)
        else:
            root.addWidget(self.assets)
        root.addStretch(1)

    def set_owner(self, person: str) -> None:
        """Whose card layout the lab dashboard shows (each person keeps their own)."""
        if self.board is not None:
            self.board.set_owner(self.project, person)

    def set_project(self, project: Project) -> None:
        self.project = project
        self.assets.project = project  # an open box stays open when the folder is only rebuilt
        if self.board is not None:
            self.board.set_owner(project, self.board.person)
        self.refresh()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.assets.fit_list(self.height())

    def _assets_turned(self, _i: int) -> None:
        """A box was opened: bring its list to the top of the page; back: where the boxes were."""
        bar = self.scroll.verticalScrollBar()
        if self.assets.stack.currentWidget() is self.assets.list_page:
            if self.assets.group is not None:
                self._boxes_at = bar.value()
                QTimer.singleShot(0, self, lambda: bar.setValue(self.assets.mapTo(self.scroll.widget(), QPoint(0, 0)).y()
                                                                      - tokens.space("margin")))
        elif self._boxes_at is not None:
            at, self._boxes_at = self._boxes_at, None
            QTimer.singleShot(0, self, lambda: bar.setValue(at))

    def _scope_clicked(self, button) -> None:
        self.scope = button.property("scope")
        self.refresh()

    def set_kind(self, kind: str) -> None:
        """Kept for old callers: the dashboard always shows 자산 관리, whatever kind is asked for."""
        self.kind = "assets"
        self.refresh()

    def refresh(self) -> None:
        self.assets.setVisible(True)
        self.assets.resume(self.scope)
        self.refresh_viz()

    # ---- timeline and heat grids ----------------------------------------------------------
    def _stock_clicked(self, target) -> None:
        """A heat cell on this page: open the filtered list right here (‹ back to the boxes)."""
        _tag, _scope, kinds, places_, states, title = target
        self.assets.open_cross(title, kinds, places_, states)

    def refresh_viz(self) -> None:
        from datetime import date as _date
        from ..core import dash_data as D
        today = _date.today()
        if self.stock_heat is not None and self.project is not None:
            from .dash_viz import stock_rows
            try:
                self.stock_heat.set_heat(stock_rows(self.project, "common"), "common")
            except Exception:  # noqa: BLE001  a view must never break the dashboard
                self.stock_heat.setVisible(False)
        if self.lab_timeline is None or self.project is None:
            return
        if self._events_day != today:
            self._load_events(today)
        members = self.project.members()
        projects = self.work.projects() if self.work is not None else []
        tasks = self.work.tasks() if self.work is not None else []
        me = people.current_user() or ""
        rows = D.lab_timeline(members, self.events, projects, tasks, today, me)
        n_sprint = sum(1 for r in rows if r.group == "스프린트")
        self.lab_timeline.timeline.empty_text = "구성원이 없습니다."
        self.lab_timeline.set_rows(rows, today, f"구성원 {len(rows) - n_sprint}명" +
                                   (f" · 스프린트 {n_sprint}개" if n_sprint else ""))
        if self.work_heat is not None:
            requests = self.work.requests() if self.work is not None else []
            self.work_heat.set_heat(D.work_heat(members, projects, tasks, requests, today))

    def _load_events(self, today) -> None:
        if self._loader is not None and self._loader.isRunning():
            return
        from .dash_viz import EventsLoader
        self._events_day = today
        # no parent: a page closed while the calendar is still being read must not destroy a
        # running thread (Qt aborts); the loader keeps itself alive until it ends
        w = EventsLoader(self.project.setting("calendar"), today)
        w.done.connect(self._events_loaded)
        self._loader = w
        w.start()

    def _events_loaded(self, events, _errors) -> None:
        self.events = list(events or [])
        self.refresh_viz()
