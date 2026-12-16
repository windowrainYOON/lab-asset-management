"""출퇴근 기록 tab (view only): a month of clock-in times, dates down, members across.

Records come from the 출퇴근 기록 Google Sheet and are changed only by the web app;
this page reads them, marks late arrivals, and folds the days that do not count
(weekends, Korean public holidays, calendar events marked 출퇴근 기록에서 제외).
The inspector sums up one member's month. 설정 writes 출근 시간 / 지각 허용 / 근무 요일
to the sheet's 설정 tab.
"""
from __future__ import annotations

import dataclasses
from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QRectF, Qt, QThread, QTime, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QCheckBox, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSpinBox, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QTimeEdit, QVBoxLayout, QWidget,
)

from ..core import attendance as att
from .inset import InsetGroup, inset_title
from .theme import icons, tokens
from .widgets import EmptyState, InspectorPanel, PageHeader, Segmented, StatTile, fit_select, glass_capsule

ROW_H = 34
FOLD_H = 24
DATE_W = 76
KIND_ROLE = Qt.UserRole + 1   # "day" | "fold"
VALUE_ROLE = Qt.UserRole + 2  # time | text | None
DATE_ROLE = Qt.UserRole + 3
OUT_ROLE = Qt.UserRole + 4    # clock-out time | None
STATUS_ROLE = Qt.UserRole + 5  # att.day_status(): late | excused | ontime | text | none
LEAVEKIND_ROLE = Qt.UserRole + 8  # 'full' | 'am' | 'pm' written in the cell
PENDING_ROLE = Qt.UserRole + 9  # changed here, not sent yet (next sync)
NOTE_ROLE = Qt.UserRole + 7   # the cell's note: a manager fixed it in the app
LEAVE_ROLE = Qt.UserRole + 6  # True: this day's clock-out was a late leave (next day excused)


def _hm(t: time | None) -> str:
    return t.strftime("%H:%M") if t else "—"


FIXED_CARD_H = 420  # 매니저 보기의 오늘 현황 · 출·퇴근 시각


def _scroll_box() -> tuple[QScrollArea, QVBoxLayout]:
    """A frameless vertical scroll area inside a card; returns it and its content layout."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    inner = QWidget()
    inner.setObjectName("pageBody")
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(0, 0, 0, 0)
    area.setWidget(inner)
    return area, lay


def _clear_layout(lay) -> None:
    while lay.count():
        it = lay.takeAt(0)
        w, sub = it.widget(), it.layout()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif sub is not None:
            _clear_layout(sub)


def _day_label(d: date) -> str:
    return f"{d.month}월 {d.day}일 ({att.WEEKDAYS[d.weekday()]})"


class _CalWorker(QThread):
    done = Signal(str, object, object, object, object)  # month key, holidays, excluded, leaves, errors

    def __init__(self, key: str, setting, start: date, end: date, members=None, parent=None):
        super().__init__(parent)
        self.key, self.setting, self.first, self.last = key, setting, start, end  # not .start: that would hide QThread.start()
        self.members = list(members or [])

    def run(self):
        try:
            h, e, lv, errs = att.load_calendar_info(self.setting, self.first, self.last, self.members)
        except Exception as exc:  # noqa: BLE001  shown as a note; the table still works
            h, e, lv, errs = {}, {}, {}, [str(exc)]
        self.done.emit(self.key, h, e, lv, errs)


class CellDelegate(QStyledItemDelegate):
    """Clock-in times; late ones on a warning pill, excused ones (after a late leave) on a blue
    pill, then the clock-out in gray when there is one (indigo when it was a late leave);
    words (휴가 …) on a gray pill, folded rows (weekend / holiday / excluded) as one line of text."""

    def __init__(self, page: "AttendancePage"):
        super().__init__(page.table)
        self.page = page

    def paint(self, p: QPainter, opt, index) -> None:
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(opt.rect)
        kind = index.data(KIND_ROLE)
        d = index.data(DATE_ROLE)
        sep = tokens.color("separator")
        if kind == "fold":
            p.fillRect(r, tokens.tint("fill", 0.14))
        elif d == date.today():
            p.fillRect(r, tokens.selection())
        p.setPen(QPen(sep, 1))
        p.drawLine(r.bottomLeft(), r.bottomRight())
        f = QFont(opt.font)
        f = tokens.tabular(f)
        if index.column() == 0:
            f.setBold(d == date.today())
            p.setFont(f)
            p.setPen(tokens.text("label-secondary" if kind == "fold" else "label", "region-box"))
            p.drawText(r.adjusted(8, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, index.data(Qt.DisplayRole) or "")
            p.restore()
            return
        if kind == "fold":
            text = index.data(Qt.DisplayRole) or ""
            if text:
                p.setFont(f)
                p.setPen(tokens.text("label-secondary", "region-box"))
                p.drawText(r.adjusted(10, 0, -8, 0), Qt.AlignVCenter | Qt.AlignLeft, text)
            p.restore()
            return
        v = index.data(VALUE_ROLE)
        settings = self.page.settings()
        selected = (self.page.sel_person == self.page.col_person(index.column()) and self.page.sel_day == d)
        st = index.data(STATUS_ROLE) or ""
        if st in ("leave", "halfday"):
            # 휴가 from the calendar: a purple pill (연차 = 휴가, 오전 반차 = 출근, never late)
            word = "연차" if st == "leave" else "오전 반차"
            text = f"{v.strftime('%H:%M')} · {word}" if isinstance(v, time) and st == "halfday" else word
            p.setFont(f)
            w = p.fontMetrics().horizontalAdvance(text) + 14
            pill = QRectF(r.center().x() - w / 2, r.center().y() - 10, w, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(tokens.tint("purple", 0.16))
            p.drawRoundedRect(pill, 6, 6)
            p.setPen(tokens.text("purple", "region-box"))
            p.drawText(pill, Qt.AlignCenter, text)
        elif isinstance(v, time):
            late, excused = st == "late", st == "excused"
            out = index.data(OUT_ROLE)
            text = v.strftime("%H:%M")
            f.setBold(late)
            p.setFont(f)
            w = p.fontMetrics().horizontalAdvance(text) + 14
            out_text = ("– " + out.strftime("%H:%M")) if isinstance(out, time) else ""
            pm = index.data(LEAVEKIND_ROLE) == "pm"
            if pm:
                out_text = "오후 반차"  # the clock-out is noon by rule
            fs = QFont(f)
            fs.setBold(False)
            fs.setPointSizeF(max(8.0, f.pointSizeF() - 1.5))
            ow = QFontMetricsF(fs).horizontalAdvance(out_text) + 4 if out_text else 0
            if ow and w + ow > r.width() - 8:
                out_text, ow = "", 0          # too narrow: the clock-out stays in the tooltip
            x0 = r.center().x() - (w + ow) / 2
            pill = QRectF(x0, r.center().y() - 11, w, 22)
            if late or excused:
                p.setPen(Qt.NoPen)
                p.setBrush(tokens.color("status-warning-tint" if late else "status-info-tint"))
                p.drawRoundedRect(pill, 7, 7)
                p.setPen(tokens.text("orange" if late else "accent", "region-box"))
            else:
                p.setPen(tokens.text("label", "region-box"))
            p.drawText(pill, Qt.AlignCenter, text)
            if out_text:
                p.setFont(fs)
                p.setPen(tokens.text("purple" if pm else "indigo" if index.data(LEAVE_ROLE) else "label-secondary",
                                     "region-box"))
                p.drawText(QRectF(pill.right() + 4, r.top(), ow, r.height()), Qt.AlignVCenter | Qt.AlignLeft, out_text)
        elif v:
            text = str(v)
            p.setFont(f)
            w = p.fontMetrics().horizontalAdvance(text) + 14
            pill = QRectF(r.center().x() - w / 2, r.center().y() - 10, w, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(tokens.color("fill"))
            p.drawRoundedRect(pill, 6, 6)
            p.setPen(tokens.text("label-secondary", "region-box"))
            p.drawText(pill, Qt.AlignCenter, text)
        elif d is not None and d <= date.today():
            p.setFont(f)
            p.setPen(tokens.text("label-tertiary", "region-box") if tokens.raw("label-tertiary") else
                     tokens.text("label-secondary", "region-box"))
            p.drawText(r, Qt.AlignCenter, "—")
        if index.data(NOTE_ROLE) or index.data(PENDING_ROLE):  # fixed in the app: a dot at the top-end
            p.setPen(Qt.NoPen)                                 # (gray while it waits for the next sync)
            p.setBrush(tokens.color("label-tertiary" if index.data(PENDING_ROLE) else "accent"))
            p.drawEllipse(QRectF(r.right() - 9, r.top() + 4, 5, 5))
        if selected:
            w = 62
            box = QRectF(r.center().x() - w / 2, r.center().y() - 13, w, 26)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(tokens.color("accent"), 2))
            p.drawRoundedRect(box, 8, 8)
        p.restore()


class Tile(StatTile):
    """출퇴근 tiles are the same StatTile as the dashboard's (Card 수치); warn = orange value."""

    def __init__(self, title: str):
        super().__init__(title)

    def set(self, title: str, value: str, warn: bool = False) -> None:  # noqa: A003
        self.label.setText(title)
        StatTile.set(self, value)
        self.value.setProperty("warn", warn)
        self.value.style().unpolish(self.value)
        self.value.style().polish(self.value)


