"""공지사항 tab and the dashboard's latest-notices card.

The tab has two screens on the canvas: reading (the list and the chosen notice, content
only, then its poll or, after 마감, its result, then who has read it) and writing (새 공지 /
수정: only the title and the body on the canvas; every option sits in the inspector beside
it: 중요, 게시 지금/예약, 메일 받는 사람 chips, and the ‘투표 붙이기’ disclosure box whose
choices live in a box inside it). An unchecked checkbox or an off switch hides its details.
The writer is whoever uses this app (사이드바 맨 위 이름 = people.me); editing keeps the first writer.
A new notice being written is kept on this Mac (설정 `notice_draft`) and is never pushed
off the screen by a sync.
Opening a notice marks it read for the person named in 설정; the read chips only show who
has read it. Vote chips are the poll's choices: click to vote, click again to take it back,
until the deadline. 공개 polls show who chose what; 무기명 polls show counts only (see
core/notices.py for how the ballots are kept).
"""
from __future__ import annotations

import html
from datetime import datetime

from PySide6.QtCore import QDateTime, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDateTimeEdit, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QMessageBox, QProgressBar, QPushButton, QScrollArea, QSplitter, QStackedWidget, QTextBrowser, QTextEdit,
    QVBoxLayout, QWidget,
)

from ..core import settings
from ..core.notices import (
    VOTE_SETTING, Notice, NoticeBoard, Poll, VoteError, clean_option, new_lab_key, newest, voter_key,
)
from .alerts import confirm_delete
from .inset import InsetGroup, inset_title
from .theme import icons, tokens
from .widgets import Card, EmptyState, FlowLayout, InspectorPanel, ListView, PageHeader, Segmented, Switch

DASHBOARD_COUNT = 3
DRAFT_KEY = "notice_draft"


def _esc(t: str) -> str:
    return html.escape(t or "")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def everyone(names: list[str], notice: Notice | None) -> list[str]:
    """Lab members in their order, then anyone else who has read it."""
    out = list(dict.fromkeys(n for n in names if n))
    if notice is not None:
        out += [r for r in notice.readers if r not in out]
    return out


def read_count(notice: Notice, names: list[str]) -> tuple[int, int]:
    people = everyone(names, notice)
    return sum(1 for n in people if notice.read_by(n)), len(people)


def vote_count(notice: Notice, names: list[str]) -> tuple[int, int]:
    """(people who voted, lab members + anyone else who voted)."""
    p = notice.poll
    if p is None:
        return 0, 0
    people = list(dict.fromkeys([n for n in names if n] + p.voters))
    return len(p.voters), len(people)


def waiting_vote(notice: Notice, me: str) -> bool:
    """An open poll I have not voted in yet (shown as ‘투표 전’)."""
    p = notice.poll
    return bool(p and me and not p.closed() and me not in p.voters)


def vote_meta(p: Poll) -> str:
    bits = ["무기명" if p.anonymous else "공개", "여러 개 고르기" if p.multi else "하나만 고르기"]
    if p.deadline:
        bits.append(("마감됨 " if p.closed() else "마감 ") + p.deadline)
    return " · ".join(bits)


def result_text(p: Poll) -> str:
    """‘결과: 12월 17일’ after 마감 (ties joined with ·); '' before or with no votes."""
    if not p.closed():
        return ""
    won = [p.options[i] for i in p.winners()]
    return ("결과: " + " · ".join(won)) if won else "결과: 투표 없음"


def _short(stamp: str) -> str:
    return stamp[5:16].replace("-", "/") if len(stamp) >= 16 else stamp


def list_tags(n: Notice, names: list[str], me: str) -> str:
    got, total = read_count(n, names)
    out = []
    if n.scheduled():
        out.append("예약 " + _short(n.publish_at))
        if n.mail_to:
            out.append(f"메일 {len(n.mail_to)}명")
        return " · ".join(out)
    if n.poll is not None:
        res = result_text(n.poll)
        if res:
            out.append(("무기명 " if n.poll.anonymous else "") + res)
        else:
            v, vt = vote_count(n, names)
            out.append(("무기명 투표" if n.poll.anonymous else "투표") + f" {v}/{vt}")
            if waiting_vote(n, me):
                out.append("투표 전")
    out.append(f"열람 {got}/{total}")
    return " · ".join(out)

# ---- dashboard -------------------------------------------------------------------------
def _date(n: Notice) -> str:
    d = (n.date or "")[:10]
    return d[5:].replace("-", "/") if len(d) == 10 else d


def add_notice_row(lst: ListView, n: Notice, names: list[str]):
    """One List '세 줄' row: title (pin first), author · 열람 got/total, the body's first line;
    the date at the title line's end. A scheduled notice says 예약 and when."""
    from ..core import people as _people
    tags = list_tags(n, names, _people.me())
    it = lst.add_row(n.title, f"{n.author} · {tags}" if n.author else tags,
                     " ".join((n.body or "").split()), _date(n), data=n.id, pinned=n.pinned)
    if n.scheduled():
        it.setToolTip(f"{n.publish_at}에 올라가요. 그때까지 웹앱·대시보드·브리핑에는 안 보여요.")
    else:
        it.setToolTip((", ".join(n.readers) + " 읽음") if n.readers else "아직 아무도 읽지 않았습니다")
    return it


class NoticeCard(Card):
    """The latest three notices on the common dashboard (List 세 줄, like the 공지사항 tab)."""
    open_notices = Signal()
    open_notice = Signal(str)

    def __init__(self, parent=None, count: int = DASHBOARD_COUNT):
        super().__init__("공지사항", "모두 보기", parent=parent)
        self.limit = count
        self.action.connect(self.open_notices.emit)
        self.list = ListView("three")
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.itemClicked.connect(lambda it: self.open_notice.emit(it.data(Qt.UserRole)))
        self.list.setCursor(Qt.PointingHandCursor)
        self.add(self.list)

    def set_notices(self, notices: list[Notice] | None, names: list[str] | None = None) -> None:
        self.list.clear()
        if notices is None:
            self.setVisible(False)
            return
        self.setVisible(True)
        shown = newest(notices, len(notices) or 1)
        self.set_count(len(shown) if shown else None)
        self.set_empty(not shown, "아직 공지가 없습니다", "‘모두 보기’에서 새 공지를 쓸 수 있어요.", "", "bell")
        for n in shown[:self.limit]:
            add_notice_row(self.list, n, names or [])
        self.list.fit_height()


