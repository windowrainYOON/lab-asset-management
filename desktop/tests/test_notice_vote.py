"""공지 투표: the poll format shared with the web app, voting until the deadline, anonymous ballots."""
from pathlib import Path

import pytest

from app.core.notices import (
    Notice, NoticeBoard, Poll, VoteError, ballot_key, merge_poll, read_notices, write_notices,
)

KEY = "0123456789abcdef0123456789abcdef"


def board(tmp_path: Path, *notices: Notice) -> NoticeBoard:
    b = NoticeBoard(None, tmp_path)
    for n in notices:
        b.upsert(n)
    return b


def test_poll_text_round_trip():
    p = Poll.parse("무기명 · 여러 개 · 마감 2026-12-05 9:00 | 가 | 나 | 다", "ab12cd34=1,3 | ff00ee11=2", "김, 이")
    assert (p.options, p.anonymous, p.multi, p.deadline) == (["가", "나", "다"], True, True, "2026-12-05 09:00")
    assert p.counts() == [1, 1, 1] and p.voters == ["김", "이"] and p.names_for(0) == []
    assert p.spec_text() == "무기명 · 여러 개 · 마감 2026-12-05 09:00 | 가 | 나 | 다"
    assert p.ballots_text() == "ab12cd34=1,3 | ff00ee11=2"
    assert Poll.parse("") is None and Poll.parse("공개 · 하나만") is None
    pub = Poll.parse("공개 · 하나만 | A|B", "김연구=2 | 박=9")  # out-of-range choices are ignored
    assert not pub.anonymous and not pub.multi and pub.ballots == {"김연구": [1]} and pub.names_for(1) == ["김연구"]


def test_file_keeps_poll_columns(tmp_path):
    n = Notice(title="회식", author="김", readers=["김"],
               poll=Poll(["수", "목"], False, True, "2026-12-05 18:00", {"김": [0, 1]}, ["김"]))
    path = tmp_path / "n.xlsx"
    write_notices(path, [n, Notice(title="그냥 공지")])
    back = {x.title: x for x in read_notices(path)}
    assert back["그냥 공지"].poll is None
    assert back["회식"].poll == n.poll


def test_public_vote_change_and_cancel(tmp_path):
    b = board(tmp_path, Notice(id="n1", title="회식", poll=Poll(["수", "목", "금"], multi=True)))
    b.vote("n1", "김", [0, 2])
    b.vote("n1", "이", [1])
    p = b.notices[0].poll
    assert p.counts() == [1, 1, 1] and p.names_for(2) == ["김"] and p.voters == ["김", "이"]
    assert "김" in b.notices[0].readers  # voting means it was read
    b.vote("n1", "김", [2])  # change
    b.vote("n1", "이", [])  # take back
    p = b.notices[0].poll
    assert p.ballots == {"김": [2]} and p.voters == ["김"]


def test_single_choice_keeps_last(tmp_path):
    b = board(tmp_path, Notice(id="n1", title="t", poll=Poll(["a", "b"])))
    b.vote("n1", "김", [0, 1])
    assert b.notices[0].poll.ballots == {"김": [1]}


def test_deadline_locks(tmp_path):
    b = board(tmp_path, Notice(id="n1", title="t", poll=Poll(["a", "b"], deadline="2026-12-05 18:00")))
    b.vote("n1", "김", [0], now="2026-12-05 17:59")
    with pytest.raises(VoteError):
        b.vote("n1", "김", [1], now="2026-12-05 18:00")
    assert b.notices[0].poll.ballots == {"김": [0]}


def test_anonymous_ballots_hide_names_but_can_change(tmp_path):
    b = board(tmp_path, Notice(id="n1", title="t", poll=Poll(["a", "b"], anonymous=True)))
    with pytest.raises(VoteError):
        b.vote("n1", "김", [0], "")  # no lab key yet
    b.vote("n1", "김", [0], KEY)
    b.vote("n1", "이", [0], KEY)
    p = b.notices[0].poll
    assert "김" not in p.ballots_text() and p.counts() == [2, 0] and p.voters == ["김", "이"]
    k = ballot_key("n1", "김", KEY)
    assert p.ballots[k] == [0] and len(k) == 8
    b.vote("n1", "김", [1], KEY)  # same person, any device: same key
    assert b.notices[0].poll.counts() == [1, 1]


def test_hmac_matches_web_app():
    # the web app (Notices.gs voteKey_) makes the same key: HMAC-SHA256(key, "id\nname") hex[:8]
    import hashlib
    import hmac
    want = hmac.new(KEY.encode(), "n1\n김연구".encode(), hashlib.sha256).hexdigest()[:8]
    assert ballot_key("n1", "김연구", KEY) == want


def test_editing_after_votes(tmp_path):
    old = Poll(["a", "b"], False, False, "", {"김": [0]}, ["김"])
    kept = merge_poll(old, Poll(["a", "b", "c"], True, True, "2026-12-09 10:00"))
    assert (kept.options, kept.anonymous, kept.multi, kept.deadline, kept.ballots) == (
        ["a", "b", "c"], False, False, "2026-12-09 10:00", {"김": [0]})
    with pytest.raises(VoteError):
        merge_poll(old, Poll(["b", "a"]))
    with pytest.raises(VoteError):
        merge_poll(old, None)
    assert merge_poll(Poll(["a", "b"]), None) is None  # no votes yet: the poll can be taken off
    b = board(tmp_path, Notice(id="n1", title="t", poll=Poll(["a", "b"])))
    b.vote("n1", "김", [1])
    n = Notice(**{**b.notices[0].__dict__})
    n.poll = Poll(["a", "b", "c"])
    b.upsert(n)
    assert b.notices[0].poll.ballots == {"김": [1]} and b.notices[0].poll.options == ["a", "b", "c"]


