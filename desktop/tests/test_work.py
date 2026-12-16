"""Work tab: rotation filling, re-sorting, deleting from a date, the current/next task."""
from datetime import date, datetime, timedelta

from app.core import work as w


def _proj(**kw):
    return w.WorkProject(name="청소", members=["A", "B", "C"], freq="weekly", **kw)


def test_dates_by_frequency():
    d = date(2026, 11, 6)  # a Friday
    assert w.dates(d, "weekly", 3) == [date(2026, 11, 6), date(2026, 11, 13), date(2026, 11, 20)]
    assert w.dates(d, "alternate", 2) == [d, date(2026, 11, 8)]
    assert w.dates(d, "weekdays", 3) == [d, date(2026, 11, 9), date(2026, 11, 10)]  # skips the weekend
    assert w.dates(date(2026, 11, 7), "weekdays", 1) == [date(2026, 11, 9)]
    assert w.dates(date(2026, 1, 31), "monthly", 3) == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)]
    assert w.dates(d, "biweekly", 2)[1] == date(2026, 11, 20)


def test_fill_from_first_person_and_resort():
    p = _proj()
    tasks = w.fill_rotation(p, [], "B", date(2026, 11, 2), count=5)
    assert [t.assignee for t in w.of_project(tasks, p.id)] == ["B", "C", "A", "B", "C"]
    cur, nxt = w.current_next(tasks, p.id)
    assert (cur.assignee, nxt.assignee) == ("B", "C")
    tasks = w.set_done(tasks, cur.id)
    cur, nxt = w.current_next(tasks, p.id)
    assert (cur.assignee, nxt.assignee) == ("C", "A")  # the highlight moves on
    # someone moved the 3rd one and swapped a person; re-sort from it puts the order back
    third = w.of_project(tasks, p.id)[2]
    tasks = w.assign(w.move(tasks, third.id, date(2026, 11, 18)), third.id, "C")
    tasks = w.resort_from(p, tasks, date(2026, 11, 16))
    open_ = [t for t in w.of_project(tasks, p.id) if t.day >= date(2026, 11, 16)]
    assert [(t.day.day, t.assignee) for t in open_] == [(18, "C"), (25, "A"), (2, "B")]
    # delete from a date keeps the done record and the earlier ones
    tasks = w.delete_from(p.id, tasks, date(2026, 11, 20))
    assert [t.day.day for t in w.of_project(tasks, p.id)] == [2, 9, 18]


def test_turn_shared_by_two_people(tmp_path):
    p = _proj(per_turn=2)
    # 순번 boxes of two (the last one short): [A, B] · [C]
    assert p.groups() == [["A", "B"], ["C"]]
    tasks = w.fill_rotation(p, [], "C", date(2026, 11, 2), count=4)
    assert [t.people for t in w.of_project(tasks, p.id)] == [["C"], ["A", "B"], ["C"], ["A", "B"]]
    t = w.of_project(tasks, p.id)[1]
    tasks = w.toggle_person(tasks, t.id, "B")
    assert next(x for x in tasks if x.id == t.id).people == ["A"]
    tasks = w.add_person(tasks, t.id, "C")
    assert next(x for x in tasks if x.id == t.id).people == ["A", "C"]
    path = tmp_path / "w.xlsx"
    w.write_work(path, [p], tasks)
    ps, ts = w.read_work(path)
    assert ps[0].per_turn == 2 and w.of_project(ts, p.id)[1].people == ["A", "C"]
    # more per turn than people: everyone once
    assert w.fill_rotation(_proj(per_turn=5), [], "A", date(2026, 11, 2), count=1)[0].people == ["A", "B", "C"]


def test_members_reorder_and_swap():
    assert w.reorder(["A", "B", "C"], "C", 0) == ["C", "A", "B"]
    p = _proj()
    t = w.fill_rotation(p, [], "A", date(2026, 11, 2), count=2)
    a, b = w.of_project(t, p.id)
    t = w.swap_people(t, a.id, b.id)
    assert [x.assignee for x in w.of_project(t, p.id)] == ["B", "A"]


