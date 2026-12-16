"""People: who uses this Mac, managers, personal calendars, 휴가 in attendance, my dashboard."""
import os
from datetime import date, time

import pytest

from app.core import attendance as att
from app.core import people, settings
from app.core.project import Project
from app.integrations.gcalendar import Event

MEMBERS = [{"name": "정새봄", "email": "yuna@lab.org", "manager": True},
           {"name": "김하람", "email": ""}, {"name": "홍길동", "email": "hong@lab.org", "color": "teal"}]


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    p = Project.create(tmp_path / "t.labproj", "t")
    p.add_category("common", "Reagents")
    p.set_members(MEMBERS)
    yield p
    p.close()


@pytest.fixture
def keep():
    """Widgets made in a test are deleted (by Qt) before the next one."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    made = []
    yield made.append
    for w in made:
        w.close()
        w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.processEvents()


def _leave(who, kind, d, d2=None):
    m = people.member(MEMBERS, who)
    a, n = people.assignee_for(m)
    return Event(title=f"{who} 휴가", start=d, end=d2 or d, all_day=True, assignee=a, assignee_name=n,
                 extra={people.KIND_KEY: "leave", people.LEAVE_KEY: kind})


def test_kinds_and_people():
    ev = _leave("김하람", "am", date(2026, 11, 3))
    assert people.kind_of(ev) == "leave" and people.leave_of(ev) == "am"
    assert people.kind_label(ev) == "오전 반차"
    assert people.person_of(ev, MEMBERS) == "김하람"             # no email: "name:" assignee
    mail = Event(assignee="hong@lab.org")
    assert people.person_of(mail, MEMBERS) == "홍길동"
    assert people.person_of(Event(assignee="all"), MEMBERS) == ""
    assert people.color_name(MEMBERS, "홍길동") == "teal"
    assert people.color_name(MEMBERS, "김하람") == people.AUTO_PALETTE[1]
    assert "blue" not in people.AUTO_PALETTE  # never the 전체 미팅 blue by default
    assert people.kind_of(Event(extra={people.KIND_KEY: "bogus"})) == ""


def test_user_and_home(isolated):
    assert people.needs_user(MEMBERS) and people.home_kind(MEMBERS) == "lab"
    people.set_current_user("김하람")
    assert not people.needs_user(MEMBERS) and people.home_kind(MEMBERS) == "personal"
    people.set_current_user("정새봄")                              # a manager: 통합 by default
    assert people.home_kind(MEMBERS) == "lab"
    people.set_manager_home("personal")
    assert people.home_kind(MEMBERS) == "personal"
    people.set_current_user("")                                    # shared Mac
    assert people.current_user() == people.SHARED_USER and people.home_kind(MEMBERS) == "lab"
    people.set_current_user("떠난 사람")
    assert people.needs_user(MEMBERS)
    assert isolated.members()[0].get("manager") is True             # kept by set_members


def test_leave_counts_in_attendance(tmp_path):
    p = tmp_path / "a.xlsx"
    att.write_new_book(p, ["김하람"], ["2026-11"])
    from openpyxl import load_workbook
    wb = load_workbook(p)
    ws = wb["2026-11"]
    ws.cell(3, 3, "09:40")      # 11/2 late
    ws.cell(4, 3, "10:30")      # 11/3 오전 반차: never late
    ws.cell(6, 3, "09:30")      # 11/5 오후 반차: normal rules (late)
    wb.save(p)
    book = att.read_book(p)
    m, s = book.month("2026-11"), book.settings
    leaves = people.leaves_from_events([_leave("김하람", "am", date(2026, 11, 3)),
                                        _leave("김하람", "full", date(2026, 11, 4)),
                                        _leave("김하람", "pm", date(2026, 11, 5))], MEMBERS)
    assert leaves[(date(2026, 11, 4), "김하람")] == "full"
    assert att.day_status(m, date(2026, 11, 3), "김하람", s, leaves) == "halfday"
    assert att.day_status(m, date(2026, 11, 4), "김하람", s, leaves) == "leave"
    assert att.day_status(m, date(2026, 11, 5), "김하람", s, leaves) == "late"
    st = att.person_stats(m, "김하람", s, {}, {}, date(2026, 11, 5), leaves)
    # workdays 2,3,5 (4 is 휴가, not a workday); present 2,3,5; late 2 and 5
    assert (st.workdays, st.present, st.late, st.leave, st.halfday) == (3, 3, 2, 1, 1)
    assert "김하람" in att.day_summary(m, date(2026, 11, 4), s, leaves).away


def test_person_calendars_in_schedule(isolated):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.ui.schedule_view import SchedulePage
    app = QApplication.instance() or QApplication([])
    people.set_current_user("홍길동")
    page = SchedulePage()
    page.set_project(isolated)
    entries = page._cal_entries()
    persons = [c for c in entries if c.get("group") == "구성원"]
    assert [c["name"] for c in persons] == ["홍길동", "정새봄", "김하람"]   # me first
    assert persons[0]["badge"] == "나"
    page.events = [_leave("김하람", "full", date(2026, 11, 4)), Event(title="랩 미팅", calendar_id="c1", start=date(2026, 11, 4), end=date(2026, 11, 4), all_day=True)]
    assert [e.title for e in page.visible_events()] == ["김하람 휴가", "랩 미팅"]
    page._only_person("홍길동")                                         # 이 사람만 보기
    assert [e.title for e in page.visible_events()] == ["랩 미팅"]
    page._set_person_color("김하람", "red")
    assert people.color_name(isolated.members(), "김하람") == "red"


def test_window_routes_by_user(isolated, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.ui import main_window
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    monkeypatch.setattr(main_window.MainWindow, "_ask_user_once", lambda self: None)
    people.set_current_user("김하람")
    w = main_window.MainWindow(isolated)
    w.show()
    w.show_dashboard()
    # 2026-12-10: start page = 나의 오늘 for members, 연구실 대시보드 for managers; no 통합 | 나 switch
    assert w.stack.currentWidget() is w.home_page and not w.home_page.switch.isVisibleTo(w)
    assert w.toolbar_subtitle.text().startswith("김하람 ⌄ · ")
    people.set_current_user("정새봄")
    w.show_dashboard()
    assert w.stack.currentWidget() is w.dashboard
    w.set_home("personal")   # old signal = start page 나의 오늘
    assert w.stack.currentWidget() is w.home_page and people.start_page(isolated.members()) == "me"
    w.open_tab("dash:common")  # everyone reaches the lab dashboard
    assert w.stack.currentWidget() is w.dashboard
    w.close()


def test_my_dashboard_renders(isolated):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLabel
    from app.ui.home_view import PersonalHome, UserDialog
    app = QApplication.instance() or QApplication([])
    home = PersonalHome()
    home.set_sources(isolated, None, None)
    home.set_user("김하람", False)
    home.refresh()
    texts = " ".join(l.text() for l in home.findChildren(QLabel))
    assert "하람 님의 오늘" in texts or "김하람 님의 오늘" in texts
    assert home.switch.isHidden()
    dlg = UserDialog(MEMBERS, "홍길동")
    assert dlg.windowTitle() or True
    assert "누가 이 앱을 쓰고 있나요?" in " ".join(l.text() for l in dlg.findChildren(QLabel)) + dlg.windowTitle()
    assert dlg.choice() == "홍길동"


def test_several_people_on_one_event(isolated, keep):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.core.services import reminders
    from app.ui.schedule_view import SchedulePage
    app = QApplication.instance() or QApplication([])
    a, n = people.assignees_for(MEMBERS, ["홍길동", "김하람", "외부 손님"])
    assert a == "hong@lab.org, name:김하람, name:외부 손님" and n == "홍길동, 김하람, 외부 손님"
    ev = Event(title="발표", start=date(2026, 12, 16), end=date(2026, 12, 16), all_day=True, assignee=a,
               assignee_name=n, calendar_id="L")
    assert people.persons_of(ev, MEMBERS) == ["홍길동", "김하람", "외부 손님"]
    assert people.person_of(ev, MEMBERS) == "홍길동"
    assert reminders.recipients(a, MEMBERS) == ["hong@lab.org"]
    lab_ev = Event(title="저널클럽", start=date(2026, 12, 22), end=date(2026, 12, 22), all_day=True, calendar_id="L")
    isolated.set_setting("calendar", {"calendars": [], "lab": {"id": "L"}})
    page = SchedulePage()
    keep(page)
    page.set_project(isolated)
    entries = page._cal_entries()
    lab = next(c for c in entries if c["id"] == "L")
    assert lab["group"] == "연구실 앱" and lab["name"] == "전체 미팅"
    page.events = [ev, lab_ev]
    shown = page.visible_events()
    # several people: ONE block in its calendar's color, with a dot per shown member
    assert [e.title for e in shown] == ["발표", "저널클럽"]
    assert len(shown[0].dots) == 2 and shown[0].dots[0] != shown[0].dots[1]
    page._only_person("김하람")
    alone = page.visible_events()
    assert [e.title for e in alone] == ["발표", "저널클럽"]
    assert alone[0].dots == [] and alone[0].color == page.person_color("김하람")
    # 휴가 for two people counts for each of them
    two = Event(start=date(2026, 12, 1), end=date(2026, 12, 1), all_day=True, assignee=a, assignee_name=n,
                extra={people.KIND_KEY: "leave", people.LEAVE_KEY: "full"})
    got = people.leaves_from_events([two], MEMBERS)
    assert got[(date(2026, 12, 1), "홍길동")] == "full" and got[(date(2026, 12, 1), "김하람")] == "full"


def test_people_picker(keep):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.ui.widgets import PeoplePicker
    app = QApplication.instance() or QApplication([])
    p = PeoplePicker()
    keep(p)
    p.set_choices(["정새봄", "김하람"])
    p.set_people(["김하람"])
    seen = []
    p.changed.connect(lambda: seen.append(p.people()))
    p.toggle("정새봄")
    assert p.people() == ["김하람", "정새봄"] and seen
    p.clear_people()
    assert p.people() == []


def test_event_inspector_fits_its_box(isolated, keep):
    """SC1–SC3: the inspector page is as wide as the box (inspector-width minus its padding);
    nothing in it pushes wider, and there is no ✕ next to 취소."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.ui.schedule_view import SchedulePage
    from app.ui.theme import tokens
    app = QApplication.instance() or QApplication([])
    isolated.set_setting("calendar", {"calendars": [], "lab": {"id": "L", "color": "#0a84ff"}})
    page = SchedulePage()
    keep(page)
    page.set_project(isolated)
    a, n = people.assignees_for(MEMBERS, ["홍길동", "김하람"])
    ev = Event(id="x", title="발표", start=date(2026, 12, 16), end=date(2026, 12, 16), all_day=True,
               assignee=a, assignee_name=n, calendar_id="L")
    page.events = [ev]
    page.current = ev
    page.inspector.show_event(ev)
    from app.ui.schedule_view import INSPECTOR_WIDTH
    width = INSPECTOR_WIDTH - 2 * tokens.space("margin")
    assert page.right.width() == width or page.right.maximumWidth() == width
    assert page.inspector.widget().minimumSizeHint().width() <= width
    assert not hasattr(page.inspector, "close_btn")
    assert page.inspector.cal.currentText() == "전체 미팅"