class AttendanceInspector(QScrollArea):
    """One member's month: counts, the chosen day, and the late days."""

    def __init__(self, page: "AttendancePage"):
        super().__init__()
        self.page = page
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        self.setWidget(body)
        self.lay = QVBoxLayout(body)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(tokens.space("space-3"))
        self.name = QLabel()
        self.name.setObjectName("sectionTitle")
        self.sub = QLabel()
        self.sub.setObjectName("muted")
        self.lay.addWidget(self.name)
        self.lay.addWidget(self.sub)
        grid = QGridLayout()
        grid.setSpacing(tokens.space("space-2"))
        self.t_present, self.t_late = Tile("출근"), Tile("지각")
        self.t_avg, self.t_ontime = Tile("평균 출근"), Tile("정시 출근")
        for i, t in enumerate((self.t_present, self.t_late, self.t_avg, self.t_ontime)):
            grid.addWidget(t, i // 2, i % 2)
        self.lay.addLayout(grid)
        self.day_title = inset_title("")
        self.lay.addWidget(self.day_title)
        self.day_group = InsetGroup()
        self.day_in = QLabel()
        self.day_rule = QLabel()
        self.day_group.add_row("출근", self.day_in)
        self.day_out = QLabel()
        self.day_group.add_row("퇴근", self.day_out)
        self.day_group.add_row("기준", self.day_rule)
        self.lay.addWidget(self.day_group)
        self.lay.addWidget(inset_title("이번 달 지각"))
        self.late_group = QVBoxLayout()
        self.late_group.setSpacing(0)
        self.late_holder = QWidget()
        self.late_holder.setLayout(self.late_group)
        self.lay.addWidget(self.late_holder)
        hint = QLabel("기록은 출입문 태그(웹앱)로만 남습니다. 퇴근은 찍은 사람만 보입니다. 이 앱에서는 휴가를 넣고, 매니저는 칸을 고칠 수 있습니다(오른쪽 클릭).")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        self.lay.addWidget(hint)
        self.lay.addStretch(1)
        self._late_box: InsetGroup | None = None

    def show_person(self, person: str, m: att.Month | None, day: date | None) -> None:
        page = self.page
        s = page.settings()
        self.name.setText(person or "구성원을 고르세요")
        if not person or m is None:
            self.sub.setText("")
            for t in (self.t_present, self.t_late, self.t_avg, self.t_ontime):
                t.set(t.title.text(), "—")
            self.day_title.setVisible(False)
            self.day_group.setVisible(False)
            self._set_late([])
            return
        st = att.person_stats(m, person, s, page.holidays, page.excluded, date.today(), page.leaves)
        self.sub.setText(f"{m.year}년 {m.month}월 · 근무일 {st.workdays}일"
                         + (f" · 휴가 {st.leave}일" if st.leave else "")
                         + (f" · 오전 반차 {st.halfday}일" if st.halfday else ""))
        self.t_present.set("출근", f"{st.present} / {st.workdays}일")
        self.t_late.set("지각", f"{st.late}회", warn=st.late > 0)
        self.t_avg.set("평균 출근", _hm(st.avg_in))
        self.t_ontime.set("정시 출근", f"{st.ontime}회" + (f" (감안 {st.excused})" if st.excused else ""))
        show_day = day is not None and day.month == m.month
        self.day_title.setVisible(show_day)
        self.day_group.setVisible(show_day)
        if show_day:
            self.day_title.setText(_day_label(day))
            info = att.day_info(day, s, page.holidays, page.excluded)
            v = m.get(day, person)
            leave = page.leaves.get((day, person), "")
            if not info.workday:
                self.day_in.setText(f"{info.reason} · 계산 제외")
                self.day_in.setStyleSheet("")
            elif leave in ("full", "am"):
                self.day_in.setText("휴가 (연차) · 계산 제외" if leave == "full" else
                                    (f"{_hm(v)} · 오전 반차" if isinstance(v, time) else "오전 반차 · 출근으로 셈"))
                self.day_in.setStyleSheet(f"color: {tokens.css(tokens.text('purple', 'region-box'))};")
            elif isinstance(v, time):
                st_day = att.day_status(m, day, person, s, page.leaves)
                late = st_day == "late"
                text = (f"{_hm(v)} · 지각 {s.late_by(v)}분" if late else
                        f"{_hm(v)} · 감안 (전날 늦은 퇴근)" if st_day == "excused" else f"{_hm(v)} · 정시")
                self.day_in.setText(text)
                c = tokens.text("orange", "region-box") if late else tokens.text("label", "region-box")
                self.day_in.setStyleSheet(f"color: {tokens.css(c)}; font-weight: {600 if late else 400};")
            else:
                self.day_in.setText(str(v) if v else "기록 없음")
                self.day_in.setStyleSheet("")
            o = m.get_out(day, person)
            if o is None:
                self.day_out.setText("기록 없음")
            else:
                nxt = isinstance(v, time) and o < v
                self.day_out.setText(f"{'다음날 ' if nxt else ''}{_hm(o)}"
                                     + (" · 늦은 퇴근, 다음날 지각 감안" if att.late_leave(m, day, person, s) else ""))
            self.day_rule.setText(f"{s.start.strftime('%H:%M')} · 허용 {s.grace}분")
        self._set_late(st.late_days)

    def _set_late(self, days: list[tuple[date, time]]) -> None:
        if self._late_box is not None:
            self._late_box.setParent(None)
            self._late_box.deleteLater()
            self._late_box = None
        box = InsetGroup()
        if not days:
            lbl = QLabel("없음")
            lbl.setObjectName("muted")
            box.add_row(lbl)
        for d, t in days:
            v = QLabel(_hm(t))
            v.setStyleSheet(f"color: {tokens.css(tokens.text('orange', 'region-box'))}; font-weight: 600;")
            box.add_row(_day_label(d), v)
        self._late_box = box
        self.late_group.addWidget(box)


class AttendanceSettingsDialog(QDialog):
    """출근 시간 · 지각 허용 · 근무 요일, written to the sheet's 설정 tab."""

    def __init__(self, store: att.AttendanceStore, location: str, people: int, month: str, parent=None):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("출퇴근 기록 · 설정")
        self.setMinimumWidth(460)
        s = store.book.settings
        lay = QVBoxLayout(self)
        lay.setSpacing(tokens.space("space-3"))
        info = QLabel("기록 시트의 ‘설정’ 탭에 저장됩니다. 웹앱도 같은 기준으로 지각을 판단합니다.")
        info.setObjectName("muted")
        info.setWordWrap(True)
        lay.addWidget(info)
        lay.addWidget(inset_title("기준"))
        g = InsetGroup()
        self.start = QTimeEdit(QTime(s.start.hour, s.start.minute))
        self.start.setDisplayFormat("HH:mm")
        self.grace = QSpinBox()
        self.grace.setRange(0, 180)
        self.grace.setSuffix("분")
        self.grace.setValue(s.grace)
        g.add_row("출근 시간", self.start)
        g.add_row("지각 허용 범위", self.grace)
        days = QWidget()
        dl = QHBoxLayout(days)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(tokens.space("space-2"))
        self.day_btns = []
        for i, ch in enumerate(att.WEEKDAYS):
            b = QPushButton(ch)
            b.setObjectName("dayToggle")
            b.setCheckable(True)
            b.setChecked(i in s.workdays)
            b.setFixedSize(tokens.space("control-md"), tokens.space("control-md"))
            b.setToolTip(f"{ch}요일 근무")
            self.day_btns.append(b)
            dl.addWidget(b)
        dl.addStretch(1)
        g.add_row("근무 요일", days)
        self.late_out = QTimeEdit(QTime(s.late_out.hour, s.late_out.minute))
        self.late_out.setDisplayFormat("HH:mm")
        g.add_row("늦은 퇴근 기준", self.late_out)
        self._base = s
        hol = QLabel("자동 제외 · Google 캘린더 ‘대한민국 공휴일’")
        hol.setObjectName("muted")
        g.add_row("한국 공휴일", hol)
        lay.addWidget(g)
        self.rule = QLabel()
        self.rule.setObjectName("muted")
        self.rule.setWordWrap(True)
        lay.addWidget(self.rule)
        self.start.timeChanged.connect(self._rule)
        self.grace.valueChanged.connect(self._rule)
        self.late_out.timeChanged.connect(self._rule)
        self._rule()
        lay.addWidget(inset_title("기록 시트"))
        g2 = InsetGroup()
        for label, value in (("위치", location), ("현재 시트", f"{month} · 구성원 {people}명"),
                             ("이 앱에서의 권한", "매니저는 칸을 두 번 눌러 고치기")):
            v = QLabel(value)
            v.setObjectName("muted")
            g2.add_row(label, v)
        lay.addWidget(g2)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("저장")
        bb.button(QDialogButtonBox.Cancel).setText("취소")
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def value(self) -> att.AttendanceSettings:
        t = self.start.time()
        days = frozenset(i for i, b in enumerate(self.day_btns) if b.isChecked())
        lo = self.late_out.time()
        return dataclasses.replace(self._base, start=time(t.hour(), t.minute()), grace=self.grace.value(),
                                   workdays=days or frozenset(range(5)), late_out=time(lo.hour(), lo.minute()))

    def _rule(self) -> None:
        s = self.value()
        late = (s.deadline.hour * 60 + s.deadline.minute + 1)
        self.rule.setText(f"{s.deadline.strftime('%H:%M')}까지 출근하면 정시, {late // 60:02d}:{late % 60:02d}부터 "
                          "지각으로 표시됩니다. 근무 요일이 아닌 날, 공휴일, 일정에서 ‘출퇴근 기록에서 제외’를 켠 날은 "
                          "접혀 보이고 계산에서 빠집니다. 다음날 새벽 "
                          f"{s.late_out.strftime('%H:%M')} 이후에 퇴근을 찍으면 그다음 날(둘 다 근무 요일일 때) "
                          "지각을 감안합니다.")

    def _save(self) -> None:
        from .cloud import run_blocking
        new = self.value()
        try:
            run_blocking(self, lambda: self.store.save_settings(new), "출퇴근 설정을 저장하는 중…")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "출퇴근 기록", f"설정을 저장하지 못했습니다.\n{exc}")
            return
        self.accept()


