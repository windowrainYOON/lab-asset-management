"""Main window: left sidebar (app-name row, small search field, menu tabs + Common/Personal
files + hidden tabs), then the canvas box (page title row with the global capsules, the page)
and the inspector box. There is no search band (RegionLayout 「검색」, 2026-11-27)."""
from __future__ import annotations

from pathlib import Path

from .theme import icons, tokens
from .alerts import confirm_delete
from PySide6.QtCore import QEvent, QSize, Qt, QThread, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QMainWindow, QMenu, QMessageBox, QPushButton, QSplitter, QToolButton, QVBoxLayout, QWidget,
)

from ..core import nav_tabs, people, settings
from ..core.notices import visible
from ..core.project import FILE_SUFFIX, Project
from . import cloud as cloud_ui
from .category_view import CategoryPage
from .dashboard import DashboardPage
from .search_view import SearchPage
from .sequence_view import SequenceView
from .sidebar import Sidebar, sidebar_width
from .widgets import CurrentStack, InspectorBox, glass_capsule
from .window_chrome import SyncLabel, WindowChrome

FILE_FILTER = f"Asset Manager 프로젝트 (*{FILE_SUFFIX})"

# Sequence Map tabs (app/core/nav_tabs.py) and the Drive subfolder each one shows.
SEQUENCE_GROUPS = {"seq:common": "Common Plasmid", "seq:personal": "Personal Plasmid"}
SEARCH_CLEAR = 14        # the search field's ✕ (icon-sm)
SEARCH_CLEAR_INSET = 7   # from the field's end edge


# SplitView: content keeps at least 360.
CONTENT_MIN_WIDTH = 360