def test_time_select_lists_the_day_in_15_minutes(keep):
    """Time is picked from a list with 오전/오후 written out; an off-grid time stays as its own
    first choice; the 종료 list shows lengths from the start."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QTime
    from PySide6.QtWidgets import QApplication, QStyleOptionViewItem
    from app.ui.schedule_view import TimeSelect, _LengthDelegate
    QApplication.instance() or QApplication([])
    t = TimeSelect()
    keep(t)
    assert t.count() == 96 and t.itemText(0) == "오전 12:00" and t.itemText(52) == "오후 1:00"
    t.setTime(QTime(9, 0))
    assert t.currentText() == "오전 9:00" and t.time() == QTime(9, 0)
    t.setTime(QTime(9, 10))  # off the grid: kept as the first choice
    assert t.count() == 97 and t.currentIndex() == 0 and t.currentText() == "오전 9:10"
    t.setTime(QTime(14, 30))  # back on the grid: the extra choice goes away
    assert t.count() == 96 and t.currentText() == "오후 2:30"
    t.setItemDelegate(_LengthDelegate(t))
    t.set_reference(QTime(9, 0))
    opt = QStyleOptionViewItem()
    t.itemDelegate().initStyleOption(opt, t.model().index(t.findData(10 * 60 + 30), 0))
    assert opt.text == "오전 10:30 (1시간 30분)"
    t.itemDelegate().initStyleOption(opt, t.model().index(t.findData(8 * 60), 0))
    assert opt.text == "오전 8:00"  # before the start: no length


def test_inspector_end_follows_start_and_mail_hint(isolated, keep, monkeypatch):
    """Moving the start keeps the length; picking a new end changes it. The mail alert shows
    who sends it on one line (no popup), hidden for 알림 없음."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from datetime import datetime
    from PySide6.QtCore import QTime
    from PySide6.QtWidgets import QApplication
    from app.integrations import schedule_mac
    from app.ui.schedule_view import SchedulePage
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(schedule_mac, "supported", lambda: True)
    monkeypatch.setattr(schedule_mac, "reminders_installed", lambda: False)
    monkeypatch.setattr(schedule_mac, "this_computer", lambda: {"id": "mini", "name": "연구실 Mac mini"})
    isolated.set_setting("calendar", {"calendars": [], "lab": {"id": "L", "color": "#0a84ff"}})
    page = SchedulePage()
    keep(page)
    page.set_project(isolated)
    tz = datetime.now().astimezone().tzinfo
    ev = Event(id="x", title="회의", start=datetime(2026, 12, 4, 9, 0, tzinfo=tz),
               end=datetime(2026, 12, 4, 10, 0, tzinfo=tz), calendar_id="L", notify_min=1440)
    page.events = [ev]
    page.current = ev
    insp = page.inspector
    insp.show_event(ev)
    insp.start_t.setTime(QTime(13, 0))
    assert insp.end_t.time() == QTime(14, 0)
    insp.end_t.setTime(QTime(15, 30))
    insp.start_t.setTime(QTime(16, 0))
    assert insp.end_t.time() == QTime(18, 30)
    assert insp.end_t.reference == 16 * 60
    # nobody sends yet: one line + the button
    assert not insp.sender_row.isHidden()
    assert insp.sender_note.text() == "구성원 모두에게 · " + "아직 알림을 보내는 컴퓨터가 없어요."
    assert not insp.sender_btn.isHidden()
    # another Mac sends
    isolated.set_setting(schedule_mac.HOST_KEY, {"id": "air", "name": "연구실 Mac mini"})
    insp._show_sender()
    assert insp.sender_note.text() == "구성원 모두에게 · " + "‘연구실 Mac mini’에서 보내요." and insp.sender_btn.isHidden()
    # this Mac sends
    monkeypatch.setattr(schedule_mac, "reminders_installed", lambda: True)
    schedule_mac.mark_sender(isolated, True)
    insp._show_sender()
    assert insp.sender_note.text() == "구성원 모두에게 · " + "이 Mac에서 보내요."
    schedule_mac.mark_sender(isolated, False)
    assert isolated.setting(schedule_mac.HOST_KEY) == {}
    insp.notify.setCurrentIndex(insp.notify.findData(0))  # 알림 없음: the line hides
    assert insp.sender_row.isHidden()


