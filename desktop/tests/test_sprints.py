"""마일스톤 → 스프린트 (2026-12-08): sprints like GitHub milestones."""
from datetime import date, datetime

from app.core import work as W


def _ms():
    return W.WorkProject(id="p1", name="세포주 구축", kind="milestone", members=["가", "나"], start="2026-11-10", every=2)


def test_new_sprints_follow_each_other():
    p = _ms()
    p, s1 = W.add_sprint(p, "설계")
    p, s2 = W.add_sprint(p)
    assert (s1.no, s1.start, s1.due) == (1, "2026-11-10", "2026-11-23")
    assert (s2.no, s2.start, s2.due) == (2, "2026-11-24", "2026-12-07")
    assert s1.title == "스프린트 1 · 설계" and s2.title == "스프린트 2"


def test_state_progress_and_current():
    p = _ms()
    p, s1 = W.add_sprint(p)
    p, s2 = W.add_sprint(p)
    ts = W.add_goal(p, [], s1.id, "gRNA", "가")
    ts = W.add_goal(p, ts, s1.id, "클로닝")
    ts = W.add_goal(p, ts, s2.id, "  ")  # blank: nothing added
    assert W.progress(ts, s1.id) == (0, 2)
    ts = W.set_goal_done(ts, ts[0].id, True, "가", datetime(2026, 11, 20, 9, 0))
    assert W.progress(ts, s1.id) == (1, 2) and W.percent(1, 2) == 50
    assert ts[0].done_by == "가 2026-11-20"
    assert W.sprint_state(s1, date(2026, 11, 25)) == ("late", "마감 2일 지남")
    assert W.sprint_state(s2, date(2026, 11, 25)) == ("now", "12일 남음")
    assert W.sprint_state(s2, date(2026, 11, 20)) == ("soon", "11/24 시작")
    assert W.current_sprint(p, date(2026, 11, 25)).id == s2.id
    assert [s.id for s in W.open_sprints(p, date(2026, 11, 25))] == [s1.id, s2.id]   # overdue first
    ts = W.set_goal_done(ts, ts[0].id, False)
    assert not ts[0].done and ts[0].done_by == ""


def test_close_moves_open_goals_to_the_next_sprint_or_a_new_one():
    p = _ms()
    p, s1 = W.add_sprint(p)
    ts = W.add_goal(p, [], s1.id, "a")
    ts = W.add_goal(p, ts, s1.id, "b")
    ts = W.set_goal_done(ts, ts[0].id, True)
    q, ts2 = W.close_sprint(p, ts, s1.id, move_open=True)
    assert len(q.sprints) == 2 and W.sprint_of(q, s1.id).closed
    new = [s for s in q.sprints if s.id != s1.id][0]
    assert [(t.title, t.sprint_id, t.moved_from) for t in ts2] == [("a", s1.id, ""), ("b", new.id, "스프린트 1")]
    q2, ts3 = W.close_sprint(p, ts, s1.id, move_open=False)
    assert len(q2.sprints) == 1 and ts3 == ts
    assert not W.sprint_of(W.reopen_sprint(q2, s1.id), s1.id).closed
    q3, ts4 = W.delete_sprint(q, ts2, s1.id)
    assert [s.id for s in q3.sprints] == [new.id] and [t.title for t in ts4] == ["b"]


def test_move_goal_remembers_where_from():
    p = _ms()
    p, s1 = W.add_sprint(p)
    p, s2 = W.add_sprint(p)
    ts = W.add_goal(p, [], s1.id, "a")
    ts = W.move_goal(p, ts, ts[0].id, s2.id)
    assert (ts[0].sprint_id, ts[0].moved_from) == (s2.id, "스프린트 1")


def test_old_steps_become_two_week_sprints():
    p = _ms()
    ts = [W.WorkTask(id="t1", project_id="p1", date="2026-11-11", assignee="가", title="설계", done=True),
          W.WorkTask(id="t2", project_id="p1", date="2026-11-28", assignee="나", title="주입"),
          W.WorkTask(id="t3", project_id="p1", date="", title="날짜 없음"),
          W.WorkTask(id="x", project_id="other", date="2026-11-11")]
    assert W.needs_sprints(p, ts)
    q, out = W.migrate_milestone(p, ts)
    ss = W.sprints_of(q)
    assert [(s.start, s.due) for s in ss] == [("2026-11-09", "2026-11-22"), ("2026-11-23", "2026-12-06")]
    assert [t.sprint_id for t in out] == [ss[0].id, ss[1].id, ss[0].id, ""]
    assert [t.date for t in out] == ["2026-11-11", "2026-11-28", "", "2026-11-11"]   # dates kept
    assert not W.needs_sprints(q, out)
    assert W.migrate_milestone(q, out) == (q, out)


