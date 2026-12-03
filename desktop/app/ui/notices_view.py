"""공지사항 tab and the dashboard's latest-notices card.

The tab has two screens on the canvas: reading (the list and the chosen notice, content
only, then its poll if it has one, then who has read it) and writing (새 공지 / 수정, with a
‘투표 붙이기’ checkbox that unfolds the choices box and the poll settings box).
Opening a notice marks it read for the person named in 설정 (보내는 사람 이름); the read
chips only show who has read it. Vote chips are the poll's choices: click to vote, click
again to take it back, until the deadline. 공개 polls show who chose what; 무기명 polls show
counts only (see core/notices.py for how the ballots are kept).
"""
from __future__ import annotations

import html

from PySide6.QtCore import QDateTime, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateTimeEdit, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QSplitter, QStackedWidget, QTextBrowser, QTextEdit,
    QVBoxLayout, QWidget,
)

from ..core import settings
from ..core.notices import (
    VOTE_SETTING, Notice, NoticeBoard, Poll, VoteError, clean_option, new_lab_key, newest, voter_key,
)
from .alerts import confirm_delete
from .theme import icons, tokens
from .widgets import FlowLayout, Segmented

DASHBOARD_COUNT = 3


def _esc(t: str) -> str:
    return html.escape(t or "")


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


def list_tags(n: Notice, names: list[str], me: str) -> str:
    got, total = read_count(n, names)
    out = []
    if n.poll is not None:
        v, vt = vote_count(n, names)
        out.append(("무기명 투표" if n.poll.anonymous else "투표") + f" {v}/{vt}" + (" · 마감" if n.poll.closed() else ""))
        if waiting_vote(n, me):
            out.append("투표 전")
    out.append(f"열람 {got}/{total}")
    return " · ".join(out)

# ---- dashboard -------------------------------------------------------------------------
class _NoticeRow(QFrame):
    clicked = Signal(str)

    def __init__(self, n: Notice, names: list[str]):
        super().__init__()
        self.nid = n.id
        self.setObjectName("noticeRow")
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("눌러서 공지 열기")
        h = QHBoxLayout(self)
        pad = tokens.space("space-2")
        h.setContentsMargins(pad, pad, pad, pad)
        h.setSpacing(tokens.space("gap-group"))
        body = n.body.replace("\n", " ")
        body = body[:110] + ("…" if len(body) > 110 else "")
        muted = tokens.css(tokens.text("label-secondary", "region-box"))
        lab = QLabel(f"<b>{'📌 ' if n.pinned else ''}{_esc(n.title)}</b>&nbsp;&nbsp;<span style='color:{muted}'>"
                     f"{_esc(n.date[:10])} · {_esc(n.author)}</span><br>{_esc(body)}")
        lab.setWordWrap(True)
        lab.setTextFormat(Qt.RichText)
        lab.setAttribute(Qt.WA_TransparentForMouseEvents)
        h.addWidget(lab, 1)
        me = settings.load_settings().get("requester_name", "").strip()
        seen = QLabel(list_tags(n, names, me).replace(" · 열람", "\n열람"))
        seen.setObjectName("readCount")
        seen.setFont(tokens.tabular(seen.font()))
        seen.setToolTip(", ".join(n.readers) + " 읽음" if n.readers else "아직 아무도 읽지 않았습니다")
        h.addWidget(seen, 0, Qt.AlignTop)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.nid)
        super().mouseReleaseEvent(e)


class NoticeCard(QFrame):
    """The latest three notices on the common dashboard, each with how many have read it."""
    open_notices = Signal()
    open_notice = Signal(str)

    def __init__(self, parent=None, count: int = DASHBOARD_COUNT):
        super().__init__(parent)
        self.setObjectName("card")
        self.count = count
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*[tokens.space("card-pad")] * 4)
        head = QHBoxLayout()
        t = QLabel("📢 공지사항")
        t.setObjectName("sectionTitle")
        more = QPushButton("모두 보기")
        more.clicked.connect(self.open_notices.emit)
        head.addWidget(t)
        head.addStretch(1)
        head.addWidget(more)
        lay.addLayout(head)
        self.body = QVBoxLayout()
        self.body.setSpacing(0)
        lay.addLayout(self.body)

    def set_notices(self, notices: list[Notice] | None, names: list[str] | None = None) -> None:
        while self.body.count():
            w = self.body.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        if notices is None:
            self.setVisible(False)
            return
        self.setVisible(True)
        if not notices:
            empty = QLabel("아직 공지가 없습니다. ‘모두 보기’에서 새 공지를 쓸 수 있어요.")
            empty.setObjectName("muted")
            self.body.addWidget(empty)
        for n in newest(notices, self.count):
            row = _NoticeRow(n, names or [])
            row.clicked.connect(self.open_notice.emit)
            self.body.addWidget(row)


