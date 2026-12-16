"""매니저가 출퇴근 칸 고치기 (2026-12-16): sheet positions, notes, the write, the dialog."""
import os
from datetime import date, datetime, time
from pathlib import Path


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.core import attendance as att
from app.core.gsheet_ops import SheetMeta


def _xlsx(path: Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    wb = Workbook()
    ws = wb.active
    ws.title = "2026-12"
    ws.append([])                                   # an empty first row: positions must still match
    ws.append(["날짜", "요일", "가나", "다라"])
    ws.append(["2026-12-01", "화", "09:00–18:30", "연차"])
    ws.append(["2026-12-02", "수", "09:40", "08:58–12:00 오후 반차"])
    ws.append(["2026-12-03", "목", "13:10 오전 반차", "오전 반차"])
    ws["C4"].comment = Comment("다라이(가) 2026-12-02 10:00에 고침 · 이전 값 비어 있음", "app")
    wb.save(path)
    return path


class Remote:
    """A fake Drive: `sheet` is the xlsx it hands out; a write moves the revision."""
    def __init__(self, sheet=None):
        self.rev, self.calls, self.sheet = "r1", [], sheet

    def download(self, _fid, path):
        Path(path).write_bytes(Path(self.sheet).read_bytes())

    def revision(self, _fid):
        return self.rev

    def sheet_meta(self, _fid):
        return {"2026-12": SheetMeta(sheet_id=7, rows=40, cols=6)}

    def sheet_batch(self, _fid, reqs):
        self.calls.append(reqs)
        self.rev = "r2"


def _store(tmp_path):
    sheet = _xlsx(tmp_path / "a.xlsx")
    st = att.AttendanceStore(Remote(sheet), tmp_path / "cache", "f1")
    st.load()
    return st


def test_positions_and_notes(tmp_path):
    m = att.read_book(_xlsx(tmp_path / "a.xlsx")).month("2026-12")
    assert m.rows[date(2026, 12, 1)] == 2 and m.rows[date(2026, 12, 2)] == 3
    assert m.cols == {"가나": 2, "다라": 3}
    assert m.notes[(date(2026, 12, 2), "가나")].startswith("다라")
    assert att.shown_text(m, date(2026, 12, 1), "가나") == "09:00–18:30"
    assert att.cell_text(time(9, 30), time(1, 30)) == "09:30–01:30" and att.cell_text(None, word=" 출장 ") == "출장"


def test_changes_wait_here_then_go_up_with_a_note(tmp_path):
    st = _store(tmp_path)
    d = date(2026, 12, 2)
    st.save_cell("2026-12", d, "가나", "08:50–19:00", "다라", datetime(2026, 12, 16, 17, 30))
    assert st.remote.calls == [] and st.dirty() and st.is_pending(d, "가나")
    assert st.book.month("2026-12").get(d, "가나") == time(8, 50)           # shown at once
    again = att.AttendanceStore(st.remote, tmp_path / "cache", "f1")         # kept across a restart
    assert again.pending and again.pending[0]["base"] == "09:40"
    assert st.sync()
    req = st.remote.calls[0][0]["updateCells"]
    assert req["start"] == {"sheetId": 7, "rowIndex": 3, "columnIndex": 2}
    cell = req["rows"][0]["values"][0]
    assert cell["userEnteredValue"] == {"stringValue": "08:50–19:00"}
    assert cell["note"].splitlines()[0] == "다라이(가) 2026-12-16 17:30에 고침 · 이전 값 09:40"
    assert len(cell["note"].splitlines()) == 2               # the older note stays below
    assert not st.dirty() and not (tmp_path / "cache" / "attendance.pending.json").exists()
    m = st.book.month("2026-12")
    assert m.get_out(d, "가나") == time(19) and m.notes[(d, "가나")] == cell["note"]
    st.save_cell("2026-12", date(2026, 12, 1), "가나", "", "다라")            # clear
    st.sync()
    assert "userEnteredValue" not in st.remote.calls[1][0]["updateCells"]["rows"][0]["values"][0]


def test_later_change_wins(tmp_path):
    from openpyxl import load_workbook
    st = _store(tmp_path)
    d = date(2026, 12, 3)                                       # 다라: 오전 반차 (no time)
    st.save_cell("2026-12", d, "다라", "연차", "다라", datetime(2026, 12, 3, 9, 0))
    st.save_cell("2026-12", date(2026, 12, 2), "가나", "10:00", "다라", datetime(2026, 12, 3, 9, 0))
    wb = load_workbook(st.remote.sheet)                         # the web app writes both cells after
    wb["2026-12"]["D5"] = "13:10 오전 반차"                       # 13:10 (later than 09:00): web wins
    wb["2026-12"]["C4"] = "08:30"                               # 08:30 (earlier than 09:00): app wins
    wb.save(st.remote.sheet)
    st.remote.rev = "r9"
    st.sync()
    sent = [r["updateCells"]["start"]["columnIndex"] for r in st.remote.calls[0]]
    assert sent == [2]                                          # only 가나's cell
    assert st.book.month("2026-12").get(d, "다라") == time(13, 10)
    assert st.dropped and "13:10 오전 반차" in st.dropped[0]
    assert att.written_at("09:30–01:30", date(2026, 12, 2)) == datetime(2026, 12, 3, 1, 30)
    assert att.written_at("08:58–12:00 오후 반차", date(2026, 12, 2)) == datetime(2026, 12, 2, 8, 58)
    assert att.written_at("연차", date(2026, 12, 2)) is None


def test_dialog_text_and_who_may_edit(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app.core import people, settings
    from app.ui import attendance_view as av
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "s.json")  # never the real one
    st = _store(tmp_path)
    dlg = av.AttendanceEditDialog(st, "2026-12", date(2026, 12, 2), "가나", "다라")
    assert dlg.mode == "time" and dlg.text() == "09:40" and dlg.del_btn.isEnabled()
    dlg.has_out.setChecked(True)
    assert dlg.text() == "09:40–18:00"
    dlg._mode("출장")
    assert dlg.text() == "출장" and dlg.g_time.isHidden()
    dlg._mode("text")
    dlg.word.setText(" 교육 ")
    assert dlg.text() == "교육"
    assert av.AttendanceEditDialog(st, "2026-12", date(2026, 12, 1), "다라", "다라").mode == "연차"

    class Proj:
        def members(self):
            return [{"name": "가나"}, {"name": "다라", "manager": True}]
    page = av.AttendancePage.__new__(av.AttendancePage)
    page.store, page.project = st, Proj()
    people.set_current_user("다라")
    assert page.can_edit()
    people.set_current_user("가나")
    assert not page.can_edit()


def test_leave_words_in_cells(tmp_path):
    m = att.read_book(_xlsx(tmp_path / "a.xlsx")).month("2026-12")
    d1, d2, d3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)
    assert m.leaves[(d1, "다라")] == "full" and m.get(d1, "다라") == "연차"
    assert m.leaves[(d2, "다라")] == "pm" and m.get(d2, "다라") == time(8, 58) and m.get_out(d2, "다라") == time(12)
    assert m.leaves[(d3, "가나")] == "am" and m.get(d3, "가나") == time(13, 10)
    assert m.get(d3, "다라") == "오전 반차"
    s = att.AttendanceSettings()
    assert att.day_status(m, d1, "다라", s) == "leave"
    assert att.day_status(m, d3, "가나", s) == "halfday" and att.day_status(m, d3, "다라", s) == "halfday"
    assert att.day_status(m, d2, "다라", s) == "ontime"
    assert att.shown_text(m, d2, "다라") == "08:58–12:00 오후 반차"
    assert att.with_leave(time(8, 58), "pm") == "08:58–12:00 오후 반차"
    assert att.with_leave(time(13, 10), "am") == "13:10 오전 반차"
    assert att.with_leave(time(9), "full") == "연차" and att.with_leave(None, "pm") == "오후 반차"
    assert att.split_leave("09:00–12:00 오후반차") == ("09:00–12:00", "pm")