# ---- writing: the inspector's pieces ----------------------------------------------------
class RecipientChips(QWidget):
    """메일 받는 사람: one toggle chip per lab member (accent = gets the mail). People without
    an e-mail address are shown dimmed and can't be picked."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.flow = FlowLayout(self, spacing=tokens.space("gap-tight"))
        self.chips: dict[str, QPushButton] = {}

    def set_members(self, members: list[dict]) -> None:
        keep = set(self.selected())
        while self.flow.count():
            w = self.flow.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.chips = {}
        for m in members:
            name = (m.get("name") or "").strip()
            if not name or name in self.chips:
                continue
            b = QPushButton(name)
            b.setObjectName("recipientChip")
            b.setCheckable(True)
            has_mail = bool((m.get("email") or "").strip())
            b.setEnabled(has_mail)
            b.setChecked(has_mail and name in keep)
            b.setToolTip(m.get("email", "") if has_mail else "메일 주소가 없어요 (구성원 관리에서 넣을 수 있어요)")
            b.setAccessibleName(f"{name} 메일 받기")
            b.toggled.connect(lambda _=False: self.changed.emit())
            self.flow.addWidget(b)
            self.chips[name] = b
        self.updateGeometry()

    def selected(self) -> list[str]:
        return [n for n, b in self.chips.items() if b.isChecked()]

    def set_selected(self, names: list[str]) -> None:
        for n, b in self.chips.items():
            b.blockSignals(True)
            b.setChecked(b.isEnabled() and n in names)
            b.blockSignals(False)
        self.changed.emit()

    def select_all(self, on: bool) -> None:
        self.set_selected(list(self.chips) if on else [])

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, w: int) -> int:  # noqa: N802
        return self.flow.heightForWidth(w)


class PollDisclosure(QFrame):
    """‘투표 붙이기’ as a disclosure box: a header row with the checkbox and a chevron; checked,
    the box opens downward. Level 1 (rows in the box): 방식 · 고르기 · 마감. Level 2 (a box
    inside the box): the choices and ‘선택지 추가’. Unchecked = one line, details hidden."""
    toggled = Signal(bool)
    resized = Signal()   # rows came or went: the inspector re-measures

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("insetGroup")
        lay = QVBoxLayout(self)
        pad = tokens.space("row-pad")
        lay.setContentsMargins(pad, 0, pad, 0)
        lay.setSpacing(0)
        head = QFrame()
        head.setObjectName("insetRow")
        h = QHBoxLayout(head)
        h.setContentsMargins(0, 0, 0, 0)
        self.check = QCheckBox("투표 붙이기")
        self.chev = QLabel()
        self.chev.setObjectName("muted")
        h.addWidget(self.check, 1)
        h.addWidget(self.chev)
        lay.addWidget(head)
        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, tokens.space("row-pad"))
        bl.setSpacing(0)
        self.rows: list[QFrame] = []
        self.mode_seg = Segmented([("public", "공개"), ("anon", "무기명")])
        self.pick_seg = Segmented([("one", "하나만"), ("multi", "여러 개")])
        self.mode_seg.set_current("public")
        self.pick_seg.set_current("one")
        self.deadline_on = QCheckBox("마감")
        self.deadline = QDateTimeEdit()
        self.deadline.setCalendarPopup(True)
        self.deadline.setDisplayFormat("M/d (ddd) HH:mm")
        self.deadline_on.toggled.connect(self._deadline_toggled)
        for label, w in (("방식", self.mode_seg), ("고르기", self.pick_seg)):
            bl.addWidget(self._row(QLabel(label), w))
        bl.addWidget(self._row(self.deadline_on, self.deadline))
        # level 2: the choices, a box inside the box
        self.choices = QFrame()
        self.choices.setObjectName("pollChoices")
        cl = QVBoxLayout(self.choices)
        cp = tokens.space("row-pad")
        cl.setContentsMargins(cp, tokens.space("space-2"), cp, tokens.space("space-1"))
        cl.setSpacing(tokens.space("space-1"))
        t = QLabel("선택지")
        t.setObjectName("subHeading")
        cl.addWidget(t)
        self.opt_rows = QVBoxLayout()
        self.opt_rows.setSpacing(tokens.space("space-1"))
        cl.addLayout(self.opt_rows)
        self.add_opt = QPushButton("선택지 추가")
        icons.set_icon(self.add_opt, "plus")
        self.add_opt.setObjectName("plain")
        self.add_opt.clicked.connect(lambda: self.add_option("", focus=True))
        cl.addWidget(self.add_opt, 0, Qt.AlignLeft)
        bl.addSpacing(tokens.space("space-2"))
        bl.addWidget(self.choices)
        self.lock = QLabel()
        self.lock.setObjectName("muted")
        self.lock.setWordWrap(True)
        bl.addWidget(self.lock)
        lay.addWidget(self.body)
        self.check.toggled.connect(self._toggled)
        self._toggled(False)

    def _row(self, label: QWidget, w: QWidget) -> QFrame:
        row = QFrame()
        row.setObjectName("insetRow")
        row.setProperty("sep", True)
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(label, 1)
        h.addWidget(w, 0, Qt.AlignRight | Qt.AlignVCenter)
        self.rows.append(row)
        return row

    def _deadline_toggled(self, on: bool) -> None:
        self.deadline.setVisible(on)
        self.resized.emit()

    def _toggled(self, on: bool) -> None:
        self.body.setVisible(on)
        self.chev.setText("⌃" if on else "⌄")
        if on and self.opt_rows.count() == 0:
            self.add_option("")
            self.add_option("")
        self.toggled.emit(on)
        self.resized.emit()

    # -- choices --
    def add_option(self, text: str, locked: bool = False, focus: bool = False) -> None:
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(tokens.space("space-2"))
        minus = QPushButton()
        minus.setObjectName("destructive")
        icons.set_icon(minus, "minus", "선택지 지우기")
        edit = QLineEdit(text)
        edit.setPlaceholderText(f"선택지 {self.opt_rows.count() + 1}")
        edit.setMaxLength(100)
        edit.setReadOnly(locked)
        minus.setVisible(not locked)
        minus.clicked.connect(lambda: self._remove_option(row))
        h.addWidget(minus)
        h.addWidget(edit, 1)
        row.edit = edit
        row.setMinimumHeight(tokens.space("control-md"))
        self.opt_rows.addWidget(row)
        self.resized.emit()
        if focus:
            edit.setFocus()

    def _remove_option(self, row: QWidget) -> None:
        self.opt_rows.removeWidget(row)
        row.hide()
        row.deleteLater()
        self.resized.emit()

    def clear_options(self) -> None:
        while self.opt_rows.count():
            w = self.opt_rows.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()

    def options(self) -> list[str]:
        out = []
        for i in range(self.opt_rows.count()):
            w = self.opt_rows.itemAt(i).widget()
            text = clean_option(w.edit.text()) if w is not None else ""
            if text and text not in out:
                out.append(text)
        return out

    def load(self, p: Poll | None) -> None:
        self.clear_options()
        locked = bool(p and p.has_ballots())
        self.check.blockSignals(True)
        self.check.setChecked(p is not None)
        self.check.blockSignals(False)
        self.check.setEnabled(not locked)
        self.mode_seg.set_current("anon" if p and p.anonymous else "public")
        self.pick_seg.set_current("multi" if p and p.multi else "one")
        self.mode_seg.setEnabled(not locked)
        self.pick_seg.setEnabled(not locked)
        for o in (p.options if p else []):
            self.add_option(o, locked=locked)
        self.deadline_on.setChecked(bool(p and p.deadline))
        when = QDateTime.fromString(p.deadline, "yyyy-MM-dd HH:mm") if p and p.deadline else QDateTime()
        if not when.isValid():
            when = QDateTime.currentDateTime().addDays(2)
            when.setTime(when.time().fromString("18:00", "HH:mm"))
        self.deadline.setDateTime(when)
        self._deadline_toggled(self.deadline_on.isChecked())
        self.lock.setText("이미 투표한 사람이 있어서 방식과 기존 선택지는 바꿀 수 없어요. 새 선택지와 마감만 바꿀 수 있어요."
                          if locked else "")
        self.lock.setVisible(locked)
        self._toggled(p is not None)

    def poll(self) -> Poll | None:
        if not self.check.isChecked():
            return None
        deadline = self.deadline.dateTime().toString("yyyy-MM-dd HH:mm") if self.deadline_on.isChecked() else ""
        return Poll(self.options(), self.mode_seg.buttons["anon"].isChecked(),
                    self.pick_seg.buttons["multi"].isChecked(), deadline)


class ComposeInspector(QWidget):
    """The writing screen's inspector: 게시 옵션 (중요), 게시 (지금 / 예약 + 올라가는 시각),
    메일 (switch → 받는 사람 chips with 모두 선택 · 모두 해제; sent at 게시 시각) and 투표."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("space-2"))
        head = QLabel("게시 옵션")
        head.setObjectName("sectionTitle")
        lay.addWidget(head)
        self.who = QLabel()
        self.who.setObjectName("muted")
        self.who.setWordWrap(True)
        lay.addWidget(self.who)
        g = InsetGroup()
        self.pinned = Switch()
        self.pinned.setAccessibleName("중요 (맨 위에 고정)")
        g.add_row("중요 (맨 위에 고정)", self.pinned)
        lay.addWidget(g)
        # 게시
        lay.addWidget(inset_title("게시"))
        self.pub = InsetGroup()
        self.when_seg = Segmented([("now", "지금"), ("later", "예약")])
        self.when_seg.set_current("now")
        self.pub.add_widget(self.when_seg)
        self.publish = QDateTimeEdit()
        self.publish.setCalendarPopup(True)
        self.publish.setDisplayFormat("M/d (ddd) HH:mm")
        self.publish_row = self.pub.add_row("올라가는 시각", self.publish)
        lay.addWidget(self.pub)
        self.pub_note = QLabel("예약하면 그 시각까지 웹앱·위젯·대시보드에 안 보이고, 이 앱 목록에만 ‘예약’으로 보여요.")
        self.pub_note.setObjectName("muted")
        self.pub_note.setWordWrap(True)
        lay.addWidget(self.pub_note)
        self.when_seg.changed.connect(lambda _k: self._sync_visibility())
        # 메일
        lay.addWidget(inset_title("메일"))
        self.mail = InsetGroup()
        self.mail_on = Switch()
        self.mail_on.setAccessibleName("메일로도 보내기")
        self.mail_on.toggled.connect(lambda _on: self._sync_visibility())
        self.mail.add_row("메일로도 보내기", self.mail_on)
        bar = QWidget()
        bh = QHBoxLayout(bar)
        bh.setContentsMargins(0, 0, 0, 0)
        bh.setSpacing(tokens.space("space-1"))
        self.count = QLabel()
        self.all_btn = QPushButton("모두 선택")
        self.none_btn = QPushButton("모두 해제")
        for b in (self.all_btn, self.none_btn):
            b.setObjectName("plain")
        dot = QLabel("·")
        dot.setObjectName("muted")
        bh.addWidget(self.count, 1)
        bh.addWidget(self.all_btn)
        bh.addWidget(dot)
        bh.addWidget(self.none_btn)
        self.bar_row = self.mail.add_widget(bar)
        self.people = RecipientChips()
        self.chips_row = self.mail.add_widget(self.people, tall=True)
        self.all_btn.clicked.connect(lambda: self.people.select_all(True))
        self.none_btn.clicked.connect(lambda: self.people.select_all(False))
        self.people.changed.connect(self._count)
        lay.addWidget(self.mail)
        self.mail_note = QLabel("칩을 눌러 받는 사람을 켜고 꺼요. 메일은 공지가 올라가는 시각에 함께 나가요 (웹 앱 서버가 보냄).")
        self.mail_note.setObjectName("muted")
        self.mail_note.setWordWrap(True)
        lay.addWidget(self.mail_note)
        # 투표
        lay.addWidget(inset_title("투표"))
        self.poll = PollDisclosure()
        lay.addWidget(self.poll)
        lay.addStretch(1)
        for sig in (self.pinned.toggled, self.mail_on.toggled, self.people.changed, self.poll.toggled,
                    self.publish.dateTimeChanged):
            sig.connect(lambda *_: self.changed.emit())
        self.when_seg.changed.connect(lambda *_: self.changed.emit())
        self.poll.resized.connect(lambda: QTimer.singleShot(0, self._fit))
        self._sync_visibility()

    def _fit(self) -> None:
        """Never squeeze the rows: the content keeps its full height and, past the inspector
        box, the box scrolls (a scroll area does not do this by itself for wrapping chips)."""
        lay = self.layout()
        w = self.width() or lay.sizeHint().width()
        h = lay.heightForWidth(w) if lay.hasHeightForWidth() else lay.sizeHint().height()
        h = max(h, lay.sizeHint().height())
        if h != self.minimumHeight():
            self.setMinimumHeight(h)

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        QTimer.singleShot(0, self._fit)

    def later(self) -> bool:
        return self.when_seg.buttons["later"].isChecked()

    def _count(self) -> None:
        n = len(self.people.selected())
        self.count.setText(f"받는 사람 {n}명")

    def _sync_visibility(self) -> None:
        """An off switch / 지금 hides what belongs to it."""
        self.publish_row.setVisible(self.later())
        self.pub_note.setVisible(self.later())
        self.pub.restripe()
        on = self.mail_on.isChecked()
        self.bar_row.setVisible(on)
        self.chips_row.setVisible(on)
        self.mail_note.setVisible(on)
        self.mail.restripe()
        self._count()
        QTimer.singleShot(0, self._fit)

    def load(self, n: Notice | None, members: list[dict], writer: str) -> None:
        self.who.setText(f"{writer} 이름으로 올라가요." if writer else
                         "여러 사람이 함께 쓰는 맥이에요. 올릴 때 누구 이름인지 물어봐요.")
        self.people.set_members(members)
        self.pinned.setChecked(bool(n and n.pinned))
        later = bool(n and n.scheduled())
        self.when_seg.set_current("later" if later else "now")
        when = QDateTime.fromString(n.publish_at, "yyyy-MM-dd HH:mm") if later else QDateTime()
        if not when.isValid():
            when = QDateTime.currentDateTime().addDays(1)
            when.setTime(when.time().fromString("09:00", "HH:mm"))
        self.publish.setDateTime(when)
        mailed = bool(n and n.mailed)
        self.mail_on.setChecked(bool(n and n.mail_to))
        self.people.set_selected(list(n.mail_to) if n else [])
        for w in (self.mail_on, self.people, self.all_btn, self.none_btn):
            w.setEnabled(not mailed)
        self.mail_note.setText(f"메일은 {n.mailed}에 이미 보냈어요." if mailed else
                               "칩을 눌러 받는 사람을 켜고 꺼요. 메일은 공지가 올라가는 시각에 함께 나가요 (웹 앱 서버가 보냄).")
        self.poll.load(n.poll if n else None)
        self._sync_visibility()

    def publish_at(self) -> str:
        return self.publish.dateTime().toString("yyyy-MM-dd HH:mm") if self.later() else ""

    def mail_to(self) -> list[str]:
        return self.people.selected() if self.mail_on.isChecked() else []

    # -- the draft kept on this Mac --
    def state(self) -> dict:
        p = self.poll.poll()
        return {"pinned": self.pinned.isChecked(), "publish_at": self.publish_at(),
                "mail_on": self.mail_on.isChecked(), "mail_to": self.people.selected(),
                "poll": None if p is None else {"options": [self.poll.opt_rows.itemAt(i).widget().edit.text()
                                                            for i in range(self.poll.opt_rows.count())
                                                            if self.poll.opt_rows.itemAt(i).widget()],
                                                "anonymous": p.anonymous, "multi": p.multi, "deadline": p.deadline}}

    def restore(self, d: dict) -> None:
        self.pinned.setChecked(bool(d.get("pinned")))
        if d.get("publish_at"):
            self.when_seg.set_current("later")
            when = QDateTime.fromString(d["publish_at"], "yyyy-MM-dd HH:mm")
            if when.isValid():
                self.publish.setDateTime(when)
        self.mail_on.setChecked(bool(d.get("mail_on")))
        self.people.set_selected(d.get("mail_to") or [])
        p = d.get("poll")
        if isinstance(p, dict):
            self.poll.load(Poll([o for o in p.get("options", [])], bool(p.get("anonymous")),
                                bool(p.get("multi")), p.get("deadline", "")))
            self.poll.clear_options()
            for o in p.get("options", []) or ["", ""]:
                self.poll.add_option(o)
        self._sync_visibility()


