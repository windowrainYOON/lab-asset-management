"""일정 tab, laid out like macOS Calendar (Desktop profile, tahoe style).

    [+]        ( 일 | 주 | 월 | 년 )        [⟳ ⚙]      <- glass capsules
    2026년 4월                               (‹ 오늘 ›)
    캘린더 목록 |  day / week / month / year view   | 일정 inspector
    미니 달력   |                                    |

Events come from the chosen Google calendars; each can be assigned to a member (or
everyone) with an optional mail alert before it starts (default: no alert). Adding and
editing happen in the inspector on the right (inset groups), not in a modal dialog.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QDate, QEvent, QLocale, Qt, QTime, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QStackedWidget, QStyledItemDelegate, QStyleOptionViewItem, QTextEdit,
    QVBoxLayout, QWidget,
)

from ..core import settings as app_settings
from ..core import people
from ..core.attendance import EXCLUDE_KEY
from ..integrations import gcalendar
from ..integrations.gcalendar import NOTIFY_CHOICES, REPEAT_CHOICES, Event
from . import calendar_views as cv
from .alerts import confirm_delete
from .inset import InsetGroup, inset_title
from .theme import icons, tokens
from .widgets import InspectorPanel, Segmented, Switch, glass_capsule

VIEWS = [("day", "일"), ("week", "주"), ("month", "월"), ("year", "년")]
DUTY_KEY = "schedule_duty_lane"        # 당번 줄: all · mine · hidden (per Mac)
DUTY_OPEN_KEY = "schedule_duty_lane_open"
DUTY_MODES = [("all", "모두"), ("mine", "내 차례만"), ("hidden", "숨기기")]
HIDDEN_KEY = "schedule_hidden_calendars"  # per Mac, like the sidebar's hidden tabs
VIEW_KEY = "schedule_view"


def _esc(t: str) -> str:
    import html
    return html.escape(t or "")


def ensure_calendar_permission(parent) -> bool:
    from ..integrations.gdrive import drive
    from .cloud import run_blocking

    if gcalendar.can_use():
        return True
    if QMessageBox.question(parent, "캘린더 권한",
                            "일정을 보고 고치려면 Google 계정으로 한 번 더 로그인해 ‘캘린더’ 권한을 허용해야 합니다. "
                            "지금 로그인할까요?") != QMessageBox.Yes:
        return False
    try:
        run_blocking(parent, drive.sign_in, "브라우저에서 로그인하고 캘린더 권한을 허용해 주세요…")
    except Exception as exc:  # noqa: BLE001
        QMessageBox.warning(parent, "Google 로그인", f"로그인하지 못했습니다.\n{exc}")
        return False
    return gcalendar.can_use()


def _assignee_label(ev: Event) -> str:
    if ev.assignee == "all":
        return "전체"
    return ev.assignee_name or ev.assignee


def _when(ev: Event) -> str:
    if ev.all_day:
        return "종일"
    s = ev.start if isinstance(ev.start, datetime) else None
    e = ev.end if isinstance(ev.end, datetime) else None
    if s is None:
        return ""
    s = s.astimezone()
    return f"{s:%H:%M}" + (f"–{e.astimezone():%H:%M}" if e else "")




class CalendarSettingsDialog(QDialog):
    def __init__(self, project, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QListWidget, QListWidgetItem
        from ..integrations import schedule_mac
        from .cloud import run_blocking

        self.project = project
        self.setWindowTitle("일정 · 캘린더 설정")
        self.resize(520, 520)
        lay = QVBoxLayout(self)
        info = QLabel("함께 보여 줄 Google 캘린더를 모두 체크하세요. 연구실 일정은 연구실 앱의 ‘전체 미팅’ 캘린더에 "
                      "들어가고, 담당자가 있는 일정은 그 사람의 달력으로 보입니다.")
        info.setWordWrap(True)
        lay.addWidget(info)
        cals = run_blocking(self, gcalendar.list_calendars, "캘린더 목록을 읽는 중…")
        chosen = {c["id"] for c in gcalendar.selected_calendars(project.setting("calendar"))}
        self.list = QListWidget()
        lab = gcalendar.lab_calendar(project.setting("calendar"))
        cals = [c for c in cals if lab is None or c["id"] != lab["id"]]  # 전체 미팅 is always shown
        for c in sorted(cals, key=lambda c: (not c["primary"], c["name"].lower())):
            it = QListWidgetItem("● " + c["name"] + ("  (내 기본 캘린더)" if c["primary"] else "")
                                 + ("" if c["writable"] else "  · 보기만 가능"))
            it.setData(Qt.UserRole, c)
            it.setForeground(QBrush(QColor(c.get("color") or tokens.raw("accent"))))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if c["id"] in chosen else Qt.Unchecked)
            self.list.addItem(it)
        self.list.itemChanged.connect(lambda _it: self._fill_default())
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("새 일정 기본 캘린더"))
        self.default = QComboBox()
        row.addWidget(self.default, 1)
        lay.addLayout(row)
        self._fill_default(gcalendar.default_calendar(project.setting("calendar")))
        self.here = QCheckBox("이 컴퓨터에서 일정 알림 메일 보내기 (5분마다 확인, 앱이 꺼져 있어도 동작)")
        self.here.setChecked(schedule_mac.reminders_installed())
        self.here.setEnabled(schedule_mac.supported())
        lay.addWidget(self.here)
        note = QLabel("알림 발송은 한 대의 컴퓨터에서만 켜 두면 됩니다. 보낸 알림은 일정에 기록되어 두 번 가지 않습니다.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _checked(self) -> list[dict]:
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.checkState() == Qt.Checked:
                c = it.data(Qt.UserRole)
                out.append({"id": c["id"], "name": c["name"], "color": c.get("color", ""),
                            "writable": c["writable"]})
        return out

    def _fill_default(self, want: str | None = None) -> None:
        want = want or (self.default.currentData() or {}).get("id")
        self.default.clear()
        lab = gcalendar.lab_calendar(self.project.setting("calendar"))
        for c in ([lab] if lab else []) + self._checked():
            if c["writable"]:
                self.default.addItem(c["name"], c)
                if c["id"] == want:
                    self.default.setCurrentIndex(self.default.count() - 1)

    def _save(self) -> None:
        from ..integrations import schedule_mac
        from .mail_ui import ensure_mail_permission

        cals = self._checked()
        old = dict(self.project.setting("calendar") or {})
        if not cals and not old.get("lab"):
            QMessageBox.information(self, "캘린더", "캘린더를 하나 이상 체크해 주세요.")
            return
        d = self.default.currentData()
        new = {"calendars": cals, "default": d["id"] if d else ""}
        if old.get("lab"):
            new["lab"] = old["lab"]
        self.project.set_setting("calendar", new)
        if schedule_mac.supported():
            if self.here.isChecked():
                if not ensure_mail_permission(self):
                    return
                schedule_mac.install_reminders()
                schedule_mac.mark_sender(self.project, True)
            elif schedule_mac.reminders_installed():
                schedule_mac.uninstall_reminders()
                schedule_mac.mark_sender(self.project, False)
        self.accept()


def _dot_icon(color: str) -> QIcon:
    s = tokens.space("icon-sm")
    pm = QPixmap(s * 2, s * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color or tokens.raw("accent")))
    d = tokens.space("space-2") + 2
    p.drawEllipse((s - d) / 2, (s - d) / 2, d, d)
    p.end()
    return QIcon(pm)


INSPECTOR_WIDTH = 340  # 일정 inspector box (design system inspector-width range 240–360)


def _value_width(w) -> int:
    """A date value field fits its longest text (hig-value: padding 8 each side)."""
    fm = w.fontMetrics()
    sample = "12월 31일 (수)"
    extra = tokens.space("space-4")  # the popup chevron
    # + space-3: the style's own frame and caret room, so the text is never clipped
    return fm.horizontalAdvance(sample) + 2 * tokens.space("space-2") + extra + tokens.space("space-3")


def _described(title: str, note: str) -> QWidget:
    """SettingsPane '설명 있는 토글 행': the title with its description under it, in the row."""
    box = QWidget()
    v = QVBoxLayout(box)
    v.setContentsMargins(0, tokens.space("space-2"), 0, tokens.space("space-2"))
    v.setSpacing(2)
    v.addWidget(QLabel(title))
    d = QLabel(note)
    d.setObjectName("rowNote")
    d.setWordWrap(True)
    v.addWidget(d)
    return box


def _ampm(t: QTime) -> str:
    h = t.hour()
    return f"{'오전' if h < 12 else '오후'} {h % 12 or 12}:{t.minute():02d}"


def _length_text(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return " ".join(x for x in (f"{h}시간" if h else "", f"{m}분" if m else "") if x) or "0분"


class _LengthDelegate(QStyledItemDelegate):
    """The 종료 list shows each choice's length after the time: '오전 10:00 (1시간)'."""

    def __init__(self, combo: "TimeSelect"):
        super().__init__(combo)
        self.combo = combo

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        ref = self.combo.reference
        if ref is not None:
            d = index.data(Qt.UserRole) - ref
            if d > 0:
                option.text += f" ({_length_text(d)})"


