"""공용 업무 온보딩: the 온보딩 tab, 온보딩 보이기, the head-only gate and the editor."""
from openpyxl import load_workbook

from app.core import work as w


def _steps():
    return [w.OnboardingStep("장갑 끼기", "니트릴 장갑\n두 겹", ["장갑", "고글", "가운"]),
            w.OnboardingStep("", "제목 없는 단계", ["x"]),
            w.OnboardingStep("폐기", "", [])]


def test_round_trip_multiline_checks_and_empty_title_dropped(tmp_path):
    path = tmp_path / "업무.xlsx"
    a = w.WorkProject(name="청소", kind="owner", guide=_steps())
    b = w.WorkProject(name="주문", kind="milestone", guide_visible=False)
    w.write_work(path, [a, b], [])
    wb = load_workbook(path)
    assert wb[w.GUIDE_TAB][1][0].value == "업무 ID"
    rows = [[c.value for c in r] for r in wb[w.GUIDE_TAB].iter_rows(min_row=2)]
    assert rows == [[a.id, 1, "장갑 끼기", "니트릴 장갑\n두 겹", "장갑\n고글\n가운"], [a.id, 2, "폐기", None, None]]
    head = [c.value for c in wb["프로젝트"][1]]
    assert "온보딩 보이기" in head
    ps, _ = w.read_work(path)
    pa, pb = ps
    assert [s.title for s in pa.guide] == ["장갑 끼기", "폐기"]
    assert pa.guide[0].checks == ["장갑", "고글", "가운"] and pa.guide[0].body == "니트릴 장갑\n두 겹"
    assert pa.guide_visible and pb.guide_visible and pb.guide == []   # 2026-12-10: always shown, never written as 끔
    assert w.onboarding_summary(pa.guide) == "2단계 · 체크 3개" and w.onboarding_summary([]) == ""


def test_missing_tab_and_tab_written_only_when_needed(tmp_path):
    path = tmp_path / "업무.xlsx"
    p = w.WorkProject(name="청소")
    w.write_work(path, [p], [])
    assert w.GUIDE_TAB not in load_workbook(path).sheetnames
    ps, _ = w.read_work(path)
    assert ps[0].guide == [] and ps[0].guide_visible
    # once there, the tab stays (header only) even when the last onboarding goes
    p.guide = [w.OnboardingStep("a")]
    w.write_work(path, [p], [])
    p.guide = []
    w.write_work(path, [p], [])
    wb = load_workbook(path)
    assert w.GUIDE_TAB in wb.sheetnames and wb[w.GUIDE_TAB].max_row == 1


def test_board_delete_drops_rows_and_keeps_other_tabs(tmp_path):
    path = tmp_path / "업무.xlsx"
    board = w.WorkBoard(None, tmp_path, local=path)
    a = w.WorkProject(name="청소", guide=[w.OnboardingStep("1단계", checks=["a"])])
    b = w.WorkProject(name="정리", kind="owner")
    board.save(lambda _p, _t: ([a, b], []))
    wb = load_workbook(path)
    wb.create_sheet("메모").append(["손대지 않는 탭", 1])
    wb.save(path)
    board.save(lambda ps, ts: (w.set_onboarding(ps, b.id, [w.OnboardingStep("처음", "", ["x", "", "y"])], False), ts))
    assert set(board.onboarding) == {a.id, b.id} and board.onboarding[b.id][0].checks == ["x", "y"]
    assert not board.project(b.id).guide_visible
    board.save(lambda ps, ts: ([x for x in ps if x.id != a.id], ts))  # deleting a 업무
    wb = load_workbook(path)
    assert [r[0].value for r in wb[w.GUIDE_TAB].iter_rows(min_row=2)] == [b.id]
    assert [c.value for c in wb["메모"][1]] == ["손대지 않는 탭", 1]
    ps, _ = w.read_work(path)
    assert [p.name for p in ps] == ["정리"] and ps[0].guide[0].title == "처음"


