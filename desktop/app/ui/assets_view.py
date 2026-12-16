"""자산 관리 (Personal Asset, and since 2026-12-04 Common Asset): boxes that sum up each group, a click opens the group's list.

    [사람: 윤가온] [종류별 | 위치별 | 재고 상태 | 마지막 주문]   [표로 내보내기] [＋ 자산 추가]
    [전체 143] [부족 17] [소진 13] [6개월 넘게 주문 없음 61]
    ┌ 시약 35 ›─────┐ ┌ 플라스틱 27 › ┐ ┌ 항체 33 › ┐   one Card per group: count, a stock bar,
    │ ▬▬▬▬▬▬▬▬▬▬▬▬ │ │ …             │ │ …         │   소진/부족/미확인/6개월+ counts and the
    │ 소진 2 부족 7 │                                    three items to look at first
    │ ● PMSF   0 · │      click → ‹ 종류별  시약  35개   [이 상자에서 찾기]  + the whole list
    └ 35개 모두 보기┘

마지막 주문 has no boxes: one table, newest order first. Picking a row fills the inspector, where
분류 / 위치 / 수량 are changed (several rows at once) and written to the owner's file.
Nothing is dragged (the user's choice, 2026-12-03).

Each dashboard holds one (embedded=True: no title row, and it scrolls with the dashboard).
The boxes are always three to a row, each a third of the canvas and all as tall as the tallest.

One page serves both scopes (start(scope)). Common Asset: the select picks a file instead of a
person, 종류 is the sheet (read only), and a file without a quantity column edits 재고 상태.
＋ 자산 추가 (⌘N) opens AddAssetDialog, which writes the new row into the file itself.
"""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QPainter, QPainterPath, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..core import people
from ..core import personal_assets as PA
from ..core import places
from ..core import settings as app_settings
from .inset import InsetGroup, inset_title
from .places_ui import PlaceDetails, PlacePicker
from .table_model import STATE_COLORS, compact_rows, state_dot
from .theme import icons, tokens
from .widgets import (
    CurrentStack, ElidedLabel, EmptyState, InspectorPanel, PageHeader, Segmented, StatTile, fit_select,
)

ALL = "전체"
VIEW_KEY = "assets_view"  # the last view, per Mac (common: assets_view_common)
SCOPE_LABEL = {"personal": "Personal Asset", "common": "Common Asset"}
COLS = ["이름", "주인", "분류", "위치", "수량", "상태", "마지막 주문"]
BOX_COLUMNS = 3
LIST_MIN_HEIGHT = 420  # the table inside the dashboard's scroll area
C_NAME, C_OWNER, C_KIND, C_LOC, C_QTY, C_STATE, C_LAST = range(len(COLS))


def _short(d: str) -> str:
    return d[2:].replace("-", ".") if d else "—"


class Separator(QFrame):
    """A 1px line in the separator color of the theme on now."""

    def __init__(self):
        super().__init__()
        self.setObjectName("separator")
        self.setFrameShape(QFrame.HLine)
        self.setFixedHeight(1)

    def paintEvent(self, _e) -> None:  # noqa: N802
        QPainter(self).fillRect(self.rect(), tokens.color("separator"))


class StockBar(QWidget):
    """A thin capsule split by 소진 · 부족 · 충분 · 미확인, in the state colors."""

    def __init__(self):
        super().__init__()
        self.counts: dict[str, int] = {}
        self.setFixedHeight(tokens.space("space-2"))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_counts(self, counts: dict[str, int]) -> None:
        self.counts = counts
        n = sum(counts.values())
        self.setToolTip(" · ".join(f"{PA.STATE_LABELS[s]} {counts.get(s, 0)}" for s in PA.STATES) if n else "")
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setClipPath(clip)
        p.fillRect(r, tokens.color("fill"))
        total = sum(self.counts.values())
        x = r.left()
        for s in ("out", "low", "ok", "unknown"):
            n = self.counts.get(s, 0)
            if not total or not n:
                continue
            w = r.width() * n / total
            p.fillRect(QRectF(x, r.top(), w, r.height()), STATE_COLORS.get(s) or tokens.color("gray"))
            x += w
        p.end()


class BoxLabel(ElidedLabel):
    """A line of a box: as wide as its text when there is room, … when not. It never widens the
    box (no minimum width), and it asks for the full text again when the box grows."""

    def __init__(self, text: str, fill: bool = False):
        super().__init__(text)
        self.setSizePolicy(QSizePolicy.Ignored if fill else QSizePolicy.Maximum, QSizePolicy.Preferred)

    def sizeHint(self) -> QSize:  # noqa: N802
        h = super().sizeHint().height()
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 2, h)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(0, super().minimumSizeHint().height())