class MainWindow(QMainWindow):
    def __init__(self, project: Project, session=None):
        super().__init__()
        self.project = project
        self.session = None  # FolderSession when the data is a Google Drive folder
        self.current_category: int | None = None
        self.setWindowTitle("Asset Manager")
        self.resize(1440, 900)
        # translucent backgrounds and the hidden title bar (설정 → 화면 모양, window_chrome.py)
        self.chrome = WindowChrome(self)

        # Window (components/RegionLayout): Sidebar | Canvas, split by tone and depth, no lines.
        #   sidebar = raised face (background): logo + app name + sidebar toggle, nav tree
        #   canvas = recessed face (background-secondary) with the sidebar's soft shade on its
        #     start edge; its header row (page · where the data lives … search, 구성원, ⚙, cart)
        #     then the page. Inspectors inside pages are raised faces again.
        central = QWidget()
        central.setObjectName("windowBack")
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.sidebar_btn = icons.set_icon(QPushButton(), "sidebar.left", "사이드바 숨기기")
        self.sidebar_btn.setObjectName("chromeIcon")
        self.sidebar_btn.setToolTip("사이드바 숨기기 (⌃⌘S)")
        self.sidebar_btn.clicked.connect(self.toggle_sidebar)
        from .widgets import ElidedLabel
        self.toolbar_subtitle = ElidedLabel()  # who · where the data lives, under the app name
        self.toolbar_subtitle.setObjectName("brandSubtitle")
        # no controls at the sidebar's bottom edge (components/Sidebar): 구성원 sits in the header
        self.members_btn = icons.set_icon(QPushButton(), "person.crop.circle", "구성원 관리")
        self.members_btn.setToolTip("구성원 관리… (설정 › 연구실에도 있습니다)")
        self.members_btn.clicked.connect(self.edit_members)

        # the sidebar's small search field (Sidebar 「맨 위」): typing switches the canvas to 검색
        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("globalSearch")
        self.search_edit.setPlaceholderText("검색")
        self.search_edit.setToolTip("재고, 주문, 공지, 업무, 일정, 예약, 예산에서 찾습니다 (⌘F) · esc: 보던 화면으로")
        # our own ✕ (Qt's built-in clear button stuck out past the field's end): only while there is text
        self.search_edit.setClearButtonEnabled(False)
        self._before_search = None  # the page to go back to when the search is cleared
        # magnifier at the start of the field (HIG: Search); the text starts gap-tight after it
        self._search_icon = QLabel(self.search_edit)
        self._search_icon.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._search_icon.setPixmap(self._magnifier())
        self._search_clear = QToolButton(self.search_edit)
        self._search_clear.setObjectName("searchClear")
        self._search_clear.setAutoRaise(True)
        self._search_clear.setCursor(Qt.PointingHandCursor)
        self._search_clear.setToolTip("지우기 (esc)")
        self._search_clear.setAccessibleName("지우기")
        self._search_clear.setFocusPolicy(Qt.NoFocus)
        self._search_clear.setFixedSize(SEARCH_CLEAR, SEARCH_CLEAR)
        self._search_clear.setIconSize(QSize(SEARCH_CLEAR, SEARCH_CLEAR))
        self._search_clear.setIcon(self._clear_icon())
        self._search_clear.clicked.connect(self._clear_search)
        self._search_clear.hide()
        self.search_edit.textChanged.connect(lambda _: self._sync_search_clear())
        self.search_edit.setTextMargins(tokens.space("icon-sm") + tokens.space("gap-tight") - 2, 0,
                                        SEARCH_CLEAR + SEARCH_CLEAR_INSET + 6, 0)
        self.search_edit.setAttribute(Qt.WA_MacShowFocusRect, False)  # the 3px tahoe ring instead
        self.search_edit.installEventFilter(self)
        self.search_edit.returnPressed.connect(self.run_search)
        self._search_timer = QTimer(self, singleShot=True, interval=250)
        self._search_timer.timeout.connect(self.run_search)
        self.search_edit.textEdited.connect(lambda _: self._search_timer.start())
        self.refresh_btn = icons.set_icon(QPushButton(), "arrow.clockwise", "최신화")
        self.refresh_btn.setToolTip("최신화: 이 Mac에 저장해 둔 수정을 드라이브에 올리고, 바뀐 파일만 받아옵니다 "
                                    "(2분마다 자동) (⌘R)")
        self.refresh_btn.clicked.connect(self.sync_folder)
        self.refresh_btn.setVisible(False)
        self.tabs_btn = icons.set_icon(QPushButton(), "gearshape", "설정")
        self.tabs_btn.setToolTip("설정… (⌘,)")
        self.tabs_btn.clicked.connect(lambda: self.open_settings())
        from .mail_ui import Cart
        self.cart = Cart()
        self.cart_btn = icons.set_icon(QPushButton(), "cart", "장바구니")
        self.cart_btn.setToolTip("장바구니: 담은 품목으로 주문을 만듭니다 (주문 메뉴에도 있습니다)")
        self.cart_btn.clicked.connect(self.open_cart)
        # 업무 요청 (2026-12-10): out of the sidebar, an icon beside the cart; badge = received, not yet 확인
        self.req_btn = icons.set_icon(QPushButton(), "tray", "업무 요청")
        self.req_btn.setToolTip("업무 요청: 받은 요청 · 보낸 요청 · 요청 보내기")
        self.req_btn.clicked.connect(self._requests_popover)
        # shown in the header only while the sidebar is hidden, so it can come back
        self.show_sidebar_btn = icons.set_icon(QPushButton(), "sidebar.left", "사이드바 보기")
        self.show_sidebar_btn.setObjectName("chromeIcon")
        self.show_sidebar_btn.setToolTip("사이드바 보기 (⌃⌘S)")
        self.show_sidebar_btn.clicked.connect(self.toggle_sidebar)
        self.show_sidebar_btn.setVisible(False)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setHandleWidth(1)  # on the window base, unseen
        self.splitter.setChildrenCollapsible(False)
        outer.addWidget(self.splitter, 1)
        self.sidebar = Sidebar(self)
        self.splitter.addWidget(self.sidebar)
        holder = QWidget()
        holder.setMinimumWidth(CONTENT_MIN_WIDTH)
        hl = QVBoxLayout(holder)
        gap = tokens.space("region-box-gap")
        hl.setContentsMargins(0, 0, gap, gap)  # 0 on the sidebar side; the top row (52) is the global bar
        hl.setSpacing(0)
        # canvas box | inspector box, split by a 10-wide unpainted gap (the splitter handle)
        self.box_split = QSplitter(Qt.Horizontal)
        self.box_split.setObjectName("boxSplit")
        self.box_split.setHandleWidth(gap)
        self.box_split.setChildrenCollapsible(False)
        hl.addWidget(self.box_split)
        main = QFrame()
        main.setObjectName("mainArea")  # the canvas box
        self.box_split.addWidget(main)
        self.inspector_box = InspectorBox()
        self.box_split.addWidget(self.inspector_box)
        self.box_split.setStretchFactor(0, 1)
        self.box_split.setStretchFactor(1, 0)
        # RegionLayout '창 폭이 바뀔 때': the inspector keeps its own width at the window's end,
        # the canvas takes the rest (QSplitter alone leaves a blank strip beside a capped box)
        self.box_split.installEventFilter(self)
        self.box_split.splitterMoved.connect(lambda *_a: self.fit_boxes())
        self.inspector_box.fitted = self.fit_boxes
        ml = QVBoxLayout(main)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)

        # 전역 아이콘 (RegionLayout, 2026-12-01): the window's top row (52, the traffic lights' row)
        # holds [최신화 · 구성원 · 설정] and the cart at its right end, outside the canvas and the
        # inspector, at the same spot on every page; the boxes start below it. The canvas title is
        # each page's own PageHeader (one L1 at the canvas's top-left).
        bar = QFrame()
        bar.setObjectName("globalBar")
        self.global_bar = bar
        self.content_header = bar  # older name (window_chrome drags the window from it)
        bar.setFixedHeight(tokens.space("bar-height"))
        th = QHBoxLayout(bar)
        th.setContentsMargins(0, 0, 0, 0)
        th.setSpacing(tokens.space("space-2"))
        th.addWidget(self.show_sidebar_btn)
        th.addStretch(1)
        th.addWidget(glass_capsule(self.refresh_btn, self.members_btn, self.tabs_btn))
        th.addWidget(glass_capsule(self.req_btn, self.cart_btn))
        hl.insertWidget(0, bar)
        from .widgets import CountBadge
        self.cart_badge = CountBadge(self.cart_btn, bar)  # how many items are in the cart
        self.req_badge = CountBadge(self.req_btn, bar)    # 업무 요청 to me not yet 확인

        self._sequences = None   # SequenceLibrary, read when a Sequence Map tab is opened
        self.stack = CurrentStack()  # sized by the page on show, never by the tallest page
        from .work_view import WorkController, WorkPage
        self.work = WorkController(self)
        self.work.parent_widget = self
        self.dashboard = DashboardPage(project, scope="common", work=self.work)
        self.personal_dashboard = DashboardPage(project, scope="personal")
        # 공용 자산 관리 (sidebar, Common Asset's first row): the common 자산 관리 area for everyone
        self.common_assets_page = DashboardPage(project, scope="common", briefing=False)
        for d in (self.dashboard, self.personal_dashboard, self.common_assets_page):
            d.open_category.connect(self.show_category)
            d.open_item.connect(self.show_item)
            d.add_to_cart.connect(self.add_to_cart)
            d.add_category_requested.connect(lambda d=d: self.add_category(d.scope or "common"))
            d.assets.changed.connect(  # 자산 관리, the dashboard's third chip
                lambda: self.sidebar.refresh(self.project, self.current_category, self.sidebar.current_group))
            d.assets.order_sources = lambda: (
                (self.session.orders, self.session.order_requests) if getattr(self, "session", None) is not None
                else (None, None))
        self.category_page = CategoryPage(project)
        self.category_page.filter_cleared.connect(self._filter_cleared)
        self.category_page.structure_changed.connect(self._structure_changed)
        self.category_page.data_changed.connect(lambda: None)
        self.category_page.group_changed.connect(self._group_changed)
        self.category_page.add_to_cart.connect(self.add_to_cart)
        from .home_view import PersonalHome
        self.home_page = PersonalHome()
        self.home_page.set_sources(project, None, self.work)
        self.home_page.open_tab.connect(self.open_tab)
        self.home_page.open_notice.connect(self.open_notice)
        self.home_page.open_order.connect(lambda rid: self.show_orders(rid))
        self.home_page.open_lane.connect(self.show_order_lane)
        self.home_page.open_target.connect(self.open_dash_target)
        self.home_page.home_switch.connect(self.set_home)
        self.dashboard.open_target.connect(self.open_dash_target)
        # 2026-12-10: no 통합 | 나 switch — 나의 오늘 and 연구실 대시보드 are two sidebar rows; the start
        # page is chosen in 설정 › 일반
        self.search_page = SearchPage(project)
        self.search_page.open_item.connect(self.show_item)
        self.search_page.open_record.connect(self.open_record_hit)
        self.search_page.sources = self._search_sources
        self.search_page.plasmids = self._search_plasmids
        from .notices_view import NoticesPage
        from .schedule_view import SchedulePage
        self.schedule_page = SchedulePage()
        self.schedule_page.set_project(project)
        self.notices_page = NoticesPage()
        self.notices_page.changed.connect(self._notices_changed)
        self.notices_page.sync_soon.connect(self._notice_sync_soon)
        self.notices_page.key_source = self._fresh_vote_key
        # 장비 예약 · 주문 · 예산: each its own Excel file of the location set
        from .budget_view import BudgetPage
        from .orders_view import OrdersPage
        from .reservation_view import ReservationPage
        self.reservation_page = ReservationPage()
        self.reservation_page.changed.connect(self._records_changed)
        self.orders_page = OrdersPage()
        self.orders_page.changed.connect(self._records_changed)
        self.budget_page = BudgetPage()
        from .attendance_view import AttendancePage
        self.attendance_page = AttendancePage()
        self.attendance_page.create_requested.connect(self.create_attendance)
        self.attendance_page.leave_requested.connect(self.new_leave)
        self.schedule_page.reservations = lambda: self.session.reservations if self.session else None
        self.schedule_page.open_reservation.connect(self.open_reservation)
        self.dashboard.notice_card.open_notices.connect(self.show_notices)
        self.dashboard.notice_card.open_notice.connect(self.open_notice)
        self.sequence_pages = {key: SequenceView(self, group)
                               for key, group in SEQUENCE_GROUPS.items()}
        self.work_page = WorkPage(self.work)
        self.work_page.set_project(project)
        self.dashboard.work_section.open_project.connect(self.show_work)
        from .requests_view import RequestsPage
        self.requests_page = RequestsPage(self.work)
        self.requests_page.lab_names = lambda: [n for n in people.names(self.project.members()) if n != people.me()]
        self.work_page.request_to.connect(self.show_requests)
        # the 일정 calendar shows the work tasks as its own calendar (업무), edits go back here
        self.schedule_page.work = self.work
        self.schedule_page.open_work.connect(self.show_work)
        self.work.changed.connect(self.schedule_page.work_changed)
        for page in (self.dashboard, self.personal_dashboard, self.common_assets_page, self.home_page, self.category_page, self.search_page,
                     self.schedule_page, self.notices_page, self.work_page, self.requests_page, self.reservation_page,
                     self.orders_page, self.budget_page, self.attendance_page, *self.sequence_pages.values()):
            self.stack.addWidget(page)
        self.dashboard.reservation_card.open_tab.connect(self.show_reservations)
        self.dashboard.reservation_card.open_equipment.connect(lambda eid: self.show_reservations(eid))
        self.dashboard.order_card.open_tab.connect(self.show_orders)
        self.dashboard.order_card.open_order.connect(lambda rid: self.show_orders(rid))
        self.dashboard.fee_card.open_tab.connect(self.show_budget)
        self.budget_page.changed.connect(
            lambda: self.dashboard.fee_card.set_budget(self.session.budget if self.session else None))
        ml.addWidget(self.stack, 1)
        self.stack.currentChanged.connect(lambda _: self._update_header())
        # the pages' inspectors live in the inspector box beside the canvas box
        for page in (self.category_page, self.schedule_page, self.reservation_page, self.orders_page,
                     self.budget_page, self.attendance_page, self.search_page, self.requests_page,
                     self.notices_page, self.work_page):
            self.inspector_box.add(page, page.inspector_panel)
        for page in (self.dashboard, self.personal_dashboard, self.common_assets_page):
            self.inspector_box.add(page, page.assets.inspector_panel)
        for page in self.sequence_pages.values():
            self.inspector_box.add(page, page.inspector)
        self.stack.currentChanged.connect(lambda _: self.inspector_box.show_for(self.stack.currentWidget()))
        self.inspector_box.show_for(self.stack.currentWidget())
        self.splitter.addWidget(holder)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([sidebar_width() + tokens.space("tahoe-inset"), 1440 - sidebar_width()])
        self.setCentralWidget(central)

        self._build_menu()
        from .theme import notifier
        notifier.changed.connect(self._theme_changed)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.focus_search)
        self.work.changed.connect(lambda: self.home_page.isVisible() and self.home_page.refresh())
        self.work.changed.connect(self._update_req_badge)
        self.work.changed.connect(lambda: self.dashboard.isVisible() and self.dashboard.refresh_viz())
        self.sync_label = SyncLabel()
        self.sync_label.setObjectName("muted")
        self.statusBar().addPermanentWidget(self.sync_label)
        self.chrome.install()
        if session is not None:
            self._switch(project, session)
        else:
            self._show_location()
            self.work.set_board(self._work_board())
            self.sidebar.refresh(project, None)
            self.show_dashboard()
            QTimer.singleShot(0, self._ask_user_once)

    def project_title(self) -> str:
        if self.session is not None and self.session.location_set is not None and not self.session.location_set.legacy:
            return f"Google Drive · {self.session.location_set.name}"
        return f"Google Drive · {self.session.name}" if self.session is not None else self.project.name

    def _show_location(self) -> None:
        self.refresh_btn.setVisible(self.session is not None)
        self._update_header()
        if self.session is not None:
            msg = f"Google Drive · {self.session.name} · 폴더의 파일을 직접 편집합니다"
            if self.session.orders is not None:
                n = sum(self.session.order_matches.values())
                msg += f" · 주문 기록 {self.session.orders.count:,}건 읽음, {n:,}개 항목에 반영"
            elif self.session.order_error:
                msg += f" · 주문 기록을 읽지 못했습니다 ({self.session.order_error})"
            self.statusBar().showMessage(msg)
            self.sync_label.setText("☁ 최신 상태")
        else:
            self.statusBar().showMessage(str(self.project.path))
            self.sync_label.setText("로컬 파일")

    # ---- menu ------------------------------------------------------------
    def _build_menu(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("파일")
        # 2026-12-10: the old .labproj items (새 프로젝트 · 열기 · 최근 · 다른 이름으로 저장 · 샘플) are gone;
        # ⌘N makes a new thing in the tab that is open (주문 → 새 주문, 일정 → 새 일정 …)
        self.new_action = self._action(file_menu, "새로 만들기", self.new_in_tab, QKeySequence.New)
        file_menu.aboutToShow.connect(self._sync_new_action)
        file_menu.addSeparator()
        self._action(file_menu, "파일 가져오기 (CSV / Excel)…", self.import_file, QKeySequence("Ctrl+I"))
        self._action(file_menu, "일정표 이미지 가져오기…",
                     lambda: (self.show_schedule(), self.schedule_page.import_image_file()), QKeySequence("Ctrl+Shift+I"))
        drive_menu = bar.addMenu("Google Drive")
        self._action(drive_menu, "데이터 파일…", self.choose_location_set, QKeySequence("Ctrl+Shift+O"))
        self._action(drive_menu, "폴더 링크로 연결…", self.connect_cloud)
        drive_menu.addSeparator()
        self.sync_action = self._action(drive_menu, "지금 최신화", self.sync_folder, QKeySequence("Ctrl+R"))
        self.drive_import_action = self._action(drive_menu, "폴더 전체 다시 읽기", self.reload_folder,
                                                QKeySequence("Ctrl+Shift+R"))
        self.drive_open_action = self._action(drive_menu, "브라우저에서 폴더 열기", self.open_drive_folder)
        drive_menu.addSeparator()
        self.orders_action = self._action(drive_menu, "주문 기록 폴더 연결…", self.set_order_folder)
        self.order_lists_action = self._action(drive_menu, "주문 기록으로 기타·개인 품목 파일 만들기…",
                                               self.make_order_lists)
        self.webapp_action = self._action(drive_menu, "웹앱 재고 찾기 목록 만들기", self.export_stock_index)
        drive_menu.addSeparator()
        self._action(drive_menu, "Google 계정 로그아웃", self.sign_out)
        drive_menu.aboutToShow.connect(self._update_drive_menu)
        # 2026-12-10: no 메일 menu any more — 구성원 · 담당자 · 데일리 브리핑 are in 설정 (⌘,), the cart in 주문
        order_menu = bar.addMenu("주문")
        self._action(order_menu, "새 주문…", lambda: (self.show_orders(), self.orders_page.new_order()))
        self._action(order_menu, "장바구니…", self.open_cart, QKeySequence("Ctrl+Shift+C"))
        order_menu.addSeparator()
        self._action(order_menu, "주문 탭 열기", self.show_orders)
        self._action(order_menu, "업무 요청…", self.show_requests)
        edit_menu = bar.addMenu("편집")
        self._action(edit_menu, "Common Asset에 카테고리 추가…", lambda: self.add_category("common"))
        self._action(edit_menu, "Personal Asset에 카테고리 추가…", lambda: self.add_category("personal"))
        edit_menu.addSeparator()
        self._action(edit_menu, "보관 위치…", self.edit_places)
        self._action(edit_menu, "파일 열 맞추기…", self.edit_column_map)
        view_menu = bar.addMenu("보기")
        self._action(view_menu, "나의 오늘", self.show_my_day, QKeySequence("Ctrl+1"))
        self._action(view_menu, "연구실 대시보드", self.show_lab_dashboard, QKeySequence("Ctrl+2"))
        self._action(view_menu, "개인 자산", lambda: self.show_dashboard("personal"), QKeySequence("Ctrl+3"))
        self._action(view_menu, "탭 표시 설정…", lambda: self.sidebar.edit_tabs())
        # the sidebar can be hidden and brought back three ways: toolbar button, menu, shortcut
        self._action(view_menu, "사이드바 보기/숨기기", self.toggle_sidebar, QKeySequence("Ctrl+Meta+S"))
        view_menu.addSeparator()
        from . import theme
        look = view_menu.addMenu("화면 모양")
        self._look_actions: list[tuple[QAction, str, str]] = []
        for kind, choices in (("mode", theme.APPEARANCES), ("contrast", theme.CONTRASTS)):
            for key, label in choices.items():
                a = look.addAction(label, lambda kd=kind, k=key: theme.set_appearance(**{kd: k}))
                a.setCheckable(True)
                self._look_actions.append((a, kind, key))
            look.addSeparator()
        self._action(look, "화면 모양 설정…", self.edit_appearance)
        look.aboutToShow.connect(self._sync_look_menu)
        prefs = self._action(view_menu, "설정…", self.open_settings, QKeySequence("Ctrl+,"))
        prefs.setMenuRole(QAction.PreferencesRole)  # macOS: in the app menu
        self._action(view_menu, "통합 검색", self.focus_search, QKeySequence("Ctrl+F"))

    def open_settings(self, tab: str = "general") -> None:
        """설정 (⌘,): 일반 · 연구실 · 데이터 · 알림 · 웹앱 in one window (2026-12-10)."""
        from .settings_window import SettingsWindow
        dlg = getattr(self, "_settings_win", None)
        if dlg is None:
            dlg = self._settings_win = SettingsWindow(self)
        dlg.show_tab(tab if isinstance(tab, str) else "general")
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    # ---- ⌘N: the open tab's 새 … (2026-12-10) ----
    def _new_target(self):
        """(label, action) for the page on screen, or None."""
        page = self.stack.currentWidget()
        if page is self.orders_page:
            return "새 주문", lambda: self.orders_page.new_order()
        if page is self.schedule_page:
            return "새 일정", lambda: self.schedule_page.new_event()
        if page is self.notices_page:
            return "새 공지", lambda: self.notices_page.new_notice()
        if page is self.work_page:
            return "새 당번 업무", lambda: self.work_page.new_project("rotation")
        if page is self.reservation_page:
            return "새 장비", lambda: self.reservation_page.add_equipment()
        if page is self.category_page and self.category_page.category_id is not None:
            return "새 항목", lambda: self.category_page.add_item()
        if page in (self.common_assets_page, self.personal_dashboard, self.dashboard):
            return "새 자산", lambda: page.assets.add_asset()
        if page is self.requests_page:
            return "새 업무 요청", lambda: self.requests_page.compose.focus_first()
        return None

    def _sync_new_action(self) -> None:
        t = self._new_target()
        self.new_action.setText(t[0] if t else "새로 만들기")
        self.new_action.setEnabled(t is not None)

    def new_in_tab(self) -> None:
        t = self._new_target()
        if t is not None:
            t[1]()

    def edit_appearance(self) -> None:
        """설정 → 화면 모양 (non-modal: the window behind it changes as you go)."""
        from .appearance_dialog import AppearanceDialog
        dlg = getattr(self, "_appearance_dlg", None)
        if dlg is None:
            dlg = self._appearance_dlg = AppearanceDialog(self.chrome, self)
        dlg._load()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.ActivationChange and hasattr(self, "sidebar"):
            self.sidebar._select()  # tahoe: accent pill while active, gray fill when not

    def toggle_sidebar(self) -> None:
        show = not self.sidebar.isVisible()
        self.sidebar.setVisible(show)
        self.show_sidebar_btn.setVisible(not show)
        self.chrome.sidebar_toggled()

    HEADER_ICONS = {"dash:me": "person.crop.circle", "dash:common": "square.grid.2x2", "dash:personal": "person", "schedule": "calendar",
                    "work": "checkmark.circle", "requests": "square.and.pencil", "notices": "bell",
                    "reservations": "clock", "orders": "shippingbox", "budget": "wonsign", "attendance": "alarm",
                    "seq:common": "scissors", "seq:personal": "scissors"}

    def place_name(self) -> str:
        """Where the data lives, for the end of every page's meta line (PageHeader)."""
        if self.session is not None:
            ls = getattr(self.session, "location_set", None)
            if ls is not None and not getattr(ls, "legacy", True):
                return ls.name
            return self.session.name
        return getattr(self.project, "name", "") or ""

    def _update_header(self) -> None:
        """No title row of the window's own: each page's PageHeader is the one title (top-left of
        the canvas); this keeps the place name in their meta and the 통합 | 나 switch in step."""
        page = self.stack.currentWidget()
        from .widgets import PageHeader
        PageHeader.set_place(self.place_name())
        self.home_page.switch.setVisible(False)  # 통합 | 나 retired 2026-12-10 (two sidebar rows)
        if page is not self.search_page and self.search_edit.text():
            self.search_edit.blockSignals(True)  # left the search: the text was for it
            self.search_edit.clear()
            self.search_edit.blockSignals(False)
            self._sync_search_clear()
            self._before_search = None

    def _sync_look_menu(self) -> None:
        from . import theme
        now = dict(zip(("mode", "contrast"), theme.appearance()))
        for a, kind, key in self._look_actions:
            a.setChecked(now[kind] == key)

    @staticmethod
    def _magnifier():  # HIG: Search
        return icons.pixmap("magnifyingglass", tokens.text("label-secondary", "region-canvas", large=True),
                            size=tokens.space("icon-sm"))

    @staticmethod
    def _clear_icon():
        return icons.icon("xmark.circle.fill", "label-tertiary", size=SEARCH_CLEAR)

    def _sync_search_clear(self) -> None:
        self._search_clear.setVisible(bool(self.search_edit.text()))

    def _clear_search(self) -> None:
        """The field's ✕: the same as esc (clear, back to the screen before the search)."""
        self.search_edit.clear()
        self._sync_search_clear()
        self.run_search()

    def eventFilter(self, obj, event):
        if obj is self.search_edit and event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self._clear_search()
            return True
        if obj is self.search_edit and event.type() == QEvent.Resize:
            lbl = self._search_icon
            lbl.adjustSize()
            lbl.move(tokens.space("space-2"), (obj.height() - lbl.height()) // 2)
            btn = self._search_clear
            btn.move(obj.width() - SEARCH_CLEAR_INSET - SEARCH_CLEAR, (obj.height() - SEARCH_CLEAR) // 2)
        if obj is getattr(self, "box_split", None) and event.type() in (QEvent.Resize, QEvent.Show):
            QTimer.singleShot(0, self.fit_boxes)
        return super().eventFilter(obj, event)

    def fit_boxes(self) -> None:
        """Inspector box: its own width (within its min–max), flush to the window's end;
        the canvas box gets everything else."""
        split = getattr(self, "box_split", None)
        box = getattr(self, "inspector_box", None)
        if split is None or box is None or not box.isVisible():
            return
        sizes = split.sizes()
        total = sum(sizes)
        if total <= 0:
            return
        want = max(box.minimumWidth(), min(box.maximumWidth(), sizes[1] or box.minimumWidth()))
        canvas = max(CONTENT_MIN_WIDTH, total - want)
        if sizes != [canvas, total - canvas]:
            split.setSizes([canvas, total - canvas])

    def _theme_changed(self) -> None:
        """Repaint what draws its own colors (charts, state colors, sidebar fonts)."""
        self._search_icon.setPixmap(self._magnifier())
        self._search_clear.setIcon(self._clear_icon())
        self._update_header()
        self.sidebar.refresh(self.project, self.current_category, self.sidebar.current_group)
        for d in (self.dashboard, self.personal_dashboard, self.common_assets_page):
            d.refresh()
        self.category_page.table.viewport().update()
        self._notices_changed()
        self.schedule_page.theme_changed()

    def _action(self, menu, text, slot, shortcut=None) -> QAction:
        act = QAction(text, self)
        if shortcut is not None:
            act.setShortcut(shortcut)
        act.triggered.connect(slot)
        menu.addAction(act)
        return act

    def _update_drive_menu(self) -> None:
        on = self.session is not None
        for act in (self.sync_action, self.drive_import_action, self.drive_open_action, self.orders_action,
                    self.order_lists_action, self.webapp_action):
            act.setEnabled(on)

    def _fill_favorites(self) -> None:
        self.fav_menu.clear()
        favs = settings.cloud_favorites()
        if not favs:
            a = self.fav_menu.addAction("(없음)")
            a.setEnabled(False)
        for f in favs:
            label = f"☁ {f.get('name') or f['folder_id']}"
            act = self.fav_menu.addAction(label, lambda fid=f["folder_id"]: self.open_cloud(fid))
            act.setCheckable(True)
            act.setChecked(self.session is not None and self.session.folder_id == f["folder_id"])

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        recent = settings.recent_projects()
        if not recent:
            a = self.recent_menu.addAction("(없음)")
            a.setEnabled(False)
        for p in recent:
            self.recent_menu.addAction(str(p), lambda p=p: self.load_project(p))

    # ---- navigation ------------------------------------------------------
    def open_tab(self, key: str, category_id: int | None = None) -> None:
        if category_id is not None:
            self.show_category(category_id)
        elif key == nav_tabs.MY_DAY_KEY:
            self.show_my_day()
        elif key == "dash:common":
            self.show_lab_dashboard()
        elif key == "dash:personal":
            self.show_dashboard("personal")
        elif key == "schedule":
            self.show_schedule()
        elif key == "notices":
            self.show_notices()
        elif key == "work":
            self.show_work()
        elif key == "requests":
            self.show_requests()
        elif key == "reservations":
            self.show_reservations()
        elif key == "orders":
            self.show_orders()
        elif key == "budget":
            self.show_budget()
        elif key == "attendance":
            self.show_attendance()
        elif key in SEQUENCE_GROUPS:
            self.show_sequences(key)
        elif key in ("assets:personal", "assets:common"):
            self.show_assets(key.split(":", 1)[1])

    def show_dashboard(self, scope: str = "common") -> None:
        """scope 'personal' = 개인 자산; otherwise the start page (설정 › 일반 › 시작 화면:
        나의 오늘 or 연구실 대시보드; not chosen = managers the lab, everyone else 나의 오늘)."""
        if scope == "personal":
            self.current_category = None
            self.sidebar.set_nav("dash:personal")
            self.personal_dashboard.refresh()
            self.stack.setCurrentWidget(self.personal_dashboard)
        elif people.start_page(self.project.members()) == "me":
            self.show_my_day()
        else:
            self.show_lab_dashboard()

    def show_my_day(self) -> None:
        """나의 오늘: my schedule, 당번, orders, 랩비 … (a shared Mac asks who first)."""
        if not people.me():
            if self.project.members() and (people.is_shared() or people.current_user() is None):
                self.choose_user()
            if not people.me():
                self.show_lab_dashboard()
                return
        self.current_category = None
        self._update_home_user()
        self.sidebar.set_nav(nav_tabs.MY_DAY_KEY)
        self.stack.setCurrentWidget(self.home_page)

    def show_lab_dashboard(self) -> None:
        """연구실 대시보드: open to everyone (2026-12-10; it used to be managers only)."""
        self.current_category = None
        self.sidebar.set_nav("dash:common")
        self.dashboard.refresh()
        self.stack.setCurrentWidget(self.dashboard)

    def show_assets(self, scope: str = "personal") -> None:
        """The scope's 자산 관리: 개인 품목 대시보드, or 공용 자산 관리 (the common 자산 관리 area
        without the briefing, open to everyone from the sidebar since 2026-12-09)."""
        self.current_category = None
        if scope == "personal":
            page = self.personal_dashboard
            self.sidebar.set_nav("dash:personal")
        else:
            page = self.common_assets_page
            self.sidebar.set_nav(nav_tabs.ASSETS_COMMON_KEY)
        page.set_kind("assets")
        self.stack.setCurrentWidget(page)
        return page

    def open_dash_target(self, target) -> None:
        """A 타임라인 bar or 바둑판 cell on a dashboard: open the screen it stands for."""
        if not isinstance(target, tuple) or not target:
            return
        tag = target[0]
        arg = target[1] if len(target) > 1 else None
        if tag in ("schedule", "schedule_person"):
            self.show_schedule()
            if tag == "schedule" and arg is not None and hasattr(self.schedule_page, "go_date"):
                self.schedule_page.go_date(arg)
        elif tag in ("work", "work_person"):
            self.show_work(arg if tag == "work" and arg else "")
        elif tag == "requests":
            self.show_requests()
        elif tag == "orders":
            self.show_orders(arg or "")
        elif tag == "reservations":
            self.show_reservations(arg or "")
        elif tag == "assets":
            _t, scope, kinds, places_, states, title = target
            page = self.show_assets(scope)
            a = page.assets
            a.resume(scope)
            if scope == "personal":
                user = people.current_user()
                from ..core import personal_assets as PA
                if user and user in PA.owners(self.project, "personal"):
                    a.set_who(user)
            if kinds is None and places_ is None and states is None:
                a.open_cross(title, None, None, None)
            else:
                a.open_cross(title, kinds, places_, states)

    def set_home(self, kind: str) -> None:
        """Old 통합 | 나 signal: now the start page (설정 › 일반)."""
        people.set_start_page("me" if kind == "personal" else "lab")
        self.show_dashboard("common")

    def _update_home_user(self) -> None:
        user = people.current_user() or ""
        self.home_page.set_sources(self.project, self.session, self.work)
        self.home_page.set_user(user if user != people.SHARED_USER else "",
                                people.is_manager(self.project.members(), user))
        self.home_page.switch.setVisible(False)
        self.dashboard.set_owner(user or people.SHARED_USER)

    # ---- who uses this Mac ---------------------------------------------------
    def _ask_user_once(self) -> None:
        people.migrate_identity(self.project.members())   # the old typed name becomes the user
        if people.needs_user(self.project.members()):
            self.choose_user()
        QTimer.singleShot(0, self._offer_place_cleanup)

    # ---- 보관 위치 (places_ui.py) ----------------------------------------------------------
    def _place_files(self) -> dict:
        """This Mac's copy of each file (category id -> path), for the 위치 정리 backup."""
        s = getattr(self, "session", None)
        model = getattr(s, "model", None) if s is not None else None
        if model is None:
            return {}
        out = {}
        for cid, fid in model.cat_file.items():
            fs = model.files.get(fid)
            if fs is not None:
                out[cid] = fs.path
        return out

    def _places_changed(self) -> None:
        for d in (self.dashboard, self.personal_dashboard, self.common_assets_page):
            a = getattr(d, "assets", None)
            if a is not None and a.isVisible():
                a.refresh()
        self.sidebar.refresh(self.project, self.current_category, self.sidebar.current_group)

    def edit_places(self) -> None:
        """설정 → 보관 위치: the lab's storage places (only the lab head edits them)."""
        from . import places_ui
        places_ui.files_provider = self._place_files
        page = self.stack.currentWidget()
        scope = "personal" if page is self.personal_dashboard else "common"
        places_ui.PlacesDialog(self.project, self, scope=scope).exec()
        self._places_changed()

    def _offer_place_cleanup(self) -> None:
        """Once per Mac, to the lab head: the 위치 정리 preview while old 위치 text is left."""
        from . import places_ui
        places_ui.files_provider = self._place_files
        if places_ui.offer_cleanup(self, self.project):
            self._places_changed()
        self._offer_column_map()

    def _offer_column_map(self) -> None:
        """Once per new set of files, to the lab head: 파일 열 맞추기 while a file was never matched."""
        from . import colmap_ui
        if colmap_ui.offer(self, self.project):
            self._columns_changed()

    def edit_column_map(self) -> None:
        """설정 → 파일 열 맞추기: which column of each file is 이름 · 위치 · 날짜 … (랩장만 바꿈)."""
        from .colmap_ui import ColumnMapDialog
        if ColumnMapDialog(self.project, self).exec():
            self._columns_changed()

    def _columns_changed(self) -> None:
        for d in (self.dashboard, self.personal_dashboard, getattr(self, "common_assets_page", None)):
            if d is not None:
                d.refresh()
        if self.home_page.isVisible():
            self.home_page.refresh()
        self.sidebar.refresh(self.project, self.current_category, self.sidebar.current_group)

    def choose_user(self) -> None:
        from .home_view import UserDialog
        members = self.project.members()
        if not members:
            QMessageBox.information(self, "사용자", "구성원이 아직 없습니다. 구성원 관리에서 먼저 추가해 주세요.")
            return
        dlg = UserDialog(members, people.current_user(), self)
        if not dlg.exec():
            if people.current_user() is None:
                people.set_current_user(people.SHARED_USER)  # asked once: do not ask on every launch
            return
        people.set_current_user(dlg.choice())
        self.user_changed()

    def user_changed(self) -> None:
        """Who uses this Mac changed (name menu, 설정 › 일반): every 'my' view follows."""
        self.sidebar.refresh(self.project, self.current_category, self.sidebar.current_group)
        self._update_req_badge()
        self.schedule_page.cal_list.set_calendars(self.schedule_page._cal_entries(), self.schedule_page._hidden())
        if self.stack.currentWidget() in (self.dashboard, self.home_page):
            self.show_dashboard("common")
        elif self.stack.currentWidget() is self.attendance_page:
            self.attendance_page.refresh()  # managers see everyone, others their own record
        self._update_header()

    def brand_subtitle(self) -> str:
        """The app-name row's second line: who uses the app ⌄ · where the data lives."""
        me = people.me()
        where = self.project_title()
        who = me or ("함께 쓰는 맥" if people.is_shared() else "사용자 정하기")
        return f"{who} ⌄ · {where}"

    def brand_menu(self, at) -> None:
        """The app-name row (이름 ⌄): who uses this Mac, 구성원, 설정 (2026-12-10)."""
        menu = QMenu(self)
        me = people.me()
        head = menu.addAction(me or ("여러 사람이 함께 쓰는 맥" if people.is_shared() else "사용자가 정해지지 않았어요"))
        head.setEnabled(False)
        menu.addAction("사용자 바꾸기…", self.choose_user)
        shared = menu.addAction("여러 사람이 함께 쓰기")
        shared.setCheckable(True)
        shared.setChecked(people.is_shared())
        shared.toggled.connect(lambda on: (people.set_current_user(people.SHARED_USER), self.user_changed(),
                                           self.show_dashboard()) if on else self.choose_user())
        menu.addSeparator()
        menu.addAction("구성원…", self.edit_members)
        menu.addAction("설정…", lambda: self.open_settings())
        menu.exec(at)

    # ---- 업무 요청 (top bar, 2026-12-10) ----
    def _received_open(self) -> int:
        me = people.me()
        if not me:
            return 0
        from .requests_view import is_to
        return sum(1 for r in self.work.requests() if is_to(r, me) and not r.acked)

    def _update_req_badge(self) -> None:
        n = self._received_open()
        self.req_badge.set_count(n)
        self.req_btn.setAccessibleName(f"업무 요청 · 확인 전 {n}" if n else "업무 요청")

    def _requests_popover(self) -> None:
        menu = QMenu(self)
        n = self._received_open()
        menu.addAction(f"받은 요청{f' · 확인 전 {n}' if n else ''}", lambda: (self.show_requests(), self.requests_page.set_filter("to")))
        menu.addAction("보낸 요청", lambda: (self.show_requests(), self.requests_page.set_filter("from")))
        menu.addSeparator()
        menu.addAction("요청 보내기…", lambda: (self.show_requests(), self.requests_page.compose.focus_first()))
        menu.exec(self.req_btn.mapToGlobal(self.req_btn.rect().bottomLeft()))

    # ---- 웹앱 재고 찾기 목록 (2026-12-10) ----
    def export_stock_index(self, quiet: bool = False) -> None:
        """Write the stock index the web app's 재고 찾기 reads (common + personal items)."""
        s = self.session
        if s is None:
            if not quiet:
                QMessageBox.information(self, "재고 찾기 목록", "Google Drive 폴더를 열면 만들 수 있어요.")
            return
        from ..core import stock_index
        if quiet:
            import threading
            proj, remote = self.project, s.model.remote
            threading.Thread(target=lambda: self._export_quiet(stock_index, proj, remote), daemon=True).start()
            return
        from .cloud import run_blocking
        try:
            run_blocking(self, lambda: stock_index.export(self.project, s.model.remote), "재고 찾기 목록을 만드는 중…")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "재고 찾기 목록", f"만들지 못했습니다.\n{exc}")
            return
        self.statusBar().showMessage("웹앱 재고 찾기 목록을 새로 만들었어요", 4000)

    @staticmethod
    def _export_quiet(stock_index, proj, remote) -> None:
        try:
            stock_index.export(proj, remote, notify=False)
        except Exception:  # noqa: BLE001  never in the way: the manual button shows errors
            pass

    def show_schedule(self) -> None:
        self.current_category = None
        self.sidebar.set_nav("schedule")
        self.stack.setCurrentWidget(self.schedule_page)

    def new_leave(self) -> None:
        """출퇴근 기록 › 휴가 넣기…: 일정 opens with a new 휴가 for me (a shared Mac asks who first)."""
        if not people.me():
            self.choose_user()
        self.show_schedule()
        self.schedule_page.new_leave(people.me() or "")

    def show_notices(self) -> None:
        self.current_category = None
        self.sidebar.set_nav("notices")
        self.notices_page.set_board(self.session.notices if self.session else None, self.project)
        self.stack.setCurrentWidget(self.notices_page)

    def open_notice(self, nid: str) -> None:
        self.show_notices()
        self.notices_page.show_notice(nid)

    def show_work(self, project_id: str = "") -> None:
        self.current_category = None
        self.sidebar.set_nav("work")
        if project_id:
            self.work_page.show_project(project_id)
        else:
            self.work_page.refresh()
        self.stack.setCurrentWidget(self.work_page)

    def show_requests(self, work_id: str = "") -> None:
        self.current_category = None
        self.sidebar.set_nav("requests")
        self.requests_page.refresh()
        if work_id:
            self.requests_page.choose(work_id)
        self.stack.setCurrentWidget(self.requests_page)

    def show_reservations(self, equipment_id: str = "") -> None:
        self.current_category = None
        self.sidebar.set_nav("reservations")
        if equipment_id:
            self.reservation_page.show_equipment(equipment_id)
        else:
            self.reservation_page.refresh()
        self.stack.setCurrentWidget(self.reservation_page)

    def open_reservation(self, rid: str) -> None:
        board = self.session.reservations if self.session else None
        r = next((x for x in board.reservations() if x.id == rid), None) if board else None
        self.show_reservations()
        if r is not None:
            self.reservation_page.show_equipment(r.equipment_id, r.start)
            self.reservation_page._picked(r)

    def show_orders(self, order_id: str = "") -> None:
        self.current_category = None
        self.sidebar.set_nav("orders")
        self.orders_page.refresh()
        self.stack.setCurrentWidget(self.orders_page)
        if order_id:
            self.orders_page.open(order_id)

    def show_order_lane(self, lane: str) -> None:
        """주문 tab, 주문 요청 mode, the table showing one lane (진행 중 · 내 요청 · 들어온 요청)."""
        self.show_orders()
        self.orders_page.set_mode("requests")
        self.orders_page.set_lane(lane)

    def show_budget(self) -> None:
        self.current_category = None
        self.sidebar.set_nav("budget")
        self.budget_page.refresh()
        self.stack.setCurrentWidget(self.budget_page)

    def show_attendance(self) -> None:
        self.current_category = None
        self.sidebar.set_nav("attendance")
        s = self.session
        loc = ""
        if s is not None and s.location_set is not None and not s.location_set.legacy:
            loc = s.location_set.path("attendance").strip("/").replace("/", " / ")
        self.attendance_page.set_store(s.attendance if s else None, self.project, loc)
        self.stack.setCurrentWidget(self.attendance_page)

    def create_attendance(self) -> None:
        """No 출퇴근 기록 sheet yet: make one in the lab folder, one column per member."""
        from .cloud import run_blocking
        s = self.session
        if s is None:
            return
        people = [m.get("name") or m.get("email", "") for m in self.project.members()]
        people = [p for p in people if p]
        if not people:
            QMessageBox.information(self, "출퇴근 기록", "구성원이 없습니다. 먼저 ‘구성원’에서 연구실 구성원을 추가해 주세요.")
            return
        if QMessageBox.question(self, "출퇴근 기록",
                                f"Lab Management 폴더에 ‘출퇴근 기록’ Google 시트를 만들까요?\n"
                                f"구성원 {len(people)}명이 열이 되고, 이번 달·다음 달 시트와 설정 탭이 생깁니다.") \
                != QMessageBox.Yes:
            return
        try:
            run_blocking(self, lambda: s.create_attendance(people), "출퇴근 기록 시트를 만드는 중…")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "출퇴근 기록", f"시트를 만들지 못했습니다.\n{exc}")
            return
        from ..core import locations
        if s.location_set is not None:
            locations.remember_set(s.location_set)
        self.show_attendance()

    def _search_plasmids(self) -> list:
        """(tab key, "Common"/"Personal", PlasmidSummary) for every Sequence Map plasmid known
        without reading a file: the open library's summaries, else the index cache on disk."""
        lib = self._sequences
        if lib is not None:
            summaries = list(lib.summaries.values())
        else:
            cache_dir = getattr(getattr(self.session, "model", None), "cache_dir", None)
            if not cache_dir:
                return []
            from ..core.sequence.summary import CACHE_NAME, IndexCache
            path = Path(cache_dir) / CACHE_NAME
            try:
                stamp = (str(path), path.stat().st_mtime)
            except OSError:
                return []
            memo = getattr(self, "_plasmid_index", None)
            if memo is None or memo[0] != stamp:
                memo = self._plasmid_index = (stamp, list(IndexCache(cache_dir).entries.values()))
            summaries = memo[1]
        out = []
        for s in summaries:
            key = f"seq:{s.scope}"
            if key in SEQUENCE_GROUPS:
                out.append((key, SEQUENCE_GROUPS[key].split()[0], s))
        return out

    def _search_sources(self) -> dict:
        """What 통합 검색 reads besides the inventory."""
        s = self.session
        if s is None:
            return {"events": list(self.schedule_page.events)}
        return {"order_requests": s.order_requests, "orders": s.orders, "reservations": s.reservations,
                "notices": s.notices.notices if s.notices else None, "work": s.work, "budget": s.budget,
                "events": list(self.schedule_page.events)}

    def open_record_hit(self, hit) -> None:
        """‘열기’ on a 통합 검색 record: go to its tab and show it there."""
        from datetime import date as _date, datetime as _dt
        k = hit.kind
        if k == "order_request":
            self.show_orders(hit.ref)
        elif k == "reservation":
            self.open_reservation(hit.ref)
        elif k == "equipment":
            self.show_reservations(hit.ref)
        elif k == "notice":
            self.open_notice(hit.ref)
        elif k == "work":
            self.show_work(hit.ref[0] if hit.ref else "")
        elif k == "event":
            ev = hit.ref
            self.show_schedule()
            d = ev.start.date() if isinstance(ev.start, _dt) else ev.start
            if isinstance(d, _date):
                self.schedule_page.go_date(d)
            found = next((e for e in self.schedule_page.events if e.id == ev.id), None)
            if found is not None:
                self.schedule_page.select(found)
        elif k == "plasmid":  # a Sequence Map plasmid: its tab, then the map itself
            self.show_sequences(hit.tab)
            page = self.sequence_pages.get(hit.tab)
            if page is not None and hit.ref:
                page.open_plasmid(hit.ref)
        elif k in ("ledger", "fee_round"):
            self.show_budget()

    def _records_changed(self) -> None:
        """장비 예약 / 주문 changed: the dashboard boxes and the 일정 overlay follow."""
        s = self.session
        self.dashboard.reservation_card.set_board(s.reservations if s else None)
        self.dashboard.order_card.set_board(s.order_requests if s else None)
        self.schedule_page.work_changed()
        if self.home_page.isVisible():
            self.home_page.refresh()
        self._order_badge()

    def _order_badge(self) -> None:  # noqa: D401
        """The 주문 row's count in the sidebar: new orders for the person using the app."""
        try:
            self.sidebar.set_order_count(self._new_orders())
        except Exception:  # noqa: BLE001  a count is a nicety; never break the window for it
            pass

    def _new_orders(self) -> int:
        from ..core import people
        s = self.session
        board = s.order_requests if s else None
        user = people.current_user() or ""
        if board is None or not user or user == people.SHARED_USER:
            return 0
        m = people.member(self.project.members(), user) or {}
        return len(board.new_for(user, m.get("email", "")))

    def _set_record_pages(self) -> None:
        s = self.session
        self.reservation_page.set_board(s.reservations if s else None, self.project)
        self.orders_page.set_board(s.order_requests if s else None, self.project, s.orders if s else None)
        self.budget_page.set_board(s.budget if s else None, self.project)
        self.dashboard.fee_card.set_budget(s.budget if s else None)
        self._records_changed()
    def show_sequences(self, key: str = "seq:common") -> None:
        """A Sequence Map tab. The maps are read from Drive the first time one is
        opened rather than at launch, since the folder can hold a lot of them."""
        page = self.sequence_pages.get(key)
        if page is None:
            return
        self.current_category = None
        self.sidebar.set_nav(key)
        if self._sequences is None:
            self._sequences = self._load_sequences()
        page.set_library(self._sequences)
        self.stack.setCurrentWidget(page)
        self._update_header()

    def _load_sequences(self):
        """Read every .dna map the folder holds, then index the Oligos and the
        restriction enzyme stock against them."""
        from ..core.sequence import SequenceLibrary
        library = SequenceLibrary(getattr(self.session, "remote", None),
                                  getattr(getattr(self.session, "model", None), "cache_dir", None))
        # the user's thresholds: at least this many bases in a row, and a run
        # shorter than 15 nt only counts when its Tm reaches the minimum
        prefs = settings.load_settings()
        library.set_limits(min_match=prefs.get("sequence_min_match"),
                           min_tm=prefs.get("sequence_min_tm"),
                           full_length=prefs.get("sequence_full_length"))

        def listing():
            """Which maps the folder holds, and the stock to index them against.

            No .dna file is read here: a folder of hundreds would take a minute
            to fetch, and the table only needs the stored index.
            """
            client = getattr(self.session, "client", None)
            root = self._sequence_root()
            if client is not None and root:
                from ..integrations.gdrive.folder_remote import sequence_files
                _, files = sequence_files(client, root)
                library.load_entries(files, lambda fid, dest: client.download(fid, dest))
            elif library.remote is not None and hasattr(library.remote, "list_sequence_files"):
                library.load_remote()
            else:
                folder = settings.user_data_dir() / "Sequence Map"
                if folder.is_dir():
                    library.load_folder(folder)
            library.read_oligos(self.project)
            library.read_enzymes(self.project)

        def run(step, message: str) -> None:
            try:
                cloud_ui.run_blocking(self, step, message)
            except Exception:  # noqa: BLE001  a folder we cannot reach must not block the tab
                try:
                    step()
                except Exception:  # noqa: BLE001
                    library.errors.append("Sequence Map 폴더를 읽지 못했습니다.")

        run(listing, "Sequence Map 목록을 읽는 중…")
        # Only the maps whose stored summary is missing or out of date are read,
        # so this is a one-off the first time and after a map or the stock changes.
        waiting = len(library.pending())
        if waiting:
            run(library.index, f"플라스미드 {waiting}개를 색인하는 중… (처음 한 번)")
        return library

    def _sequence_root(self) -> str:
        """Folder to look for "Sequence Map" in: the folder the app opened, or
        the one a chosen location set points at when there is one."""
        if self.session is None:
            return ""
        chosen = getattr(self.session, "location_set", None)
        get = getattr(chosen, "get", None)
        if callable(get):
            try:
                folder_id = get("sequence")
            except TypeError:          # a mapping that wants a default
                folder_id = get("sequence", "")
            if folder_id:
                return str(folder_id)
        return getattr(self.session, "folder_id", "") or ""

    def _work_board(self):
        """업무.xlsx in the Drive folder, or a local file for a project on this Mac."""
        if self.session is not None and getattr(self.session, "work", None) is not None:
            return self.session.work
        from ..core.work import WorkBoard
        board = WorkBoard(None, settings.user_data_dir(), local=settings.user_data_dir() / "업무.xlsx")
        try:
            board.load()
        except Exception:  # noqa: BLE001
            pass
        return board

    def _notices_changed(self) -> None:
        board = self.session.notices if self.session is not None else None
        names = [m.get("name") or m.get("email", "") for m in self.project.members()] if self.project else []
        self.dashboard.notice_card.set_notices(board.notices if board is not None else None, names)

    def show_category(self, category_id: int, item_id: int | None = None, group: str | None = None) -> None:
        if self.project.category(category_id) is None:
            return
        self.current_category = category_id
        self.sidebar.set_nav(None)
        self.category_page.show_category(category_id, item_id, group=group)
        self.sidebar.refresh(self.project, category_id, self.category_page.group_combo.currentData())
        self.stack.setCurrentWidget(self.category_page)
        self._update_header()

    def make_order_lists(self) -> None:
        """기타 품목 (common orders no inventory file lists) and one list per person
        from the personal order sheet, as new Excel files in the Drive folder."""
        from ..core import order_items
        if self.session is None:
            return
        if self.session.orders is None:
            QMessageBox.information(self, "품목 파일 만들기", "먼저 Google Drive → 주문 기록 폴더 연결…로 주문 폴더를 연결하세요.")
            return
        plans = order_items.plan(self.project, self.session.orders)
        if not plans:
            QMessageBox.information(self, "품목 파일 만들기", "새로 정리할 품목이 없습니다. 이미 모두 들어 있어요.")
            return
        new = [p for p in plans if p.category_id is None]
        old = [p for p in plans if p.category_id is not None]
        lines = [f"· {p.name}: {len(p.rows)}개" + (" (기존 파일에 추가)" if p.category_id else "") for p in plans[:12]]
        if len(plans) > 12:
            lines.append(f"· … 외 {len(plans) - 12}개 파일")
        personal = [p for p in plans if p.scope == "personal"]
        text = ("주문 기록을 정리해 아래 엑셀 파일을 드라이브 폴더에 만듭니다.\n\n" + "\n".join(lines)
                + f"\n\n기타 품목은 Common Asset, 개인 품목 {len(personal)}개는 폴더 안 "
                f"‘{order_items.PERSONAL_FOLDER}’ 하위 폴더에 넣고 Personal Asset으로 표시합니다.\n"
                "기존 재고 파일은 바꾸지 않습니다. 계속할까요?")
        if QMessageBox.question(self, "품목 파일 만들기", text) != QMessageBox.Yes:
            return
        try:
            if old:
                order_items.apply(self.session.model, self.project, old)
            if new:
                cloud_ui.run_blocking(self, lambda: order_items.apply(self.session.model, None, new),
                                      f"엑셀 파일 {len(new)}개를 만들어 올리는 중…")
            cloud_ui.run_blocking(self, self.session.model.flush, "설정을 저장하는 중…")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "품목 파일 만들기", f"파일을 만들지 못했습니다.\n{exc}")
            return
        self.reload_folder()
        QMessageBox.information(self, "품목 파일 만들기",
                                f"{len(plans)}개 파일에 {sum(len(p.rows) for p in plans):,}개 품목을 정리했습니다.")

    # ---- mail: owners, briefing, cart -------------------------------------
    def edit_members(self) -> None:
        from .mail_ui import MembersDialog
        if MembersDialog(self.project, self).exec():
            self.sync_label.setText(f"구성원 {len(self.project.members())}명을 저장했습니다")
            self.schedule_page.cal_list.set_calendars(self.schedule_page._cal_entries(),
                                                      self.schedule_page._hidden())
            self._update_header()
            from .cloud import run_blocking
            try:  # new members can see and change 전체 미팅 too
                run_blocking(self, self.schedule_page.share_lab, "전체 미팅 캘린더를 공유하는 중…")
            except Exception:  # noqa: BLE001
                pass

    def edit_owners(self, cid: int | None) -> None:
        from .mail_ui import OwnersDialog
        if OwnersDialog(self.project, self, focus_category=cid).exec():
            self.sync_label.setText("담당자를 저장했습니다")
            if self.category_page.category_id is not None:
                self.category_page._refresh_header()

    def edit_briefing(self) -> None:
        from .mail_ui import BriefingDialog
        BriefingDialog(self.project, self, drive_mode=self.session is not None,
                       sources=self._briefing_sources).exec()

    def _briefing_sources(self) -> dict:
        from ..core.services.briefing_run import week_events
        s = self.session
        out = {"events": week_events(self.project)}
        if s is not None:
            out.update(reservations=s.reservations, work=s.work, order_requests=s.order_requests,
                       notices=visible(s.notices.notices) if s.notices is not None else None,
                       budget=s.budget, attendance=s.attendance)
        return out

    def add_to_cart(self, item_ids: list) -> None:
        n = self.cart.add(self.project, list(item_ids))
        self._update_cart_btn()
        self.statusBar().showMessage(f"장바구니에 {n}개를 담았습니다 (전체 {len(self.cart)}개)", 4000)

    def open_cart(self) -> None:
        from .mail_ui import CartDialog
        if not len(self.cart):
            QMessageBox.information(self, "장바구니", "장바구니가 비어 있습니다.\n표에서 항목을 우클릭하고 ‘장바구니에 담기’를 고르세요.")
            return
        CartDialog(self.project, self.cart, self, on_sent=self._cart_sent).exec()
        self._update_cart_btn()

    def _cart_sent(self, lines, requester: str, note: str, mailed: bool = True) -> None:
        """장바구니 → 주문 만들기: one 요청 row per item in 주문 요청 (mailed or not)."""
        board = self.session.order_requests if self.session else None
        if board is None:
            if not mailed:
                raise RuntimeError("데이터 폴더가 열려 있지 않아요.")
            return
        from ..core.order_requests import from_cart_lines
        from .orders_view import email_of
        for req in from_cart_lines(lines, requester, email_of(self.project, requester), note, mailed=mailed):
            board.save(req)
        self.orders_page.refresh()

    def _update_cart_btn(self) -> None:
        n = len(self.cart)  # icon only: the count is the red badge on the button
        self.cart_badge.set_count(n)
        self.cart_btn.setAccessibleName(f"장바구니 {n}개" if n else "장바구니")
        self.cart_btn.setToolTip((f"장바구니 {n}개 · " if n else "장바구니 · ")
                                 + "담은 품목으로 주문을 만듭니다 (주문 메뉴에도 있습니다)")

    def _group_changed(self, group) -> None:
        if self.category_page.category_id is not None:
            self.sidebar.refresh(self.project, self.category_page.category_id, group)

    # ---- right-click actions on categories and sheets ----------------------
    def rename_category(self, cid: int) -> None:
        cat = self.project.category(cid)
        name, ok = QInputDialog.getText(self, "이름 바꾸기", "카테고리 이름" +
                                        (" (드라이브 파일 이름도 바뀝니다)" if self.session else ""), text=cat.name)
        if ok and name.strip() and name.strip() != cat.name:
            from ..core import nav_tabs
            nav_tabs.rename_tab(nav_tabs.category_key(cat.scope, cat.name), nav_tabs.category_key(cat.scope, name.strip()))
            self.project.update_category(cid, name=name.strip())
            self.show_category(cid)

    def edit_category(self, cid: int) -> None:
        self.show_category(cid)
        self.category_page.edit_category()

    def delete_category(self, cid: int) -> None:
        cat = self.project.category(cid)
        n = self.project.count_items(cid)
        where = "\n드라이브의 파일은 휴지통으로 이동합니다." if self.session else ""
        if confirm_delete(self, "카테고리 삭제", f"‘{cat.name}’과 항목 {n}개를 삭제할까요?{where}") \
                != QMessageBox.Yes:
            return
        self.project.delete_category(cid)
        if self.category_page.category_id == cid:
            self.category_page.category_id = None
            self.category_page.model = None
        self._structure_changed()

    def add_sheet(self, cid: int) -> None:
        name, ok = QInputDialog.getText(self, "시트 추가", "새 시트(하위 그룹) 이름")
        name = name.strip()
        if not ok or not name:
            return
        if name in self.project.subgroups(cid):
            QMessageBox.information(self, "시트 추가", f"‘{name}’ 시트가 이미 있습니다.")
            return
        self.project.add_subgroup(cid, name)
        self.show_category(cid, group=name)

    def rename_sheet(self, cid: int, group: str) -> None:
        name, ok = QInputDialog.getText(self, "시트 이름 바꾸기", "시트 이름", text=group)
        name = name.strip()
        if not ok or not name or name == group:
            return
        if name in self.project.subgroups(cid):
            QMessageBox.information(self, "시트 이름 바꾸기", f"‘{name}’ 시트가 이미 있습니다.")
            return
        self.project.rename_subgroup(cid, group, name)
        self.show_category(cid, group=name)

    def delete_sheet(self, cid: int, group: str) -> None:
        if len(self.project.subgroups(cid)) <= 1:
            QMessageBox.information(self, "시트 삭제", "마지막 시트는 지울 수 없습니다. 카테고리를 삭제하세요.")
            return
        n = sum(1 for it in self.project.items(cid) if it.subgroup == group)
        if confirm_delete(self, "시트 삭제", f"‘{group}’ 시트와 항목 {n}개를 삭제할까요?"
                                + ("\n엑셀 파일에서도 이 시트가 지워집니다." if self.session else "")) != QMessageBox.Yes:
            return
        self.project.delete_subgroup(cid, group)
        self.show_category(cid)

    def add_item_to(self, cid: int, group: str) -> None:
        self.show_category(cid, group=group)
        self.category_page.add_item()

    def show_item(self, category_id: int, item_id: int) -> None:
        self.show_category(category_id, item_id)

    def focus_search(self) -> None:
        if self.sidebar.isHidden():
            self.toggle_sidebar()
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def _list_shown(self) -> bool:
        return self.stack.currentWidget() is self.category_page and self.current_category is not None

    def _filter_cleared(self) -> None:
        pass

    def run_search(self) -> None:
        """Typing switches the canvas to 검색 (범위 preset to the list that was open);
        clearing it, or esc, goes back to the screen before."""
        text = self.search_edit.text().strip()
        on_search = self.stack.currentWidget() is self.search_page
        if not text:
            if on_search:
                back = self._before_search
                self._before_search = None
                if back is not None:
                    self._restore(back)
                else:
                    self.show_dashboard()
            return
        if not on_search:
            cur = self.stack.currentWidget()
            self._before_search = (cur, self.current_category, self.sidebar.current_key)
            scope = self.current_category if cur is self.category_page else None
            self.search_page.run(text, category_id=scope)
        else:
            self.search_page.run(text, keep_scope=True)
        self.sidebar.clear_selection()
        self.sidebar.set_nav(None)
        self.stack.setCurrentWidget(self.search_page)

    def _restore(self, back) -> None:
        page, cid, key = back
        if page is self.category_page and cid is not None and self.project.category(cid) is not None:
            self.show_category(cid)
        elif key:
            self.open_tab(key)
        elif page in (self.dashboard, self.home_page):
            self.show_dashboard()
        else:
            self.stack.setCurrentWidget(page)

    def _structure_changed(self) -> None:
        if self.category_page.category_id is None:
            self.sidebar.refresh(self.project, None)
            self.show_dashboard()
        else:
            self.sidebar.refresh(self.project, self.category_page.category_id,
                                 self.category_page.group_combo.currentData())

    # ---- categories / import --------------------------------------------
    def add_category(self, scope: str) -> None:
        from .dialogs.category_dialog import PERSONAL_FIELDS, STARTER_FIELDS, CategoryDialog
        dlg = CategoryDialog(self, scope=scope)
        if not dlg.exec():
            return
        v = dlg.values()
        cat = self.project.add_category(v["scope"], v["name"], threshold=v["threshold"], kind=v["kind"])
        for name, ftype, role in (PERSONAL_FIELDS if v["scope"] == "personal" else STARTER_FIELDS):
            self.project.add_field(cat.id, name, ftype, role)
        self.show_category(cat.id)

    def import_file(self) -> None:
        from .dialogs.import_dialog import ImportDialog
        path, _ = QFileDialog.getOpenFileName(self, "가져올 파일", "", "표 파일 (*.xlsx *.xls *.xlsm *.csv *.tsv)")
        if not path:
            return
        if self.session is not None:
            # Drive folder: the file itself goes into the folder and shows up as a category.
            name = Path(path).name
            try:
                cloud_ui.run_blocking(self, lambda: self.session.remote.upload_new(name, Path(path)),
                                      f"{name}을(를) 폴더에 올리는 중…")
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "Google Drive", f"올리지 못했습니다.\n{exc}")
                return
            self.reload_folder()
            return
        scope = "common"
        if self.current_category:
            scope = self.project.category(self.current_category).scope
        try:
            dlg = ImportDialog(self.project, path, self, scope=scope, category_id=self.current_category)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "가져오기", f"파일을 읽지 못했습니다.\n{exc}")
            return
        if dlg.exec() and dlg.result_category_id:
            self.show_category(dlg.result_category_id)

    # ---- projects --------------------------------------------------------
    def load_project(self, path: Path | str) -> None:
        path = Path(path)
        try:
            project = Project(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "프로젝트 열기", f"열 수 없습니다.\n{exc}")
            return
        if not self._leave_cloud():
            project.close()
            return
        self._switch(project)

    def _leave_cloud(self) -> bool:
        """Save pending edits before switching away from a Drive folder."""
        if self.session is None:
            return True
        if not self.session.flush(self):
            return False
        self.session.stop()
        return True

    def _switch(self, project: Project, session=None) -> None:
        old = self.project
        if self.session is not None and self.session is not session:
            self.session.stop()
            self.session.deleteLater()
        self.project = project
        self.session = session
        if session is not None:
            session.setParent(self)
            session.status_changed.connect(self._sync_status, Qt.UniqueConnection)
            session.remote_changed.connect(self._rebuild_folder, Qt.UniqueConnection)
            session.boards_changed.connect(self._boards_changed, Qt.UniqueConnection)
        for page in (self.dashboard, self.personal_dashboard, self.common_assets_page, self.category_page, self.search_page,
                     self.schedule_page, self.work_page):
            page.set_project(project)
        self._sequences = None   # a different folder has its own maps
        for page in self.sequence_pages.values():
            page.set_library(None)
        self._notices_changed()
        self.work.set_board(self._work_board())
        self._set_record_pages()
        if old is not project:
            old.observer = None
            old.close()
        if session is None:
            settings.remember_project(project.path)
        self._show_location()
        self.search_edit.clear()
        self.home_page.set_sources(project, session, self.work)
        self.sidebar.refresh(project, None)
        self.show_dashboard()
        self._update_req_badge()
        if session is not None:   # the web app's 재고 찾기 follows the files just read
            QTimer.singleShot(8000, lambda: self.session is session and self.export_stock_index(quiet=True))
        if session is not None:
            from .mail_ui import migrate_briefing
            try:
                migrate_briefing(project)
            except Exception:  # noqa: BLE001  never block opening the folder
                pass
        QTimer.singleShot(0, self._ask_user_once)

    # ---- Google Drive ----------------------------------------------------
    def connect_cloud(self) -> None:
        dlg = cloud_ui.CloudConnectDialog(self)
        if dlg.exec() and dlg.folder_id:
            self.open_cloud(dlg.folder_id)

    def _settings_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("탭 표시 설정…", self.sidebar.edit_tabs)
        menu.addAction("데이터 파일…", self.choose_location_set)
        menu.addAction("보관 위치…", self.edit_places)
        menu.addAction("파일 열 맞추기…", self.edit_column_map)
        menu.exec(self.tabs_btn.mapToGlobal(self.tabs_btn.rect().bottomLeft()))

    def choose_location_set(self) -> None:
        """데이터 파일: the location sets and each feature's file; open another set or read
        the open one again after a change."""
        from .locations_ui import DataFilesDialog
        cur = self.session.location_set if self.session is not None else None
        dlg = DataFilesDialog(self, current_id=cur.id if cur is not None else None)
        if dlg.exec() and dlg.chosen is not None:
            self.open_location_set(dlg.chosen, force=dlg.reload)

    edit_locations = choose_location_set  # the old 데이터 위치… entry

    def open_location_set(self, s, force: bool = False) -> None:
        cur = self.session.location_set if self.session else None
        if not force and cur is not None and cur.id == s.id:
            return
        if not self._leave_cloud():
            return
        opened = cloud_ui.open_folder_session(self, s.root_id, location_set=s)
        if opened is None:
            if self.session is not None:
                self.session.start()
            return
        session, project = opened
        self._switch(project, session)

    def open_cloud(self, folder_id: str) -> None:
        if self.session is not None and self.session.folder_id == folder_id:
            return
        if not self._leave_cloud():
            return
        opened = cloud_ui.open_folder_session(self, folder_id)
        if opened is None:
            if self.session is not None:  # stay on the current folder
                self.session.start()
            return
        session, project = opened
        self._switch(project, session)

    def hidden_tabs_changed(self) -> None:
        """A list was hidden or shown in the sidebar: the dashboards follow."""
        for page in (self.dashboard, self.personal_dashboard, self.common_assets_page):
            page.refresh()

    def edit_webapp(self) -> None:
        """설정 · 웹앱: the mobile web app's lab password, kept in the folder's settings file."""
        from .webapp_dialog import WebAppDialog
        if self.session is None:
            QMessageBox.information(self, "모바일 웹앱", "Google Drive 폴더 프로젝트를 열면 웹앱 비밀번호를 바꿀 수 있습니다.")
            return
        WebAppDialog(self.project, lambda: self.session.sync_now(self), self).exec()

    def sync_folder(self) -> None:
        """최신화: send what is queued here and fetch only the files that changed."""
        if self.session is not None:
            self.session.sync_now(self)

    def _boards_changed(self) -> None:
        """공지사항 / 업무 came in changed from Drive: show them (nothing else is rebuilt)."""
        self._notices_changed()
        if self.stack.currentWidget() is self.notices_page:
            self.notices_page.set_board(self.session.notices if self.session else None, self.project)
        self.work.changed.emit()
        for page in (self.reservation_page, self.orders_page, self.budget_page):
            if page.inspector_panel.wanted:
                continue  # don't pull the form out from under the user
            page.refresh()
        if self.stack.currentWidget() is self.attendance_page:
            self.attendance_page.refresh()
        self._records_changed()

    def _rebuild_folder(self) -> None:
        """Someone else changed inventory files: rebuild from the files just downloaded
        (no network) and stay on the page that was open."""
        if self.session is None:
            return
        page = self.stack.currentWidget()
        cur = self.current_category
        cur_file = self.session.model.cat_file.get(cur) if cur else None
        work_pid = self.work_page.pid
        self._switch(self.session.rebuild(), self.session)
        if cur_file:
            for cid, fid in self.session.model.cat_file.items():
                if fid == cur_file:
                    self.show_category(cid)
                    break
        elif page is self.personal_dashboard:
            self.show_dashboard("personal")
        elif page is self.common_assets_page:
            self.show_assets("common")
        elif page is self.schedule_page:
            self.show_schedule()
        elif page is self.notices_page:
            self.show_notices()
        elif page is self.work_page:
            self.show_work(work_pid)
        elif page is self.requests_page:
            self.show_requests()
        elif page is self.reservation_page:
            self.show_reservations()
        elif page is self.orders_page:
            self.show_orders()
        elif page is self.budget_page:
            self.show_budget()

    def reload_folder(self) -> None:
        """Read every file in the folder again (someone else changed it, or on request)."""
        if self.session is None:
            return
        cur = self.current_category
        cur_file = self.session.model.cat_file.get(cur) if cur else None
        try:
            project = self.session.reload(self)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Google Drive", f"폴더를 다시 읽지 못했습니다.\n{exc}")
            return
        self._switch(project, self.session)
        self.sync_label.setText("☁ 폴더와 주문 기록을 최신으로 불러왔습니다")
        if self.stack.currentWidget() is self.budget_page:
            self.show_budget()
        if cur_file:
            for cid, fid in self.session.model.cat_file.items():
                if fid == cur_file:
                    self.show_category(cid)

    def set_order_folder(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        from ..integrations.gdrive.drive import DriveError, folder_url, parse_folder_id
        if self.session is None:
            return
        cur = self.session.order_folder_id
        text, ok = QInputDialog.getText(
            self, "주문 기록 폴더",
            "주문 기록 엑셀이 있는 Google Drive 폴더 링크를 붙여넣으세요.\n"
            "각 항목의 ‘마지막 주문 날짜 · 수량’을 이 폴더에서 찾아 앱 안에만 보여 줍니다(파일은 바뀌지 않음).\n"
            "비워 두면 연결을 해제합니다.",
            text=folder_url(cur) if cur else "")
        if not ok:
            return
        try:
            fid = parse_folder_id(text) if text.strip() else ""
        except DriveError as exc:
            QMessageBox.warning(self, "주문 기록 폴더", str(exc))
            return
        self.session.set_order_folder(fid)
        self.reload_folder()

    def open_drive_folder(self) -> None:
        if self.session is not None:
            from ..integrations.gdrive.drive import folder_url
            QDesktopServices.openUrl(QUrl(folder_url(self.session.folder_id)))

    def sign_out(self) -> None:
        from ..integrations.gdrive import drive
        if QMessageBox.question(self, "로그아웃", "Google 계정에서 로그아웃할까요? 다음 연결 때 다시 로그인합니다.") \
                == QMessageBox.Yes:
            drive.sign_out()

    def _sync_status(self, text: str) -> None:
        if self.session is not None:
            self.sync_label.setText(f"☁ {text}")
            if not text.endswith("중…") and "실패" not in text:
                self.notices_page.synced()

    def _notice_sync_soon(self) -> None:
        """A vote or a notice was saved: send it now (not at the next 2-minute sync), so the
        web app sees it at once and a mail goes out on time."""
        if self.session is not None:
            QTimer.singleShot(300, self.session.sync_background)

    def _fresh_vote_key(self) -> str:
        """The anonymous-vote key as it is in the Drive folder's settings file right now."""
        from ..core.notices import VOTE_SETTING
        if self.session is None:
            return ""
        value = self.session.model.fresh_setting(VOTE_SETTING) or {}
        return value.get("key", "") if isinstance(value, dict) else ""

    def new_project(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "새 프로젝트", str(settings.user_data_dir() / f"새 프로젝트{FILE_SUFFIX}"),
                                              FILE_FILTER)
        if not path:
            return
        if not path.endswith(FILE_SUFFIX):
            path += FILE_SUFFIX
        if not self._leave_cloud():
            return
        self._switch(Project.create(path))

    def open_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "프로젝트 열기", str(self.project.path.parent), FILE_FILTER)
        if path:
            self.load_project(path)

    def open_sample(self) -> None:
        sample = settings.sample_project_path()
        if not sample.exists():
            QMessageBox.information(self, "샘플 프로젝트", "샘플 프로젝트가 없습니다.")
            return
        self.load_project(sample)

    def save_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "다른 이름으로 저장", str(self.project.path.with_name(
            self.project.path.stem + " 사본" + FILE_SUFFIX)), FILE_FILTER)
        if not path:
            return
        if not path.endswith(FILE_SUFFIX):
            path += FILE_SUFFIX
        if not self._leave_cloud():
            return
        self.project.observer = None
        project = self.project.save_as(path)
        self.project = project  # the old connection is already closed
        self._switch(project)

    def closeEvent(self, event) -> None:
        if self.session is not None:
            if not self.session.flush(self):
                event.ignore()
                return
        else:
            settings.remember_project(self.project.path)
        for t in self.findChildren(QThread):  # calendar reads: a running one aborts the app when freed
            if t.isRunning():
                t.quit()
                t.wait(3000)
        self.project.close()
        super().closeEvent(event)