def test_sheet_cells_for_a_new_onboarding(tmp_path):
    """The 2-minute sync sends a native Google Sheet only the cells that changed: a new tab and its rows."""
    from app.core.gsheet_ops import SheetMeta, diff_requests, workbook_grids
    a = w.WorkProject(name="청소")
    before, after = tmp_path / "a.xlsx", tmp_path / "b.xlsx"
    w.write_work(before, [a], [])
    w.write_work(after, w.set_onboarding([a], a.id, [w.OnboardingStep("t", "b", ["c1", "c2"])]), [])
    meta = {"프로젝트": SheetMeta(1, 1000, 26), "업무": SheetMeta(2, 1000, 26)}
    reqs = diff_requests(workbook_grids(before), workbook_grids(after), meta)
    assert any("addSheet" in r and r["addSheet"]["properties"]["title"] == w.GUIDE_TAB for r in reqs)
    texts = [r["updateCells"]["rows"][0]["values"][0].get("userEnteredValue", {}).get("stringValue")
             for r in reqs if "updateCells" in r]
    assert "c1\nc2" in texts
    assert not any("deleteSheet" in r for r in reqs)


def test_head_only_gate():
    members = [{"name": "교수", "manager": True}, {"name": "학생"}]
    assert w.can_edit_onboarding(members, "교수")
    assert not w.can_edit_onboarding(members, "학생")
    # 2026-12-10: a shared Mac / nobody chosen / not a member no longer acts as the head
    assert not w.can_edit_onboarding(members, None) and not w.can_edit_onboarding(members, "")
    assert not w.can_edit_onboarding(members, "모르는 사람")
    assert w.can_edit_onboarding([{"name": "학생"}], "학생")   # no manager set in the lab yet: anyone


def _app(tmp_path, monkeypatch, user=None):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.core import people, settings
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    monkeypatch.setattr(people, "current_user", lambda: user)
    return app


def test_editor_builds_and_return_adds_a_line(tmp_path, monkeypatch):
    _app(tmp_path, monkeypatch)
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from app.ui.onboarding_view import OnboardingEditor
    ed = OnboardingEditor()
    ed.resize(800, 600)
    ed.show()
    ed.activateWindow()
    p = w.WorkProject(name="청소", guide=[w.OnboardingStep("a", "b", ["x", "y"])])
    ed.open(p)
    assert ed.w_title.text() == "청소 · 온보딩" and ed.step_label.text() == "1단계 / 1"
    first = ed.checks.rows()[0]
    first.edit.setFocus()
    QTest.keyClick(first.edit, Qt.Key_Return)
    assert ed.checks.lines() == ["x", "", "y"]
    assert ed.focusWidget() is ed.checks.rows()[1].edit  # the new line has the focus
    QTest.keyClicks(ed.checks.rows()[1].edit, "z")
    assert ed.steps[0].checks == ["x", "z", "y"] and ed.dirty()
    ed.save_draft()  # kept on this Mac while editing
    from app.core import settings
    assert settings.load_settings()["onboarding_draft"]["pid"] == p.id
    ed.add_step()
    assert ed.step_label.text() == "2단계 / 2" and ed.side.steps.count() == 2
    ed.title_edit.setText("둘째")
    ed._reordered([1, 0])
    assert [s.title for s in ed.steps] == ["둘째", "a"] and ed.index == 0
    got = []
    ed.save.connect(lambda pid, steps, vis: got.append((pid, steps, vis)))
    ed.commit()
    assert got and [s.title for s in got[0][1]] == ["둘째", "a"] and got[0][1][1].checks == ["x", "z", "y"]
    assert "onboarding_draft" not in settings.load_settings()
    ed.close()


def test_work_page_card_and_editor(tmp_path, monkeypatch):
    _app(tmp_path, monkeypatch)
    from app.core.project import Project
    from app.ui.main_window import MainWindow
    win = MainWindow(Project.create(tmp_path / "t.labproj", "t"))
    ctrl = win.work
    p = w.WorkProject(name="정리", kind="milestone")
    ctrl.upsert_project(p)
    win.open_tab("work")
    page = win.work_page
    insp = page.inspector_panel
    assert insp.wanted and insp.card.btn.text() == "만들기…" and insp.card.summary.text() == "없음"
    page.open_onboarding()
    assert page.editing_onboarding() and insp.editing()
    page.guide_editor.title_edit.setText("첫 단계")
    page.guide_editor.checks.add_line("체크")
    ctrl.changed.emit()  # a sync while editing does not close the editor
    assert page.editing_onboarding() and page.guide_editor.title_edit.text() == "첫 단계"
    page.guide_editor.commit()
    assert not page.editing_onboarding()
    q = ctrl.project(p.id)
    assert [s.title for s in q.guide] == ["첫 단계"] and q.guide[0].checks == ["체크"]
    assert insp.card.summary.text() == "1단계 · 체크 1개" and insp.card.btn.text() == "편집…"
    assert insp.card.progress.text().startswith("함께 체크 · 1회차 0/1") and insp.card.switch_row.isVisibleTo(insp.card)
    ctrl.undo()
    assert ctrl.project(p.id).guide == []