def test_workbook_round_trip(tmp_path):
    p = _proj(task_title="실험실 청소")
    m = w.WorkProject(name="논문", kind="milestone", members=["A", "B"])
    tasks = w.fill_rotation(p, [], "A", date(2026, 11, 2), count=3)
    tasks.append(w.WorkTask(project_id=m.id, date="2026-12-01", assignee="B", title="초고"))
    tasks = w.set_done(tasks, tasks[0].id)
    board = w.WorkBoard(None, tmp_path, local=tmp_path / "업무.xlsx")
    board.save(lambda _p, _t: ([p, m], tasks))
    projects, again = w.read_work(tmp_path / "업무.xlsx")
    assert [(x.name, x.kind, x.members, x.freq) for x in projects] == [
        ("청소", "rotation", ["A", "B", "C"], "weekly"), ("논문", "milestone", ["A", "B"], "weekly")]
    assert sorted((t.date, t.assignee, t.done) for t in again) == sorted((t.date, t.assignee, t.done) for t in tasks)
    assert again[0].title in ("실험실 청소", "초고")


def test_work_tab_dashboard_and_calendar(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.core import settings
    from app.core.project import Project
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    from app.ui.main_window import MainWindow
    proj = Project.create(tmp_path / "t.labproj", "t")
    win = MainWindow(proj)
    ctrl = win.work
    p = w.WorkProject(name="청소", members=["A", "B", "C"])
    ctrl.upsert_project(p)
    ctrl.fill(p.id, "B", date(2026, 11, 2), (2026, 2), "weekly")
    assert (tmp_path / "업무.xlsx").exists()
    win.open_tab("work")
    assert win.stack.currentWidget() is win.work_page and win.work_page.pid == p.id
    assert win.work_page.people.names == ["A", "B", "C"]
    # dashboard box: this turn B; 다음 담당자 · 날짜 are hidden (the 연구실 2주 timeline shows them)
    sec = win.dashboard.work_section
    assert [sec.table.item(0, c).text() for c in (0, 1)] == ["청소", "2. B"]
    assert sec.table.isColumnHidden(3) and sec.table.isColumnHidden(4)
    sec.table.cellClicked.emit(0, 1)  # the blue person = done
    app.processEvents()
    # done: the row moves on to the next turn (C), highlighted
    assert sec.table.item(0, 1).text() == "3. C" and sec.table.item(0, 1).font().weight() == 600
    assert sec.undo_btn.isEnabled() and sec.table.columnCount() == 5
    # drag-and-drop paths (the signals the drop handlers emit)
    win.work_page.people.reordered.emit(["C", "A", "B"])
    assert ctrl.project(p.id).members == ["C", "A", "B"]
    first_open = w.current_next(ctrl.tasks(), p.id)[0]
    win.work_page.month.task_moved.emit(first_open.id, date(2026, 11, 10))
    win.work_page.month.task_assigned.emit(first_open.id, "A")
    t = ctrl.task(first_open.id)
    assert (t.date, t.assignee) == ("2026-11-10", "A")
    ctrl.undo()
    assert ctrl.task(first_open.id).assignee == "C"
    # the 일정 calendar shows them as the 업무 calendar and a drag there moves the task
    evs = [e for e in win.schedule_page.visible_events() if e.calendar_id == "work"]
    assert len(evs) == 9 and evs[0].all_day
    from datetime import datetime
    win.schedule_page.move_event(evs[1], datetime(2026, 11, 20, 0, 0), datetime(2026, 11, 21, 0, 0))
    assert ctrl.task(evs[1].extra["work_task"]).date == "2026-11-20"
    win.close()
    proj.close()


def test_rotation_period_by_year_and_half(tmp_path):
    p = _proj()
    p.until = "2027-1"
    tasks = w.fill_rotation(p, [], "A", date(2026, 11, 2))  # weekly through 2027-06-30
    days = [t.day for t in tasks]
    assert days[0] == date(2026, 11, 2) and days[-1] <= date(2027, 6, 30) < days[-1] + timedelta(weeks=1)
    assert w.parse_half("2026년 하반기") == (2026, 2) and w.parse_half("2027-1") == (2027, 1)
    assert w.half_end(2026, 1) == date(2026, 6, 30)
    # unset period = the start's own half; saved as "2027년 상반기" and read back
    assert _proj().until_half == w.half_of(date.fromisoformat(_proj().start))
    path = tmp_path / "업무.xlsx"
    w.write_work(path, [p], tasks)
    ps, _ = w.read_work(path)
    assert ps[0].until_half == (2027, 1)


def test_owner_duty_and_requests_round_trip(tmp_path):
    from openpyxl import load_workbook
    path = tmp_path / "업무.xlsx"
    rot = _proj()
    own = w.WorkProject(name="액체질소 관리", kind="owner", members=["김민준", "정하늘"], note="금요일 충전")
    tasks = w.fill_rotation(rot, [], "B", date(2026, 11, 2), count=2)
    board = w.WorkBoard(None, tmp_path, local=path)
    board.save(lambda _p, _t: ([rot, own], tasks))
    # a tab another app added (e.g. something new on the web) is kept when the desktop writes
    wb = load_workbook(path)
    wb.create_sheet("메모").append(["x", "y"])
    wb.save(path)
    targets = dict((p.id, ppl) for p, ppl in w.request_targets([rot, own], tasks))
    assert targets[own.id] == ["김민준", "정하늘"] and targets[rot.id] == ["B"]
    assert [p.kind for p, _ in w.request_targets([rot, own], tasks)] == ["owner", "rotation"]
    board = w.WorkBoard(None, tmp_path, local=path)
    board.load()
    req = board.send_request("A", own.id, "  내일 문 열어 주세요  ", when=datetime(2026, 11, 12, 9, 30))
    assert (req.to, req.memo, req.date, req.mailed) == (["김민준", "정하늘"], "내일 문 열어 주세요", "2026-11-12 09:30", "")
    for bad, msg in (("", "내용"), ("x", None)):
        try:
            board.send_request("A", own.id if not bad else "nope", bad and "hi")
            raise AssertionError("expected ValueError")
        except ValueError:
            pass
    board.ack_request(req.id, "정하늘", when=datetime(2026, 11, 12, 10, 0))
    # editing 업무 afterwards keeps the requests and the other tab
    board.save(lambda p, t: (p, t))
    again = w.read_requests(path)
    assert len(again) == 1 and again[0].acked and (again[0].ack_by, again[0].ack_at) == ("정하늘", "2026-11-12 10:00")
    projects, _ = w.read_work(path)
    o = next(p for p in projects if p.kind == "owner")
    assert (o.name, o.members, o.note, o.kind_label) == ("액체질소 관리", ["김민준", "정하늘"], "금요일 충전", "담당")
    assert "메모" in load_workbook(path).sheetnames
    # an old file without a 요청 tab reads as no requests
    w.write_work(tmp_path / "old.xlsx", [rot], tasks, [])
    assert w.read_requests(tmp_path / "old.xlsx") == []


def test_requests_page(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.core import settings
    from app.core.project import Project
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    s = settings.load_settings()
    s["requester_name"] = "정하늘"
    settings.save_settings(s)
    from app.ui.main_window import MainWindow
    proj = Project.create(tmp_path / "t.labproj", "t")
    win = MainWindow(proj)
    ctrl = win.work
    own = w.WorkProject(name="액체질소 관리", kind="owner", members=["김민준", "정하늘"])
    ctrl.upsert_project(own)
    # the 업무 page shows the owner duty without the month calendar; its button opens 업무 요청
    win.show_work(own.id)
    assert win.work_page.owner_box.isVisibleTo(win.work_page) and not win.work_page.month.isVisibleTo(win.work_page)
    assert own.id not in [p.id for p in win.dashboard.work_section.ctrl.projects() if p.kind != "owner"]
    win.work_page.ask_btn.click()
    page = win.requests_page
    assert win.stack.currentWidget() is page and page.compose.work.currentData() == own.id
    assert page.compose.recipients() == ["김민준", "정하늘"]  # 받는 사람 = 이 업무 담당자 모두
    assert page.compose.to.text() == "이 업무 담당: 김민준, 정하늘"
    page.compose.memo.setPlainText("CO₂ 봄베 교체 부탁해요")
    assert page.compose.send.isEnabled()
    page.compose.send.click()
    app.processEvents()
    assert page.compose.memo.toPlainText() == "" and page.table.rowCount() == 1
    assert [page.table.item(0, c).text() for c in (1, 2, 3, 5)] == ["액체질소 관리", "CO₂ 봄베 교체 부탁해요", "정하늘", "확인 전"]
    page.set_filter("to")
    btn = page.table.cellWidget(0, 6)
    assert btn is not None and btn.text() == "확인"
    btn.click()
    app.processEvents()
    assert ctrl.requests()[0].acked and page.table.item(0, 5).text() == "확인함"
    page.set_filter("from")
    assert page.table.rowCount() == 1
    win.open_tab("requests")
    assert win.stack.currentWidget() is page and page.header.title.text() == "업무 요청"
    # 2026-12-10: a request without a 업무, to one person
    page.lab_names = lambda: ["김민준", "박서준"]  # the window gives the lab's members (none in this project)
    page.compose.work.setCurrentIndex(0)
    i = page.compose.who.findData("김민준")
    assert page.compose.work.currentData() == "" and i > 0
    page.compose.who.setCurrentIndex(i)
    page.compose.memo.setPlainText("내일 시약 좀 빌려주세요")
    assert page.compose.send.isEnabled()
    page.compose.send.click()
    app.processEvents()
    last = ctrl.requests()[-1]
    assert (last.work_id, last.to, last.memo) == ("", ["김민준"], "내일 시약 좀 빌려주세요")
    win.close()
    proj.close()


def test_units_steps_and_spans():
    p = _proj(per_turn=2, every=2)
    p.members = ["A", "B", "C", "D", "E", "F"]
    assert (p.unit, p.step, p.unit_label) == ("week", 2, "2주마다")
    ts = w.fill_rotation(p, [], "C", date(2026, 11, 30), count=3)
    got = [(t.day, t.people) for t in w.of_project(ts, p.id)]
    assert got == [(date(2026, 11, 30), ["C", "D"]), (date(2026, 12, 14), ["E", "F"]), (date(2026, 12, 28), ["A", "B"])]
    # 2주마다: one week on, the week between stays empty
    assert w.turn_span(p, w.of_project(ts, p.id)[0]) == (date(2026, 11, 30), date(2026, 12, 6))
    d = w.WorkProject(name="n", members=["A"], freq="daily", every=3)
    assert (d.unit, d.unit_label) == ("date", "3일마다")
    assert [t.day.day for t in w.fill_rotation(d, [], "A", date(2026, 12, 1), count=3)] == [1, 4, 7]
    assert w.WorkProject(freq="biweekly").step == 2 and w.WorkProject(freq="alternate").unit_label == "2일마다"


def test_check_per_person_records_the_day():
    p = _proj(per_turn=2)
    p.members = ["A", "B", "C", "D"]
    ts = w.fill_rotation(p, [], "A", date(2026, 11, 30), count=2)
    t = w.of_project(ts, p.id)[0]
    ts = w.check(p, ts, t.id, "A", True, datetime(2026, 12, 4, 9, 0))
    t1 = next(x for x in ts if x.id == t.id)
    assert not t1.done and t1.checks() == {"A": "2026-12-04"} and t1.person_done("A") and not t1.person_done("B")
    ts = w.check(p, ts, t.id, "B", True, datetime(2026, 12, 5, 9, 0))
    t2 = next(x for x in ts if x.id == t.id)
    assert t2.done and t2.done_by == "A 2026-12-04, B 2026-12-05"
    ts = w.check(p, ts, t.id, "B", False)
    assert not next(x for x in ts if x.id == t.id).done  # tap again = undo


def test_as_needed_hand_over_and_take_over():
    p = w.WorkProject(name="질소", members=["A", "B", "C"], freq="asneeded")
    assert p.unit == "asneeded"
    _p, ts = w.relay_after_current(p, [], date(2026, 12, 1))
    cur, _ = w.current_next(ts, p.id)
    assert cur.people == ["A"] and cur.date == "2026-12-01"
    assert w.can_take_over(p, ts, "B") and not w.can_take_over(p, ts, "C")  # only the next one
    ts = w.check(p, ts, cur.id, "A", True, datetime(2026, 12, 3, 10, 0))  # 완료 → B from today
    cur, _ = w.current_next(ts, p.id)
    assert cur.people == ["B"] and cur.date == "2026-12-03"
    ts = w.take_over(p, ts, "C", datetime(2026, 12, 4, 11, 0))
    old = next(t for t in ts if t.people == ["B"])
    assert old.done and old.handed == "C"
    cur, _ = w.current_next(ts, p.id)
    assert cur.people == ["C"] and cur.date == "2026-12-04"
    try:
        w.take_over(p, ts, "B")
        assert False
    except ValueError:
        pass


def test_drag_people_and_boxes_relays_after_current():
    p = _proj(per_turn=2)
    p.members = ["A", "B", "C", "D", "E", "F"]
    ts = w.fill_rotation(p, [], "A", date(2026, 11, 30), count=4)
    # box 3 ([E, F]) to the front → order [E F] [A B] [C D]
    q = w.move_group(p, 2, 0)
    assert q.groups() == [["E", "F"], ["A", "B"], ["C", "D"]]
    q2, ts2 = w.relay_after_current(q, ts, date(2026, 12, 2))
    got = [t.people for t in w.of_project(ts2, p.id)][:4]
    assert got == [["A", "B"], ["C", "D"], ["E", "F"], ["A", "B"]]  # the turn on now stays, then the new order
    assert q2.until  # the period moved on when it ends soon
    # a person onto a full box swaps
    r = w.move_person(p, "B", 1, before="D")
    assert r.groups() == [["A", "D"], ["C", "B"], ["E", "F"]]
    p3 = w.WorkProject(name="x", members=["A", "B", "C"], per_turn=2)
    assert w.move_person(p3, "A", 1).groups() == [["B", "C"], ["A"]]  # a box with room: moves


def test_new_columns_round_trip(tmp_path):
    p = _proj(every=3)
    ts = w.fill_rotation(p, [], "A", date(2026, 11, 30), count=2)
    ts = w.check(p, ts, ts[0].id, "A", True, datetime(2026, 12, 2, 8, 0))
    ts[1].handed = "B"
    path = tmp_path / "w.xlsx"
    w.write_work(path, [p], ts)
    ps, again = w.read_work(path)
    assert ps[0].every == 3 and ps[0].unit_label == "3주마다"
    a = sorted(again, key=lambda t: t.date)
    assert a[0].done_by == "A 2026-12-02" and a[0].done and a[1].handed == "B"


def test_duty_inspector_and_schedule_lane(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.core import people, settings
    from app.core.project import Project
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    monkeypatch.setattr(people, "current_user", lambda: "C")
    from app.ui.main_window import MainWindow
    win = MainWindow(Project.create(tmp_path / "t.labproj", "t"))
    ctrl = win.work
    p = w.WorkProject(name="청소", members=["A", "B", "C", "D"], per_turn=2)
    ctrl.upsert_project(p)
    ctrl.apply_project(p)
    win.open_tab("work")
    insp = win.work_page.duty
    assert insp.wanted and insp.turns.project.groups() == [["A", "B"], ["C", "D"]]
    assert win.work_page.month.grid_start().weekday() == 0  # Monday first
    # 방식: 2주마다 from the inspector
    insp.weeks.setValue(2)
    assert ctrl.project(p.id).step == 2
    open_ = [t for t in ctrl.tasks(p.id) if not t.done]
    assert (open_[1].day - open_[0].day).days == 14
    # drag a box: [C D] first; the turn on now stays [A B], then the box after it in the new order
    insp.turns.group_moved.emit(1, 0)
    assert ctrl.project(p.id).groups() == [["C", "D"], ["A", "B"]]
    seq = [t.people for t in ctrl.tasks(p.id) if not t.done][:3]
    assert seq == [["A", "B"], ["C", "D"], ["A", "B"]]
    # a person checks their part; the day is kept
    cur = w.current_next(ctrl.tasks(), p.id)[0]
    insp.turns.checked.emit(cur.id, "A", True)
    assert "A" in ctrl.task(cur.id).checks() and not ctrl.task(cur.id).done
    # 일정: the 당번 lane (모두 / 내 차례만 / 숨기기)
    win.open_tab("schedule")
    sp = win.schedule_page
    sp.set_view("week")
    sp.go_date(cur.day)
    lane = sp.time_view.duty
    assert sp.duty_mode() == "all" and lane.isVisibleTo(win) and lane.events
    sp.set_duty_mode("mine")
    assert all("C" in e.extra["people"] for e in lane.events)
    sp.set_duty_mode("hidden")
    assert "work" in sp.cal_list.hidden() and not lane.isVisibleTo(win)
    sp.set_duty_mode("all")
    assert "work" not in sp._hidden()


def test_long_inspector_never_grows_the_window(tmp_path, monkeypatch):
    """2026-12-04: a long 당번 순번 list made the window taller on 업무 (and on every page, since
    the stacks took the tallest page). Now the window keeps its size; the inspector scrolls."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.core import people, settings
    from app.core.project import Project
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    monkeypatch.setattr(people, "current_user", lambda: "C")
    from app.ui.main_window import MainWindow
    win = MainWindow(Project.create(tmp_path / "t.labproj", "t"))
    win.resize(1200, 560)
    win.show()
    p = w.WorkProject(name="큰 당번", members=[f"사람{i}" for i in range(24)], per_turn=3)
    win.work.upsert_project(p)
    win.work.apply_project(p)
    for tab in ("work", "attendance", "schedule", "work"):
        win.open_tab(tab)
        for _ in range(5):
            app.processEvents()
        assert win.height() == 560, tab
    box = win.inspector_box
    assert box.isVisible() and box.scroll.verticalScrollBar().maximum() > 0  # the 순번 list scrolls
    assert win.work_page.month.minimumHeight() < 400  # the month shrinks with the window
    win.close()


def test_restart_from_keeps_done_turns_and_starts_box_one():
    """F1 (2026-12-04): 방식 카드 '시작' lays the 당번 out again from that week's Monday."""
    p = _proj(per_turn=2)
    p.members = ["A", "B", "C", "D"]
    q, ts = w.relay_after_current(p, [], date(2026, 11, 30))
    first = w.of_project(ts, q.id)[0]
    ts = w.check(q, ts, first.id, "A", True, datetime(2026, 12, 1, 9))   # A checked: that turn stays
    q2, ts2 = w.restart_from(q, ts, date(2026, 12, 9))                  # a Wednesday → 12/7
    mine = w.of_project(ts2, q2.id)
    assert q2.start == "2026-12-07"
    assert mine[0].id == first.id                                        # the checked turn kept
    assert [(t.day, t.people) for t in mine[1:3]] == [(date(2026, 12, 7), ["A", "B"]), (date(2026, 12, 14), ["C", "D"])]
    assert not any(t.day == date(2026, 11, 30) and t.id != first.id for t in mine)


def test_month_view_duty_lane(tmp_path, monkeypatch):
    """F2: the month view gets the 당번 lane too; 당번 leave the day cells."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.integrations.gcalendar import Event
    from app.ui.calendar_views import MonthGrid
    app = QApplication.instance() or QApplication([])
    g = MonthGrid()
    g.resize(900, 700)
    ev = Event(id="work:t1", title="청소", start=date(2026, 12, 7), end=date(2026, 12, 13), all_day=True,
               calendar_id="work", extra={"duty": True, "people": ["A"], "project": "청소", "span": (date(2026, 12, 7), date(2026, 12, 13))})
    g.set_month(date(2026, 12, 1), None)
    g.set_events([ev], None)
    g.set_duty([ev], True)
    lanes = g._duty_week(date(2026, 12, 6))  # the grid row that starts on Sunday 12/6
    assert lanes and lanes[0][1:3] in ((1, 6), (0, 6))
    g.grab()
    app.processEvents()
    assert any(e is ev for _r, e in g._rows)                              # drawn (and clickable) in the lane