class GroupBox(QFrame):
    """One group as a Card: title + count + ›, the stock bar, counts, three items, 모두 보기."""
    opened = Signal(str)

    def __init__(self, group: PA.Group, view: str, today: date):
        super().__init__()
        self.key = group.key
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)  # the column's width, not the text's
        self.setProperty("interactive", True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(f"{group.key} {len(group.rows)}개")
        lay = QVBoxLayout(self)
        pad = tokens.space("card-pad")
        lay.setContentsMargins(pad, pad, pad, pad)
        lay.setSpacing(tokens.space("space-2"))
        head = QHBoxLayout()
        head.setSpacing(tokens.space("space-2"))
        if view == "stock":
            dot = QLabel()
            state = next(s for s, label in PA.STATE_LABELS.items() if label == group.key)
            dot.setPixmap(state_dot(state).pixmap(tokens.space("icon-sm")))
            head.addWidget(dot)
        title = BoxLabel(group.key)
        title.setObjectName("sectionTitle")
        head.addWidget(title)
        count = QLabel(f"{len(group.rows)}개")
        count.setObjectName("cardCount")
        count.setFont(tokens.tabular(count.font()))
        head.addWidget(count)
        head.addStretch(1)
        chev = QLabel()
        chev.setPixmap(icons.icon("chevron.right").pixmap(tokens.space("icon-sm")))
        head.addWidget(chev)
        lay.addLayout(head)
        bar = StockBar()
        c = group.counts
        bar.set_counts(c)
        lay.addWidget(bar)
        parts = [f"소진 {c['out']}", f"부족 {c['low']}", f"미확인 {c['unknown']}", f"6개월+ {group.old(today)}"]
        if view == "stock":
            parts = [f"6개월+ {group.old(today)}"]
        nums = BoxLabel(" · ".join(parts), fill=True)
        nums.setObjectName("muted")
        nums.setFont(tokens.tabular(nums.font()))
        lay.addWidget(nums)
        lay.addWidget(Separator())
        for r in group.top():
            row = QHBoxLayout()
            row.setSpacing(tokens.space("gap-tight"))
            dot = QLabel()
            dot.setPixmap(state_dot(r.state).pixmap(tokens.space("icon-sm")))
            row.addWidget(dot)
            name = BoxLabel(r.name, fill=True)
            name.setToolTip(f"{r.name} · {r.owner}")
            row.addWidget(name, 1)
            qty = r.quantity or "—"
            meta = QLabel(f"{qty if len(qty) <= 8 else qty[:7] + '…'} · {_short(r.last)}")
            meta.setToolTip(f"{qty} · {_short(r.last)}")
            meta.setObjectName("muted")
            meta.setFont(tokens.tabular(meta.font()))
            row.addWidget(meta)
            lay.addLayout(row)
        more = QPushButton(f"{len(group.rows)}개 모두 보기")
        more.setObjectName("plain")
        more.clicked.connect(lambda: self.opened.emit(self.key))
        lay.addWidget(more, 0, Qt.AlignLeft)
        lay.addStretch(1)

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton:
            self.opened.emit(self.key)
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.opened.emit(self.key)
        else:
            super().keyPressEvent(e)


class AssetsPage(QWidget):
    open_item = Signal(int, int)  # category id, item id
    add_to_cart = Signal(list)    # item ids
    changed = Signal()            # an edit was written

    def __init__(self, project, parent=None, embedded: bool = False):
        super().__init__(parent)
        self.project = project
        self.embedded = embedded
        self._started_for = None  # (user, manager) the page was started for
        self.rows: list[PA.AssetRow] = []
        self.shown: list[PA.AssetRow] = []
        self.boxes: list[GroupBox] = []
        self.group: str | None = None  # the open box
        self.cross: tuple | None = None  # a 재고 상태 heat cell: (kinds, places, states), group = its title
        self.who = ALL
        self.scope = "personal"
        self.order_sources = lambda: (None, None)  # (OrderIndex, OrderRequestBoard), set by the window
        self.view = self._saved_view()
        self.today = date.today()

        root = QVBoxLayout(self)
        m = 0 if embedded else tokens.space("margin")
        root.setContentsMargins(m, m, m, m)
        root.setSpacing(tokens.space("space-3"))
        self.who_box = QComboBox()
        self.who_box.setToolTip("누구의 개인 자산을 볼지")
        self.who_box.activated.connect(lambda _i: self.set_who(self.who_box.currentData()))
        fit_select(self.who_box)
        self.switch = Segmented(PA.VIEWS)
        self.switch.changed.connect(self.set_view)
        self.cart_btn = icons.set_icon(QPushButton("부족·소진 장바구니에 담기"), "cart.badge.plus")
        self.cart_btn.clicked.connect(self._cart_short)
        self.export_btn = icons.set_icon(QPushButton("표로 내보내기"), "square.and.arrow.up")
        self.export_btn.clicked.connect(self.export)
        self.new_btn = icons.set_icon(QPushButton("자산 추가"), "plus")
        self.new_btn.setObjectName("primary")
        self.new_btn.setToolTip("새 품목을 재고 파일에 넣기 (⌘N)")
        self.new_btn.clicked.connect(self.add_asset)
        filters, actions = (self.who_box, self.switch), (self.cart_btn, self.export_btn, self.new_btn)
        self.header = self.bar = None
        if embedded:
            self._build_bar(filters, actions)
        else:
            self.header = PageHeader("자산 관리")
            for w in filters:
                self.header.add_filter(w)
            for w in actions:
                self.header.add_action(w)
        # ⌘N: the window's 파일 › 새로 만들기 calls add_asset on this page (2026-12-10)
        root.addWidget(self.bar if embedded else self.header)

        tiles = QHBoxLayout()
        tiles.setSpacing(tokens.space("space-2"))
        self.tiles = {"all": StatTile("전체 품목"), "low": StatTile("부족 (수량 1)", "low"),
                      "out": StatTile("소진 (수량 0)", "out"), "old": StatTile("6개월 넘게 주문 없음")}
        for t in self.tiles.values():
            tiles.addWidget(t, 1)
        self.tiles_row = QWidget()
        self.tiles_row.setLayout(tiles)
        tiles.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.tiles_row)

        self.stack = CurrentStack()
        root.addWidget(self.stack, 1)
        # boxes
        self.board = QWidget()
        self.board.setObjectName("pageBody")
        self.grid = QGridLayout(self.board)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(tokens.space("space-3"))
        self.board_page = self.board
        if not embedded:
            self.board_page = QScrollArea()
            self.board_page.setWidgetResizable(True)
            self.board_page.setFrameShape(QFrame.NoFrame)
            self.board_page.setWidget(self.board)
        self.stack.addWidget(self.board_page)
        # list (an open box, or the 마지막 주문 table)
        lst = QWidget()
        ll = QVBoxLayout(lst)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(tokens.space("space-2"))
        crumb = QHBoxLayout()
        crumb.setSpacing(tokens.space("space-2"))
        self.back_btn = icons.set_icon(QPushButton("종류별"), "chevron.left")
        self.back_btn.setObjectName("plain")
        self.back_btn.setShortcut(Qt.Key_Escape)
        self.back_btn.clicked.connect(self.back)
        crumb.addWidget(self.back_btn)
        self.list_title = QLabel()
        self.list_title.setObjectName("sectionTitle")
        crumb.addWidget(self.list_title)
        self.list_meta = QLabel()
        self.list_meta.setObjectName("muted")
        crumb.addWidget(self.list_meta, 1)
        self.find = QLineEdit()
        self.find.setPlaceholderText("이 상자에서 찾기")
        self.find.setClearButtonEnabled(True)
        self.find.setFixedWidth(tokens.space("settings-control") + tokens.space("control-md"))
        self.find.textChanged.connect(lambda _t: self._fill_table())
        crumb.addWidget(self.find)
        ll.addLayout(crumb)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        compact_rows(self.table, numeric=(C_QTY,))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)  # ⌘ / ⇧ click: several
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setSectionResizeMode(C_NAME, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._selected)
        self.table.cellDoubleClicked.connect(lambda r, _c: self._open_file(r))
        cl.addWidget(self.table)
        ll.addWidget(card, 1)
        self.stack.addWidget(lst)
        self.list_page = lst
        self.empty = EmptyState("archivebox", "개인 자산이 없습니다",
                                "Personal Asset에 사람별 파일이 생기면 여기에 모아 보여줍니다.")
        self.stack.addWidget(self.empty)
        if embedded:
            self.table.setMinimumHeight(LIST_MIN_HEIGHT)
            self.empty.setMinimumHeight(240)

        self._build_inspector()
        self.switch.set_current(self.view)

    # ---- inside a dashboard --------------------------------------------------------------
    def _build_bar(self, filters, actions) -> None:
        """One row: filters at the start, actions at the end; two rows when the canvas is narrow."""
        self.bar = QWidget()
        self.bar.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)  # never widens the page
        self.bar_lay = QBoxLayout(QBoxLayout.LeftToRight, self.bar)
        self.bar_lay.setContentsMargins(0, 0, 0, 0)
        self.bar_lay.setSpacing(tokens.space("space-2"))
        self.bar_halves = []
        for widgets in (filters, actions):
            half = QHBoxLayout()
            half.setSpacing(tokens.space("space-2"))
            for w in widgets:
                half.addWidget(w)
            if widgets is filters:
                half.addStretch(1)
            self.bar_lay.addLayout(half)
            self.bar_halves.append(half)
        self.bar_lay.setAlignment(half, Qt.AlignRight)

    def _fit_bar(self) -> None:
        if self.bar is not None:
            need = sum(h.sizeHint().width() for h in self.bar_halves) + self.bar_lay.spacing()
            self.bar_lay.setDirection(QBoxLayout.TopToBottom if need > self.width() else QBoxLayout.LeftToRight)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_bar()

    def fit_list(self, height: int) -> None:
        """The open box's table fills the dashboard's visible height, under the filter row and the crumb."""
        above = 2 * tokens.space("margin") + 2 * (tokens.space("control-md") + tokens.space("space-4"))
        self.table.setMinimumHeight(max(LIST_MIN_HEIGHT, height - above))

    def resume(self, scope: str | None) -> None:
        """Shown again: start() the first time and when the user changed, else keep the open box."""
        if self._started_for != self._user() or (scope in PA.SCOPES and scope != self.scope):
            self.start(scope)
        else:
            self.refresh()

    # ---- inspector ---------------------------------------------------------------------
    def _build_inspector(self) -> None:
        self.inspector_panel = InspectorPanel(wanted=False)
        self.inspector_panel.setMinimumWidth(280)
        self.inspector_panel.setMaximumWidth(360)
        lay = QVBoxLayout(self.inspector_panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("space-2"))
        self.i_title = QLabel()
        self.i_title.setObjectName("sectionTitle")
        self.i_title.setWordWrap(True)
        lay.addWidget(self.i_title)
        self.i_sub = QLabel()
        self.i_sub.setObjectName("muted")
        self.i_sub.setWordWrap(True)
        lay.addWidget(self.i_sub)
        g = InsetGroup()
        self.kind_edit = QComboBox()
        self.kind_edit.setEditable(True)
        self.loc_edit = PlacePicker()  # only the lab's 보관 위치 (several allowed)
        self.loc_edit.edited.connect(self.apply_places)
        self.loc_edit.manage_requested.connect(self.manage_places)
        self.place_details = PlaceDetails()  # 세부 위치, one per chosen place
        self.place_details.edited.connect(self.apply_detail)
        self.qty_edit = QLineEdit()
        for what, w in (("kind", self.kind_edit),):
            w.setInsertPolicy(QComboBox.NoInsert)
            w.lineEdit().editingFinished.connect(lambda what=what: self.apply_edit(what))
            w.activated.connect(lambda _i, what=what: self.apply_edit(what))
        self.qty_edit.editingFinished.connect(lambda: self.apply_edit("qty"))
        self.kind_row = g.add_row("분류", self.kind_edit, expand=True)
        g.add_row("위치", self.loc_edit, expand=True)
        self.qty_row = g.add_row("수량", self.qty_edit, expand=True)
        self.state_edit = QComboBox()  # common files without a quantity column
        for k, label in (("ok", "충분"), ("low", "부족"), ("out", "소진"), ("", "미확인")):
            self.state_edit.addItem(label, k)
        self.state_edit.activated.connect(lambda _i: self.apply_state())
        self.state_row = g.add_row("재고 상태", self.state_edit, expand=True)
        self.state_row.setVisible(False)
        self.i_state = QLabel()
        self.i_last = QLabel()
        g.add_row("상태", self.i_state)
        g.add_row("마지막 주문", self.i_last)
        lay.addWidget(g)
        lay.addWidget(self.place_details)
        self.i_hint = QLabel()
        self.i_hint.setObjectName("sectionFooter")
        self.i_hint.setWordWrap(True)
        lay.addWidget(self.i_hint)
        lay.addStretch(1)
        btns = QHBoxLayout()
        self.file_btn = QPushButton("파일에서 보기")
        self.file_btn.clicked.connect(lambda: self._open_file(self.table.currentRow()))
        self.add_btn = icons.set_icon(QPushButton("장바구니에 담기"), "cart.badge.plus")
        self.add_btn.setObjectName("primary")
        self.add_btn.clicked.connect(lambda: self.add_to_cart.emit([r.item_id for r in self.selected_rows()]))
        btns.addWidget(self.file_btn)
        btns.addStretch(1)
        btns.addWidget(self.add_btn)
        lay.addLayout(btns)

    # ---- data ----------------------------------------------------------------------------
    def set_project(self, project) -> None:
        self.project = project
        self.group = None
        self.cross = None
        self.refresh()

    def _user(self) -> tuple[str | None, bool]:
        members = self.project.members() if self.project is not None else []
        u = people.current_user()
        if not u or u == people.SHARED_USER or people.member(members, u) is None:
            return None, True
        return u, people.is_manager(members, u)

    def _saved_view(self) -> str:
        v = app_settings.load_settings().get(VIEW_KEY + ("_common" if self.scope == "common" else ""), "kind")
        return v if v in dict(PA.VIEWS) else "kind"

    def start(self, scope: str | None = None) -> None:
        """Opened from the sidebar. Personal: managers (and a shared Mac) start with everyone, others
        with their own items when they have a file. Common: every file."""
        if scope in PA.SCOPES and scope != self.scope:
            self.scope = scope
            self.view = self._saved_view()
            self.switch.set_current(self.view)
        user, manager = self._started_for = self._user()
        if self.scope == "common":
            self.who = ALL
        else:
            self.who = ALL if manager or user not in PA.owners(self.project) else user
        self.group = None
        self.cross = None
        self.refresh()

    def refresh(self) -> None:
        self.today = date.today()
        common = self.scope == "common"
        owners = PA.owners(self.project, self.scope) if self.project is not None else []
        if self.who != ALL and self.who not in owners:
            self.who = ALL
        what = "파일" if common else "사람"
        self.who_box.blockSignals(True)
        self.who_box.clear()
        self.who_box.addItem(f"{what}: {'모든 파일' if common else '전체'}", ALL)
        for o in owners:
            self.who_box.addItem(f"{what}: {o}", o)
        self.who_box.setToolTip("어느 파일을 볼지" if common else "누구의 개인 자산을 볼지")
        self.who_box.setCurrentIndex(max(0, self.who_box.findData(self.who)))
        self.who_box.blockSignals(False)
        self.who_box.currentIndexChanged.emit(self.who_box.currentIndex())  # fit_select: refit the width
        self.rows = self._collect() if self.project else []
        n = len(self.rows)
        c = {s: sum(1 for r in self.rows if r.state == s) for s in PA.STATES}
        self.tiles["all"].set(f"{n:,}")
        self.tiles["low"].set(f"{c['low']:,}")
        self.tiles["out"].set(f"{c['out']:,}")
        self.tiles["old"].set(f"{sum(PA.is_old(r, self.today) for r in self.rows):,}")
        everyone = (f"재고 관리 파일 {len(owners)}개" if common else "모든 사람") if self.who == ALL else self.who
        if self.header is not None:
            self.header.set_meta(f"{SCOPE_LABEL[self.scope]} · {everyone} · {n:,}개")
        self.cart_btn.setVisible(self.view == "stock")
        self._fit_bar()
        if self.cross is None and self.group is not None and \
                not PA.in_group(self.rows, self.view, self.group, self._order()):
            self.group = None  # the box is gone (another folder, or its last item moved)
        self.table.setHorizontalHeaderItem(C_OWNER, QTableWidgetItem("파일" if common else "주인"))
        self.table.setHorizontalHeaderItem(C_KIND, QTableWidgetItem("시트" if common else "분류"))
        self.empty.set("재고 관리 파일이 없습니다" if common else "개인 자산이 없습니다",
                       "Common Asset에 재고 파일이 생기면 여기에 모아 보여줍니다." if common else
                       "Personal Asset에 사람별 파일이 생기면 여기에 모아 보여줍니다.")
        if not owners:
            self.stack.setCurrentWidget(self.empty)
            self.tiles_row.setVisible(False)
            self.inspector_panel.set_wanted(False)
            return
        if self.view == "last" or self.group is not None:
            self._show_list()
        else:
            self._show_boxes()

    def open_cross(self, title: str, kinds=None, places_=None, states=None) -> None:
        """A 재고 상태 heat cell (or its row / column): the list of those items, filtered by
        종류 · 보관 위치 · 재고 상태 at once. ‹ back returns to the boxes."""
        if self.view == "last":
            self.view = "kind"
            self.switch.set_current(self.view)
        self.cross = (kinds, places_, states)
        self.group = title
        self.find.clear()
        self.refresh()

    def _collect(self) -> list[PA.AssetRow]:
        return PA.collect(self.project, None if self.who == ALL else self.who, self.scope)

    def _show_boxes(self) -> None:
        self.tiles_row.setVisible(True)
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.boxes = []
        groups = PA.groups(self.rows, self.view, self._order())
        for i, g in enumerate(groups):
            box = GroupBox(g, self.view, self.today)
            box.opened.connect(self.open_group)
            self.grid.addWidget(box, i // BOX_COLUMNS, i % BOX_COLUMNS)
            self.boxes.append(box)
        height = max((b.sizeHint().height() for b in self.boxes), default=0)
        for b in self.boxes:
            b.setFixedHeight(height)
        for c in range(BOX_COLUMNS):
            self.grid.setColumnStretch(c, 1)
        for r in range(self.grid.rowCount()):  # rows of an earlier, longer board
            self.grid.setRowStretch(r, 0)
        self.grid.setRowStretch(len(groups) // BOX_COLUMNS + 1, 1)
        self.stack.setCurrentWidget(self.board_page)
        self.inspector_panel.set_wanted(False)

    def open_group(self, key: str) -> None:
        self.cross = None
        self.group = key
        self.find.clear()
        self._show_list()

    def back(self) -> None:
        if self.view == "last" or self.group is None:
            return
        self.group = None
        self.cross = None
        self._show_boxes()

    def _show_list(self) -> None:
        self.tiles_row.setVisible(self.view == "last")
        last = self.view == "last"
        self.back_btn.setVisible(not last)
        self.back_btn.setText(dict(PA.VIEWS)[self.view])
        if last:
            self.shown = PA.by_last_order(self.rows)
            self.list_title.setText("최신 주문 순")
            self.list_meta.setText(f"{len(self.shown):,}개 · 주문 기록이 없으면 구입일, 둘 다 없으면 맨 아래")
            self.find.setPlaceholderText("이 목록에서 찾기")
        else:
            if self.cross is not None:
                kinds, places_, states = self.cross
                self.shown = PA.cross(self.rows, kinds, places_, states, self._order())
            else:
                self.shown = PA.in_group(self.rows, self.view, self.group or "", self._order())
            c = {s: sum(1 for r in self.shown if r.state == s) for s in PA.STATES}
            self.list_title.setText(self.group or "")
            self.list_meta.setText(f"{len(self.shown):,}개 · 소진 {c['out']} · 부족 {c['low']}")
            self.find.setPlaceholderText("이 상자에서 찾기")
        self._fill_table()
        self.stack.setCurrentWidget(self.list_page)

    def _fill_table(self) -> None:
        q = self.find.text().strip().lower()
        rows = [r for r in self.shown
                if not q or q in f"{r.name} {r.kind} {r.location} {r.detail} {r.owner}".lower()]
        order = self._order()
        self.table.setSortingEnabled(False)
        self.table.clearSelection()
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            urgency = "".join(str(x) for x in PA.urgency(r)[:2])
            spot = places.describe_text(r.location, r.detail, order) if (r.location or r.detail) else ""
            cells = [r.name, r.owner, r.kind or "—", spot or "—", r.quantity or "—",
                     PA.STATE_LABELS[r.state], _short(r.last)]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                if c == C_NAME:
                    it.setData(Qt.UserRole, r.item_id)
                if c == C_STATE:
                    it.setIcon(state_dot(r.state))
                    it.setData(Qt.UserRole + 1, urgency)
                if c == C_QTY:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(i, c, it)
        self.table.setColumnHidden(C_OWNER, self.who != ALL or self.scope == "common")
        cross = self.cross is not None
        self.table.setColumnHidden(C_KIND, self.view == "kind" and not cross)
        self.table.setColumnHidden(C_LOC, self.view == "loc" and not cross)
        self.table.setColumnHidden(C_STATE, self.view == "stock" and not cross)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(C_NAME, QHeaderView.Stretch)
        self.inspector_panel.set_wanted(False)

    # ---- switches ------------------------------------------------------------------------
    def set_view(self, view: str) -> None:
        if view not in dict(PA.VIEWS):
            return
        self.view = view
        self.group = None
        self.cross = None
        self.switch.set_current(view)
        data = app_settings.load_settings()
        data[VIEW_KEY + ("_common" if self.scope == "common" else "")] = view
        app_settings.save_settings(data)
        self.refresh()

    def set_who(self, who: str) -> None:
        self.who = who or ALL
        self.group = None if self.view != "last" else self.group
        self.cross = None
        self.refresh()

    # ---- selection and edits -------------------------------------------------------------
    def _row(self, table_row: int) -> PA.AssetRow | None:
        it = self.table.item(table_row, C_NAME) if table_row >= 0 else None
        if it is None:
            return None
        iid = it.data(Qt.UserRole)
        return next((r for r in self.rows if r.item_id == iid), None)

    def selected_rows(self) -> list[PA.AssetRow]:
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [r for r in (self._row(i) for i in rows) if r is not None]

    def _selected(self) -> None:
        sel = self.selected_rows()
        if not sel:
            self.inspector_panel.set_wanted(False)
            return
        user, manager = self._user()
        editable = all(PA.can_edit(r.owner, user, manager) for r in sel)
        first = sel[0]
        same = lambda f: len({f(r) for r in sel}) == 1  # noqa: E731
        common = self.scope == "common"
        if len(sel) == 1:
            self.i_title.setText(first.name)
            cat = self.project.category(first.category_id)
            self.i_sub.setText(first.kind if common else f"{first.owner} · {cat.name if cat else ''}")
        else:
            self.i_title.setText(f"{len(sel)}개 품목")
            self.i_sub.setText(", ".join(r.name for r in sel[:3]) + (" …" if len(sel) > 3 else ""))
        self.loc_edit.set_places(self._order(), manage=places.is_head(self.project))
        self.loc_edit.set_text_value(first.location if same(lambda r: r.location) else None)
        self.loc_edit.setEnabled(editable)
        spots = {(r.location, r.detail) for r in sel}
        parts, subs = places.item_places(self.project, first.item_id)
        self.place_details.set_places(parts, subs, editable=editable, mixed=len(spots) > 1)
        for what, w, get in (("kind", self.kind_edit, lambda r: r.kind),):
            w.blockSignals(True)
            w.clear()
            w.addItems(PA.values(PA.collect(self.project, scope=self.scope), what))
            w.setCurrentText(get(first) if same(get) else "")
            w.lineEdit().setPlaceholderText("" if same(get) else "여러 값")
            w.setEnabled(editable)
            w.blockSignals(False)
        self.kind_edit.setEnabled(editable and not common)  # common: the sheet, not a column
        self.kind_row.findChild(QLabel).setText("시트" if common else "분류")
        no_qty = common and not any(PA.has_quantity(self.project, r.category_id) for r in sel)
        self.qty_row.setVisible(not no_qty)
        self.state_row.setVisible(no_qty)
        if no_qty:
            states = {self.project.item(r.item_id).status or "" for r in sel}
            st = states.pop() if len(states) == 1 else None
            self.state_edit.setCurrentIndex(max(0, self.state_edit.findData(st if st in ("ok", "low", "out") else "")))
        self.qty_edit.setText(first.quantity if same(lambda r: r.quantity) else "")
        self.qty_edit.setPlaceholderText("" if same(lambda r: r.quantity) else "여러 값")
        self.qty_edit.setEnabled(editable)
        self.i_state.setText(PA.STATE_LABELS[first.state] if same(lambda r: r.state) else "여러 상태")
        days = PA.days_since(first, self.today)
        self.i_last.setText(f"{_short(first.last)}" + (f" · {days}일 전" if days is not None else "")
                            if len(sel) == 1 else "—")
        owners = sorted({r.owner for r in sel})
        if common:
            self.i_hint.setText(f"바꾼 칸은 {', '.join(owners)} 파일의 같은 줄에 저장됩니다. 시트는 여기서 바꾸지 않습니다."
                                + (" 고른 품목이 모두 바뀝니다." if len(sel) > 1 else ""))
        elif editable:
            self.i_hint.setText(f"바꾼 칸은 {', '.join(owners)}의 개인 품목 파일 같은 줄에 저장됩니다."
                                + (" 고른 품목이 모두 바뀝니다." if len(sel) > 1 else ""))
        else:
            self.i_hint.setText("다른 사람의 자산은 읽기만 할 수 있습니다. 주인이나 매니저가 고칠 수 있습니다.")
        self.file_btn.setEnabled(len(sel) == 1)
        self.inspector_panel.set_wanted(True)

    def apply_edit(self, what: str) -> None:
        sel = self.selected_rows()
        if not sel:
            return
        user, manager = self._user()
        if not all(PA.can_edit(r.owner, user, manager) for r in sel):
            return
        if self.scope == "common":
            if what == "kind":
                return
            if what == "qty":
                sel = [r for r in sel if PA.has_quantity(self.project, r.category_id)]
                if not sel:
                    return
        w = {"kind": self.kind_edit}.get(what)
        field = w.lineEdit() if w is not None else self.qty_edit
        value = field.text().strip()
        if not value and field.placeholderText():
            return  # several values shown and nothing typed: leave them as they are
        ids = [r.item_id for r in sel]
        if what in ("kind", "loc") and value:
            files = PA.missing_columns(self.project, ids, what)
            if files:
                col = "분류" if what == "kind" else "위치"
                ok = QMessageBox.question(
                    self, "열 추가", f"{', '.join(files)} 파일에 ‘{col}’ 열이 없습니다.\n열을 하나 더해서 저장할까요?")
                if ok != QMessageBox.Yes:
                    return
        if not PA.set_values(self.project, ids, what, value):
            return
        self._reselect(set(ids))
        self.changed.emit()

    # ---- 보관 위치 -------------------------------------------------------------------------
    def _order(self) -> list[str]:
        return places.names(self.project, self.scope) if self.project is not None else []

    def _editable_selection(self) -> list[PA.AssetRow]:
        sel = self.selected_rows()
        user, manager = self._user()
        return sel if sel and all(PA.can_edit(r.owner, user, manager) for r in sel) else []

    def apply_places(self, chosen: list) -> None:
        """위치 picked from the lab's list: written to each item's file (several items at once)."""
        sel = self._editable_selection()
        if not sel:
            return
        ids = [r.item_id for r in sel]
        if chosen:
            files = PA.missing_columns(self.project, ids, "loc")
            if files:
                ok = QMessageBox.question(
                    self, "열 추가", f"{', '.join(files)} 파일에 ‘위치’ 열이 없습니다.\n열을 하나 더해서 저장할까요?")
                if ok != QMessageBox.Yes:
                    self._selected()
                    return
        if places.set_places(self.project, ids, list(chosen)):
            self._reselect(set(ids))
            self.changed.emit()

    def apply_detail(self, subs: dict) -> None:
        """세부 위치 of one place (or of all, '' key) for the picked items (same places)."""
        sel = self._editable_selection()
        if not sel:
            return
        ids = [r.item_id for r in sel]
        n = sum(places.set_place_details(self.project, iid, subs) for iid in ids)
        if n:
            self._reselect(set(ids))
            self.changed.emit()

    def manage_places(self) -> None:
        """위치 관리… (the lab head): 설정 → 보관 위치 for this page's scope."""
        from . import places_ui
        dlg = places_ui.PlacesDialog(self.project, self, scope=self.scope, files=places_ui.files_provider)
        dlg.exec()
        self.refresh()
        self.changed.emit()

    def apply_state(self) -> None:
        """재고 상태 of common items whose file has no quantity column (kept in the settings JSON)."""
        sel = [r for r in self.selected_rows() if not PA.has_quantity(self.project, r.category_id)]
        if not sel:
            return
        st = self.state_edit.currentData() or ""
        for r in sel:
            self.project.update_item(r.item_id, status=st)
        self._reselect({r.item_id for r in sel})
        self.changed.emit()

    def _reselect(self, keep: set[int]) -> None:
        """Read the rows again and keep `keep` picked (if still in this list)."""
        self.rows = self._collect()
        if self.view != "last" and self.group is not None:
            self.shown = PA.in_group(self.rows, self.view, self.group, self._order())
        elif self.view == "last":
            self.shown = PA.by_last_order(self.rows)
        self._fill_table()
        from PySide6.QtCore import QItemSelectionModel
        sm = self.table.selectionModel()
        for i in range(self.table.rowCount()):  # keep the edited rows picked (if still in this list)
            if self.table.item(i, C_NAME).data(Qt.UserRole) in keep:
                sm.select(self.table.model().index(i, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
                self.table.scrollToItem(self.table.item(i, C_NAME))

    # ---- ＋ 자산 추가 ------------------------------------------------------------------------
    def prefill(self) -> dict:
        """What the open box already says about a new item: its sheet / 분류 / 위치, or the person."""
        pre: dict = {}
        if self.scope == "personal" and self.who != ALL:
            pre["owner"] = self.who
        if self.group is not None and self.view in ("kind", "loc"):
            rows = PA.in_group(self.rows, self.view, self.group, self._order())
            if self.view == "loc":
                if self.group in self._order():
                    pre["location"] = self.group
            elif self.view == "kind":
                if self.scope == "common" and rows:
                    it = self.project.item(rows[0].item_id)
                    pre["place"] = (rows[0].category_id, it.subgroup if it else "")
                elif rows and rows[0].kind:
                    pre["kind"] = rows[0].kind
        elif self.scope == "common" and self.who != ALL:
            cat = next((c for c in PA.categories(self.project, "common") if c.name == self.who), None)
            if cat is not None:
                subs = self.project.subgroups(cat.id)
                pre["place"] = (cat.id, subs[0] if subs else "")
        return pre

    def add_asset(self) -> None:
        if self.project is None:
            return
        from .add_asset_dialog import AddAssetDialog
        user, manager = self._user()
        dlg = AddAssetDialog(self, self.project, self.scope, user, manager, self.prefill(), self.order_sources)
        if dlg.exec() != AddAssetDialog.Accepted or dlg.result_item is None:
            return
        self.show_item_row(dlg.result_item)
        self.changed.emit()

    def show_item_row(self, item_id: int) -> None:
        """Open the box that holds `item_id` (its 종류) and pick it."""
        self.rows = self._collect()
        row = next((r for r in self.rows if r.item_id == item_id), None)
        if row is None:  # another person's file while one person is shown: show everyone
            self.who = ALL
            self.refresh()
            row = next((r for r in self.rows if r.item_id == item_id), None)
            if row is None:
                return
        if self.view == "loc":
            self.group = places.keys(row.location, self._order())[0]
        elif self.view != "last":
            self.group = row.key(self.view)
        self.refresh()
        self._reselect({item_id})

    def _open_file(self, table_row: int) -> None:
        r = self._row(table_row)
        if r is not None:
            self.open_item.emit(r.category_id, r.item_id)

    def _cart_short(self) -> None:
        ids = [r.item_id for r in self.rows if r.state in ("out", "low")]
        if ids:
            self.add_to_cart.emit(ids)

    # ---- export ---------------------------------------------------------------------------
    def export(self) -> None:
        rows = self.shown if self.stack.currentWidget() is self.list_page else self.rows
        path, _ = QFileDialog.getSaveFileName(self, "표로 내보내기", "자산 관리.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "자산 관리"
        ws.append(COLS)
        for r in rows:
            ws.append([r.name, r.owner, r.kind, r.location, r.quantity, PA.STATE_LABELS[r.state], r.last])
        wb.save(path)