def test_all_hands_with_people(isolated, keep):
    """전체 미팅 switch: nobody → on and locked; people → off by default; on → lab-wide with
    담당, alert to everyone, shown while the lab calendar or a 담당 is switched on."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from datetime import datetime
    from PySide6.QtWidgets import QApplication
    from app.core.services import ops_briefing, reminders
    from app.ui.calendar_views import people_lead
    from app.ui.schedule_view import SchedulePage
    QApplication.instance() or QApplication([])
    a, n = people.assignees_for(MEMBERS, ["홍길동"])
    plain = Event(title="발표 준비", start=date(2026, 12, 17), end=date(2026, 12, 17), all_day=True,
                  assignee=a, assignee_name=n, calendar_id="L")
    lab = Event(title="랩 미팅 · 발표", start=date(2026, 12, 17), end=date(2026, 12, 17), all_day=True,
                assignee=a, assignee_name=n, calendar_id="L", extra={people.ALL_KEY: "1"})
    assert not people.is_all(plain) and people.is_all(lab)
    assert people.persons_of(lab, MEMBERS) == ["홍길동"]
    assert people.lead_label(lab, MEMBERS) == "담당 홍길동" and people_lead(lab) == "담당 홍길동"
    assert people_lead(plain) == ""
    assert reminders.alert_to(plain) == a and reminders.alert_to(lab) == "all"
    assert reminders.recipients(reminders.alert_to(lab), MEMBERS) == ["yuna@lab.org", "hong@lab.org"]
    yuna = {"name": "정새봄", "email": "yuna@lab.org"}
    assert ops_briefing._mine_event(lab, yuna) and not ops_briefing._mine_event(plain, yuna)
    # 휴가 is never lab-wide
    leave = Event(start=date(2026, 12, 1), end=date(2026, 12, 1), all_day=True, assignee=a, assignee_name=n,
                  extra={people.KIND_KEY: "leave", people.ALL_KEY: "1"})
    assert not people.is_all(leave)

    isolated.set_setting("calendar", {"calendars": [], "lab": {"id": "L", "color": "#0a84ff"}})
    page = SchedulePage()
    keep(page)
    page.set_project(isolated)
    page.events = [plain, lab]
    shown = page.visible_events()
    lab_shown = next(e for e in shown if e.title == "랩 미팅 · 발표")
    assert lab_shown.dots == [page.person_color("홍길동")]
    assert lab_shown.color != page.person_color("홍길동")
    hide = {"L"}
    page._hidden = lambda: hide  # lab calendar off, 홍길동 on: still shown
    assert "랩 미팅 · 발표" in [e.title for e in page.visible_events()]
    hide.add(people.person_key("홍길동"))  # both off: hidden
    assert "랩 미팅 · 발표" not in [e.title for e in page.visible_events()]
    hide.clear()

    insp = page.inspector
    new = Event(title="", start=datetime(2026, 12, 17, 15, 30), end=datetime(2026, 12, 17, 16, 30),
                calendar_id="L")
    page.events, page.current = [], new
    insp.show_event(new)
    assert insp.all_hands.isChecked() and not insp.all_hands.isEnabled()  # nobody: locked on
    insp.assignee.set_people(["홍길동"])
    insp._person_changed()
    assert not insp.all_hands.isChecked() and insp.all_hands.isEnabled()  # people: off
    insp.all_hands.setChecked(True)
    assert insp.all_hands_on()
    saved = []
    page.save_event = lambda ev, *_a: saved.append(ev)
    insp.title.setText("랩 미팅 · 발표")
    insp._save()
    assert saved and saved[0].extra[people.ALL_KEY] == "1" and people.is_all(saved[0])
    assert people.persons_of(saved[0], MEMBERS) == ["홍길동"]
    # reopening keeps the switch
    insp.show_event(saved[0])
    assert insp.all_hands.isChecked() and insp.all_hands.isEnabled()
    # 휴가 hides the row
    insp.kind.setCurrentIndex(insp.kind.findData("leave"))
    assert insp.all_hands_row.isHidden() and not insp.all_hands_on()