def test_non_head_sees_read_only(tmp_path, monkeypatch):
    _app(tmp_path, monkeypatch, user="학생")
    from app.core.project import Project
    from app.ui.main_window import MainWindow
    proj = Project.create(tmp_path / "t.labproj", "t")
    monkeypatch.setattr(type(proj), "members", lambda self: [{"name": "교수", "manager": True}, {"name": "학생"}])
    win = MainWindow(proj)
    ctrl = win.work
    p = w.WorkProject(name="청소", kind="owner", guide=[w.OnboardingStep("a", "", ["x"])])
    ctrl.upsert_project(p)
    win.open_tab("work")
    page = win.work_page
    card = page.inspector_panel.card
    assert card.btn.text() == "보기…" and not card.switch_row.isVisible()
    page.open_onboarding()
    ed = page.guide_editor
    assert ed.readonly and ed.title_edit.isReadOnly() and not ed.save_btn.isVisible()
    ed.cancel()
    assert not page.editing_onboarding()


# ---- 온보딩 함께 체크 (2026-12-10) ----
def test_shared_checks_any_order_only_checker_unchecks_round_resets(tmp_path):
    steps = [w.OnboardingStep("장갑", "", ["장갑 꼈어요"]), w.OnboardingStep("소독", "", ["벤치", "거치대"]),
             w.OnboardingStep("마무리", "읽기만", [])]
    pid = "p1"
    checks, full = w.guide_check(steps, [], pid, 3, 1, "박서준")            # a later step first
    assert not full and w.guide_state(steps, checks, pid).filled == 1
    checks, _ = w.guide_check(steps, checks, pid, 1, 1, "김랩장")
    again, _ = w.guide_check(steps, checks, pid, 1, 1, "박서준")             # already checked: no change
    assert again == checks
    import pytest
    with pytest.raises(ValueError):
        w.guide_check(steps, checks, pid, 1, 1, "박서준", on=False)          # not mine
    checks, _ = w.guide_check(steps, checks, pid, 2, 1, "김랩장")
    checks, full = w.guide_check(steps, checks, pid, 2, 2, "박서준")
    assert full
    st = w.guide_state(steps, checks, pid)
    assert st.round == 2 and st.filled == 0 and st.total == 4 and st.last_done
    assert w.guide_done_since(steps, checks, pid, st.last_done[:10])
    assert not w.guide_done_since(steps, checks, pid, "2999-01-01")
    assert w.guide_done_since([], [], pid, "2999-01-01")                     # no onboarding: always done


def test_checks_tab_round_trip_and_kept_when_not_loaded(tmp_path):
    path = tmp_path / "업무.xlsx"
    a = w.WorkProject(name="청소", kind="owner", guide=[w.OnboardingStep("a", "", ["x"])])
    w.write_work(path, [a], [])
    assert w.read_guide_checks(path) is None                                 # no tab yet
    c = w.GuideCheck(project_id=a.id, step=1, box=1, who="박서준", at="2026-12-10 09:00")
    w.write_work(path, [a], [], None, [c])
    got = w.read_guide_checks(path)
    assert [(x.project_id, x.round, x.step, x.box, x.who) for x in got] == [(a.id, 1, 1, 1, "박서준")]
    w.write_work(path, [a], [])                                              # None = keep the tab as it is
    assert len(w.read_guide_checks(path)) == 1


def test_board_check_guide_and_duty_waits_for_onboarding(tmp_path):
    board = w.WorkBoard(None, tmp_path, local=tmp_path / "업무.xlsx")
    board.load()
    p = w.WorkProject(name="청소", kind="owner", guide=[w.OnboardingStep("a", "", ["x", "y"])])
    board.save(lambda ps, ts: (ps + [p], ts))
    assert board.check_guide(p.id, 1, 1, "박서준") is False
    assert board.check_guide(p.id, 1, 2, "김랩장") is True
    board2 = w.WorkBoard(None, tmp_path, local=tmp_path / "업무.xlsx")
    board2.load()
    assert board2.guide_state(p.id).round == 2 and board2.guide_state(p.id).last_done