class AttendanceEditDialog(QDialog):
    """A manager's fix of one 출퇴근 cell: times, 휴가 · 출장, or a word; or clear it.
    Written to the sheet with a note (who, when, the old value)."""

    MODES = (("time", "시각"), ("연차", "연차"), ("출장", "출장"), ("text", "직접 쓰기"))

    def __init__(self, store: att.AttendanceStore, key: str, d: date, person: str, editor: str, parent=None):
        super().__init__(parent)
        self.store, self.key, self.d, self.person, self.editor = store, key, d, person, editor
        m = store.book.month(key)
        v, out = m.get(d, person), m.outs.get(d, {}).get(person)
        self.setWindowTitle("출퇴근 기록 고치기")
        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)
        lay.setSpacing(tokens.space("space-3"))
        head = QLabel(f"{person} · {_day_label(d)}")
        head.setObjectName("sectionTitle")
        lay.addWidget(head)
        now = att.shown_text(m, d, person)
        sub = QLabel(f"지금 시트 값: {now or '비어 있음'}" + (" (퇴근 기록 없음)" if isinstance(v, time) and out is None else ""))
        sub.setObjectName("muted")
        lay.addWidget(sub)
        note = m.notes.get((d, person), "")
        if note:
            past = QLabel(note)
            past.setObjectName("muted")
            past.setWordWrap(True)
            lay.addWidget(past)
        self.kind = m.leaves.get((d, person), "")  # 오전 / 오후 반차 stays on a fixed time
        self.mode = "time" if isinstance(v, time) or not v else ("text" if v not in ("연차", "출장") else v)
        self.seg = Segmented(list(self.MODES))
        self.seg.set_current(self.mode)
        self.seg.changed.connect(self._mode)
        lay.addWidget(self.seg, 0, Qt.AlignLeft)
        g = InsetGroup()
        self.t_in = QTimeEdit(QTime(v.hour, v.minute) if isinstance(v, time) else QTime(9, 0))
        self.t_in.setDisplayFormat("HH:mm")
        self.has_out = QCheckBox("퇴근")
        self.has_out.setChecked(out is not None)
        self.t_out = QTimeEdit(QTime(out.hour, out.minute) if out is not None else QTime(18, 0))
        self.t_out.setDisplayFormat("HH:mm")
        outs = QWidget()
        ol = QHBoxLayout(outs)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.addWidget(self.has_out)
        ol.addWidget(self.t_out)
        ol.addStretch(1)
        self.has_out.toggled.connect(self.t_out.setVisible)  # 꺼진 체크박스는 세부 설정을 숨김
        self.t_out.setVisible(out is not None)
        g.add_row("출근", self.t_in)
        g.add_row("퇴근 기록", outs)
        lay.addWidget(g)
        self.g_time = g
        self.word = QLineEdit(str(v) if v and not isinstance(v, time) and v not in ("연차", "출장") else "")
        self.word.setPlaceholderText("예: 교육, 재택")
        self.g_word = InsetGroup()  # its own group: no stray separator when the times are hidden
        self.g_word.add_row("글자", self.word)
        lay.addWidget(self.g_word)
        self.hint = QLabel("퇴근이 출근보다 이르면 다음 날 새벽으로 셉니다 (예: 09:30–01:30).")
        self.hint.setObjectName("muted")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        btns = QHBoxLayout()
        self.del_btn = QPushButton()
        self.del_btn.setObjectName("destructive")
        icons.set_icon(self.del_btn, "trash", "기록 지우기")
        self.del_btn.clicked.connect(lambda: self._save(""))
        self.del_btn.setEnabled(bool(now))
        btns.addWidget(self.del_btn)  # destructive leads, apart from the safe actions
        btns.addStretch(1)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("저장")
        ok.setObjectName("primary")
        ok.setDefault(True)
        ok.clicked.connect(lambda: self._save(self.text()))
        btns.addWidget(cancel)
        btns.addWidget(ok)
        lay.addLayout(btns)
        self._mode(self.mode)

    def _mode(self, mode: str) -> None:
        self.mode = mode
        self.g_time.setVisible(mode == "time")
        self.hint.setVisible(mode == "time")
        self.g_word.setVisible(mode == "text")
        self.adjustSize()

    def text(self) -> str:
        if self.mode == "time":
            t = self.t_in.time()
            o = self.t_out.time() if self.has_out.isChecked() else None
            text = att.cell_text(time(t.hour(), t.minute()), time(o.hour(), o.minute()) if o else None)
            return f"{text} {att.LEAVE_WORDS[self.kind]}" if self.kind in ("am", "pm") else text
        return self.word.text().strip() if self.mode == "text" else self.mode

    def _save(self, text: str) -> None:
        try:
            self.store.save_cell(self.key, self.d, self.person, text, self.editor)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "출퇴근 기록", f"고치지 못했습니다.\n{exc}")
            return
        self.accept()