class TimeSelect(QComboBox):
    """Select (value + round cap) listing the day in 15-minute steps, 오전/오후 written out, so
    the half of the day is picked from the list rather than typed. A time off the 15-minute grid
    (e.g. 9:10 from Google) is kept as its own first choice. Typing digits jumps: 9 → 9:00,
    930 → 9:30, staying in the current 오전/오후 half for 1–11."""

    STEP = 15
    timeChanged = Signal(QTime)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.reference: int | None = None  # 종료: minutes of the start, to show lengths
        self.setProperty("timeSelect", True)  # base.qss: a scrolling list of 12, not a full-height menu
        self.setMaxVisibleItems(12)
        for m in range(0, 24 * 60, self.STEP):
            self.addItem(_ampm(QTime(m // 60, m % 60)), m)
        self._extra = False
        self._typed = ""
        self._typed_at = 0.0
        self.currentIndexChanged.connect(lambda _i: self.timeChanged.emit(self.time()))

    def time(self) -> QTime:
        m = self.currentData()
        return QTime(m // 60, m % 60) if m is not None else QTime(0, 0)

    def setTime(self, t: QTime) -> None:
        m = t.hour() * 60 + t.minute()
        if self._extra and self.itemData(0) != m:
            self.blockSignals(True)
            self.removeItem(0)
            self.blockSignals(False)
            self._extra = False
        i = self.findData(m)
        if i < 0:  # off the grid: its own choice at the top
            self.blockSignals(True)
            self.insertItem(0, _ampm(t), m)
            self.blockSignals(False)
            self._extra = True
            i = 0
        self.setCurrentIndex(i)

    def set_reference(self, start: QTime | None) -> None:
        self.reference = None if start is None else start.hour() * 60 + start.minute()

    def showPopup(self) -> None:
        # the popup is as wide as its longest line, lengths included
        fm = self.view().fontMetrics()
        opt = QStyleOptionViewItem()
        widest = 0
        for i in range(self.count()):
            self.view().itemDelegate().initStyleOption(opt, self.model().index(i, 0))
            widest = max(widest, fm.horizontalAdvance(opt.text))
        self.view().setMinimumWidth(widest + 3 * tokens.space("control-pad"))
        super().showPopup()

    def keyPressEvent(self, e) -> None:
        import time as _time
        ch = e.text()
        if not (ch.isdigit() and len(ch) == 1):
            return super().keyPressEvent(e)
        now = _time.monotonic()
        self._typed = (self._typed if now - self._typed_at < 1.0 else "") + ch
        self._typed_at = now
        digits = self._typed[-4:]
        h, m = (int(digits[:-2]), int(digits[-2:])) if len(digits) >= 3 else (int(digits), 0)
        if h > 23 or m > 59:
            self._typed = ch
            h, m = int(ch), 0
        if 1 <= h <= 11 and self.time().hour() >= 12:
            h += 12  # stay in 오후
        want = h * 60 + m
        best = min(range(self.count()), key=lambda i: (abs(self.itemData(i) - want), i))
        self.setCurrentIndex(best)


class EventInspector(QScrollArea):
    """The event inspector (tahoe inset groups): title and calendar, date and time with a 종일
    switch, repeat and mail alert, place and assignee, notes. 저장 is the one prominent
    button; 일정 삭제… is the red Delete button, leading, kept apart and confirmed.
    RegionLayout: a raised face beside the recessed canvas."""

    def __init__(self, page: "SchedulePage"):
        super().__init__()
        self.page = page
        self.ev: Event | None = None
        self.from_calendar = ""
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setObjectName("inspectorScroll")
        body = QWidget()
        body.setObjectName("inspector")
        self.setWidget(body)
        lay = QVBoxLayout(body)
        # the inspector box already pads 20 (RegionLayout); the page uses its whole width
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("gap-group"))

        # actions at the top (never at the window's bottom edge): 일정 · 취소 · 저장
        bar = QHBoxLayout()
        self.heading = QLabel("일정")
        self.heading.setObjectName("sectionTitle")
        self.cancel_btn = QPushButton("취소")
        self.cancel_btn.setObjectName("plain")
        self.cancel_btn.setToolTip("닫기 (esc)")
        self.cancel_btn.clicked.connect(self.page.close_inspector)
        self.save_btn = QPushButton("저장")
        self.save_btn.setObjectName("primary")
        self.save_btn.setToolTip("Google 캘린더에 저장합니다 (⌘S)")
        self.save_btn.clicked.connect(self._save)
        bar.addWidget(self.heading, 1)
        bar.addWidget(self.cancel_btn)
        bar.addWidget(self.save_btn)
        lay.addLayout(bar)
        self.readonly_note = QLabel("보기만 가능한 캘린더라 고칠 수 없습니다.")
        self.readonly_note.setObjectName("muted")
        self.readonly_note.setWordWrap(True)
        lay.addWidget(self.readonly_note)

        # SettingsPane cards: one card face on the box, no field boxes inside (borderless
        # text, value fields for dates); rows 40, label at the start, controls on one end line
        top = InsetGroup()
        title_row = QWidget()
        th = QHBoxLayout(title_row)
        th.setContentsMargins(0, 0, 0, 0)
        th.setSpacing(tokens.space("space-2"))
        self.cal_dot = QLabel()
        self.cal_dot.setFixedSize(tokens.space("icon-sm"), tokens.space("icon-sm"))
        self.title = QLineEdit()
        self.title.setPlaceholderText("새 일정")
        self.title.setObjectName("eventTitle")
        self.title.setProperty("inset", True)
        self.title.returnPressed.connect(self._save)
        th.addWidget(self.cal_dot)
        th.addWidget(self.title, 1)
        th.setSpacing(tokens.space("space-2") - tokens.space("space-1"))  # inset padding: text stays put
        self.title_row = top.add_widget(title_row, tall=True)
        self.cal = QComboBox()
        self.cal.currentIndexChanged.connect(self._paint_dot)
        top.add_row("캘린더", self.cal)
        self.kind = QComboBox()
        for key, label in people.KINDS:
            self.kind.addItem(label, key)
        self.kind.setToolTip("휴가는 출퇴근 기록에 반영됩니다 (연차 = 휴가, 오전 반차 = 출근)")
        self.kind.currentIndexChanged.connect(self._kind_changed)
        top.add_row("종류", self.kind)
        self.leave = Segmented(people.LEAVES)
        self.leave.set_current("full")
        self.leave.changed.connect(self._leave_changed)
        self._leave_key = "full"
        self.leave_row = top.add_row("휴가", self.leave)
        self.kind_group = top
        lay.addWidget(top)

        # 사람: a person's events show in that person's calendar (구성원 in the list)
        who_card = InsetGroup()
        from .widgets import PeoplePicker
        self.assignee = PeoplePicker(inline_add=False)
        self.assignee.setToolTip("고른 사람마다 그 사람의 달력에 보입니다 · 아무도 없으면 전체 미팅")
        self.assignee.changed.connect(self._person_changed)
        people_row = QWidget()
        pv = QVBoxLayout(people_row)
        pv.setContentsMargins(0, tokens.space("space-2"), 0, tokens.space("space-3"))
        pv.setSpacing(tokens.space("space-2"))
        ph = QHBoxLayout()
        ph.setContentsMargins(0, 0, 0, 0)
        ph.addWidget(QLabel("사람"), 1)
        ph.addWidget(self.assignee.add_btn)
        pv.addLayout(ph)
        pv.addWidget(self.assignee)
        who_card.add_widget(people_row, tall=True)
        # 전체 미팅 even with people: they become its 담당, the event stays lab-wide
        self.all_hands = Switch()
        self.all_hands.setAccessibleName("전체 미팅")
        self.all_hands.setToolTip("켜면 고른 사람이 있어도 연구실 전체 일정이고, 메일 알림은 구성원 모두에게 갑니다")
        self.all_hands.toggled.connect(self._all_hands_changed)
        self.all_hands_row = who_card.add_row(
            _described("전체 미팅", "켜면 고른 사람이 있어도 연구실 전체 일정이에요. 고른 사람은 ‘담당’으로 표시돼요."),
            self.all_hands)
        self.who_card = who_card
        lay.addWidget(who_card)
        self.leave_note = QLabel()
        self.leave_note.setObjectName("muted")
        self.leave_note.setWordWrap(True)
        self.leave_note.setContentsMargins(tokens.space("row-pad"), 0, 0, 0)
        lay.addWidget(self.leave_note)

        lay.addWidget(inset_title("날짜 및 시간"))
        when = InsetGroup()
        self.all_day = Switch()
        self.all_day.setAccessibleName("종일")
        self.all_day.toggled.connect(self._all_day)
        when.add_row("종일", self.all_day)
        self.start_d, self.start_t = QDateEdit(), TimeSelect()
        self.end_d, self.end_t = QDateEdit(), TimeSelect()
        self.end_t.setItemDelegate(_LengthDelegate(self.end_t))
        self.start_t.setAccessibleName("시작 시간")
        self.end_t.setAccessibleName("종료 시간")
        ko = QLocale(QLocale.Korean, QLocale.SouthKorea)
        for d in (self.start_d, self.end_d):
            d.setCalendarPopup(True)
            d.setDisplayFormat("M월 d일 (ddd)")
            d.setLocale(ko)
            d.setProperty("valueField", True)  # hig-value: filled 22, radius 6, no border
            d.setFixedWidth(_value_width(d))  # the box is wide enough for the whole text
        self.start_t.timeChanged.connect(self._keep_length)
        self.start_d.dateChanged.connect(self._keep_length)
        self.end_t.timeChanged.connect(self._end_moved)
        self.end_d.dateChanged.connect(self._end_moved)
        when.add_row("시작", self.start_d, self.start_t)
        when.add_row("종료", self.end_d, self.end_t)
        self.repeat = QComboBox()
        for key, label in REPEAT_CHOICES:
            self.repeat.addItem(label, key)
        self.repeat_row = when.add_row("반복", self.repeat)
        self.repeat_note = QLabel("반복 일정 · 이 일정만 바뀝니다")
        self.repeat_note.setObjectName("muted")
        self.repeat_note_row = when.add_row("반복", self.repeat_note)
        self.more = when
        lay.addWidget(when)

        alerts = InsetGroup()
        self.notify = QComboBox()
        for minutes, label in NOTIFY_CHOICES:
            self.notify.addItem(label, minutes)
        self.notify.setToolTip("담당자(전체 미팅이면 구성원 모두)에게 시작 전에 한 번 메일을 보냅니다")
        alerts.add_row("메일 알림", self.notify)
        # who sends the mail: one line under the row instead of a popup after saving
        sender_row = QWidget()
        sh = QVBoxLayout(sender_row)
        sh.setContentsMargins(0, 0, 0, tokens.space("space-2"))
        sh.setSpacing(tokens.space("space-1"))
        self.sender_note = QLabel()
        self.sender_note.setObjectName("rowNote")
        self.sender_note.setWordWrap(True)
        sh.addWidget(self.sender_note)
        self.sender_btn = QPushButton("이 Mac에서 보내기…")
        self.sender_btn.setObjectName("plain")
        self.sender_btn.clicked.connect(self._send_here)
        sh.addWidget(self.sender_btn, 0, Qt.AlignLeft)
        self.sender_row = alerts.add_widget(sender_row, tall=True)
        self.sender_row.setProperty("sep", False)  # it belongs to the 메일 알림 row above
        self.notify.currentIndexChanged.connect(lambda _i: self._show_sender())
        self.att_exclude = Switch()
        self.att_exclude.setToolTip("켜면 이 일정이 있는 날은 출퇴근 기록의 출근일·지각 계산에서 빠집니다")
        alerts.add_row(_described("출퇴근 기록에서 제외",
                                  "켜면 이 일정이 있는 날(여러 날이면 모두)은 출퇴근 기록에서 빠집니다."),
                       self.att_exclude)
        lay.addWidget(alerts)

        notes = InsetGroup()
        self.location = QLineEdit()
        self.location.setPlaceholderText("장소 추가")
        self.location.setProperty("inset", True)
        notes.add_row("장소", self.location, expand=True)
        self.desc = QTextEdit()
        self.desc.setAcceptRichText(False)
        self.desc.setPlaceholderText("메모 및 URL")
        self.desc.setProperty("inset", True)
        self.desc.setFixedHeight(3 * tokens.space("row"))
        memo = QWidget()
        mv = QVBoxLayout(memo)
        mv.setContentsMargins(0, tokens.space("space-1"), 0, tokens.space("space-1"))
        mv.addWidget(self.desc)
        notes.add_widget(memo, tall=True)
        lay.addWidget(notes)

        links = QHBoxLayout()
        links.setContentsMargins(0, tokens.space("space-2"), 0, 0)
        self.open_btn = QPushButton("Google 캘린더에서 열기")
        self.open_btn.setObjectName("plain")
        self.open_btn.clicked.connect(self._open_web)
        self.del_btn = QPushButton("일정 삭제…")
        self.del_btn.setObjectName("destructive")
        icons.set_icon(self.del_btn, "trash")
        self.del_btn.clicked.connect(lambda: self.page.delete_event(self.ev))
        links.addWidget(self.del_btn)  # Delete: leading, never the trailing slot
        links.addStretch(1)
        links.addWidget(self.open_btn)
        lay.addLayout(links)
        lay.addStretch(1)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save, context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence("Escape"), self, activated=self.page.close_inspector,
                  context=Qt.WidgetWithChildrenShortcut)

    # ---- filling -------------------------------------------------------------------
    def show_event(self, ev: Event) -> None:
        self.ev = ev
        self.from_calendar = ev.calendar_id
        project = self.page.project
        new = not ev.id
        self.heading.setText("새 일정" if new else "일정")
        self.title.setText(ev.title)
        self.cal.blockSignals(True)
        self.cal.clear()
        for c in self.page.calendars():
            if c.get("writable", True) or c["id"] == ev.calendar_id:
                self.cal.addItem(_dot_icon(c.get("color", "")), c.get("name") or c["id"], c)
        want = ev.calendar_id or gcalendar.default_calendar(project.setting("calendar") if project else None)
        idx = next((i for i in range(self.cal.count()) if self.cal.itemData(i)["id"] == want), 0)
        self.cal.setCurrentIndex(max(0, idx))
        self.cal.blockSignals(False)
        self.cal.currentIndexChanged.emit(self.cal.currentIndex())  # fit the select, paint the dot
        s, e = cv.span(ev)
        if ev.all_day:
            e = e - timedelta(days=1)
        self._loading = True
        self.all_day.setChecked(ev.all_day)
        self.start_d.setDate(QDate(s.year, s.month, s.day))
        self.start_t.setTime(QTime(s.hour, s.minute))
        self.end_d.setDate(QDate(e.year, e.month, e.day))
        self.end_t.setTime(QTime(e.hour, e.minute) if not ev.all_day else QTime(s.hour + 1 if s.hour < 23 else 23, 0))
        self._length = (cv.span(ev)[1] - cv.span(ev)[0]) if not ev.all_day else timedelta(hours=1)
        self._loading = False
        self._show_lengths()
        self._all_day(ev.all_day)
        self.repeat.setCurrentIndex(max(0, self.repeat.findData(ev.repeat)))
        self.repeat_row.setVisible(new)
        self.repeat_note_row.setVisible(bool(ev.recurring_id))
        self.more.restripe()
        self.notify.setCurrentIndex(max(0, self.notify.findData(ev.notify_min)))
        self._show_sender()
        self.location.setText(ev.location)
        self._loading = True
        members = project.members() if project else []
        self.assignee.set_choices(people.names(members), self.page.person_color)
        who = people.persons_of(ev, members)
        if not who and new and self.page.new_person:  # a new event from a person's calendar
            who = [self.page.new_person]
        self.assignee.set_people(who)
        self._all_hands_on = people.is_all(ev) and bool(who)
        self.kind.setCurrentIndex(max(0, self.kind.findData(people.kind_of(ev))))
        self._leave_key = people.leave_of(ev) or "full"
        self.leave.set_current(self._leave_key)
        self._loading = False
        self._kind_changed()
        self._sync_all_hands()
        self.desc.setPlainText(ev.description)
        self.att_exclude.setChecked(str((ev.extra or {}).get(EXCLUDE_KEY, "")) == "1")  # new: off
        writable = self.page.writable(ev)
        for w in (self.title, self.cal, self.all_day, self.start_d, self.start_t, self.end_d, self.end_t,
                  self.repeat, self.notify, self.location, self.assignee, self.desc, self.att_exclude,
                  self.kind, self.leave):
            w.setEnabled(writable)
        self._sync_all_hands()
        self.readonly_note.setVisible(not writable)
        self.save_btn.setVisible(writable)
        self.cancel_btn.setText("취소" if writable else "닫기")
        self.del_btn.setVisible(writable and not new)
        self.open_btn.setVisible(bool(ev.html_link))
        if new:
            self.title.setFocus()
            self.title.selectAll()

    def _paint_dot(self, *_a) -> None:
        data = self.cal.currentData() or {}
        self.cal_dot.setPixmap(_dot_icon(data.get("color", "")).pixmap(tokens.space("icon-sm")))

    # ---- 종류 · 사람 · 휴가 -----------------------------------------------------------------
    def kind_key(self) -> str:
        return self.kind.currentData() or ""

    def _persons(self) -> list[str]:
        return self.assignee.people()

    def _person_name(self) -> str:
        got = self._persons()
        return got[0] if got else ""

    def _kind_changed(self, *_a) -> None:
        k = self.kind_key()
        leave = k == "leave"
        self.leave_row.setVisible(leave)
        self.kind_group.restripe()
        if leave and not getattr(self, "_loading", False):
            self.all_day.setChecked(True)  # 휴가 is by the day: no times
        if k == "class" and not getattr(self, "_loading", False) and self.repeat_row.isVisible() \
                and not self.repeat.currentData():
            i = self.repeat.findData("weekly")
            if i >= 0:
                self.repeat.setCurrentIndex(i)
        writable = self.page.writable(self.ev) if self.ev is not None else True
        self.all_day.setEnabled(writable and not leave)
        self._update_leave_note()
        self._sync_all_hands()

    def _leave_changed(self, key: str) -> None:
        self._leave_key = key
        if key in ("am", "pm"):  # a half day is one day
            self.end_d.setDate(self.start_d.date())
        self._update_leave_note()

    def _person_changed(self, *_a) -> None:
        self._update_leave_note()
        self._sync_all_hands()

    def _all_hands_changed(self, on: bool) -> None:
        if not getattr(self, "_syncing_all", False) and self._persons():
            self._all_hands_on = on  # remembered only while people are chosen
            self._show_sender()

    def _sync_all_hands(self) -> None:
        """Nobody chosen: 전체 미팅, on and locked. People chosen: the user's choice
        (off by default). 휴가 is always one person's: the row is hidden."""
        if not hasattr(self, "all_hands"):
            return
        anyone = bool(self._persons())
        self._syncing_all = True
        self.all_hands.setChecked(getattr(self, "_all_hands_on", False) if anyone else True)
        self._syncing_all = False
        writable = self.page.writable(self.ev) if self.ev is not None else True
        self.all_hands.setEnabled(writable and anyone)
        self.all_hands_row.setVisible(self.kind_key() != "leave")
        self.who_card.restripe()
        self._show_sender()

    def all_hands_on(self) -> bool:
        return bool(self._persons()) and self.kind_key() != "leave" and self.all_hands.isChecked()

    def _update_leave_note(self) -> None:
        if self.kind_key() != "leave":
            self.leave_note.setVisible(False)
            return
        who = ", ".join(self._persons()) or "사람을 고르세요 ·"
        text = {"full": f"{who} 연차 · 이날은 출퇴근 기록에서 ‘휴가’로 셉니다 (출근·지각·근무일에서 빠짐).",
                "am": f"{who} 오전 반차 · 출근으로 세고, 오후에 찍어도 지각이 아닙니다.",
                "pm": f"{who} 오후 반차 · 평소처럼 출근 시간에 맞춰 찍어야 합니다."}[self._leave_key]
        self.leave_note.setText(text)
        self.leave_note.setVisible(True)

    def _show_sender(self) -> None:
        """'이 Mac에서 보내요' / '‘연구실 Mac mini’에서 보내요' / none yet + a button. Hidden for 알림 없음."""
        from ..integrations import schedule_mac
        project = self.page.project
        on = bool(self.notify.currentData()) and schedule_mac.supported()
        self.sender_row.setVisible(on)
        if not on:
            return
        who = schedule_mac.sender(project)
        if who == "here":
            text = "이 Mac에서 보내요."
        elif who == "other":
            name = ((project.setting(schedule_mac.HOST_KEY) if project else None) or {}).get("name", "다른 컴퓨터")
            text = f"‘{name}’에서 보내요."
        else:
            text = "아직 알림을 보내는 컴퓨터가 없어요."
        everyone = not self._persons() or self.all_hands_on()
        self.sender_note.setText(("구성원 모두에게 · " if everyone else "담당자에게 · ") + text)
        self.sender_btn.setVisible(who == "none" and self.page.writable(self.ev) if self.ev else False)

    def _send_here(self) -> None:
        """Turn this Mac's alert sender on right here (the same switch as 캘린더 설정)."""
        from ..integrations import schedule_mac
        from .mail_ui import ensure_mail_permission
        if not ensure_mail_permission(self):
            return
        try:
            schedule_mac.install_reminders()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "메일 알림", f"이 Mac에서 켜지 못했습니다.\n{exc}")
            return
        schedule_mac.mark_sender(self.page.project, True)
        self._show_sender()

    def _all_day(self, on: bool) -> None:
        self.start_t.setVisible(not on)
        self.end_t.setVisible(not on)

    def _keep_length(self) -> None:
        """Moving the start moves the end with it, like Calendar."""
        if getattr(self, "_loading", False) or self.all_day.isChecked():
            return
        s = datetime.combine(self.start_d.date().toPython(), self.start_t.time().toPython())
        e = s + getattr(self, "_length", timedelta(hours=1))
        self._loading = True  # moving the end here keeps the length
        self.end_d.setDate(QDate(e.year, e.month, e.day))
        self.end_t.setTime(QTime(e.hour, e.minute))
        self._loading = False
        self._show_lengths()

    def _end_moved(self) -> None:
        """Picking a new end changes the length that moving the start keeps."""
        self._show_lengths()
        if getattr(self, "_loading", False) or self.all_day.isChecked():
            return
        s = datetime.combine(self.start_d.date().toPython(), self.start_t.time().toPython())
        e = datetime.combine(self.end_d.date().toPython(), self.end_t.time().toPython())
        if e > s:
            self._length = e - s

    def _show_lengths(self) -> None:
        """The 종료 list shows lengths only when it ends on the start's day."""
        same = self.start_d.date() == self.end_d.date()
        self.end_t.set_reference(self.start_t.time() if same else None)

    def _open_web(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if self.ev and self.ev.html_link:
            QDesktopServices.openUrl(QUrl(self.ev.html_link))

    # ---- saving --------------------------------------------------------------------
    def _save(self) -> None:
        ev = self.ev
        if ev is None or not self.page.writable(ev):
            return
        kind = self.kind_key()
        if kind == "leave" and not self._person_name():
            QMessageBox.information(self, "일정", "휴가는 누구의 휴가인지 ‘사람’을 골라 주세요.")
            self.assignee.setFocus()
            return
        if kind == "leave" and not self.title.text().strip():  # e.g. "정새봄 연차"
            self.title.setText(f"{self._person_name()} {people.LEAVE_LABELS[self._leave_key]}")
        if not self.title.text().strip():
            self.title.setProperty("invalid", True)
            self.title.style().polish(self.title)
            self.title.setPlaceholderText("제목을 적어 주세요")
            self.title.setFocus()
            return
        if self.cal.count() == 0:
            if not self.page.ensure_lab_calendar():
                return
            self.show_event_keep()
            if self.cal.count() == 0:
                return
        all_day = self.all_day.isChecked() or kind == "leave"
        sd, ed = self.start_d.date().toPython(), self.end_d.date().toPython()
        if kind == "leave" and self._leave_key in ("am", "pm"):
            ed = sd
        if all_day:
            s, e = sd, max(ed, sd)
        else:
            s = datetime.combine(sd, self.start_t.time().toPython()).astimezone()
            e = datetime.combine(ed, self.end_t.time().toPython()).astimezone()
            if e <= s:
                QMessageBox.information(self, "일정", "종료 시간이 시작보다 빠릅니다.")
                return
        out = Event(**ev.__dict__)
        c = self.cal.currentData()
        out.calendar_id, out.calendar_name, out.color = c["id"], c.get("name", ""), c.get("color", "")
        out.title = self.title.text().strip()
        out.all_day = all_day
        out.start, out.end = s, e
        out.location = self.location.text().strip()
        out.description = self.desc.toPlainText().strip()
        out.extra = dict(ev.extra or {})
        # "0" rather than removing: a patch keeps private properties it is not given
        out.extra[EXCLUDE_KEY] = "1" if self.att_exclude.isChecked() else "0"
        out.extra[people.KIND_KEY] = kind
        out.extra[people.LEAVE_KEY] = self._leave_key if kind == "leave" else ""
        out.extra[people.ALL_KEY] = "1" if self.all_hands_on() else "0"
        out.repeat = self.repeat.currentData() if not ev.id else ""
        old_alert = (ev.assignee, ev.notify_min, people.is_all(ev))
        members = self.page.members()
        chosen = self._persons()
        out.notify_min = self.notify.currentData()
        if chosen:
            out.assignee, out.assignee_name = people.assignees_for(members, chosen)
        else:  # 전체 미팅: an alert goes to everyone
            out.assignee, out.assignee_name = ("all", "전체") if out.notify_min else ("", "")
        if (out.assignee, out.notify_min, people.is_all(out)) != old_alert:
            out.notified = ""  # alert changed: send again
        self.title.setProperty("invalid", False)
        self.title.style().polish(self.title)
        if kind == "leave" and len(chosen) > 1:  # 휴가 is counted per person: one event each
            batch = []
            for i, n in enumerate(chosen):
                one = Event(**out.__dict__)
                one.extra = dict(out.extra)
                one.assignee, one.assignee_name = people.assignees_for(members, [n])
                one.title = f"{n} {people.LEAVE_LABELS[self._leave_key]}" if out.title.startswith(chosen[0]) else out.title
                if i:
                    one.id, one.html_link, one.recurring_id = "", "", ""
                batch.append(one)
            self.page.save_events(batch, self.from_calendar)
            return
        self.page.save_event(out, self.from_calendar)

    def show_event_keep(self) -> None:
        """Refill the 캘린더 list (e.g. after 전체 미팅 was made), keeping what was typed."""
        cur = self.cal.currentData()
        self.cal.clear()
        for c in self.page.calendars():
            if c.get("writable", True):
                self.cal.addItem(_dot_icon(c.get("color", "")), c.get("name") or c["id"], c)
        project = self.page.project
        want = (cur or {}).get("id") or gcalendar.default_calendar(project.setting("calendar") if project else None)
        idx = next((i for i in range(self.cal.count()) if self.cal.itemData(i)["id"] == want), 0)
        self.cal.setCurrentIndex(max(0, idx))


class SchedulePage(QWidget):
    open_work = Signal(str)  # a 업무 task was opened: show its project in the Work tab
    open_reservation = Signal(str)  # a 장비 예약 booking was opened: show it in its tab

    def __init__(self, parent=None):
        super().__init__(parent)
        self.work = None  # WorkController: its tasks are shown as the 업무 calendar
        self.new_person = ""  # a new event starts on this person's calendar (only one shown)
        self.reservations = lambda: None  # () -> ReservationBoard: bookings shown as 장비 예약
        self.project = None
        self.events: list[Event] = []
        self.draft: Event | None = None      # a new event being added (not saved yet)
        self.current: Event | None = None
        self.day = date.today()               # the date the view is on
        data = app_settings.load_settings()
        self.view = data.get(VIEW_KEY, "week") if data.get(VIEW_KEY) in dict(VIEWS) else "week"
        self._loaded: tuple | None = None     # (calendar ids, first day, last day)

        root = QVBoxLayout(self)
        m = tokens.space("margin")
        root.setContentsMargins(m, tokens.space("space-2"), m, m)  # inside the canvas box
        root.setSpacing(tokens.space("gap-group"))

        # one row (SC5): [목록] 2026년 12월 · [일 주 월 년] · status · [‹ 오늘 ›] · [＋ 이미지 ⟳ ⚙]
        bar = QHBoxLayout()
        bar.setSpacing(tokens.space("space-3"))
        self.list_btn = icons.set_icon(QPushButton(), "sidebar.left", "캘린더 목록 보기/숨기기 (⌥⌘S)")
        self.list_btn.clicked.connect(self.toggle_list)
        self.add_btn = icons.set_icon(QPushButton(), "plus", "새 일정 (⌘N)")
        self.add_btn.clicked.connect(lambda: self.new_event())
        self.image_btn = icons.set_icon(QPushButton(), "photo.on.rectangle",
                                        "일정표 이미지에서 가져오기… (⇧⌘I) · 달력에 끌어다 놓거나 ⌘V로 붙여넣어도 됩니다")
        self.image_btn.clicked.connect(self.import_image_file)
        bar.addWidget(glass_capsule(self.list_btn))
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = QLabel()
        self.title.setObjectName("calendarTitle")
        self.title.setTextFormat(Qt.RichText)
        self.subtitle = QLabel()
        self.subtitle.setObjectName("calendarSubtitle")
        self.subtitle.setVisible(False)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        bar.addLayout(titles)
        bar.addStretch(1)
        self.seg = Segmented(VIEWS)
        self.seg.changed.connect(self.set_view)
        for key, label in VIEWS:
            self.seg.buttons[key].setToolTip(f"{label} 단위로 보기")
        bar.addWidget(self.seg)
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        bar.addWidget(self.status, 1)
        # 당번 줄: a view switch (SegmentedControl) at the header's end, day and week views only
        self.duty_label = QLabel("▼ 당번")
        self.duty_label.setObjectName("toolbarSubtitle")
        self.duty_label.setCursor(Qt.PointingHandCursor)
        self.duty_label.setToolTip("당번 줄 접기 · 펼치기")
        self.duty_label.installEventFilter(self)
        bar.addWidget(self.duty_label)
        self.duty_seg = Segmented(DUTY_MODES)
        self.duty_seg.setToolTip("당번 줄: 모두 · 내 차례만 · 숨기기")
        self.duty_seg.changed.connect(self.set_duty_mode)
        bar.addWidget(self.duty_seg)
        prev_btn = icons.set_icon(QPushButton(), "chevron.left", "이전 (⌘←)")
        prev_btn.clicked.connect(lambda: self.step(-1))
        today_btn = QPushButton("오늘")
        today_btn.setToolTip("오늘로 가기 (⌘T)")
        today_btn.clicked.connect(self.go_today)
        next_btn = icons.set_icon(QPushButton(), "chevron.right", "다음 (⌘→)")
        next_btn.clicked.connect(lambda: self.step(1))
        bar.addWidget(glass_capsule(prev_btn, today_btn, next_btn))
        self.reload_btn = icons.set_icon(QPushButton(), "arrow.clockwise", "일정 새로고침 (⌥⌘R)")
        self.reload_btn.clicked.connect(lambda: self.load(force=True))
        self.settings_btn = icons.set_icon(QPushButton(), "gearshape", "캘린더 설정… (⌥⌘,)")
        self.settings_btn.clicked.connect(self.edit_settings)
        bar.addWidget(glass_capsule(self.add_btn, self.image_btn, self.reload_btn, self.settings_btn))
        root.addLayout(bar)

        # body: calendar list + mini month | view | inspector
        body = QHBoxLayout()
        body.setSpacing(tokens.space("gap-group"))
        self.side = QWidget()
        self.side.setFixedWidth(tokens.space("sidebar-width") - tokens.space("gap-section"))
        sl = QVBoxLayout(self.side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(tokens.space("gap-group"))
        # SC6: the mini month on top (nothing important at the bottom edge), then the lists
        self.mini = cv.MiniMonth()
        self.mini.date_clicked.connect(self.go_date)
        sl.addWidget(self.mini)
        self.cal_list = cv.CalendarList()
        self.cal_list.toggled.connect(self._visibility_changed)
        self.cal_list.person_menu.connect(self._person_menu)
        sl.addWidget(self.cal_list)
        sl.addStretch(1)
        body.addWidget(self.side)

        self.stack = QStackedWidget()
        self.time_view = cv.TimeView()
        self.month_view = cv.MonthGrid()
        self.year_view = cv.YearGrid()
        for w in (self.time_view, self.month_view, self.year_view):
            self.stack.addWidget(w)
        for v in self.time_view.views() + [self.month_view, self.year_view]:
            v.writable = self.writable
            v.selected.connect(self.select)
            v.opened.connect(self.open_event)
            v.create.connect(self.new_event_at)
            v.moved.connect(self.move_event)
            v.day_opened.connect(lambda d: (self.go_date(d), self.set_view("day")))
        self.time_view.header.day_clicked.connect(lambda d: (self.go_date(d), self.set_view("day")))
        self.time_view.duty.set_open(bool(app_settings.load_settings().get(DUTY_OPEN_KEY, True)))
        self.duty_label.setText(("▼ " if self.time_view.duty.open else "▶ ") + "당번")
        self.time_view.duty.toggled.connect(self._duty_open)
        self.month_view.day_clicked.connect(self._month_day)
        self.year_view.month_opened.connect(lambda d: (self.go_date(d), self.set_view("month")))
        body.addWidget(self.stack, 1)
        self.drop_note = QLabel("여기에 놓으면 일정표를 읽습니다\nPNG · JPG · HEIC 이미지", self.stack)
        self.drop_note.setObjectName("dropTarget")
        self.drop_note.setAlignment(Qt.AlignCenter)
        self.drop_note.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.drop_note.hide()
        self.setAcceptDrops(True)

        # right: inspector (mini month above it in the day view, like Calendar)
        # in the window's inspector box (RegionLayout boxes), which pads and paints it
        self.right = self.inspector_panel = InspectorPanel(wanted=False)
        rl = QVBoxLayout(self.right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(tokens.space("gap-group"))
        self.day_mini = cv.MiniMonth()
        self.day_mini.date_clicked.connect(self.go_date)
        rl.addWidget(self.day_mini)
        self.inspector = EventInspector(self)
        rl.addWidget(self.inspector, 1)
        self.empty_note = QLabel("일정을 고르면 여기에서 보고 고칠 수 있습니다.\n빈 시간을 끌거나 두 번 누르면 새 일정을 만듭니다.")
        self.empty_note.setObjectName("muted")
        self.empty_note.setWordWrap(True)
        self.empty_note.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        rl.addWidget(self.empty_note, 1)
        # the box is this app's inspector width (340, inside the design system's 240–360);
        # its own padding (margin 20) is outside the panel
        self.right.setFixedWidth(INSPECTOR_WIDTH - 2 * tokens.space("margin"))
        root.addLayout(body, 1)

        ctx = Qt.WidgetWithChildrenShortcut
        # ⌘N: the window's 파일 › 새로 만들기 (the current tab's 새 …) opens new_event here (2026-12-10)
        QShortcut(QKeySequence("Ctrl+T"), self, activated=self.go_today, context=ctx)
        QShortcut(QKeySequence("Ctrl+Left"), self, activated=lambda: self.step(-1), context=ctx)
        QShortcut(QKeySequence("Ctrl+Right"), self, activated=lambda: self.step(1), context=ctx)
        QShortcut(QKeySequence("Backspace"), self, activated=self._delete_key, context=ctx)
        QShortcut(QKeySequence("Ctrl+Alt+S"), self, activated=self.toggle_list, context=ctx)
        QShortcut(QKeySequence("Ctrl+Alt+R"), self, activated=lambda: self.load(force=True), context=ctx)
        QShortcut(QKeySequence("Ctrl+Alt+,"), self, activated=self.edit_settings, context=ctx)
        # ⌘V with a picture on the clipboard: only over the calendar views (text fields keep ⌘V)
        QShortcut(QKeySequence.Paste, self.stack, activated=self.paste_image, context=ctx)
        self.seg.set_current(self.view)
        self.side.setVisible(data.get("schedule_list", True))
        self._apply_view()

    # ---- data ------------------------------------------------------------------------
    def set_project(self, project) -> None:
        self.project = project
        self._loaded = None
        self.events, self.draft, self.current = [], None, None
        self.cal_list.set_calendars(self._cal_entries(), self._hidden())

    def calendars(self) -> list[dict]:
        return gcalendar.selected_calendars(self.project.setting("calendar") if self.project else None)

    # ---- 업무 (Work) tasks as a calendar of their own ---------------------------------------
    WORK_CAL = {"id": "work", "name": "업무", "color": "", "writable": True}

    def members(self) -> list[dict]:
        return self.project.members() if self.project else []

    def person_color(self, name: str) -> str:
        return tokens.color(people.color_name(self.members(), name)).name()

    def _cal_entries(self) -> list[dict]:
        """Google 캘린더 (the chosen ones) · 구성원 (one calendar per member, me first) ·
        연구실 앱 (당번 업무, 장비 예약)."""
        cals = [dict(c, group="Google 캘린더") for c in self.calendars() if not c.get("lab")]
        me = people.current_user()
        names = people.names(self.members())
        names.sort(key=lambda n: n != me)  # my calendar on top
        for n in names:
            cals.append({"id": people.person_key(n), "name": n, "color": self.person_color(n), "group": "구성원",
                         "person": n, "badge": "나" if n == me else "",
                         "tip": f"{n}의 휴가·수업·공식 일정·개인 미팅과 당번 · 우클릭: 색 바꾸기, 이 사람만 보기"})
        lab = self.lab_calendar()
        if lab is not None:
            cals.append(dict(lab, group="연구실 앱", tip=f"담당자가 없는 연구실 일정 · Google 캘린더 ‘{gcalendar.LAB_NAME}’"))
        if self.work is not None and self.work.projects():
            cals.append(dict(self.WORK_CAL, name="당번 업무", color=tokens.color("gray").name(), group="연구실 앱",
                             tip="업무 탭의 당번·업무 · 담당자 달력 색으로 보입니다"))
        board = self.reservations()
        if board is not None and board.equipment():
            cals.append(dict(self.RES_CAL, color=tokens.color("orange").name(), group="연구실 앱"))
        return cals

    def _person_menu(self, cal: dict, pos) -> None:
        from PySide6.QtWidgets import QMenu
        name = cal.get("person", "")
        menu = QMenu(self)
        menu.addAction("이 사람만 보기", lambda: self._only_person(name))
        menu.addAction("모든 구성원 보기", lambda: self._only_person(""))
        colors = menu.addMenu("색 바꾸기")
        cur = people.color_name(self.members(), name)
        for c in people.PALETTE:
            a = colors.addAction(_dot_icon(tokens.color(c).name()), c, lambda c=c: self._set_person_color(name, c))
            a.setCheckable(True)
            a.setChecked(c == cur)
        menu.exec(pos)

    def _only_person(self, name: str) -> None:
        hidden = set(self._hidden())
        for n in people.names(self.members()):
            k = people.person_key(n)
            if not name or n == name:
                hidden.discard(k)
            else:
                hidden.add(k)
        data = app_settings.load_settings()
        data[HIDDEN_KEY] = sorted(hidden)
        app_settings.save_settings(data)
        self.cal_list.set_calendars(self._cal_entries(), self._hidden())
        self._refresh_views()

    def _set_person_color(self, name: str, color: str) -> None:
        """A person's color is shared (settings JSON members), so every Mac shows the same."""
        members = [dict(m) for m in self.members()]
        for m in members:
            if (m.get("name") or m.get("email", "")) == name:
                m["color"] = color
        self.project.set_members(members)
        self.cal_list.set_calendars(self._cal_entries(), self._hidden())
        self._refresh_views()

    RES_CAL = {"id": "reservations", "name": "장비 예약", "color": "", "writable": True}

    @staticmethod
    def is_work(ev: Event | None) -> bool:
        """업무 tasks and 장비 예약 bookings: edited in their own tabs, not in Google Calendar."""
        return ev is not None and ev.calendar_id in ("work", "reservations")

    def work_changed(self) -> None:
        self.cal_list.set_calendars(self._cal_entries(), self._hidden())
        if self.current is not None and self.is_work(self.current):
            self.current = None
        self._refresh_views()

    def calendar_id(self) -> str:
        return ",".join(c["id"] for c in self.calendars())

    def writable(self, ev: Event) -> bool:
        if not ev.calendar_id and not ev.id:
            return True
        return next((c.get("writable", True) for c in self.calendars() if c["id"] == ev.calendar_id), True)

    @staticmethod
    def _hidden() -> set[str]:
        return set(app_settings.load_settings().get(HIDDEN_KEY, []))

    def _visibility_changed(self) -> None:
        data = app_settings.load_settings()
        data[HIDDEN_KEY] = sorted(self.cal_list.hidden())
        app_settings.save_settings(data)
        self._refresh_views()

    def visible_events(self) -> list[Event]:
        """A person's events (휴가 · 수업 · …, also 당번) follow that person's checkbox and color;
        the rest follow their calendar's checkbox."""
        hidden = self._hidden()
        members = self.members()
        member_names = set(people.names(members))
        cal_color = {c["id"]: c.get("color", "") for c in self.calendars()}
        out = []
        for e in self.events:
            mine = [n for n in people.persons_of(e, members) if n in member_names]
            if mine and people.is_all(e):
                # 전체 미팅 with 담당 people: the lab calendar's block, a dot per 담당; shown
                # while the calendar or any of the people is switched on
                shown = [n for n in mine if people.person_key(n) not in hidden]
                if e.calendar_id in hidden and not shown:
                    continue
                e.color = cal_color.get(e.calendar_id, e.color)
                e.dots = [self.person_color(n) for n in mine]
                out.append(e)
                continue
            if mine:
                shown = [n for n in mine if people.person_key(n) not in hidden]
                if not shown:
                    continue
                if len(shown) == 1:  # one person: that person's color
                    e.color = self.person_color(shown[0])
                    e.dots = []
                else:  # several: one block in its calendar's color, a dot per person
                    e.color = cal_color.get(e.calendar_id, e.color)
                    e.dots = [self.person_color(n) for n in shown]
                out.append(e)
                continue
            if e.calendar_id in hidden:
                continue
            e.color = cal_color.get(e.calendar_id, e.color)
            out.append(e)
        if self.work is not None and "work" not in hidden:
            for e in self.work.calendar_events():
                mine = [n for n in (e.extra or {}).get("people", []) if n in member_names]
                shown = [n for n in mine if people.person_key(n) not in hidden]
                if mine and not shown:
                    continue  # every person on this turn is switched off
                if shown:
                    e.color = self.person_color(shown[0])
                out.append(e)
        board = self.reservations()
        if board is not None and "reservations" not in hidden:
            out += board.calendar_events()
        if self.draft is not None:
            out.append(self.draft)
        return out

    def range(self) -> tuple[date, date]:
        """First and last day the current view shows."""
        d = self.day
        if self.view == "day":
            return d, d
        if self.view == "week":
            s = cv.week_start(d)
            return s, s + timedelta(days=6)
        if self.view == "month":
            s = cv.month_grid_start(d)
            return s, s + timedelta(days=41)
        return date(d.year, 1, 1), date(d.year, 12, 31)

    def showEvent(self, e) -> None:  # load the first time the tab is opened
        super().showEvent(e)
        self.load()
        if self.view in ("day", "week"):
            self.time_view.scroll_to_morning()

    def load(self, force: bool = False) -> None:
        """Read the events of the shown range (a whole year at a time in the year view;
        otherwise the month around it, so stepping by day or week needs no new request)."""
        from .cloud import run_blocking
        first, last = self.range()
        if self.view != "year":
            first = min(first, cv.month_grid_start(self.day))
            last = max(last, cv.month_grid_start(self.day) + timedelta(days=41))
        cal = self.calendar_id()
        if not force and self._loaded and self._loaded[0] == cal and self._loaded[1] <= first and last <= self._loaded[2]:
            self._refresh_views()
            return
        cals = self.calendars()
        self.cal_list.set_calendars(self._cal_entries(), self._hidden())
        if not cal:
            self.events = []
            self._set_status("‘캘린더 설정…’(⚙)에서 보여 줄 Google 캘린더를 고르세요.")
            self._refresh_views()
            return
        if not gcalendar.can_use():
            self.events = []
            self._set_status("캘린더 권한이 필요합니다. ‘캘린더 설정…’(⚙)을 누르면 로그인 창이 열립니다.")
            self._refresh_views()
            return
        start = datetime.combine(first, time()).astimezone()
        end = datetime.combine(last + timedelta(days=1), time()).astimezone()
        try:
            self.events, errors = run_blocking(self, lambda: gcalendar.list_all(cals, start, end), "일정을 읽는 중…")
        except Exception as exc:  # noqa: BLE001
            self.events = []
            self._set_status(f"일정을 읽지 못했습니다: {exc}")
        else:
            self._loaded = (cal, first, last)
            self._set_status("⚠ 읽지 못한 캘린더: " + "; ".join(errors) if errors else "")
        if self.current is not None and self.current.id:  # keep the selection across reloads
            self.current = next((e for e in self.events if e.id == self.current.id), None)
            if self.current is None:
                self.close_inspector()
        self._refresh_views()

    def _set_status(self, text: str) -> None:
        self.status.setText(text)

    # ---- views -----------------------------------------------------------------------
    def set_view(self, view: str) -> None:
        self.view = view
        self.seg.set_current(view)
        data = app_settings.load_settings()
        data[VIEW_KEY] = view
        app_settings.save_settings(data)
        self._apply_view()
        self.load()
        if view in ("day", "week"):
            self.time_view.scroll_to_morning()

    def _apply_view(self) -> None:
        v = self.view
        self.stack.setCurrentWidget({"day": self.time_view, "week": self.time_view,
                                     "month": self.month_view, "year": self.year_view}[v])
        self.mini.setVisible(v != "day")
        self.mini.week = v == "week"
        self._update_right()
        self._refresh_views()

    def _update_right(self) -> None:
        editing = self.current is not None and not self.is_work(self.current)
        day = self.view == "day"
        self.right.set_wanted(day or editing)
        self.day_mini.setVisible(day)
        self.inspector.setVisible(editing)
        self.empty_note.setVisible(day and not editing)

    # ---- 당번 줄 ------------------------------------------------------------------------------
    def duty_mode(self) -> str:
        if "work" in self._hidden():
            return "hidden"
        m = app_settings.load_settings().get(DUTY_KEY, "all")
        return m if m in ("all", "mine") else "all"  # the calendar switched back on: shown again

    def set_duty_mode(self, mode: str) -> None:
        """숨기기 also switches the 당번 calendar off in the list (and showing it switches it on)."""
        data = app_settings.load_settings()
        data[DUTY_KEY] = mode
        hidden = set(data.get(HIDDEN_KEY, []))
        if mode == "hidden":
            hidden.add("work")
        else:
            hidden.discard("work")
        data[HIDDEN_KEY] = sorted(hidden)
        app_settings.save_settings(data)
        self.cal_list.set_calendars(self._cal_entries(), self._hidden())
        self._refresh_views()

    def _duty_open(self, on: bool) -> None:
        data = app_settings.load_settings()
        data[DUTY_OPEN_KEY] = bool(on)
        app_settings.save_settings(data)
        self.duty_label.setText(("▼ " if on else "▶ ") + "당번")
        if self.time_view.duty.open != bool(on):
            self.time_view.duty.set_open(bool(on))
        if self.view == "month":
            self.month_view.set_duty(self.month_view.duty, bool(on))

    def eventFilter(self, obj, ev) -> bool:
        if obj is getattr(self, "duty_label", None) and ev.type() == QEvent.MouseButtonPress:
            self._duty_open(not bool(app_settings.load_settings().get(DUTY_OPEN_KEY, True)))
            return True
        return super().eventFilter(obj, ev)

    def duty_events(self, evs: list) -> list | None:
        mode = self.duty_mode()
        if mode == "hidden" or self.work is None or not any(p.kind == "rotation" for p in self.work.projects()):
            return None
        duty = [e for e in evs if (getattr(e, "extra", None) or {}).get("duty")]
        me = people.current_user() or ""
        if mode == "mine":
            duty = [e for e in duty if me in (e.extra.get("people") or [])]
        for e in duty:  # what the lane paints: 사람 동그라미 (나 first) and whether it is my turn
            ps = sorted(e.extra.get("people") or [], key=lambda n: n != me)
            e.extra["me"] = me
            e.extra["avatars"] = [("나" if n == me else n[:1], self.person_color(n)) for n in ps]
        return duty

    def _refresh_views(self) -> None:
        d = self.day
        first, last = self.range()
        evs = self.visible_events()
        cur = self.current
        mode = self.duty_mode()
        self.duty_seg.set_current(mode)
        self.duty_seg.setVisible(self.view in ("day", "week", "month") and self.work is not None
                                 and any(p.kind == "rotation" for p in self.work.projects()))
        self.duty_label.setVisible(self.duty_seg.isVisibleTo(self))
        if self.view in ("day", "week"):
            days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
            self.time_view.set_days(days)
            self.time_view.set_events(evs, cur, self.duty_events(evs))
        elif self.view == "month":
            self.month_view.set_month(d, d)
            self.month_view.set_events(evs, cur)
            self.month_view.set_duty(self.duty_events(evs), bool(app_settings.load_settings().get(DUTY_OPEN_KEY, True)))
        else:
            self.year_view.set_year(d.year)
            self.year_view.set_events(evs, cur)
        for mm in (self.mini, self.day_mini):
            mm.set_selected(d)
            mm.set_marked({x for e in evs for x in cv.days_of(e)})
        self._titles()

    def _titles(self) -> None:
        d = self.day
        if self.view == "day":
            self.title.setText(f"<b>{d.year}년 {d.month}월 {d.day}일</b>")
            self.subtitle.setText(cv.WEEKDAYS[(d.weekday() + 1) % 7] + "요일")
            self.subtitle.setVisible(True)
        elif self.view == "year":
            self.title.setText(f"<b>{d.year}년</b>")
            self.subtitle.setVisible(False)
        else:
            self.title.setText(f"{d.year}년 <b>{d.month}월</b>")
            self.subtitle.setVisible(False)

    def step(self, n: int) -> None:
        if self.view == "day":
            self.day += timedelta(days=n)
        elif self.view == "week":
            self.day += timedelta(days=7 * n)
        elif self.view == "month":
            self.day = cv.add_months(self.day, n)
        else:
            self.day = cv.add_months(self.day, 12 * n)
        self.load()

    def go_today(self) -> None:
        self.go_date(date.today())
        if self.view in ("day", "week"):
            self.time_view._scrolled = False
            self.time_view.scroll_to_morning()

    def go_date(self, d: date) -> None:
        self.day = d
        self.load()

    def _month_day(self, d: date) -> None:
        self.day = d
        if d.month != self.month_view.month.month:
            self.load()
        else:
            self._refresh_views()

    def toggle_list(self) -> None:
        on = not self.side.isVisible()
        self.side.setVisible(on)
        data = app_settings.load_settings()
        data["schedule_list"] = on
        app_settings.save_settings(data)

    # ---- selection and editing ----------------------------------------------------------
    def select(self, ev: Event | None) -> None:
        if ev is None:
            if self.draft is not None:  # clicking away drops an unsaved new event
                self.draft = None
            self.close_inspector()
            return
        if ev is not self.draft:
            self.draft = None
        if self.is_work(ev):  # 업무 tasks are edited in the Work tab: just highlight here
            self.current = ev
            self._update_right()
            self._refresh_views()
            return
        self.current = ev
        self.inspector.show_event(ev)
        self._update_right()
        self._refresh_views()

    def open_event(self, ev: Event) -> None:
        if self.is_work(ev):
            if ev.calendar_id == "reservations":
                self.open_reservation.emit(ev.extra.get("reservation", ""))
            else:
                self.open_work.emit(ev.extra.get("work_project", ""))
            return
        self.select(ev)
        if self.writable(ev):
            self.inspector.title.setFocus()

    def close_inspector(self) -> None:
        self.draft = None
        self.current = None
        self._update_right()
        self._refresh_views()

    def _ready(self) -> bool:
        if not self.calendar_id():
            if not ensure_calendar_permission(self):
                return False
            return bool(self.ensure_lab_calendar())
        return ensure_calendar_permission(self)

    # ---- 전체 미팅 (the lab's calendar, made by the app) ----------------------------------------
    def lab_calendar(self) -> dict | None:
        return gcalendar.lab_calendar(self.project.setting("calendar") if self.project else None)

    def ensure_lab_calendar(self, ask: bool = True) -> str:
        """The 전체 미팅 calendar's id; when there is none, offer to make it in the signed-in
        Google account and share it with the members. '' when it was not made."""
        lab = self.lab_calendar()
        if lab is not None:
            return lab["id"]
        if self.project is None or not ensure_calendar_permission(self):
            return ""
        emails = [m["email"] for m in self.members() if m.get("email")]
        if ask:
            box = QMessageBox(self)
            box.setWindowTitle("전체 미팅 캘린더")
            box.setText("일정을 넣을 ‘전체 미팅’ 캘린더를 만들까요?")
            box.setInformativeText(
                f"로그인한 Google 계정에 ‘{gcalendar.LAB_NAME}’ 캘린더를 만들고, 메일 주소가 있는 구성원 "
                f"{len(emails)}명이 보고 고칠 수 있게 공유합니다(초대 메일은 보내지 않습니다).\n"
                "담당자가 있는 일정도 이 캘린더에 저장되고, 앱에서는 각 사람의 달력으로 보입니다.")
            make = box.addButton("만들기", QMessageBox.AcceptRole)
            box.addButton("취소", QMessageBox.RejectRole)
            box.setDefaultButton(make)
            box.exec()
            if box.clickedButton() is not make:
                return ""
        from .cloud import run_blocking

        def make_it():
            cal = gcalendar.create_lab_calendar()
            return cal, gcalendar.share_calendar(cal["id"], emails)
        try:
            cal, errors = run_blocking(self, make_it, "전체 미팅 캘린더를 만드는 중…")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "전체 미팅 캘린더", f"캘린더를 만들지 못했습니다.\n{exc}")
            return ""
        setting = dict(self.project.setting("calendar") or {})
        setting["lab"] = {"id": cal["id"], "color": cal.get("color", "")}
        self.project.set_setting("calendar", setting)
        self.cal_list.set_calendars(self._cal_entries(), self._hidden())
        if errors:
            QMessageBox.information(self, "전체 미팅 캘린더", "캘린더를 만들었지만 몇 명에게는 공유하지 못했습니다.\n"
                                    + "\n".join(errors[:6]))
        self._loaded = None
        return cal["id"]

    def share_lab(self) -> None:
        """New members get 전체 미팅 too (after 구성원 is saved). Quiet: failures only go to the log."""
        lab = self.lab_calendar()
        if lab is None or not gcalendar.can_use():
            return
        emails = [m["email"] for m in self.members() if m.get("email")]
        try:
            gcalendar.share_calendar(lab["id"], emails)
        except Exception:  # noqa: BLE001
            import logging
            logging.getLogger("schedule").warning("전체 미팅 공유 실패", exc_info=True)

    def new_event(self, day: date | None = None) -> None:
        """⌘N / +: a one-hour event at the next full hour of the shown day."""
        d = day or self.day
        now = datetime.now()
        h = now.hour + 1 if d == now.date() else 9
        s = datetime.combine(d, time(min(h, 23)))
        self.new_event_at(s, s + timedelta(hours=1), False)

    def new_leave(self, person: str = "", day: date | None = None) -> None:
        """휴가 넣기 (출퇴근 기록 · 2026-12-10): a new all-day event, 종류 휴가 (연차), for `person`."""
        d = day or date.today()
        if not self._ready():
            return
        self.new_event_at(datetime.combine(d, time(9)), datetime.combine(d + timedelta(days=1), time(9)), True)
        if self.draft is None:
            return
        ins = self.inspector
        i = ins.kind.findData("leave")
        if i >= 0:
            ins.kind.setCurrentIndex(i)
        if person:
            ins.assignee.set_people([person])
            self.new_person = person
        ins._kind_changed()
        ins._sync_all_hands()
        if not ins.title.text().strip():
            ins.title.setText(f"{person} 연차" if person else "연차")

    def new_event_at(self, start: datetime, end: datetime, all_day: bool) -> None:
        if not self._ready():
            return
        setting = self.project.setting("calendar") if self.project else None
        cid = gcalendar.default_calendar(setting)
        c = next((c for c in self.calendars() if c["id"] == cid), {"id": cid})
        ev = Event(title="", calendar_id=cid, calendar_name=c.get("name", ""), color=c.get("color", ""))
        ev.all_day = all_day
        ev.start, ev.end = (start.date(), end.date()) if all_day else (start.astimezone(), end.astimezone())
        ev.calendar_id = ""  # not saved yet: the inspector picks the calendar
        hidden = self._hidden()
        shown = [n for n in people.names(self.members()) if people.person_key(n) not in hidden]
        everyone = people.names(self.members())
        self.new_person = shown[0] if len(shown) == 1 and len(everyone) > 1 else ""
        self.draft = ev
        ev.color = c.get("color", "")
        self.current = ev
        self.inspector.show_event(ev)
        self._update_right()
        self._refresh_views()

    def save_event(self, ev: Event, from_calendar: str) -> None:
        self.save_events([ev], from_calendar)

    def save_events(self, evs: list[Event], from_calendar: str) -> None:
        from .cloud import run_blocking

        def save():
            for i, one in enumerate(evs):
                gcalendar.save_event(one.calendar_id, one, from_calendar=from_calendar if i == 0 else "")
        try:
            run_blocking(self, save, "일정을 저장하는 중…")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "일정", f"저장하지 못했습니다.\n{exc}")
            return
        self.draft = None
        self.current = None
        self._update_right()
        self.load(force=True)

    def move_event(self, ev: Event, start: datetime, end: datetime) -> None:
        """Dragged to a new time: saved right away (the drag is the confirmation)."""
        if self.is_work(ev) and ev.calendar_id == "reservations":  # moved: same checks as its tab
            board = self.reservations()
            r = next((x for x in board.reservations() if x.id == ev.extra.get("reservation")), None) if board else None
            if r is not None:
                from ..core.reservations import Reservation
                s, e = [(t.astimezone().replace(tzinfo=None) if t.tzinfo else t) for t in (start, end)]
                moved = Reservation(r.id, r.equipment_id, r.equipment, r.person, s, e, r.purpose, r.notify_min, r.created)
                problem = board.check(moved)
                if problem:
                    QMessageBox.warning(self, "장비 예약", f"옮기지 못했습니다. {problem}")
                else:
                    board.save_reservation(moved)
            self._refresh_views()
            return
        if self.is_work(ev):  # dragged to another day: the work task moves with it
            if "work_task" in (ev.extra or {}):  # a 스프린트 bar / 마감 stays (its dates are in the 업무 tab)
                self.work.move(ev.extra["work_task"], start.date())
            else:
                self._refresh_views()
            return
        if ev is self.draft:
            ev.start, ev.end = start.astimezone(), end.astimezone()
            self.inspector.show_event(ev)
            self._refresh_views()
            return
        if not self.writable(ev) or not ensure_calendar_permission(self):
            return
        out = Event(**ev.__dict__)
        out.start, out.end = start.astimezone(), end.astimezone()
        out.repeat = ""
        self.save_event(out, ev.calendar_id)

    def _delete_key(self) -> None:
        if self.current is not None and self.current.id and not self.inspector.hasFocus():
            fw = self.focusWidget()
            if isinstance(fw, (QLineEdit, QTextEdit)):
                return
            self.delete_event(self.current)

    def delete_event(self, ev: Event | None) -> None:
        from .cloud import run_blocking
        if ev is None or not ev.id or not self.writable(ev) or self.is_work(ev):
            return
        msg = f"‘{ev.title}’ 일정을 삭제할까요?"
        if ev.recurring_id:
            msg += "\n반복 일정 중 이 날짜의 일정만 지웁니다."
        if confirm_delete(self, "일정 삭제", msg) != QMessageBox.Yes:
            return
        try:
            run_blocking(self, lambda: gcalendar.delete_event(ev.calendar_id, ev.id), "일정을 삭제하는 중…")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "일정", f"삭제하지 못했습니다.\n{exc}")
            return
        self.close_inspector()
        self.load(force=True)

    def edit_settings(self) -> None:
        if not ensure_calendar_permission(self):
            return
        try:
            dlg = CalendarSettingsDialog(self.project, self)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "캘린더", f"캘린더 목록을 읽지 못했습니다.\n{exc}")
            return
        if dlg.exec():
            self.cal_list.set_calendars(self.calendars(), self._hidden())
            self.load(force=True)

    # ---- 일정표 이미지 가져오기 (schedule-table picture → events) ------------------------------
    IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".heic", ".heif", ".gif", ".bmp", ".webp", ".tif", ".tiff")

    def _image_url(self, mime) -> str:
        for u in mime.urls() if mime.hasUrls() else []:
            if u.isLocalFile() and u.toLocalFile().lower().endswith(self.IMAGE_SUFFIXES):
                return u.toLocalFile()
        return ""

    def dragEnterEvent(self, e) -> None:
        mime = e.mimeData()
        if self._image_url(mime) or mime.hasImage():
            e.acceptProposedAction()
            self.drop_note.setGeometry(self.stack.rect().adjusted(4, 4, -4, -4))
            self.drop_note.raise_()
            self.drop_note.show()
        else:
            super().dragEnterEvent(e)

    def dragLeaveEvent(self, e) -> None:
        self.drop_note.hide()
        super().dragLeaveEvent(e)

    def dropEvent(self, e) -> None:
        self.drop_note.hide()
        mime = e.mimeData()
        path = self._image_url(mime)
        if path:
            e.acceptProposedAction()
            self.import_image(path)
        elif mime.hasImage():
            e.acceptProposedAction()
            self.import_image(self._qimage_bytes(mime.imageData()), "끌어 놓은 이미지")

    @staticmethod
    def _qimage_bytes(img) -> bytes:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QImage
        q = img if isinstance(img, QImage) else QImage(img)
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.WriteOnly)
        q.save(buf, "PNG")
        return bytes(data)

    def import_image_file(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "일정표 이미지 고르기", "",
                                              "이미지 (" + " ".join("*" + s for s in self.IMAGE_SUFFIXES) + ")")
        if path:
            self.import_image(path)

    def paste_image(self) -> None:
        from PySide6.QtWidgets import QApplication
        mime = QApplication.clipboard().mimeData()
        path = self._image_url(mime)
        if path:
            self.import_image(path)
        elif mime.hasImage():
            self.import_image(self._qimage_bytes(mime.imageData()), "붙여넣은 이미지")

    def _events_between(self, first: date, last: date) -> list[Event]:
        start = datetime.combine(first, time()).astimezone()
        end = datetime.combine(last + timedelta(days=1), time()).astimezone()
        events, _errors = gcalendar.list_all(self.calendars(), start, end)
        return events

    def import_image(self, src, name: str = "") -> None:
        """Read a monthly schedule picture, let the user check the rows, then add them."""
        import time as _time
        from pathlib import Path
        from ..core import ocr_engine
        from ..core import schedule_image as si
        from .cloud import run_blocking
        from .schedule_import import ScheduleImportDialog

        if not self._ready():
            return
        if not ocr_engine.available():
            QMessageBox.warning(self, "일정표 가져오기", "글자 인식(OCR) 엔진을 불러오지 못해 이미지를 읽을 수 없습니다.\n"
                                f"{ocr_engine.last_error or 'easyocr가 설치되어 있지 않습니다.'}")
            return
        if not any(c.get("writable", True) for c in self.calendars()):
            QMessageBox.warning(self, "일정표 가져오기", "지금 고른 캘린더는 모두 보기만 할 수 있어 일정을 넣을 곳이 없습니다.\n"
                                "⚙ ‘캘린더 설정…’에서 일정을 고칠 수 있는 캘린더(내 캘린더, 편집 권한으로 공유받은 캘린더)를 "
                                "추가해 주세요.")
            return
        try:
            img = ocr_engine.load_image(src)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "일정표 가져오기", f"이미지를 열지 못했습니다.\n{exc}")
            return
        name = name or (Path(src).name if isinstance(src, str) else "")
        t0 = _time.monotonic()

        def read():
            boxes = ocr_engine.read(img)
            si.mark_blue(img, boxes)
            return boxes
        try:
            boxes = run_blocking(self, read, "일정표를 읽는 중… (처음 한 번은 글자 인식 모델을 불러오느라 조금 더 걸립니다)")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "일정표 가져오기", f"이미지를 읽지 못했습니다.\n{exc}")
            return
        seconds = _time.monotonic() - t0
        members = self.project.members() if self.project else []
        opts = si.options(self.project)
        grid = si.find_grid(img, boxes)
        if grid is None:
            QMessageBox.warning(self, "일정표 가져오기", "달력 칸을 찾지 못했습니다. 요일 머리줄과 날짜 칸이 다 보이게 "
                                "찍거나 캡처한 월간 일정표를 넣어 주세요.")
            return
        cache: dict = {}

        def existing(y: int, m: int) -> list[Event]:
            if (y, m) not in cache:
                first = date(y, m, 1) - timedelta(days=7)
                last = (date(y, m, 28) + timedelta(days=4)).replace(day=1) + timedelta(days=7)
                try:
                    cache[(y, m)] = run_blocking(self, lambda: self._events_between(first, last), "캘린더와 겹치는지 보는 중…")
                except Exception:  # noqa: BLE001  (still importable; duplicates are just not marked)
                    cache[(y, m)] = []
            return cache[(y, m)]

        def titles(evs: list[Event], person_title: str) -> list[str]:
            return [e.title for e in evs if e.title and e.title != person_title]

        y, m = si.guess_month(grid, boxes)
        evs = existing(y, m)
        cands, info = si.build(img, boxes, members, opts, y, m, evs, titles(evs, opts["person_title"]))
        cid = gcalendar.default_calendar(self.project.setting("calendar") if self.project else None)
        dlg = ScheduleImportDialog(self, img, cands, info, members, self.calendars(), cid, opts, name, seconds)

        def rebuild():
            yy, mm = dlg.chosen_month()
            o = dlg.current_opts()
            ev2 = existing(yy, mm)
            c2, _ = si.build(img, boxes, members, o, yy, mm, ev2, titles(ev2, o["person_title"]))
            dlg.set_candidates(c2)
        dlg.rebuild.connect(rebuild)
        if dlg.exec() != QDialog.Accepted:
            return
        rows = dlg.result_candidates()
        cal = dlg.calendar_id()
        from .schedule_import import NEW_LAB
        if cal == NEW_LAB:
            cal = self.ensure_lab_calendar()
            if not cal:
                return
        self.add_imported(rows, cal, name)
        if self.project is not None:
            self.project.set_setting(si.SETTING_KEY, si.learn(dlg.current_opts(), rows))

    def add_imported(self, rows, calendar_id: str, name: str = "") -> None:
        import uuid
        from .cloud import run_blocking
        batch = uuid.uuid4().hex[:12]
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        note = f"일정표 이미지에서 가져옴 ({stamp}" + (f", {name})" if name else ")")
        c = next((c for c in self.calendars() if c["id"] == calendar_id), {"name": ""})

        def save():
            done = []
            for r in rows:
                ev = Event(title=r.title, location=r.location,
                           description=note + (f"\n팀: {r.team}" if r.team else ""), assignee=r.assignee,
                           assignee_name=r.assignee_name, calendar_id=calendar_id)
                if r.start is None:
                    ev.all_day, ev.start, ev.end = True, r.day, r.day
                else:
                    ev.start, ev.end = r.start_dt().astimezone(), r.end_dt().astimezone()
                ev.extra = {"am_import": batch}
                done.append(gcalendar.save_event(calendar_id, ev).id)
            return done
        try:
            ids = run_blocking(self, save, f"일정 {len(rows)}개를 추가하는 중…")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "일정표 가져오기", f"일정을 다 추가하지 못했습니다.\n{exc}\n"
                                "이미 들어간 일정은 캘린더에 남아 있습니다.")
            self.load(force=True)
            return
        if rows:
            self.go_date(min(r.day for r in rows))
            self.set_view("month")
        self.load(force=True)
        box = QMessageBox(self)
        box.setWindowTitle("일정표 가져오기")
        mine = {n for r in rows for n in r.names() if n in set(people.names(self.members()))}
        lab_n = sum(1 for r in rows if not any(n in mine for n in r.names()))
        text = f"일정 {len(ids)}개를 추가했습니다."
        if mine:
            text += f" 담당자 {len(mine)}명의 달력에 {len(rows) - lab_n}개"
            text += f", {c.get('name') or '캘린더'}에 {lab_n}개입니다." if lab_n else "입니다."
        else:
            text = f"일정 {len(ids)}개를 {c.get('name') or '캘린더'}에 추가했습니다."
        box.setText(text)
        undo = box.addButton("실행 취소", QMessageBox.DestructiveRole)
        box.addButton("확인", QMessageBox.AcceptRole)
        box.exec()
        if box.clickedButton() is undo:
            try:
                run_blocking(self, lambda: [gcalendar.delete_event(calendar_id, i) for i in ids],
                             "추가한 일정을 지우는 중…")
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "일정표 가져오기", f"다 지우지 못했습니다.\n{exc}")
            self.load(force=True)

    def theme_changed(self) -> None:
        self._refresh_views()
        self.cal_list.update()
