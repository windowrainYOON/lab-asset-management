"""설정 (⌘,, 2026-12-10): one window for every setting that used to be spread over five menus
(메일 · Google Drive · 보기 · 편집 · the ⚙ capsule). Tabs 일반 · 연구실 · 데이터 · 알림 · 웹앱
(a Segmented at the top, components/SettingsPane rows below). Most rows open the dialog that
already does the job; 일반 holds the two choices that live only here (who uses this Mac, the
start page).

    일반     사용하는 사람 (이름 · 바꾸기…) · 여러 사람이 함께 쓰기 · 시작 화면 · 화면 모양… · 탭 표시…
    연구실   구성원… · 담당자 지정… · 보관 위치… (랩장만)
    데이터   데이터 파일… · 폴더 링크로 연결… · 주문 기록 폴더… · 기타·개인 품목 파일 만들기… · 지금 최신화 · 로그아웃
    알림     데일리 브리핑…
    웹앱     모바일 웹앱 비밀번호… · 웹앱 재고 찾기 목록 지금 만들기
"""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from ..core import people
from .inset import InsetGroup, inset_title
from .theme import tokens
from .widgets import Segmented, Switch

TABS = [("general", "일반"), ("lab", "연구실"), ("data", "데이터"), ("alerts", "알림"), ("webapp", "웹앱")]