class LeaveDialog(QDialog):
    """휴가 넣기: who (a manager picks), 연차 · 오전 반차 · 오후 반차, the day (연차: from – to)."""

    def __init__(self, names: list[str], who: str, parent=None):
        super().__init__(parent)
        from PySide6.QtCore import QDate
        from PySide6.QtWidgets import QDateEdit
        self.setWindowTitle("휴가 넣기")
        self.setMinimumWidth(360)
        lay = QVBoxLayout(self)
        lay.setSpacing(tokens.space("space-3"))
        self.kind = "full"
        self.seg = Segmented(list(att.LEAVE_WORDS.items()))
        self.seg.set_current("full")
        self.seg.changed.connect(self._kind)
        lay.addWidget(self.seg, 0, Qt.AlignLeft)
        g = InsetGroup()
        self.who = QComboBox()
        self.who.addItems(names)
        self.who.setCurrentText(who)
        self.who.setEnabled(len(names) > 1)
        g.add_row("사람", self.who)
        self.start = QDateEdit(QDate.currentDate())
        self.end = QDateEdit(QDate.currentDate())
        for e in (self.start, self.end):
            e.setCalendarPopup(True)
            e.setDisplayFormat("yyyy-MM-dd")
        self.start.dateChanged.connect(lambda q: self.end.setDate(max(self.end.date(), q)))
        g.add_row("날짜", self.start)
        self.end_row = g.add_row("끝나는 날", self.end)
        lay.addWidget(g)
        hint = QLabel("출퇴근 기록표의 칸에 씁니다. 그날 출근 기록은 지우지 않고, 오후 반차는 퇴근을 12:00으로 씁니다. "
                      "근무 요일이 아닌 날과 공휴일은 건너뜁니다.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("넣기")
        bb.button(QDialogButtonBox.Cancel).setText("취소")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _kind(self, kind: str) -> None:
        self.kind = kind
        self.end_row.setVisible(kind == "full")
        self.adjustSize()

    def value(self) -> tuple[str, str, list[date]]:
        a = self.start.date().toPython()
        b = self.end.date().toPython() if self.kind == "full" else a
        return self.who.currentText(), self.kind, [a + timedelta(days=i) for i in range((b - a).days + 1)]

    def _ok(self) -> None:
        if len(self.value()[2]) > 31:
            QMessageBox.warning(self, "휴가 넣기", "한 번에 31일까지 넣을 수 있습니다.")
            return
        self.accept()


class AttendancePage(QWidget):
    create_requested = Signal()  # no 출퇴근 기록 sheet yet: the window makes one

    def __init__(self, parent=None):
        super().__init__(parent)
        self.store: att.AttendanceStore | None = None
        self.project = None
        self.location = ""
        today = date.today()
        self.month_key = att.month_key(today)
        self.only_late = False
        self.person_filter = ""
        self.sel_person = ""
        self.sel_day: date | None = None
        self.holidays: dict = {}
        self.excluded: dict = {}
        self.leaves: dict = {}   # (day, person) -> 'full' | 'am' | 'pm', from 휴가 events
        self._cal_cache: dict[str, tuple[dict, dict]] = {}
        self._cal_note = ""
        self._workers: list[_CalWorker] = []
        self._cols: list[str] = []

        root = QVBoxLayout(self)
        m = tokens.space("margin")
        root.setContentsMargins(m, m, m, m)  # the canvas top: PageHeader at the window margin
        root.setSpacing(tokens.space("space-2"))
        self.header = PageHeader("출퇴근 기록")
        self.header.title.setToolTip("기록은 출퇴근 웹앱(태그)으로 남깁니다. 오른쪽 클릭: 휴가 넣기, 매니저는 수정")
        head = self.header.actions
        self.open_btn = icons.set_icon(QPushButton(), "square.and.arrow.up", "Google 시트에서 열기")
        self.open_btn.clicked.connect(self._open_sheet)
        self.settings_btn = icons.set_icon(QPushButton(), "gearshape", "출퇴근 설정")
        self.settings_btn.clicked.connect(self.edit_settings)
        self.leave_btn = QPushButton("휴가 넣기…")
        self.leave_btn.setToolTip("출퇴근 기록표에 연차 · 반차를 넣습니다. 계산에 바로 반영돼요.")
        self.leave_btn.clicked.connect(self.new_leave)
        head.addWidget(self.leave_btn)
        head.addWidget(glass_capsule(self.open_btn, self.settings_btn))
        root.addWidget(self.header)
        self.sub = self.header  # the meta line (열람 전용 · sheet · rule)

        ctrl = QHBoxLayout()
        prev = icons.set_icon(QPushButton(), "chevron.left", "이전 달")
        prev.clicked.connect(lambda: self.step(-1))
        today_btn = QPushButton("이번 달")
        today_btn.clicked.connect(self.go_today)
        nxt = icons.set_icon(QPushButton(), "chevron.right", "다음 달")
        nxt.clicked.connect(lambda: self.step(1))
        ctrl.addWidget(glass_capsule(prev, today_btn, nxt))
        self.month_label = QLabel()
        self.month_label.setObjectName("sectionTitle")
        ctrl.addWidget(self.month_label)
        self.seg = Segmented([("all", "전체"), ("late", "지각만")])
        self.seg.set_current("all")
        self.seg.changed.connect(self._set_late_only)
        ctrl.addWidget(self.seg)
        self.people = QComboBox()
        self.people.setVisible(False)  # no empty Select: shown once there are people to pick
        fit_select(self.people)
        self.people.currentIndexChanged.connect(self._people_changed)
        ctrl.addWidget(self.people)
        ctrl.addStretch(1)
        root.addLayout(ctrl)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        root.addWidget(scroll, 1)
        body = QWidget()
        body.setObjectName("pageBody")
        scroll.setWidget(body)
        page = QVBoxLayout(body)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(tokens.space("space-2"))
        tiles = QHBoxLayout()
        tiles.setSpacing(tokens.space("space-2"))
        self.tiles = [Tile(""), Tile(""), Tile(""), Tile("")]
        for t in self.tiles:
            tiles.addWidget(t, 1)
        page.addLayout(tiles)
        self._build_stats(page)

        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # the page scrolls, not the table
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.horizontalHeader().sectionClicked.connect(self._header_clicked)
        self.table.setItemDelegate(CellDelegate(self))
        self.table.cellClicked.connect(self._cell_clicked)
        # right-click: managers fix any cell, everyone puts 휴가 in their own (2026-12-16)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._cell_menu)
        cl.addWidget(self.table, 1)
        self.empty = EmptyState("alarm", "출퇴근 기록 시트가 없습니다", "", "시트 만들기")
        self.empty_text = self.empty.text
        self.create_btn = self.empty.button
        self.create_btn.setObjectName("primary")
        self.create_btn.clicked.connect(self.create_requested.emit)
        cl.addWidget(self.empty, 1)
        self.legend = QLabel("주황 = 지각 · 파랑 = 지각 감안(전날 늦은 퇴근) · 회색 – 시각 = 퇴근 (보라 = 늦은 퇴근) · — = 기록 없음 · 보라 알약 휴가·오전 반차 = 일정의 휴가 (연차는 근무일에서 빠지고, 오전 반차는 출근으로 셈) · 회색 글자 = 시트에 적힌 글자 · 접힌 줄 = 주말·공휴일·제외 일정")
        self.legend.setObjectName("sectionFooter")
        self.legend.setWordWrap(True)
        cl.addWidget(self.legend)
        page.addWidget(card)
        page.addStretch(1)

        # the page never opens the inspector box (2026-12-16): it took width from the canvas;
        # the stats cards below the table already show the chosen member
        self.inspector_panel = InspectorPanel(wanted=False)
        il = QVBoxLayout(self.inspector_panel)
        il.setContentsMargins(0, 0, 0, 0)
        self.inspector = AttendanceInspector(self)
        il.addWidget(self.inspector)
        self.inspector_panel.setMinimumWidth(280)
        self.inspector_panel.setMaximumWidth(340)

    # ---- data ----------------------------------------------------------------------------
    def settings(self) -> att.AttendanceSettings:
        return self.store.book.settings if self.store else att.AttendanceSettings()

    def month(self) -> att.Month | None:
        return self.store.book.month(self.month_key) if self.store else None

    def set_store(self, store: att.AttendanceStore | None, project, location: str = "") -> None:
        self.store, self.project, self.location = store, project, location
        self.refresh(fetch=True)

    # ---- who may see what: managers (and a shared Mac) see everyone, others only themselves ----
    def own_only(self) -> str:
        """The user's name when this Mac shows only their own record, else ''."""
        from ..core import people
        user = people.current_user()
        members = self.project.members() if self.project is not None else []
        if not user or user == people.SHARED_USER or people.member(members, user) is None:
            return ""
        return "" if people.is_manager(members, user) else user

    def can_edit(self) -> bool:
        """Only a manager fixes records (a shared Mac sees everyone but does not edit)."""
        from ..core import people
        user = people.current_user()
        members = self.project.members() if self.project is not None else []
        return bool(self.store and self.store.file_id and user and people.is_manager(members, user))

    def can_leave(self, person: str) -> bool:
        """휴가 넣기 for `person`: a manager for anyone, a member for themself."""
        from ..core import people
        return bool(self.store and self.store.file_id) and (self.can_edit() or person == people.me())

    def _cell_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu
        it = self.table.itemAt(pos)
        if it is None or it.column() == 0 or it.data(KIND_ROLE) != "day":
            return
        d, person = it.data(DATE_ROLE), self.col_person(it.column())
        if not self.can_leave(person):
            return
        menu = QMenu(self)
        if self.can_edit():
            menu.addAction("수정하기…", lambda: self._edit_cell(d, person))
        sub = menu.addMenu("휴가 넣기")
        for kind, word in att.LEAVE_WORDS.items():
            sub.addAction(word, lambda k=kind: self.put_leave(person, [d], k))
        if self.can_edit():
            menu.addSeparator()
            clear = menu.addAction("기록 지우기", lambda: self._write([(self.month_key, d, person, "")]))
            clear.setEnabled(bool(att.shown_text(self.month(), d, person)))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _edit_cell(self, d: date, person: str) -> None:
        from ..core import people
        dlg = AttendanceEditDialog(self.store, self.month_key, d, person, people.current_user(), self)
        if dlg.exec() == QDialog.Accepted:
            self.refresh()

    def put_leave(self, person: str, days: list[date], kind: str) -> bool:
        """연차 / 오전 반차 / 오후 반차 into the sheet; a day's clock-in stays (오후 반차: out = 12:00)."""
        cells = []
        for d in days:
            m = self.store.book.month(att.month_key(d)) if self.store else None
            v = m.get(d, person) if m is not None else None
            cells.append((att.month_key(d), d, person, att.with_leave(v, kind)))
        return self._write(cells)

    def _write(self, cells) -> bool:
        """Shown at once; the next sync (2 min) sends it to the sheet."""
        from ..core import people
        try:
            self.store.save_cells(cells, people.current_user())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "출퇴근 기록", f"저장하지 못했습니다.\n{exc}")
            return False
        self.refresh()
        return True

    def new_leave(self) -> None:
        """위쪽 ‘휴가 넣기…’: a member for themself, a manager for anyone (written into the sheet)."""
        from ..core import people
        m = self.month()
        names = [p for p in (m.people if m else []) if self.can_leave(p)]
        if not names:
            QMessageBox.information(self, "휴가 넣기", "출퇴근 기록 시트에 내 열이 없거나, 사용자를 고르지 않았습니다.")
            return
        dlg = LeaveDialog(names, people.me() if people.me() in names else names[0], self)
        if dlg.exec() != QDialog.Accepted:
            return
        person, kind, days = dlg.value()
        s = self.settings()
        days = [d for d in days if att.day_info(d, s, self.holidays, self.excluded).workday] or days[:1]
        self.put_leave(person, days, kind)

    def visible_people(self, m: att.Month) -> list[str]:
        me = self.own_only()
        return [p for p in m.people if p == me] if me else list(m.people)

    def col_person(self, col: int) -> str:
        return self._cols[col - 1] if 0 < col <= len(self._cols) else ""

    def _year_month(self) -> tuple[int, int]:
        return int(self.month_key[:4]), int(self.month_key[5:7])

    def step(self, delta: int) -> None:
        y, mo = self._year_month()
        mo += delta
        y, mo = y + (mo - 1) // 12, (mo - 1) % 12 + 1
        self.month_key = f"{y:04d}-{mo:02d}"
        self.sel_day = None
        self.refresh(fetch=True)

    def go_today(self) -> None:
        self.month_key = att.month_key(date.today())
        self.refresh(fetch=True)

    def _set_late_only(self, key: str) -> None:
        self.only_late = key == "late"
        self.refresh()

    def _people_changed(self, _i: int) -> None:
        if getattr(self, "_filling", False):
            return
        self.person_filter = self.people.currentData() or ""
        if self.person_filter:
            self.sel_person = self.person_filter
        self.refresh()

    # ---- calendar (holidays / excluded events), fetched off the UI thread ------------------
    def _fetch_calendar(self, force: bool = False) -> None:
        key = self.month_key
        if key in self._cal_cache and not force:
            self._use_cache(key)
            return
        if any(w.key == key and w.isRunning() for w in self._workers):
            return
        y, mo = self._year_month()
        start = date(y, mo, 1)
        end = (date(y + (mo == 12), mo % 12 + 1, 1)) - timedelta(days=1)
        setting = self.project.setting("calendar") if self.project is not None else None
        members = self.project.members() if self.project is not None else []
        w = _CalWorker(key, setting, start, end, members, self)
        w.done.connect(self._calendar_loaded)
        w.finished.connect(lambda w=w: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    def _use_cache(self, key: str) -> None:
        h, e, *rest = self._cal_cache[key]
        self.holidays, self.excluded, self.leaves = h, e, (rest[0] if rest else {})

    def _calendar_loaded(self, key: str, holidays, excluded, leaves, errors) -> None:
        self._cal_cache[key] = (holidays, excluded, leaves)
        self._cal_note = " · ".join(errors[:2]) if errors else ""
        if key == self.month_key:
            self.holidays, self.excluded, self.leaves = holidays, excluded, leaves
            self.refresh()

    # ---- drawing -------------------------------------------------------------------------
    def refresh(self, fetch: bool = False) -> None:
        if self.store is not None and self.store.dropped and self.isVisible():
            lines, self.store.dropped = self.store.dropped, []
            QMessageBox.information(self, "출퇴근 기록", "올리지 않은 변경이 있습니다.\n" + "\n".join(lines))
        if fetch:
            self._fetch_calendar(force=True)
        elif self.month_key in self._cal_cache:
            self._use_cache(self.month_key)
        y, mo = self._year_month()
        self.month_label.setText(f"{y}년 {mo}월")
        s = self.settings()
        has_sheet = bool(self.store and self.store.file_id)
        m = self.month()
        self.open_btn.setEnabled(has_sheet)
        self.settings_btn.setEnabled(has_sheet)
        rule = f"출근 {s.start.strftime('%H:%M')} · 지각 허용 {s.grace}분 ({s.deadline.strftime('%H:%M')}까지 정시)"
        if not has_sheet:
            self.sub.setText("열람 전용 · Lab Management 폴더에 시트가 아직 없습니다")
        elif m is None:
            self.sub.setText(f"Google 시트 · {self.month_key} 시트 없음 · {rule}")
        else:
            me = self.own_only()
            who = f"{me} 님의 기록만 보입니다 (매니저는 전체)" if me else f"구성원 {len(m.people)}명"
            self.sub.setText(f"Google 시트 · {self.month_key} 시트 · {who} · {rule}"
                             + (f" · 캘린더: {self._cal_note}" if self._cal_note else ""))
        self.create_btn.setVisible(not has_sheet and self.store is not None)
        if not has_sheet or m is None:
            self.table.setVisible(False)
            self.empty.setVisible(True)
            self.legend.setVisible(False)
            self.empty.title.setText("출퇴근 기록 시트가 없습니다" if not has_sheet else
                                     f"{self.month_key} 탭이 없습니다")
            self.empty_text.setVisible(True)
            self.empty_text.setText(
                "Lab Management 폴더에 만듭니다 "
                "(이번 달·다음 달 시트와 설정 탭, 구성원 목록으로 열을 만듭니다)." if not has_sheet else
                f"시트에 {self.month_key} 탭이 없습니다. 웹앱이 그 달 기록을 남기면 여기에 보입니다.")
            self._fill_tiles(None)
            self._fill_stats(None)
            self.inspector_panel.set_wanted(False)
            return
        me = self.own_only()
        if me and me not in m.people:
            self.table.setVisible(False)
            self.empty.setVisible(True)
            self.legend.setVisible(False)
            self.empty.title.setText(f"‘{me}’ 열이 없습니다")
            self.empty_text.setVisible(True)
            self.empty_text.setText(f"{self.month_key} 시트에 ‘{me}’ 열이 없습니다. 시트의 이름이 구성원 이름과 "
                                    "같은지 확인해 주세요. 매니저는 모든 구성원의 기록을 봅니다.")
            self._fill_tiles(None)
            self._fill_stats(None)
            self.inspector_panel.set_wanted(False)
            return
        self.table.setVisible(True)
        self.empty.setVisible(False)
        self.legend.setVisible(True)
        self._fill_people(m)
        self._fill_table(m)
        self._fill_tiles(m)
        vis = self.visible_people(m)
        if not self.sel_person or self.sel_person not in vis:
            self.sel_person = vis[0] if vis else ""
        self._fill_stats(m)
        self.inspector.show_person(self.sel_person, m, self.sel_day)

    def _fill_people(self, m: att.Month) -> None:
        self._filling = True
        cur = self.person_filter
        self.people.clear()
        self.people.addItem("모든 구성원", "")
        for p in self.visible_people(m):
            self.people.addItem(p, p)
        self.people.setVisible(not self.own_only() and self.people.count() > 1)
        i = self.people.findData(cur)
        self.people.setCurrentIndex(max(0, i))
        if i < 0:
            self.person_filter = ""
        self._filling = False

    def _fill_table(self, m: att.Month) -> None:
        s = self.settings()
        today = date.today()
        cols = [p for p in self.visible_people(m) if not self.person_filter or p == self.person_filter]
        self._cols = cols
        dates = [d for d in m.dates() if d <= today] if self.month_key == att.month_key(today) else m.dates()
        rows = []
        for d in dates:
            info = att.day_info(d, s, self.holidays, self.excluded)
            if self.only_late:
                if not info.workday or not any(att.day_status(m, d, p, s, self.leaves) == "late" for p in cols):
                    continue
            rows.append((d, info))
        t = self.table
        t.clearSpans()
        t.clear()
        t.setColumnCount(1 + len(cols))
        t.setRowCount(len(rows))
        t.setHorizontalHeaderLabels(["날짜"] + cols)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        t.setColumnWidth(0, DATE_W)
        for r, (d, info) in enumerate(rows):
            kind = "day" if info.workday else "fold"
            it = QTableWidgetItem(f"{d.month}/{d.day} {att.WEEKDAYS[d.weekday()]}")
            it.setData(KIND_ROLE, kind)
            it.setData(DATE_ROLE, d)
            t.setItem(r, 0, it)
            if kind == "fold":
                label = info.reason if info.kind == "weekend" else (
                    f"{info.reason} · 공휴일" if info.kind == "holiday" else f"{info.reason} · 일정에서 출퇴근 기록 제외")
                fold = QTableWidgetItem(label)
                fold.setData(KIND_ROLE, "fold")
                fold.setData(DATE_ROLE, d)
                t.setItem(r, 1, fold)
                if len(cols) > 1:
                    t.setSpan(r, 1, 1, len(cols))
                t.setRowHeight(r, FOLD_H)
                continue
            for c, p in enumerate(cols, start=1):
                v = m.get(d, p)
                cell = QTableWidgetItem()
                cell.setData(KIND_ROLE, "day")
                cell.setData(DATE_ROLE, d)
                cell.setData(VALUE_ROLE, v)
                st = att.day_status(m, d, p, s, self.leaves)
                out = m.get_out(d, p)
                leave = att.late_leave(m, d, p, s)
                cell.setData(STATUS_ROLE, st)
                cell.setData(OUT_ROLE, out)
                cell.setData(LEAVE_ROLE, leave)
                cell.setData(LEAVEKIND_ROLE, m.leaves.get((d, p), ""))
                if st == "leave":
                    tip = f"{p} · {_day_label(d)} · 연차 · 출근일 계산에서 빠집니다"
                elif st == "halfday":
                    tip = f"{p} · {_day_label(d)} · 오전 반차 · 출근으로 셉니다" + (
                        f" ({v.strftime('%H:%M')} 기록)" if isinstance(v, time) else "")
                elif isinstance(v, time):
                    tip = f"{p} · {_day_label(d)} · {v.strftime('%H:%M')} 출근"
                    tip += {"late": " · 지각", "excused": " · 지각 감안 (전날 늦은 퇴근)"}.get(st, "")
                    if out is not None:
                        tip += f" · {'다음날 ' if out < v else ''}{out.strftime('%H:%M')} 퇴근"
                        tip += " · 늦은 퇴근" if leave else ""
                else:
                    tip = f"{p} · {_day_label(d)} · {v or '기록 없음'}"
                note = m.notes.get((d, p), "")
                cell.setData(NOTE_ROLE, note)
                waiting = self.store.is_pending(d, p) if self.store else False
                cell.setData(PENDING_ROLE, waiting)
                if waiting:
                    tip += "\n이 Mac에 저장됨 · 다음 동기화(2분 안)에 시트로 올라갑니다"
                elif note:
                    tip += "\n" + note
                if self.can_edit() or self.can_leave(p):
                    tip += "\n오른쪽 클릭: 수정 · 휴가 넣기" if self.can_edit() else "\n오른쪽 클릭: 휴가 넣기"
                cell.setToolTip(tip)
                t.setItem(r, c, cell)
            t.setRowHeight(r, ROW_H)
        hdr = t.horizontalHeader()
        for c, p in enumerate(cols, start=1):
            item = t.horizontalHeaderItem(c)
            if item is not None:
                f = item.font()
                f.setBold(p == self.sel_person)
                item.setFont(f)
                if p == self.sel_person:
                    item.setForeground(tokens.text("accent", "region-box"))
        hdr.viewport().update()
        t.setFixedHeight(hdr.sizeHint().height() + sum(t.rowHeight(r) for r in range(t.rowCount())) + 4)

    def _fill_tiles(self, m: att.Month | None) -> None:
        s = self.settings()
        today = date.today()
        if m is None:
            for t, name in zip(self.tiles, ("오늘 출근", "오늘 지각", "아직 기록 없음", "이번 달 지각")):
                t.set(name, "—")
            return
        me = self.own_only()
        if me:  # my own month only
            st = att.person_stats(m, me, s, self.holidays, self.excluded, today, self.leaves)
            if self.month_key == att.month_key(today):
                word = {"late": "지각", "ontime": "정시 출근", "excused": "출근 (지각 감안)", "leave": "휴가",
                        "halfday": "오전 반차", "none": "아직 기록 없음", "text": "기록"}
                v = m.get(today, me)
                stt = att.day_status(m, today, me, s, self.leaves)
                when = v.strftime("%H:%M") + " · " if isinstance(v, time) else ""
                info = att.day_info(today, s, self.holidays, self.excluded)
                self.tiles[0].set(f"오늘 · {_day_label(today)}", when + word.get(stt, "—") if info.workday
                                  else info.reason, warn=stt == "late")
            else:
                self.tiles[0].set("근무일", f"{st.workdays}일")
            self.tiles[1].set("이번 달 출근", f"{st.present} / {st.workdays}일")
            self.tiles[2].set("휴가 · 오전 반차", f"{st.leave}일 · {st.halfday}일")
            self.tiles[3].set("이번 달 지각", f"{st.late}회", warn=st.late > 0)
            return
        total_late = att.month_late_total(m, s, self.holidays, self.excluded, today, self.leaves)
        if self.month_key == att.month_key(today) and att.day_info(today, s, self.holidays, self.excluded).workday:
            ds = att.day_summary(m, today, s, self.leaves)
            self.tiles[0].set(f"오늘 출근 · {_day_label(today)}", f"{len(ds.present)} / {len(m.people)}명")
            self.tiles[1].set("오늘 지각", f"{len(ds.late)}명" + (f" · {', '.join(ds.late[:3])}" if ds.late else ""),
                              warn=bool(ds.late))
            self.tiles[2].set("아직 기록 없음", f"{len(ds.missing)}명"
                              + (f" · {', '.join(ds.missing[:3])}" if ds.missing else ""))
        else:
            work = [d for d in m.dates() if d <= today and att.day_info(d, s, self.holidays, self.excluded).workday]
            present = sum(1 for d in work for p in m.people if isinstance(m.get(d, p), time))
            info = att.day_info(today, s, self.holidays, self.excluded) if self.month_key == att.month_key(today) else None
            self.tiles[0].set("근무일", f"{len(work)}일" + (f" · 오늘은 {info.reason}" if info else ""))
            self.tiles[1].set("출근 기록", f"{present}칸")
            slots = len(work) * len(m.people)
            self.tiles[2].set("정시 출근 비율", f"{round((present - total_late) / slots * 100)}%" if slots else "—")
        self.tiles[3].set("이번 달 지각 (전체)", f"{total_late}회", warn=total_late > 0)

    # ---- 통계 카드 (2026-12-16): 오늘 현황 · 근무 시간 · 출·퇴근 시각 · 근무 시간 바둑판 ------------
    def _build_stats(self, page: QVBoxLayout) -> None:
        from .viz import HeatGrid, HeatScale
        from .widgets import Card, ListView, TimeBands, WeekBars
        self.stats = QWidget()
        self.stats_grid = QGridLayout(self.stats)
        self.stats_grid.setContentsMargins(0, 0, 0, 0)
        self.stats_grid.setSpacing(tokens.space("region-box-gap"))
        page.addWidget(self.stats)

        self.c_today = Card("오늘 현황", fill=True)
        self.today_box = QVBoxLayout()
        self.today_box.setSpacing(tokens.space("space-3"))
        self.today_scroll, inner = _scroll_box()
        inner.addLayout(self.today_box)
        inner.addStretch(1)
        self.c_today.body.addWidget(self.today_scroll, 1)

        self.c_hours = Card("근무 시간", fill=True)
        nums = QHBoxLayout()
        self.h_total, self.h_avg = QLabel(), QLabel()
        for lab in (self.h_total, self.h_avg):
            lab.setTextFormat(Qt.RichText)
            nums.addWidget(lab, 1)
        self.c_hours.body.addLayout(nums)
        cap = QLabel("주별 근무 시간 · 최근 8주")
        cap.setObjectName("muted")
        self.c_hours.body.addWidget(cap)
        self.week_bars = WeekBars(120)
        self.c_hours.body.addWidget(self.week_bars, 1)  # grows with the row: 출·퇴근 시각 is taller
        self.h_note = QLabel()
        self.h_note.setObjectName("sectionFooter")
        self.h_note.setWordWrap(True)
        self.c_hours.body.addWidget(self.h_note)

        self.c_times = Card("출·퇴근 시각", fill=True)
        self.t_avg = QLabel()
        self.t_avg.setObjectName("muted")
        self.c_times.add_header_widget(self.t_avg)
        row = QHBoxLayout()
        row.setSpacing(tokens.space("space-4"))
        self.people_list = ListView("row")  # names only (2026-12-16); width follows the longest name
        self.people_list.itemClicked.connect(lambda it: self._pick_person(it.data(Qt.UserRole)))
        row.addWidget(self.people_list, 0, Qt.AlignTop)
        right = QVBoxLayout()
        self.bands = TimeBands()
        right.addWidget(self.bands)
        legend = QLabel("파랑 = 정시 · 주황 = 지각 · 점선 = 근무 중 / 퇴근 기록 없음 · 회색 = 휴가 · ┆ = 지각 기준")
        legend.setObjectName("sectionFooter")
        legend.setWordWrap(True)
        right.addWidget(legend)
        right.addStretch(1)
        row.addLayout(right, 1)
        self.times_scroll, inner = _scroll_box()
        inner.addLayout(row)
        self.c_times.body.addWidget(self.times_scroll, 1)

        self.c_heat = Card("근무 시간 바둑판")
        self.c_heat.set_count("사람 × 날짜 · 칸의 숫자 = 근무 시간")
        self.heat = HeatGrid()
        self.heat.CELL_MIN, self.heat.CELL_H = 22, 24  # 31 days in one row
        self.heat.activated.connect(lambda t: isinstance(t, str) and self._pick_person(t))
        self.c_heat.body.addWidget(self.heat)
        self.c_heat.body.addWidget(HeatScale("8시간 미만", "11시간 이상"), 0, Qt.AlignLeft)

    def _pick_person(self, name: str) -> None:
        if name:
            self.sel_person = name
            self.refresh()

    def _place_stats(self, layout: list[tuple[QWidget, int, int, int]]) -> None:
        g = self.stats_grid
        for w in (self.c_today, self.c_hours, self.c_times, self.c_heat):
            g.removeWidget(w)
            w.setVisible(False)
        for w, r, c, span in layout:
            g.addWidget(w, r, c, 1, span)
            w.setVisible(True)
        # 매니저: 오늘 현황 and 출·퇴근 시각 keep one height and scroll inside (2026-12-16)
        fixed = not self.own_only()
        for card, box in ((self.c_today, self.today_scroll), (self.c_times, self.times_scroll)):
            if fixed:
                card.setFixedHeight(FIXED_CARD_H)
                box.setMinimumHeight(0)
            else:
                card.setMinimumHeight(0)
                card.setMaximumHeight(16777215)
        for i in range(3):
            g.setColumnStretch(i, 1)

    def _fill_stats(self, m: att.Month | None) -> None:
        if m is None:
            self.stats.setVisible(False)
            return
        self.stats.setVisible(True)
        today = date.today()
        me = self.own_only()
        current = self.month_key == att.month_key(today)
        if me:
            self._place_stats([(self.c_hours, 0, 0, 1), (self.c_times, 0, 1, 2)])
        elif current and att.day_info(today, self.settings(), self.holidays, self.excluded).workday:
            self._place_stats([(self.c_today, 0, 0, 1), (self.c_times, 0, 1, 2), (self.c_heat, 1, 0, 3)])
        else:
            self._place_stats([(self.c_times, 0, 0, 3), (self.c_heat, 1, 0, 3)])
        who = me or self.sel_person or (self.visible_people(m)[0] if m.people else "")
        self.people_list.setVisible(not me)
        if me:
            self._fill_hours(m, me, today)
        else:
            self._fill_today(m, today)
            self._fill_people_list(m, today, who)
            self._fill_heat(m, today)
        self._fill_bands(m, who, today)
        if me:  # a member's cards show everything: no inner scroll
            for box in (self.today_scroll, self.times_scroll):
                box.setMinimumHeight(box.widget().sizeHint().height())

    def _fill_today(self, m: att.Month, today: date) -> None:
        from .widgets import UnitDots
        _clear_layout(self.today_box)
        ds = att.day_summary(m, today, self.settings(), self.leaves)
        late = set(ds.late)
        groups = (("정시", "accent", [p for p in ds.present if p not in late]), ("지각", "orange", ds.late),
                  ("미기록", None, ds.missing), ("휴가 · 출장", "fill-secondary", ds.away))
        for label, tok, names in groups:
            head = QHBoxLayout()
            head.setSpacing(tokens.space("space-2"))
            t = QLabel(f"<b>{len(names)}</b>명 · {label}")
            t.setTextFormat(Qt.RichText)
            head.addWidget(t)
            head.addWidget(UnitDots([tok] * len(names), "lg"), 1)
            self.today_box.addLayout(head)
            times = []
            for p in names:
                v = m.get(today, p)
                times.append(f"{p} {v.strftime('%H:%M')}" if isinstance(v, time) else p)
            sub = QLabel(" · ".join(times) or "없음")
            sub.setObjectName("muted")
            sub.setWordWrap(True)
            self.today_box.addWidget(sub)

    def _fill_hours(self, m: att.Month, person: str, today: date) -> None:
        hs = att.hour_stats(m, person, today)
        y, mo = self._year_month()
        prev_key = att.month_key(date(y, mo, 1) - timedelta(days=1))
        pm = self.store.book.month(prev_key) if self.store else None
        has_prev = pm is not None and person in pm.people
        last_day = today.day if self.month_key == att.month_key(today) else None
        before = att.hour_stats(pm, person, date(9999, 1, 1), last_day) if has_prev else None
        prev_all = att.hour_stats(pm, person, date(9999, 1, 1)) if has_prev else None

        def diff(now, then):
            if now is None or not then:
                return ""
            d = now - then
            return f"{'+' if d >= 0 else '−'}{att.hours_text(abs(d))}"
        sec = tokens.css(tokens.color("label-secondary"))
        self.h_total.setText(f"<span style='color:{sec}'>이번 달 총</span><br><b style='font-size:20px'>"
                             f"{att.hours_text(hs.total) if hs.days else '—'}</b><br><span style='color:{sec}'>"
                             f"지난달 같은 기간 {diff(hs.total if hs.days else None, before.total if before else None) or '—'}</span>")
        self.h_avg.setText(f"<span style='color:{sec}'>하루 평균</span><br><b style='font-size:20px'>"
                           f"{att.hours_text(hs.avg)}</b><br><span style='color:{sec}'>"
                           f"지난달 {diff(hs.avg, prev_all.avg if prev_all else None) or '—'}</span>")
        last = min(today, date(y, mo, 1) + timedelta(days=len(m.dates()) - 1))
        wk = att.week_totals(self.store.book, person, last) if self.store else []
        running = last == today
        self.week_bars.set_bars([(f"{d.month}/{d.day}", mins, running and i == len(wk) - 1)
                                 for i, (d, mins) in enumerate(wk)])
        self.h_note.setText("근무 시간 = 퇴근 − 출근 (점심 포함)" + (
            f" · 퇴근 기록이 없는 {hs.no_out}일은 빼고 계산" if hs.no_out else ""))

    def _fill_people_list(self, m: att.Month, today: date, who: str) -> None:
        from PySide6.QtGui import QFont, QFontMetrics
        lst = self.people_list
        lst.clear()
        names = self.visible_people(m)
        for p in names:
            it = lst.add_row(p, data=p)
            if p == who:
                lst.setCurrentItem(it)
        lst.fit_height()
        f = QFont(lst.font())  # the chosen row is drawn 600: measure that
        f.setPixelSize(tokens.type_style("mac-body")["size"])
        f.setWeight(QFont.Weight(600))
        text = max((QFontMetrics(f).horizontalAdvance(p) for p in names), default=0)
        lst.setFixedWidth(text + 2 * (tokens.space("row-pad") + tokens.space("space-1")) + 4)

    def _fill_bands(self, m: att.Month, person: str, today: date) -> None:
        s = self.settings()
        hs = att.hour_stats(m, person, today)
        self.c_times.set_title(f"출·퇴근 시각 · {person}" if person else "출·퇴근 시각")
        self.t_avg.setText(f"평균 출근 {att.clock_text(hs.avg_in)} · 평균 퇴근 {att.clock_text(hs.avg_out)}")
        now = datetime.now()
        rows = []
        for d in m.dates():
            if d > today:
                break
            info = att.day_info(d, s, self.holidays, self.excluded)
            v = m.get(d, person)
            st = att.day_status(m, d, person, s, self.leaves)
            label = f"{d.month}/{d.day} {att.WEEKDAYS[d.weekday()]}"
            if st == "leave" or (st == "text" and info.workday):
                rows.append((label, None, None, "away", "휴가" if st == "leave" else str(v)))
            elif isinstance(v, time):
                start = v.hour * 60 + v.minute
                w = att.work_minutes(m, d, person)
                kind = "late" if st == "late" else "ontime"
                if w is not None:
                    out = m.get_out(d, person)
                    rows.append((label, start, start + w, kind,
                                 f"{v.strftime('%H:%M')}–{out.strftime('%H:%M')} · {att.hours_text(w)}"))
                elif d == today:
                    rows.append((label, start, max(start + 1, now.hour * 60 + now.minute), "open",
                                 f"{v.strftime('%H:%M')} · 근무 중"))
                else:
                    rows.append((label, start, None, "open", f"{v.strftime('%H:%M')} · 퇴근 기록 없음"))
            elif info.workday:
                rows.append((label, None, None, "none", "기록 없음"))
        self.bands.set_rows(rows, s.deadline.hour * 60 + s.deadline.minute)

    def _fill_heat(self, m: att.Month, today: date) -> None:
        from .viz import HCell, HRow
        s = self.settings()
        dates = m.dates()
        cols = [(str(d.day), None) for d in dates]
        rows = []
        for p in self.visible_people(m):
            cells, total = [], 0
            for d in dates:
                st = att.day_status(m, d, p, s, self.leaves) if d <= today else "none"
                w = att.work_minutes(m, d, p) if d <= today else None
                tip = f"{p} · {_day_label(d)}"
                if st in ("leave", "text"):
                    word = "휴가" if st == "leave" else str(m.get(d, p))
                    cells.append(HCell(word[:1], muted=True, tip=f"{tip} · {word}"))
                elif w is not None:
                    total += w
                    cells.append(HCell(str(round(w / 60)), att.hours_level(w), tip=f"{tip} · {att.hours_text(w)}"))
                elif isinstance(m.get(d, p), time):
                    cells.append(HCell("?", muted=True, tip=tip + (" · 근무 중" if d == today else " · 퇴근 기록 없음")))
                else:
                    cells.append(HCell())
            rows.append(HRow(p, cells, f"{total // 60}시간", target=p, tip=f"{p} 고르기"))
        self.heat.set_data(cols, rows, row_w=64, total_w=56)

    # ---- picking -------------------------------------------------------------------------
    def _cell_clicked(self, row: int, col: int) -> None:
        it = self.table.item(row, col) or self.table.item(row, 0)
        d = it.data(DATE_ROLE) if it is not None else None
        if col > 0 and self.col_person(col) and (it is None or it.data(KIND_ROLE) != "fold"):
            self.sel_person = self.col_person(col)
        self.sel_day = d
        self.inspector.show_person(self.sel_person, self.month(), self.sel_day)
        self._fill_table(self.month())
        self._fill_stats(self.month())

    def _header_clicked(self, col: int) -> None:
        if col > 0:
            self.sel_person = self.col_person(col)
            self.inspector.show_person(self.sel_person, self.month(), self.sel_day)
            self._fill_table(self.month())
            self._fill_stats(self.month())

    # ---- actions -------------------------------------------------------------------------
    def _open_sheet(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if self.store and self.store.file_id:
            QDesktopServices.openUrl(QUrl(f"https://docs.google.com/spreadsheets/d/{self.store.file_id}/edit"))

    def edit_settings(self) -> None:
        if not (self.store and self.store.file_id):
            return
        m = self.month()
        dlg = AttendanceSettingsDialog(self.store, self.location or "Lab Management / 출퇴근 기록",
                                       len(m.people) if m else 0, self.month_key, self)
        if dlg.exec():
            self.refresh()