# ---- the tab -----------------------------------------------------------------------------
class NoticesPage(QWidget):
    changed = Signal()
    sync_soon = Signal()   # a vote / a notice was saved: send it now, not in two minutes

    def __init__(self, parent=None):
        super().__init__(parent)
        self.board: NoticeBoard | None = None
        self.project = None
        self.key_source = None   # callable → the lab's vote key as it is on Drive now (folder mode)
        self.current: Notice | None = None
        self.editing: Notice | None = None  # None while writing a new one
        self._marking = False
        self._pending: list[tuple[str, str, bool]] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(*[tokens.space("margin")] * 4)  # window margin 20
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.stack.addWidget(self._reading_screen())
        self.stack.addWidget(self._writing_screen())
        # the writing screen's options live in the window's inspector box
        self.inspector_panel = InspectorPanel(wanted=False)
        il = QVBoxLayout(self.inspector_panel)
        il.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("inspectorScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.compose = ComposeInspector()
        scroll.setWidget(self.compose)
        il.addWidget(scroll)
        self.inspector_panel.setMinimumWidth(300)
        self.inspector_panel.setMaximumWidth(360)
        self.compose.changed.connect(self._compose_changed)
        self._draft_timer = QTimer(self)
        self._draft_timer.setSingleShot(True)
        self._draft_timer.setInterval(800)
        self._draft_timer.timeout.connect(self._save_draft)
        self.stack.currentChanged.connect(lambda i: self.inspector_panel.set_wanted(i == 1))

    def writing(self) -> bool:
        return self.stack.currentIndex() == 1

    # -- screens --
    def _reading_screen(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("gap-section"))
        # one title at the canvas's top-left; no reload here (the global 최신화 does it)
        self.header = PageHeader("공지사항")
        self.new_btn = icons.set_icon(QPushButton("새 공지"), "square.and.pencil")
        self.new_btn.setObjectName("primary")
        self.new_btn.clicked.connect(self.new_notice)
        self.header.add_action(self.new_btn)
        lay.addWidget(self.header)

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(tokens.space("space-3"))
        list_card = QFrame()
        list_card.setObjectName("card")
        lcl = QVBoxLayout(list_card)
        inset = tokens.space("space-1")
        lcl.setContentsMargins(inset, inset, inset, inset)
        self.list = ListView("three")  # List 세 줄: title · author and 열람 · the first line
        self.list.currentRowChanged.connect(self._pick)
        lcl.addWidget(self.list)
        split.addWidget(list_card)

        reader = QFrame()
        reader.setObjectName("card")
        rl = QVBoxLayout(reader)
        pad = tokens.space("card-pad")
        rl.setContentsMargins(pad, pad, pad, pad)
        rl.setSpacing(tokens.space("space-2"))
        top = QHBoxLayout()
        self.del_btn = QPushButton()
        self.del_btn.setObjectName("destructive")
        icons.set_icon(self.del_btn, "trash", "공지 삭제…")
        self.del_btn.clicked.connect(self.delete_notice)
        self.edit_btn = icons.set_icon(QPushButton("수정"), "square.and.pencil")
        self.edit_btn.clicked.connect(self.edit_notice)
        top.addWidget(self.del_btn)  # destructive leads, apart from the safe action
        top.addStretch(1)
        top.addWidget(self.edit_btn)
        rl.addLayout(top)
        self.r_title = QLabel()
        self.r_title.setObjectName("noticeHeading")
        self.r_title.setWordWrap(True)
        self.r_meta = QLabel()
        self.r_meta.setObjectName("sectionFooter")
        self.r_body = QTextBrowser()
        self.r_body.setObjectName("noticeBody")
        self.r_body.setOpenExternalLinks(True)
        self.r_body.document().setDocumentMargin(0)
        rl.addWidget(self.r_title)
        rl.addWidget(self.r_meta)
        rl.addWidget(self.r_body, 1)
        self.poll_box = QWidget()
        pl = QVBoxLayout(self.poll_box)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(tokens.space("space-2"))
        pl.addWidget(self._hairline())
        ph = QHBoxLayout()
        ph.setSpacing(tokens.space("gap-group"))
        vt = self.v_title = QLabel("투표")
        vt.setObjectName("readHeading")
        self.v_meta = QLabel()
        self.v_meta.setObjectName("muted")
        self.v_meta.setWordWrap(True)
        ph.addWidget(vt)
        ph.addWidget(self.v_meta, 1)
        pl.addLayout(ph)
        # no name in 설정 → nobody to vote as: say so where the chips are, with the fix at hand
        self.name_banner = QFrame()
        self.name_banner.setObjectName("nameBanner")
        nb = QHBoxLayout(self.name_banner)
        nb.setContentsMargins(tokens.space("row-pad"), tokens.space("space-1"), tokens.space("space-1"), tokens.space("space-1"))
        nl = QLabel("이 맥을 쓰는 사람이 정해지지 않았어요. 투표하면 누구인지 물어봐요.")
        nl.setWordWrap(True)
        self.name_label = nl
        set_name = QPushButton("사용자 정하기…")
        self.set_name_btn = set_name
        set_name.clicked.connect(self.ask_name)
        nb.addWidget(nl, 1)
        nb.addWidget(set_name)
        pl.addWidget(self.name_banner)
        self.v_grid_box = QWidget()
        self.v_grid = QGridLayout(self.v_grid_box)
        self.v_grid.setContentsMargins(0, 0, 0, 0)
        self.v_grid.setHorizontalSpacing(tokens.space("gap-group"))
        self.v_grid.setVerticalSpacing(tokens.space("space-1"))
        self.v_grid.setColumnStretch(1, 1)
        pl.addWidget(self.v_grid_box)
        self.v_hint = QLabel()
        self.v_hint.setObjectName("muted")
        self.v_hint.setWordWrap(True)
        pl.addWidget(self.v_hint)
        self.v_sent = QLabel()
        self.v_sent.setObjectName("sentNote")
        self.v_sent.setVisible(False)
        pl.addWidget(self.v_sent)
        rl.addWidget(self.poll_box)
        rl.addWidget(self._hairline())
        self.r_count = QLabel()
        self.r_count.setObjectName("groupHeader")
        rl.addWidget(self.r_count)
        self.chips_box = QWidget()
        self.chips = FlowLayout(self.chips_box)
        rl.addWidget(self.chips_box)
        self.r_hint = QLabel()
        self.r_hint.setObjectName("sectionFooter")
        self.r_hint.setWordWrap(True)
        rl.addWidget(self.r_hint)
        self.reader = reader
        self.empty = EmptyState("bell", "공지를 고르면 여기에 내용이 보입니다")
        right = QStackedWidget()
        right.addWidget(reader)
        right.addWidget(self.empty)
        self.right = right
        split.addWidget(right)
        split.setSizes([380, 820])
        lay.addWidget(split, 1)
        return page

    @staticmethod
    def _hairline() -> QFrame:
        line = QFrame()
        line.setObjectName("hairline")
        line.setFixedHeight(1)
        return line


    def _writing_screen(self) -> QWidget:
        """Only what is written: the title and the body, in one box (body padded 16 / 20).
        Everything else is in the inspector (ComposeInspector)."""
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("gap-group"))
        head = QHBoxLayout()
        back = icons.set_icon(QPushButton(), "chevron.left", "공지사항으로 돌아가기")
        back.clicked.connect(self.cancel_edit)
        self.w_title = QLabel("새 공지")
        self.w_title.setObjectName("pageTitle")
        self.w_saved = QLabel()
        self.w_saved.setObjectName("muted")
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.cancel_edit)
        self.save_btn = QPushButton("게시")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.save_notice)
        head.addWidget(back)
        head.addWidget(self.w_title)
        head.addWidget(self.w_saved)
        head.addStretch(1)
        head.addWidget(cancel)
        head.addWidget(self.save_btn)
        lay.addLayout(head)
        box = QFrame()
        box.setObjectName("composeBox")
        bl = QVBoxLayout(box)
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
        bl.addWidget(self.body_edit, 1)
        lay.addWidget(box, 1)
        self.title_edit.textChanged.connect(lambda _t: self._compose_changed())
        self.body_edit.textChanged.connect(self._compose_changed)
        return page

    # -- data --
    def me(self) -> str:
        """The one identity (people.me): "" on a shared Mac, which keeps no read marks."""
        from ..core import people
        return people.me()

    def ask_who(self, question: str) -> str:
        """A shared Mac (여러 사람이 함께 쓰기): who is voting / writing, for this one action only."""
        names = [n for n in self.names() if n]
        if not names:
            return ""
        name, ok = QInputDialog.getItem(self, "공지사항", question, names, 0, False)
        return (name or "").strip() if ok else ""

    def members(self) -> list[dict]:
        return self.project.members() if self.project else []

    def names(self) -> list[str]:
        return [m.get("name") or m.get("email", "") for m in self.members()]

    def set_board(self, board: NoticeBoard | None, project) -> None:
        """New data (opening the tab, or a sync brought changes). The writing screen stays as
        it is: only the list behind it is redrawn."""
        self.board = board
        self.project = project
        if board is None and self.writing():
            self.stack.setCurrentIndex(0)
        if self.writing():
            self.compose.people.set_members(self.members())
            keep = self.current.id if self.current else None
            self._fill(keep, mark=False)
            return
        self.stack.setCurrentIndex(0)
        self._fill(self.current.id if self.current else None)

    def show_notice(self, nid: str) -> None:
        if self.writing():
            return  # don't throw away what is being written
        self.stack.setCurrentIndex(0)
        self._fill(nid)

    def _fill(self, select_id: str | None = None, mark: bool = True) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        notices = self.board.notices if self.board else []
        names = self.names()
        for n in notices:
            add_notice_row(self.list, n, names)
        self.list.blockSignals(False)
        self.new_btn.setEnabled(self.board is not None)
        if self.board is None:
            self.header.set_meta("Google Drive 폴더를 열면 쓸 수 있습니다")
            self.current = None
            self.right.setCurrentWidget(self.empty)
            return
        self.header.set_meta(f"{len(notices)}개 · 드라이브 ‘공지사항.xlsx’")
        ids = [n.id for n in notices]
        self.list.blockSignals(True)
        if select_id in ids:
            self.list.setCurrentRow(ids.index(select_id))
        elif notices:
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        if not notices:
            self.current = None
            self.empty.set("아직 공지가 없습니다", "‘새 공지’로 첫 공지를 써 보세요.")
            self.right.setCurrentWidget(self.empty)
        if notices:
            self._pick(self.list.currentRow(), mark=mark)

    def _pick(self, row: int, mark: bool = True) -> None:
        if not self.board or row < 0 or row >= len(self.board.notices):
            return
        n = self.board.notices[row]
        self.current = n
        self.right.setCurrentWidget(self.reader)
        self.r_title.setText(n.title + ("  · 고정" if n.pinned else ""))
        meta = [n.date[:16], n.author]
        if n.scheduled():
            meta.insert(0, "예약됨 · 아직 안 올라감")
        if n.mail_to:
            meta.append(f"메일 {len(n.mail_to)}명" + (" · 보냄" if n.mailed else ""))
        self.r_meta.setText(" · ".join(x for x in meta if x))
        self.r_body.setPlainText(n.body)
        self._show_poll(n)
        self._show_readers(n)
        me = self.me()
        if mark and me and not n.read_by(me) and not n.scheduled() and not self.writing():
            QTimer.singleShot(0, lambda nid=n.id: self._mark(nid, me, True, quiet=True))

    def _show_readers(self, n: Notice) -> None:
        while self.chips.count():
            w = self.chips.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        people = everyone(self.names(), n)
        got = sum(1 for p in people if n.read_by(p))
        self.r_count.setText(f"열람 {got}/{len(people)}명".upper())
        for name in people:  # shown only: reading is marked when someone opens the notice
            read = n.read_by(name)
            chip = QLabel(name)
            chip.setObjectName("readChip" if read else "readChipNo")
            chip.setAccessibleName(f"{name}: {'읽음' if read else '안 읽음'}")
            chip.setToolTip(f"{name}: {'읽음' if read else '아직 안 읽음'}")
            self.chips.addWidget(chip)
        self.chips_box.updateGeometry()
        self.r_hint.setVisible(not people or not self.me())
        self.r_hint.setText("구성원 관리에 사람을 추가하면 여기에서 누가 읽었는지 볼 수 있어요." if not people else
                            "사이드바 맨 위 이름에서 사용자를 정해 두면, 공지를 열 때 자동으로 열람 표시됩니다. "
                            "여러 사람이 함께 쓰는 맥은 열람 표시를 남기지 않아요.")

    def ask_name(self) -> None:
        """‘사용자 정하기…’: who uses this Mac (the same choice as the sidebar's name menu)."""
        w = self.window()
        if hasattr(w, "choose_user"):
            w.choose_user()
        if self.current is not None:
            self._fill(self.current.id)

    # -- the poll --
    def lab_key(self, create: bool = False) -> str:
        """The lab's key for anonymous ballots (shared settings file). Before making one, ask
        Drive for the newest settings file: the web app may have made the key meanwhile, and
        two keys would split the ballots."""
        if self.project is None:
            return ""
        key = (self.project.setting(VOTE_SETTING) or {}).get("key", "")
        if not key and self.key_source is not None:
            try:
                key = self.key_source() or ""
            except Exception:  # noqa: BLE001  offline: fall back to what we have
                key = ""
            if key:
                self.project.set_setting(VOTE_SETTING, {"key": key}, notify=False)
        if not key and create:
            key = new_lab_key()
            self.project.set_setting(VOTE_SETTING, {"key": key})
        return key

    def _my_choices(self, n: Notice, who: str = "") -> list[int]:
        me, p = who or self.me(), n.poll
        if not me or p is None:
            return []
        try:
            return list(p.ballots.get(voter_key(n, me, self.lab_key()), []))
        except VoteError:
            return []

    def _clear_grid(self) -> None:
        while self.v_grid.count():
            w = self.v_grid.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _show_poll(self, n: Notice) -> None:
        p = n.poll
        self.poll_box.setVisible(p is not None)
        self._clear_grid()
        if p is None:
            return
        if p.closed():
            self._show_result(n)
            return
        self.v_title.setText("투표")
        me = self.me()
        from ..core import people
        self.name_banner.setVisible(not me and not people.is_shared())
        mine = self._my_choices(n)
        counts = p.counts()
        top = max(counts + [1])
        v, vt = vote_count(n, self.names())
        self.v_meta.setText(f"{vote_meta(p)} · {v}/{vt}명 참여")
        for i, opt in enumerate(p.options):
            chip = QPushButton(opt + (" · 내 선택" if p.anonymous and i in mine else ""))
            chip.setObjectName("voteChip")
            chip.setMinimumWidth(4 * tokens.space("control-md"))
            chip.setCheckable(True)
            chip.setChecked(i in mine)
            chip.setEnabled(bool(me))
            chip.setCursor(Qt.PointingHandCursor)
            chip.setAccessibleName(f"{opt}: {counts[i]}표{' · 내 선택' if i in mine else ''}")
            chip.setToolTip(("누르면 취소" if i in mine else "누르면 투표") if me else
                            "설정에서 내 이름을 적어 두면 투표할 수 있어요")
            chip.clicked.connect(lambda _=False, i=i, nid=n.id: self._vote(nid, i))
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setRange(0, top)
            bar.setValue(counts[i])
            bar.setFixedHeight(tokens.space("progress-height"))
            num = QLabel(f"{counts[i]}표")
            num.setObjectName("readCount")
            num.setFont(tokens.tabular(num.font()))
            r = 2 * i
            self.v_grid.addWidget(chip, r, 0)
            self.v_grid.addWidget(bar, r, 1)
            self.v_grid.addWidget(num, r, 2)
            who = p.names_for(i)
            if who:
                lab = QLabel(", ".join(who))
                lab.setObjectName("muted")
                lab.setWordWrap(True)
                self.v_grid.addWidget(lab, r + 1, 1, 1, 2)
        not_yet = [x for x in self.names() if x not in p.voters]
        hints = []
        if me:
            hints.append(("여러 개를 고를 수 있어요. " if p.multi else "") + "마감 전까지 다시 눌러 바꾸거나 취소할 수 있어요.")
        if not_yet:
            hints.append("아직 안 한 사람: " + ", ".join(not_yet))
        self.v_hint.setText(" ".join(hints))
        self.v_hint.setVisible(bool(hints))

    def _show_result(self, n: Notice) -> None:
        """After 마감: ‘투표 결과’ — choices from most to fewest votes, the top one(s) bold with
        ‘가장 많음’, votes and the share of the people who voted; names if 공개."""
        p = n.poll
        self.v_title.setText("투표 결과")
        self.name_banner.setVisible(False)
        self.v_sent.setVisible(False)
        counts = p.counts()
        voters = len(p.voters) or len(p.ballots)
        people = list(dict.fromkeys([x for x in self.names() if x] + p.voters))
        self.v_meta.setText(" · ".join([f"마감됨 {p.deadline}", "무기명" if p.anonymous else "공개",
                                        "여러 개" if p.multi else "하나만",
                                        f"{len(people)}명 중 {voters}명 참여"]))
        top = max(counts + [1])
        won = set(p.winners())
        for r, i in enumerate(p.ranked()):
            name = QWidget()
            nh = QHBoxLayout(name)
            nh.setContentsMargins(0, 0, 0, 0)
            nh.setSpacing(tokens.space("gap-tight"))
            lab = QLabel(p.options[i])
            lab.setObjectName("resultTop" if i in won else "resultName")
            nh.addWidget(lab)
            if i in won:
                badge = QLabel("가장 많음")
                badge.setObjectName("resultBadge")
                nh.addWidget(badge)
            nh.addStretch(1)
            bar = QProgressBar()
            bar.setObjectName("resultBarTop" if i in won else "resultBar")
            bar.setTextVisible(False)
            bar.setRange(0, top)
            bar.setValue(counts[i])
            bar.setFixedHeight(2 * tokens.space("progress-height") - 2)
            pct = round(100 * counts[i] / voters) if voters else 0
            num = QLabel(f"{counts[i]}표 · {pct}%")
            num.setObjectName("readCount")
            num.setFont(tokens.tabular(num.font()))
            num.setAccessibleName(f"{p.options[i]}: {counts[i]}표, {pct}퍼센트")
            self.v_grid.addWidget(name, 2 * r, 0)
            self.v_grid.addWidget(bar, 2 * r, 1)
            self.v_grid.addWidget(num, 2 * r, 2, Qt.AlignRight)
            who = p.names_for(i)
            if who:
                w = QLabel(", ".join(who))
                w.setObjectName("muted")
                w.setWordWrap(True)
                self.v_grid.addWidget(w, 2 * r + 1, 1, 1, 2)
        not_yet = [x for x in self.names() if x not in p.voters]
        hints = []
        if not_yet:
            hints.append("안 한 사람: " + ", ".join(not_yet))
        if p.multi and voters:
            hints.append(f"비율은 참여한 {voters}명 기준이에요 (여러 개 고르기라 합이 100%를 넘을 수 있어요).")
        if not voters:
            hints.append("아무도 투표하지 않았어요.")
        self.v_hint.setText(" · ".join(hints))
        self.v_hint.setVisible(bool(hints))

    def _vote(self, nid: str, choice: int) -> None:
        if self.board is None:
            return
        n = next((x for x in self.board.notices if x.id == nid), None)
        if n is None or n.poll is None:
            return
        who = self.me() or self.ask_who("누구로 투표할까요?")   # shared Mac: asked each time, not kept
        if not who:
            self._fill(nid)
            return
        mine = self._my_choices(n, who)
        if choice in mine:
            picks = [c for c in mine if c != choice]
        else:
            picks = mine + [choice] if n.poll.multi else [choice]
        ok = False
        try:
            key = self.lab_key(create=n.poll.anonymous)
            self.board.vote(nid, who, picks, key)  # shown at once; sent right after (sync_soon)
            ok = True
        except VoteError as exc:
            QMessageBox.information(self, "공지사항", str(exc))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "공지사항", f"투표를 저장하지 못했습니다.\n{exc}")
        self._fill(nid)
        if ok:
            self.v_sent.setText(("✓ 투표를 드라이브로 보내는 중이에요 · " if picks else "✓ 투표 취소를 보내는 중이에요 · ")
                                + datetime.now().strftime("%H:%M"))
            self.v_sent.setVisible(True)
            self.sync_soon.emit()
        self.changed.emit()

    def synced(self) -> None:
        """The sync after a vote went through (main window)."""
        if self.v_sent.isVisible():
            self.v_sent.setText(self.v_sent.text().replace("보내는 중이에요", "보냈어요"))


    def _mark(self, nid: str, name: str, read: bool, quiet: bool = False) -> None:
        if self.board is None:
            return
        if self._marking:  # one save at a time; the chip goes back to what is saved
            self._pending.append((nid, name, read))
            return
        self._marking = True
        try:
            self._mark_now(nid, name, read, quiet)
            while self._pending:
                self._mark_now(*self._pending.pop(0), quiet)
        finally:
            self._marking = False

    def _mark_now(self, nid: str, name: str, read: bool, quiet: bool) -> None:
        try:
            self.board.set_read(nid, name, read)  # local at once; sent with the next sync
        except Exception as exc:  # noqa: BLE001
            if not quiet:
                QMessageBox.warning(self, "공지사항", f"열람 표시를 저장하지 못했습니다.\n{exc}")
            return
        if self.current is not None and self.current.id == nid:
            self._fill(nid)
        self.changed.emit()


    # -- writing --
    def _open_writer(self, n: Notice | None) -> None:
        self.editing = n
        writer = n.author if n else self.me()
        self.compose.load(n, self.members(), writer)
        self.title_edit.blockSignals(True)
        self.body_edit.blockSignals(True)
        self.title_edit.setText(n.title if n else "")
        self.body_edit.setPlainText(n.body if n else "")
        self.title_edit.blockSignals(False)
        self.body_edit.blockSignals(False)
        self.w_title.setText("공지 수정" if n else "새 공지")
        self.w_saved.setText("")
        self.stack.setCurrentIndex(1)
        self._update_save_text()

    def new_notice(self) -> None:
        if self.board is None:
            return
        if self.writing() and self.editing is None:
            return  # already writing one: keep it
        self._open_writer(None)
        d = settings.load_settings().get(DRAFT_KEY)
        if isinstance(d, dict) and (d.get("title") or d.get("body")):
            self.title_edit.blockSignals(True)
            self.body_edit.blockSignals(True)
            self.title_edit.setText(d.get("title", ""))
            self.body_edit.setPlainText(d.get("body", ""))
            self.title_edit.blockSignals(False)
            self.body_edit.blockSignals(False)
            self.compose.restore(d)
            self.w_saved.setText("쓰던 공지를 이어서 써요 · 임시 저장 " + str(d.get("saved", ""))[11:16])
        self._update_save_text()
        self.title_edit.setFocus()

    def edit_notice(self) -> None:
        if self.current is None or self.writing():
            return
        self._open_writer(self.current)
        self.body_edit.setFocus()

    def _update_save_text(self) -> None:
        if self.editing is not None:
            self.save_btn.setText("저장")
        else:
            self.save_btn.setText("예약 게시" if self.compose.later() else "게시")

    def _compose_changed(self) -> None:
        self._update_save_text()
        if self.writing() and self.editing is None:
            self._draft_timer.start()

    def _draft(self) -> dict:
        d = self.compose.state()
        d.update(title=self.title_edit.text(), body=self.body_edit.toPlainText(), saved=_now())
        return d

    def _save_draft(self) -> None:
        """A new notice being written is kept on this Mac, so nothing is lost to a sync, a
        crash or closing the app; it comes back the next time ‘새 공지’ is opened."""
        if not self.writing() or self.editing is not None:
            return
        d = self._draft()
        data = settings.load_settings()
        if d["title"].strip() or d["body"].strip():
            data[DRAFT_KEY] = d
            self.w_saved.setText("임시 저장됨 · " + d["saved"][11:16])
        else:
            data.pop(DRAFT_KEY, None)
            self.w_saved.setText("")
        settings.save_settings(data)

    def _drop_draft(self) -> None:
        self._draft_timer.stop()
        data = settings.load_settings()
        if data.pop(DRAFT_KEY, None) is not None:
            settings.save_settings(data)

    def cancel_edit(self) -> None:
        if self.editing is None and (self.title_edit.text().strip() or self.body_edit.toPlainText().strip()):
            box = QMessageBox(QMessageBox.Question, "공지사항", "쓰던 공지를 어떻게 할까요?")
            box.setInformativeText("임시 저장해 두면 다음에 ‘새 공지’를 열 때 이어서 쓸 수 있어요.")
            keep = box.addButton("임시 저장하고 닫기", QMessageBox.AcceptRole)
            drop = box.addButton("버리기", QMessageBox.DestructiveRole)
            box.addButton("계속 쓰기", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is keep:
                self._save_draft()
            elif box.clickedButton() is drop:
                self._drop_draft()
            else:
                return
        self.editing = None
        self.stack.setCurrentIndex(0)
        self._fill(self.current.id if self.current else None)

    def _run(self, fn, message: str, network: bool = False) -> bool:
        from .cloud import run_blocking
        try:
            run_blocking(self, fn, message) if network else fn()
            return True
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "공지사항", f"저장하지 못했습니다.\n{exc}")
            return False

    def save_notice(self) -> None:
        if self.board is None:
            return
        title = self.title_edit.text().strip()
        if not title:
            QMessageBox.information(self, "공지사항", "제목을 적어 주세요.")
            return
        author = self.me()
        if self.editing is None and not author:
            author = self.ask_who("누구 이름으로 올릴까요?")   # shared Mac: asked each time, not kept
            if not author:
                return
            self.compose.who.setText(f"{author} 이름으로 올라가요.")
        c = self.compose
        n = Notice(**{**self.editing.__dict__}) if self.editing else Notice()
        n.title, n.body = title, self.body_edit.toPlainText().strip()
        n.pinned = c.pinned.isChecked()
        if self.editing is None:
            n.author = author  # whoever uses this app writes it
        publish_at = c.publish_at()
        if publish_at and publish_at <= _now():
            QMessageBox.information(self, "공지사항", "올라가는 시각을 지금보다 뒤로 정해 주세요. 바로 올리려면 ‘지금’을 고르세요.")
            return
        was_scheduled = bool(self.editing and self.editing.scheduled())
        n.publish_at = publish_at
        if publish_at:
            n.date = publish_at  # sorts where it will appear
        elif self.editing is None or was_scheduled:
            n.date = _now()
        if not (self.editing and self.editing.mailed):
            n.mail_to = c.mail_to()
            if c.mail_on.isChecked() and not n.mail_to:
                QMessageBox.information(self, "공지사항", "메일 받을 사람을 한 명 이상 골라 주세요. 메일을 안 보내려면 스위치를 꺼 주세요.")
                return
        n.poll = c.poll.poll()
        if n.poll is not None and len(n.poll.options) < 2:
            QMessageBox.information(self, "공지사항", "투표 선택지를 두 개 이상 적어 주세요.")
            return
        if n.poll is not None and n.poll.anonymous:
            self.lab_key(create=True)
        if self.editing is None and n.author:
            n.readers = [n.author]  # the writer has read it
        if self._run(lambda: self.board.upsert(n), "공지를 저장하는 중…"):
            if self.editing is None:
                self._drop_draft()
            self.editing = None
            self.stack.setCurrentIndex(0)
            self._fill(n.id)
            self.changed.emit()
            self.sync_soon.emit()

    def delete_notice(self) -> None:
        if self.board is None or self.current is None:
            return
        if confirm_delete(self, "공지사항", f"‘{self.current.title}’ 공지를 삭제할까요?") != QMessageBox.Yes:
            return
        nid = self.current.id
        if self._run(lambda: self.board.delete(nid), "공지를 삭제하는 중…"):
            self.current = None
            self._fill()
            self.changed.emit()

    def reload(self) -> None:
        if self.board is None:
            return
        keep = self.current.id if self.current else None
        if self._run(self.board.sync, "공지사항을 최신화하는 중…", network=True):
            self._fill(keep, mark=not self.writing())
            self.changed.emit()