# ---- the tab -----------------------------------------------------------------------------
class NoticesPage(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.board: NoticeBoard | None = None
        self.project = None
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

    # -- screens --
    def _reading_screen(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        title = QLabel("공지사항")
        title.setObjectName("pageTitle")
        self.info = QLabel()
        self.info.setObjectName("muted")
        self.new_btn = icons.set_icon(QPushButton("새 공지"), "square.and.pencil")
        self.new_btn.setObjectName("primary")
        self.new_btn.clicked.connect(self.new_notice)
        reload_btn = icons.set_icon(QPushButton(), "arrow.clockwise", "새로고침")
        reload_btn.clicked.connect(self.reload)
        head.addWidget(title)
        head.addWidget(self.info)
        head.addStretch(1)
        head.addWidget(reload_btn)
        head.addWidget(self.new_btn)
        lay.addLayout(head)

        split = QSplitter(Qt.Horizontal)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._pick)
        split.addWidget(self.list)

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
        self.r_meta.setObjectName("muted")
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
        vt = QLabel("투표")
        vt.setObjectName("readHeading")
        self.v_meta = QLabel()
        self.v_meta.setObjectName("muted")
        self.v_meta.setWordWrap(True)
        ph.addWidget(vt)
        ph.addWidget(self.v_meta, 1)
        pl.addLayout(ph)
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
        rl.addWidget(self.poll_box)
        rl.addWidget(self._hairline())
        self.r_count = QLabel()
        self.r_count.setObjectName("readHeading")
        rl.addWidget(self.r_count)
        self.chips_box = QWidget()
        self.chips = FlowLayout(self.chips_box)
        rl.addWidget(self.chips_box)
        self.r_hint = QLabel()
        self.r_hint.setObjectName("muted")
        self.r_hint.setWordWrap(True)
        rl.addWidget(self.r_hint)
        self.reader = reader
        self.empty = QLabel("공지를 고르면 여기에 내용이 보입니다.")
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignCenter)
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
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        back = icons.set_icon(QPushButton(), "chevron.left", "공지사항으로 돌아가기")
        back.clicked.connect(self.cancel_edit)
        self.w_title = QLabel("새 공지")
        self.w_title.setObjectName("pageTitle")
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.cancel_edit)
        self.save_btn = QPushButton("게시")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.save_notice)
        head.addWidget(back)
        head.addWidget(self.w_title)
        head.addStretch(1)
        head.addWidget(cancel)
        head.addWidget(self.save_btn)
        lay.addLayout(head)
        lay.addSpacing(tokens.space("space-2"))
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("제목")
        self.title_edit.setObjectName("noticeTitle")
        lay.addWidget(self.title_edit)
        row = QHBoxLayout()
        self.author = QComboBox()
        self.author.setEditable(True)
        self.author.setToolTip("작성자")
        self.pinned = QCheckBox("📌 중요 (맨 위에 고정)")
        self.date_label = QLabel()
        self.date_label.setObjectName("muted")
        row.addWidget(QLabel("작성자"))
        row.addWidget(self.author, 1)
        row.addWidget(self.pinned)
        row.addWidget(self.date_label)
        lay.addLayout(row)
        self.body_edit = QTextEdit()
        self.body_edit.setPlaceholderText("내용")
        self.body_edit.setAcceptRichText(False)
        lay.addWidget(self.body_edit, 1)
        lay.addSpacing(tokens.space("space-2"))
        prow = QHBoxLayout()
        self.poll_check = QCheckBox("투표 붙이기")
        self.poll_check.toggled.connect(self._poll_toggled)
        self.poll_lock = QLabel()
        self.poll_lock.setObjectName("muted")
        self.poll_lock.setWordWrap(True)
        prow.addWidget(self.poll_check)
        prow.addWidget(self.poll_lock, 1)
        lay.addLayout(prow)
        self.poll_area = QWidget()
        pa = QHBoxLayout(self.poll_area)
        pa.setContentsMargins(0, tokens.space("space-2"), 0, 0)
        pa.setSpacing(tokens.space("gap-group"))
        # box 1: the choices
        opts = QFrame()
        opts.setObjectName("pollBox")
        ol = QVBoxLayout(opts)
        pad = tokens.space("card-pad")
        ol.setContentsMargins(pad, pad, pad, pad)
        ol.setSpacing(tokens.space("space-1"))
        t1 = QLabel("선택지")
        t1.setObjectName("readHeading")
        ol.addWidget(t1)
        self.opt_rows = QVBoxLayout()
        self.opt_rows.setSpacing(tokens.space("space-1"))
        ol.addLayout(self.opt_rows)
        self.add_opt = QPushButton("선택지 추가")
        icons.set_icon(self.add_opt, "plus")
        self.add_opt.setObjectName("plain")
        self.add_opt.clicked.connect(lambda: self._add_option("", focus=True))
        ol.addWidget(self.add_opt, 0, Qt.AlignLeft)
        ol.addStretch(1)
        # box 2: how the poll works
        conf = QFrame()
        conf.setObjectName("pollBox")
        cl = QGridLayout(conf)
        cl.setContentsMargins(pad, pad, pad, pad)
        cl.setHorizontalSpacing(tokens.space("gap-group"))
        cl.setVerticalSpacing(tokens.space("space-2"))
        t2 = QLabel("투표 설정")
        t2.setObjectName("readHeading")
        cl.addWidget(t2, 0, 0, 1, 2)
        self.mode_seg = Segmented([("public", "공개"), ("anon", "무기명")])
        self.pick_seg = Segmented([("one", "하나만"), ("multi", "여러 개")])
        self.mode_seg.set_current("public")
        self.pick_seg.set_current("one")
        self.deadline_on = QCheckBox("마감")
        self.deadline = QDateTimeEdit()
        self.deadline.setCalendarPopup(True)
        self.deadline.setDisplayFormat("yyyy-MM-dd (ddd) HH:mm")
        self.deadline_on.toggled.connect(self.deadline.setEnabled)
        for r, (label, w) in enumerate((("방식", self.mode_seg), ("고르기", self.pick_seg)), start=1):
            k = QLabel(label)
            k.setObjectName("muted")
            cl.addWidget(k, r, 0)
            cl.addWidget(w, r, 1, Qt.AlignLeft)
        cl.addWidget(self.deadline_on, 3, 0)
        cl.addWidget(self.deadline, 3, 1, Qt.AlignLeft)
        hint = QLabel("공개는 고른 사람 이름이, 무기명은 표 수만 보여요. 둘 다 마감 전까지 바꿀 수 있어요. "
                      "마감이 지나면 투표가 잠기고 결과만 남아요.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        cl.addWidget(hint, 4, 0, 1, 2)
        cl.setColumnStretch(1, 1)
        cl.setRowStretch(5, 1)
        pa.addWidget(opts, 1)
        pa.addWidget(conf, 1)
        self.poll_area.setVisible(False)
        lay.addWidget(self.poll_area)
        self._locked_options = 0
        return page

    # -- poll editing --
    def _poll_toggled(self, on: bool) -> None:
        self.poll_area.setVisible(on)
        if on and self.opt_rows.count() == 0:
            self._add_option("")
            self._add_option("")

    def _add_option(self, text: str, locked: bool = False, focus: bool = False) -> None:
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
        self.opt_rows.addWidget(row)
        if focus:
            edit.setFocus()

    def _remove_option(self, row: QWidget) -> None:
        self.opt_rows.removeWidget(row)
        row.hide()
        row.deleteLater()

    def _clear_options(self) -> None:
        while self.opt_rows.count():
            w = self.opt_rows.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()

    def _load_poll(self, p: Poll | None) -> None:
        self._clear_options()
        locked = bool(p and p.has_ballots())
        self.poll_check.blockSignals(True)
        self.poll_check.setChecked(p is not None)
        self.poll_check.blockSignals(False)
        self.poll_check.setEnabled(not locked)
        self.poll_area.setVisible(p is not None)
        self.mode_seg.set_current("anon" if p and p.anonymous else "public")
        self.pick_seg.set_current("multi" if p and p.multi else "one")
        self.mode_seg.setEnabled(not locked)
        self.pick_seg.setEnabled(not locked)
        for o in (p.options if p else []):
            self._add_option(o, locked=locked)
        self.deadline_on.setChecked(bool(p and p.deadline))
        when = QDateTime.fromString(p.deadline, "yyyy-MM-dd HH:mm") if p and p.deadline else QDateTime()
        if not when.isValid():
            when = QDateTime.currentDateTime().addDays(2)
            when.setTime(when.time().fromString("18:00", "HH:mm"))
        self.deadline.setDateTime(when)
        self.deadline.setEnabled(self.deadline_on.isChecked())
        self.poll_lock.setText("이미 투표한 사람이 있어서 방식과 기존 선택지는 바꿀 수 없어요. 새 선택지와 마감만 바꿀 수 있어요."
                               if locked else "")

    def _poll_from_form(self) -> Poll | None:
        if not self.poll_check.isChecked():
            return None
        options = []
        for i in range(self.opt_rows.count()):
            w = self.opt_rows.itemAt(i).widget()
            text = clean_option(w.edit.text()) if w is not None else ""
            if text and text not in options:
                options.append(text)
        deadline = self.deadline.dateTime().toString("yyyy-MM-dd HH:mm") if self.deadline_on.isChecked() else ""
        return Poll(options, self.mode_seg.buttons["anon"].isChecked(), self.pick_seg.buttons["multi"].isChecked(),
                    deadline)

    # -- data --
    def me(self) -> str:
        return settings.load_settings().get("requester_name", "").strip()

    def names(self) -> list[str]:
        return [m.get("name") or m.get("email", "") for m in self.project.members()] if self.project else []

    def set_board(self, board: NoticeBoard | None, project) -> None:
        self.board = board
        self.project = project
        self.author.clear()
        names = self.names()
        me = self.me()
        for n in ([me] if me and me not in names else []) + names:
            self.author.addItem(n)
        if me:
            self.author.setCurrentText(me)
        self.stack.setCurrentIndex(0)
        self._fill(self.current.id if self.current else None)

    def show_notice(self, nid: str) -> None:
        self.stack.setCurrentIndex(0)
        self._fill(nid)

    def _fill(self, select_id: str | None = None) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        notices = self.board.notices if self.board else []
        names = self.names()
        me = self.me()
        for n in notices:
            it = QListWidgetItem(f"{'📌 ' if n.pinned else ''}{n.title}\n{n.date[:16]} · {n.author} · {list_tags(n, names, me)}")
            it.setData(Qt.UserRole, n.id)
            self.list.addItem(it)
        self.list.blockSignals(False)
        self.new_btn.setEnabled(self.board is not None)
        if self.board is None:
            self.info.setText("Google Drive 폴더를 열면 쓸 수 있습니다.")
            self.current = None
            self.right.setCurrentWidget(self.empty)
            return
        self.info.setText(f"드라이브 ‘공지사항.xlsx’ · {len(notices)}개")
        ids = [n.id for n in notices]
        self.list.blockSignals(True)
        if select_id in ids:
            self.list.setCurrentRow(ids.index(select_id))
        elif notices:
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        if not notices:
            self.current = None
            self.empty.setText("아직 공지가 없습니다. ‘새 공지’로 첫 공지를 써 보세요.")
            self.right.setCurrentWidget(self.empty)
        if notices:
            self._pick(self.list.currentRow())

    def _pick(self, row: int) -> None:
        if not self.board or row < 0 or row >= len(self.board.notices):
            return
        n = self.board.notices[row]
        self.current = n
        self.right.setCurrentWidget(self.reader)
        self.r_title.setText(f"{'📌 ' if n.pinned else ''}{n.title}")
        self.r_meta.setText(" · ".join(x for x in (n.date[:16], n.author) if x))
        self.r_body.setPlainText(n.body)
        self._show_poll(n)
        self._show_readers(n)
        me = self.me()
        if me and not n.read_by(me):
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
        self.r_count.setText(f"열람 {got}/{len(people)}명")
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
                            "설정에서 보내는 사람 이름을 적어 두면, 공지를 열 때 자동으로 열람 표시됩니다.")

    # -- the poll --
    def lab_key(self, create: bool = False) -> str:
        """The lab's key for anonymous ballots (shared settings file); made once when missing."""
        if self.project is None:
            return ""
        key = (self.project.setting(VOTE_SETTING) or {}).get("key", "")
        if not key and create:
            key = new_lab_key()
            self.project.set_setting(VOTE_SETTING, {"key": key})
        return key

    def _my_choices(self, n: Notice) -> list[int]:
        me, p = self.me(), n.poll
        if not me or p is None:
            return []
        try:
            return list(p.ballots.get(voter_key(n, me, self.lab_key()), []))
        except VoteError:
            return []

    def _show_poll(self, n: Notice) -> None:
        p = n.poll
        self.poll_box.setVisible(p is not None)
        while self.v_grid.count():
            w = self.v_grid.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        if p is None:
            return
        me = self.me()
        closed = p.closed()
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
            chip.setEnabled(bool(me) and not closed)
            chip.setAccessibleName(f"{opt}: {counts[i]}표{' · 내 선택' if i in mine else ''}")
            chip.setToolTip("마감된 투표입니다" if closed else
                            ("누르면 취소" if i in mine else "누르면 투표") if me else
                            "설정에서 보내는 사람 이름을 적어 두면 투표할 수 있어요")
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
        if not me:
            hints.append("설정에서 보내는 사람 이름을 적어 두면 투표할 수 있어요.")
        elif closed:
            hints.append("마감된 투표예요. 결과만 볼 수 있어요.")
        else:
            hints.append(("여러 개를 고를 수 있어요. " if p.multi else "") + "마감 전까지 다시 눌러 바꾸거나 취소할 수 있어요.")
        if not_yet and not closed:
            hints.append("아직 안 한 사람: " + ", ".join(not_yet))
        self.v_hint.setText(" ".join(hints))

    def _vote(self, nid: str, choice: int) -> None:
        if self.board is None:
            return
        n = next((x for x in self.board.notices if x.id == nid), None)
        if n is None or n.poll is None:
            return
        mine = self._my_choices(n)
        if choice in mine:
            picks = [c for c in mine if c != choice]
        else:
            picks = mine + [choice] if n.poll.multi else [choice]
        try:
            key = self.lab_key(create=n.poll.anonymous)
            self.board.vote(nid, self.me(), picks, key)  # local at once; sent with the next sync
        except VoteError as exc:
            QMessageBox.information(self, "공지사항", str(exc))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "공지사항", f"투표를 저장하지 못했습니다.\n{exc}")
        self._fill(nid)
        self.changed.emit()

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
    def new_notice(self) -> None:
        if self.board is None:
            return
        self.editing = None
        self.w_title.setText("새 공지")
        self.save_btn.setText("게시")
        self.title_edit.clear()
        self.body_edit.clear()
        self.pinned.setChecked(False)
        self._load_poll(None)
        me = self.me()
        if me:
            self.author.setCurrentText(me)
        self.date_label.setText("")
        self.stack.setCurrentIndex(1)
        self.title_edit.setFocus()

    def edit_notice(self) -> None:
        if self.current is None:
            return
        n = self.current
        self.editing = n
        self.w_title.setText("공지 수정")
        self.save_btn.setText("저장")
        self.title_edit.setText(n.title)
        self.body_edit.setPlainText(n.body)
        self.author.setCurrentText(n.author)
        self.pinned.setChecked(n.pinned)
        self._load_poll(n.poll)
        self.date_label.setText(n.date)
        self.stack.setCurrentIndex(1)
        self.body_edit.setFocus()

    def cancel_edit(self) -> None:
        self.stack.setCurrentIndex(0)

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
        n = Notice(**{**self.editing.__dict__}) if self.editing else Notice()
        n.title, n.body = title, self.body_edit.toPlainText().strip()
        n.author, n.pinned = self.author.currentText().strip(), self.pinned.isChecked()
        n.poll = self._poll_from_form()
        if n.poll is not None and len(n.poll.options) < 2:
            QMessageBox.information(self, "공지사항", "투표 선택지를 두 개 이상 적어 주세요.")
            return
        if n.poll is not None and n.poll.anonymous:
            self.lab_key(create=True)
        if self.editing is None and n.author:
            n.readers = [n.author]  # the writer has read it
        if self._run(lambda: self.board.upsert(n), "공지를 저장하는 중…"):
            self.stack.setCurrentIndex(0)
            self._fill(n.id)
            self.changed.emit()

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
            self._fill(keep)
            self.changed.emit()