def test_late_vote_is_dropped_on_replay(tmp_path):
    """A vote queued before the deadline but replayed after someone closed the poll is dropped, not stuck."""
    b = board(tmp_path, Notice(id="n1", title="t", poll=Poll(["a", "b"])))
    b.vote("n1", "김", [0])
    newer = [Notice(id="n1", title="t", poll=Poll(["a", "b"], deadline="2000-01-01 00:00"))]
    replayed = b.file._replay(newer, b.file.pending) if b.file.pending else newer
    assert replayed[0].poll.ballots == {}


def test_reader_view_votes(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton
    from app.core import settings
    from app.ui.notices_view import NoticesPage, list_tags

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "load_settings", lambda: {"requester_name": "김"})

    class Proj:
        def __init__(self):
            self.s = {}

        def members(self):
            return [{"name": "김"}, {"name": "이"}]

        def setting(self, k, d=None):
            return self.s.get(k, d)

        def set_setting(self, k, v, notify=True):
            self.s[k] = v

    proj = Proj()
    b = board(tmp_path, Notice(id="n1", title="t", poll=Poll(["a", "b"], anonymous=True)))
    page = NoticesPage()
    page.set_board(b, proj)
    QApplication.processEvents()
    assert "김" in b.notices[0].readers  # opening marks it read
    assert all(not isinstance(w, QPushButton) for w in page.chips_box.findChildren(QLabel))  # read chips: labels
    chips = [w for w in page.v_grid_box.findChildren(QPushButton) if w.objectName() == "voteChip"]
    assert [c.text() for c in chips] == ["a", "b"]
    page._vote("n1", 1)
    assert proj.s["notice_vote"]["key"]  # made once for the first anonymous vote
    p = b.notices[0].poll
    assert p.counts() == [0, 1] and p.voters == ["김"]
    assert "무기명 투표 1/2" in list_tags(b.notices[0], ["김", "이"], "이") and "투표 전" in list_tags(b.notices[0], ["김", "이"], "이")
    page._vote("n1", 1)  # click again: take it back
    assert b.notices[0].poll.voters == []
    # writing: the poll settings stay folded until 투표 붙이기 is checked
    page.new_notice()
    assert not page.poll_area.isVisibleTo(page)
    page.poll_check.setChecked(True)
    assert page.poll_area.isVisibleTo(page) and page.opt_rows.count() == 2


# ---- a Google Sheet in the web app's order (2026-12-15: votes landed on other notices' rows) ----
def _sheet_board(rows):
    import tempfile
    from test_attendance import SheetsRemote
    from app.core.notices import NoticeBoard
    remote = SheetsRemote({"공지사항": rows})
    board = NoticeBoard(remote, Path(tempfile.mkdtemp()), "fid")
    board.load()
    return remote, board


def _fresh(remote):
    import tempfile
    from app.core.notices import NoticeBoard
    b = NoticeBoard(remote, Path(tempfile.mkdtemp()), "fid")
    b.load()
    return {n.id: n for n in b.notices}


def test_vote_on_a_sheet_in_server_order_stays_on_its_row():
    head = ["ID", "날짜", "제목", "내용", "작성자", "중요", "열람", "투표", "투표 결과", "투표 참여"]
    remote, board = _sheet_board([head,
                                  ["n1", "2026-12-01 09:00", "old", "b", "A", "", "A", "", "", ""],
                                  ["n2", "2026-12-05 09:00", "mid", "b", "B", "★", "B", "", "", ""],
                                  ["n3", "2026-12-09 09:00", "poll", "b", "C", "", "C", "공개 · 하나만 | 가 | 나", "", ""]])
    board.vote("n3", "김민준", [0])
    board.sync()
    got = _fresh(remote)
    assert got["n3"].poll.ballots == {"김민준": [0]} and "김민준" in got["n3"].readers
    assert got["n1"].poll is None and got["n1"].readers == ["A"]
    assert got["n2"].poll is None and got["n2"].readers == ["B"]
    assert [r[0] for r in remote.tabs["공지사항"]["rows"]] == ["ID", "n1", "n2", "n3"]  # nothing moved


def test_new_notice_goes_below_and_columns_stay_where_they_are():
    from app.core.notices import Notice, Poll
    head = ["ID", "제목", "날짜", "내용", "작성자", "중요", "열람", "메모", "투표", "투표 결과", "투표 참여"]
    remote, board = _sheet_board([head,
                                  ["n1", "old", "2026-12-01 09:00", "b", "A", "", "A", "손대지 마세요", "", "", ""],
                                  ["n3", "poll", "2026-12-09 09:00", "b", "C", "", "C", "", "공개 · 하나만 | 가 | 나", "이서연=2", "이서연"]])
    board.upsert(Notice("n9", "2026-12-10 09:00", "new", "x", "D", True, ["D"], Poll(["예", "아니오"])))
    board.delete("n1")
    board.sync()
    rows = remote.tabs["공지사항"]["rows"]
    assert rows[0][:len(head)] == head
    assert rows[1][7] == "손대지 마세요" and not rows[1][0]  # the deleted row is emptied, a column we don't know kept
    assert rows[2][0] == "n3" and rows[3][0] == "n9" and rows[3][1] == "new"
    got = _fresh(remote)
    assert got["n3"].poll.ballots == {"이서연": [1]} and got["n9"].poll.options == ["예", "아니오"]
    assert "n1" not in got