def test_put_leave_keeps_clock_in_in_one_batch(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app.core import people, settings
    from app.ui import attendance_view as av
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "s.json")
    st = _store(tmp_path)

    class Proj:
        def members(self):
            return [{"name": "가나"}, {"name": "다라", "manager": True}]
    page = av.AttendancePage.__new__(av.AttendancePage)
    page.store, page.project = st, Proj()
    monkeypatch.setattr(av.AttendancePage, "refresh", lambda self, fetch=False: None)
    people.set_current_user("가나")
    assert page.can_leave("가나") and not page.can_leave("다라") and not page.can_edit()
    assert page.put_leave("가나", [date(2026, 12, 1), date(2026, 12, 2)], "pm")
    st.sync()
    req = st.remote.calls[0]
    assert len(req) == 2                                       # one batch
    vals = [r["updateCells"]["rows"][0]["values"][0]["userEnteredValue"]["stringValue"] for r in req]
    assert vals == ["09:00–12:00 오후 반차", "09:40–12:00 오후 반차"]
    dlg = av.LeaveDialog(["가나"], "가나")
    from PySide6.QtCore import QDate
    dlg.start.setDate(QDate(2026, 12, 7))
    dlg.end.setDate(QDate(2026, 12, 9))
    assert dlg.value() == ("가나", "full", [date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9)])
    dlg._kind("am")
    assert dlg.value()[2] == [date(2026, 12, 7)]