def _note(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("muted")
    lbl.setWordWrap(True)
    lbl.setContentsMargins(tokens.space("row-pad"), 0, tokens.space("row-pad"), 0)
    return lbl


def _button(text: str, fn) -> QPushButton:
    b = QPushButton(text)
    b.clicked.connect(fn)
    return b


class SettingsWindow(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self.setWindowTitle("설정")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        m = tokens.space("margin")
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(tokens.space("gap-group"))
        self.seg = Segmented(TABS)
        self.seg.changed.connect(self.show_tab)
        lay.addWidget(self.seg)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.pages: dict[str, QWidget] = {}
        for key, _label in TABS:
            page = QWidget()
            pl = QVBoxLayout(page)
            pl.setContentsMargins(0, 0, 0, 0)
            pl.setSpacing(tokens.space("gap-tight"))
            getattr(self, "_" + key)(pl)
            pl.addStretch(1)
            self.pages[key] = page
            self.stack.addWidget(page)
        self.show_tab("general")

    def show_tab(self, key: str) -> None:
        self.seg.set_current(key)
        self.stack.setCurrentWidget(self.pages[key])
        self.reload()

    def _run(self, fn):
        """A row's button: open that dialog, then show the new values here."""
        def go():
            fn()
            self.reload()
        return go

    # ---- pages ----
    def _general(self, lay) -> None:
        w = self.win
        lay.addWidget(inset_title("이 맥을 쓰는 사람"))
        g = InsetGroup()
        self.who = QLabel()
        g.add_row(self.who, _button("바꾸기…", self._run(w.choose_user)))
        self.shared = Switch()
        self.shared.toggled.connect(self._shared_toggled)
        g.add_row("여러 사람이 함께 쓰기", self.shared)
        lay.addWidget(g)
        lay.addWidget(_note("이 이름 하나로 주문 요청, 공지, 투표, 장비 예약, 업무 요청을 해요. 여러 사람이 함께 쓰는 맥은 "
                            "열람 표시를 남기지 않고, 투표하거나 글을 올릴 때만 누구인지 물어봐요."))
        lay.addSpacing(tokens.space("gap-group"))
        lay.addWidget(inset_title("시작 화면"))
        g = InsetGroup()
        self.start = Segmented([("me", "나의 오늘"), ("lab", "연구실 대시보드")])
        self.start.changed.connect(self._start_changed)
        g.add_row("앱을 열면", self.start)
        lay.addWidget(g)
        lay.addWidget(_note("정하지 않으면 랩장은 연구실 대시보드, 다른 사람은 나의 오늘로 열려요. "
                            "사이드바에서 둘 다 언제든 열 수 있어요."))
        lay.addSpacing(tokens.space("gap-group"))
        lay.addWidget(inset_title("화면"))
        g = InsetGroup()
        g.add_row("라이트 · 다크, 반투명, 제목 막대", _button("화면 모양…", w.edit_appearance))
        g.add_row("사이드바에 보일 탭", _button("탭 표시…", lambda: w.sidebar.edit_tabs()))
        lay.addWidget(g)

    def _lab(self, lay) -> None:
        w = self.win
        lay.addWidget(inset_title("사람"))
        g = InsetGroup()
        g.add_row("구성원 · 이메일 · 영문 이름 · 매니저", _button("구성원…", self._run(w.edit_members)))
        g.add_row("카테고리별 주문 담당자", _button("담당자 지정…", self._run(lambda: w.edit_owners(None))))
        lay.addWidget(g)
        lay.addSpacing(tokens.space("gap-group"))
        lay.addWidget(inset_title("보관 위치"))
        g = InsetGroup()
        self.places_btn = _button("보관 위치…", self._run(w.edit_places))
        g.add_row("냉장고 · 냉동고 · 선반 목록", self.places_btn)
        lay.addWidget(g)
        self.places_note = _note("보관 위치 목록과 업무 온보딩은 랩장(매니저)만 고쳐요.")
        lay.addWidget(self.places_note)

    def _data(self, lay) -> None:
        w = self.win
        lay.addWidget(inset_title("Google Drive"))
        g = InsetGroup()
        self.where = QLabel()
        g.add_row(self.where, _button("데이터 파일…", self._run(w.choose_location_set)))
        g.add_row("다른 폴더를 링크로 열기", _button("폴더 링크로 연결…", self._run(w.connect_cloud)))
        self.sync_btn = _button("지금 최신화", w.sync_folder)
        g.add_row("이 맥의 수정 올리고 바뀐 파일 받기 (2분마다 자동, ⌘R)", self.sync_btn)
        if hasattr(w, "edit_column_map"):  # 파일 열 맞추기 (2026-12-10, 랩장)
            g.add_row("파일마다 이름 · 위치 · 날짜가 어느 열인지", _button("파일 열 맞추기…", self._run(w.edit_column_map)))
        lay.addWidget(g)
        lay.addSpacing(tokens.space("gap-group"))
        lay.addWidget(inset_title("주문 기록"))
        g = InsetGroup()
        self.orders_btn = _button("주문 기록 폴더…", self._run(w.set_order_folder))
        g.add_row("지난 주문 기록이 있는 폴더", self.orders_btn)
        self.lists_btn = _button("만들기…", self._run(w.make_order_lists))
        g.add_row("주문 기록으로 기타·개인 품목 파일 만들기", self.lists_btn)
        lay.addWidget(g)
        lay.addSpacing(tokens.space("gap-group"))
        g = InsetGroup()
        g.add_row("Google 계정", _button("로그아웃", w.sign_out))
        lay.addWidget(g)

    def _alerts(self, lay) -> None:
        w = self.win
        lay.addWidget(inset_title("메일"))
        g = InsetGroup()
        g.add_row("아침마다 보내는 데일리 브리핑", _button("데일리 브리핑…", self._run(w.edit_briefing)))
        lay.addWidget(g)
        lay.addWidget(_note("주문 요청·업무 요청 메일은 보낼 때마다 고르는 칸에서 정해요."))

    def _webapp(self, lay) -> None:
        w = self.win
        lay.addWidget(inset_title("모바일 웹앱"))
        g = InsetGroup()
        self.pin_btn = _button("비밀번호…", self._run(w.edit_webapp))
        g.add_row("연구실 비밀번호 · 휴대폰 관리", self.pin_btn)
        self.stock_btn = _button("지금 만들기", self._run(w.export_stock_index))
        g.add_row("웹앱 ‘재고 찾기’ 목록", self.stock_btn)
        lay.addWidget(g)
        self.stock_note = _note("")
        lay.addWidget(self.stock_note)

    # ---- values ----
    def reload(self) -> None:
        w = self.win
        members = w.project.members()
        user = people.current_user()
        me = people.me()
        self.who.setText(me or ("여러 사람이 함께 써요" if people.is_shared() else "정하지 않음"))
        self.shared.blockSignals(True)
        self.shared.setChecked(people.is_shared())
        self.shared.blockSignals(False)
        self.start.set_current(people.start_page(members, user))
        self.start.setEnabled(bool(me))
        from ..core import places
        head = places.is_head(w.project)
        self.places_btn.setEnabled(head)
        self.places_note.setVisible(not head)
        on = w.session is not None
        self.where.setText(w.project_title())
        for b in (self.sync_btn, self.orders_btn, self.lists_btn, self.pin_btn, self.stock_btn):
            b.setEnabled(on)
        from ..core import stock_index
        made = stock_index.last_made(w.project) if on else ""
        self.stock_note.setText(("마지막으로 만든 때 " + made + ". " if made else "")
                                + "공용 재고와 각자의 개인 품목을 웹앱에서 찾을 수 있게 Lab Management 폴더에 목록 파일을 "
                                  "만들어요. 재고 파일을 읽을 때마다 자동으로 새로 만들어요.")

    def _shared_toggled(self, on: bool) -> None:
        if on:
            people.set_current_user(people.SHARED_USER)
            self.win.user_changed()
        else:
            self.win.choose_user()
        self.reload()

    def _start_changed(self, kind: str) -> None:
        people.set_start_page(kind)