def test_file_round_trip(tmp_path):
    p = _ms()
    p = W.replace(p, final_due="2027-01-04")
    p, s1 = W.add_sprint(p, "설계", "gRNA 설계까지")
    ts = W.add_goal(p, [], s1.id, "a", "가")
    p, ts = W.close_sprint(p, ts, s1.id)
    rot = W.WorkProject(id="r1", name="청소", kind="rotation", members=["가"])
    f = tmp_path / "업무.xlsx"
    W.write_work(f, [p, rot], ts)
    ps, ts2 = W.read_work(f)
    q = ps[0]
    assert (q.kind, q.sprint_weeks, q.final_due, q.until) == ("milestone", 2, "2027-01-04", "")
    assert [(s.no, s.name, s.goal, s.closed) for s in W.sprints_of(q)] == [(1, "설계", "gRNA 설계까지", True), (2, "", "", False)]
    assert [(t.title, t.moved_from, t.sprint_id == W.sprints_of(q)[1].id) for t in ts2] == [("a", "스프린트 1", True)]
    assert ps[1].sprints == [] and ps[1].every == 1
    # a file with no sprints keeps no 스프린트 tab
    g = tmp_path / "b.xlsx"
    W.write_work(g, [rot], [])
    from openpyxl import load_workbook
    assert "스프린트" not in load_workbook(g).sheetnames


def test_work_tab_sprints_dashboard_and_calendar(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.core import people, settings
    from app.core.project import Project
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    monkeypatch.setattr(people, "current_user", lambda *a, **k: "가")
    from app.ui.main_window import MainWindow
    from app.ui import sprint_view as SV
    proj = Project.create(tmp_path / "t.labproj", "t")
    win = MainWindow(proj)
    ctrl = win.work
    today = date.today()
    p = W.WorkProject(name="세포주 구축", kind="milestone", members=["가", "나"], start=today.isoformat())
    ctrl.upsert_project(p)
    ctrl.add_task(W.WorkTask(project_id=p.id, date=today.isoformat(), assignee="가", title="예전 단계"))
    win.open_tab("work")
    page = win.work_page
    page.show_project(p.id)
    app.processEvents()
    q = ctrl.project(p.id)
    assert len(q.sprints) == 1 and ctrl.tasks(p.id)[0].sprint_id == q.sprints[0].id   # migrated once
    assert page.sprint.isVisibleTo(page) and not page.month.isVisibleTo(page)
    s1 = q.sprints[0]
    assert page.sprint.rows.count() == 1
    # M2: open it, add goals, check one
    page.sprint.open_sprint(s1.id)
    page.sprint.new_goal.setText("클론 키우기")
    page.sprint.new_goal.returnPressed.emit()
    goals = W.goals_of(ctrl.tasks(), s1.id)
    assert [g.title for g in goals] == ["예전 단계", "클론 키우기"]
    page.sprint.ops.set_done(goals[0].id, True)
    assert W.progress(ctrl.tasks(), s1.id) == (1, 2)
    assert ctrl.task(goals[0].id).done_by.startswith("가 ")
    # inspector: sprint fields
    ins = page.sprint_ins
    assert ins.sprint_box.isVisibleTo(ins) and ins.s_head.text() == "스프린트 1"
    ins.s_name.setText("클론")
    ins.s_name.editingFinished.emit()
    assert W.sprint_of(ctrl.project(p.id), s1.id).name == "클론"
    # dashboard: my open goals under the 업무 box; the old table leaves this 마일스톤 out
    sec = win.dashboard.sprint_section
    assert sec.isVisibleTo(win.dashboard) is not None and sec.body.count() == 0   # my open goal? none: 가 has only the done one
    page.sprint.ops.assign(goals[1].id, "가")
    assert sec.body.count() == 1
    # 일정: sprint bar in the 당번 lane + ◆ 마감
    evs = [e for e in ctrl.calendar_events() if e.extra.get("sprint")]
    assert [e.id.split(":")[0] for e in evs] == ["sprint", "sprint-due"] and evs[0].extra["duty"]
    # M3: close → the open goal moves to a new sprint 2
    page.sprint.ops.close(p.id, s1.id, True)
    q = ctrl.project(p.id)
    s2 = [s for s in q.sprints if s.id != s1.id][0]
    assert ctrl.task(goals[1].id).sprint_id == s2.id and ctrl.task(goals[1].id).moved_from == "스프린트 1"
    ctrl.undo()
    assert not W.sprint_of(ctrl.project(p.id), s1.id).closed
    page.sprint.open_sprint("")
    page.sprint._seg("closed")
    assert page.sprint.list_empty.isVisibleTo(page.sprint) or page.sprint.rows.count() == 0
    assert isinstance(page.sprint.timeline, SV.Timeline)
    win.close()
    proj.close()
