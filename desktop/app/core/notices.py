"""Notices (공지사항) kept in one Excel file in the Drive folder.

The file is an ordinary sheet people can also open in Excel:
ID | 날짜 | 제목 | 내용 | 작성자 | 중요 | 열람 | 투표 | 투표 결과 | 투표 참여
열람 lists who has read the notice, comma separated (marked when someone opens it).
투표 (optional poll): "공개 · 여러 개 · 마감 2026-12-05 18:00 | 선택지 1 | 선택지 2"
투표 결과: one ballot per voter, "열쇠=1,3 | 열쇠=2" (choices count from 1). The 열쇠 is the
voter's name in a public poll; in an anonymous one (무기명) it is a short HMAC of the notice
id and the name made with the lab's vote key (settings file, `notice_vote.key`), so the sheet
does not show who chose what but the same person can still change their vote from any device.
투표 참여 lists who has voted (also for anonymous polls).
게시 시각 (optional) "YYYY-MM-DD HH:MM": a scheduled notice, hidden from the web app, the
dashboards and the briefings until then (this app's list shows it as 예약). Its 날짜 is the
same time, so it sorts where it will appear.
메일 받는 사람: names, comma separated; the web app's server mails them at 게시 시각 (or at
once) every five minutes and writes the time into 메일 보냄, so nobody gets it twice.
The web app (webapp/server/Notices.gs) reads and writes the same format.
It is not shown as an inventory category.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .importer import clean_text

NOTICE_NAME = "공지사항.xlsx"
HEADERS = ["ID", "날짜", "제목", "내용", "작성자", "중요", "열람", "투표", "투표 결과", "투표 참여",
           "게시 시각", "메일 받는 사람", "메일 보냄"]
VOTE_SETTING = "notice_vote"  # shared setting {"key": ...}: the lab's key for anonymous ballots
_DEADLINE = re.compile(r"(\d{4}-\d{2}-\d{2}) (\d{1,2}):(\d{2})")


class VoteError(ValueError):
    """A vote that can't be saved (closed, or the poll changed); the message is for people."""


@dataclass
class Poll:
    options: list[str] = field(default_factory=list)
    anonymous: bool = False
    multi: bool = False
    deadline: str = ""  # "YYYY-MM-DD HH:MM" (Korea time) or ""
    ballots: dict[str, list[int]] = field(default_factory=dict)  # voter key -> 0-based choices
    voters: list[str] = field(default_factory=list)

    # -- text in the sheet --
    def spec_text(self) -> str:
        head = ["무기명" if self.anonymous else "공개", "여러 개" if self.multi else "하나만"]
        if self.deadline:
            head.append("마감 " + self.deadline)
        return " | ".join([" · ".join(head)] + [clean_option(o) for o in self.options])

    def ballots_text(self) -> str:
        return " | ".join(f"{k}={','.join(str(c + 1) for c in v)}" for k, v in self.ballots.items() if v)

    @classmethod
    def parse(cls, spec: str, ballots: str = "", voters: str = "") -> "Poll | None":
        parts = [p.strip() for p in (spec or "").split("|")]
        if len(parts) < 2:
            return None
        head = parts[0]
        m = _DEADLINE.search(head)
        poll = cls([p for p in parts[1:] if p], "무기명" in head, "여러" in head,
                   f"{m.group(1)} {int(m.group(2)):02d}:{m.group(3)}" if m else "")
        for chunk in (ballots or "").split("|"):
            key, eq, nums = chunk.strip().rpartition("=")
            if not eq or not key.strip():
                continue
            picks = []
            for x in nums.split(","):
                x = x.strip()
                if x.isdigit() and 0 < int(x) <= len(poll.options) and int(x) - 1 not in picks:
                    picks.append(int(x) - 1)
            if picks:
                poll.ballots[key.strip()] = picks
        poll.voters = split_names(voters)
        return poll

    # -- reading --
    def closed(self, now: str | None = None) -> bool:
        now = now or datetime.now().strftime("%Y-%m-%d %H:%M")
        return bool(self.deadline) and now >= self.deadline

    def counts(self) -> list[int]:
        out = [0] * len(self.options)
        for picks in self.ballots.values():
            for c in picks:
                if 0 <= c < len(out):
                    out[c] += 1
        return out

    def names_for(self, choice: int) -> list[str]:
        """Who chose it (public polls only; anonymous ballots carry no names)."""
        if self.anonymous:
            return []
        return [k for k, v in self.ballots.items() if choice in v]

    def has_ballots(self) -> bool:
        return any(self.ballots.values())

    def winners(self) -> list[int]:
        """The choice(s) with the most votes (all of them on a tie); none before any vote."""
        counts = self.counts()
        top = max(counts, default=0)
        return [i for i, c in enumerate(counts) if top and c == top]

    def ranked(self) -> list[int]:
        """Choices from most to fewest votes (ties keep their order): the result after 마감."""
        counts = self.counts()
        return sorted(range(len(self.options)), key=lambda i: -counts[i])


def clean_option(text: str) -> str:
    return " ".join((text or "").replace("|", "/").split())[:100]


def ballot_key(notice_id: str, name: str, lab_key: str) -> str:
    """The anonymous ballot key: the same for a person on every device, unreadable without the lab key."""
    msg = f"{notice_id}\n{name.strip()}".encode()
    return hmac.new(lab_key.encode(), msg, hashlib.sha256).hexdigest()[:8]


def new_lab_key() -> str:
    return secrets.token_hex(16)


def voter_key(notice: "Notice", name: str, lab_key: str) -> str:
    if notice.poll is not None and notice.poll.anonymous:
        if not lab_key:
            raise VoteError("무기명 투표 열쇠가 아직 없습니다. 잠시 뒤에 다시 해 주세요.")
        return ballot_key(notice.id, name, lab_key)
    return name.strip()


def merge_poll(old: "Poll | None", new: "Poll | None") -> "Poll | None":
    """A poll as edited in the writing screen, keeping the ballots. Once someone has voted,
    the kind (공개/무기명, 하나만/여러 개) and the existing choices stay; only new choices
    and the deadline change."""
    if old is None or not old.has_ballots():
        if new is not None and old is not None:
            new.ballots, new.voters = {}, []
        return new
    if new is None:
        raise VoteError("이미 투표한 사람이 있어서 투표를 뗄 수 없습니다.")
    if new.options[:len(old.options)] != old.options:
        raise VoteError("이미 투표한 사람이 있어서 기존 선택지는 바꾸거나 지울 수 없습니다. 새 선택지만 더할 수 있어요.")
    return Poll(new.options, old.anonymous, old.multi, new.deadline, dict(old.ballots), list(old.voters))


@dataclass
class Notice:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    date: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M"))
    title: str = ""
    body: str = ""
    author: str = ""
    pinned: bool = False
    readers: list[str] = field(default_factory=list)
    poll: Poll | None = None
    publish_at: str = ""   # "YYYY-MM-DD HH:MM" for a scheduled notice, else ""
    mail_to: list[str] = field(default_factory=list)
    mailed: str = ""       # when the web app's server sent the mail
    # where the row sits in the sheet and the sheet's own columns (kept on write, so
    # cell-by-cell writes to a Google Sheet land on this notice's row; 0 = not in the sheet yet)
    row: int = field(default=0, compare=False, repr=False)
    cols: list[str] = field(default_factory=list, compare=False, repr=False)

    def read_by(self, name: str) -> bool:
        return bool(name) and name in self.readers

    def scheduled(self, now: str | None = None) -> bool:
        """Not out yet (게시 시각 still ahead)."""
        now = now or datetime.now().strftime("%Y-%m-%d %H:%M")
        return bool(self.publish_at) and now < self.publish_at


def visible(notices: list[Notice], now: str | None = None) -> list[Notice]:
    """The notices people can see now (scheduled ones wait for their 게시 시각)."""
    return [n for n in notices if not n.scheduled(now)]


def read_notices(path: Path) -> list[Notice]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = [[clean_text(c) for c in r] for r in ws.iter_rows(values_only=True)]
    wb.close()
    if not rows:
        return []
    head = [h.strip() for h in rows[0]]
    col = {h: head.index(h) for h in HEADERS if h in head}

    def get(r, h):
        i = col.get(h)
        return r[i] if i is not None and i < len(r) else ""

    out = []
    for r in rows[1:]:
        if not (get(r, "ID") or get(r, "제목") or get(r, "내용")):  # empty, or only notes in other columns
            continue
        out.append(Notice(get(r, "ID") or uuid.uuid4().hex[:8], get(r, "날짜"), get(r, "제목"), get(r, "내용"),
                          get(r, "작성자"), get(r, "중요").strip().lower() in ("o", "y", "yes", "true", "1", "중요", "★"),
                          split_names(get(r, "열람")),
                          Poll.parse(get(r, "투표"), get(r, "투표 결과"), get(r, "투표 참여")),
                          _stamp(get(r, "게시 시각")), split_names(get(r, "메일 받는 사람")), get(r, "메일 보냄")))
    for n, i in zip(out, [i for i, r in enumerate(rows[1:], start=2) if get(r, "ID") or get(r, "제목") or get(r, "내용")]):
        n.row, n.cols = i, head
    return sort_notices(out)


def _stamp(text: str) -> str:
    m = _DEADLINE.search(text or "")
    return f"{m.group(1)} {int(m.group(2)):02d}:{m.group(3)}" if m else ""


def split_names(text: str) -> list[str]:
    out = []
    for n in (text or "").replace("\n", ",").split(","):
        n = n.strip()
        if n and n not in out:
            out.append(n)
    return out


def newest(notices: list[Notice], count: int = 3) -> list[Notice]:
    """The latest `count` notices by date (the dashboard); scheduled ones are left out."""
    return sorted(visible(notices), key=lambda n: _neg(n.date))[:count]


def sort_notices(notices: list[Notice]) -> list[Notice]:
    """Pinned first, then newest first."""
    return sorted(notices, key=lambda n: (not n.pinned, _neg(n.date)))


def _neg(text: str) -> str:
    return "".join(chr(0x10FFFF - ord(c)) for c in text)


def notice_cells(n: Notice) -> dict[str, str]:
    p = n.poll
    vals = [n.id, n.date, n.title, n.body, n.author, "★" if n.pinned else "", ", ".join(n.readers),
               p.spec_text() if p else "", p.ballots_text() if p else "", ", ".join(p.voters) if p else "",
               n.publish_at, ", ".join(n.mail_to), n.mailed]
    return dict(zip(HEADERS, vals))


def write_notices(path: Path, notices: list[Notice]) -> None:
    """Write the sheet keeping its own layout: every notice stays on the row it was read
    from and every value under its own column header. Only then do the cell-by-cell writes
    to a Google Sheet (synced_file) land on the right notice: the web app's server appends
    new notices at the bottom, so the sheet is not in this app's display order. New notices
    go below the last row; a deleted one leaves its row empty."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    cols = next((list(n.cols) for n in notices if n.cols), [])
    while cols and not cols[-1]:
        cols.pop()
    cols += [h for h in HEADERS if h not in cols]
    taken: dict[int, Notice] = {}
    later = []
    for n in notices:
        if n.row >= 2 and n.row not in taken:
            taken[n.row] = n
        else:
            later.append(n)
    last = max(taken, default=1)
    for n in sorted(later, key=lambda x: (x.date, x.id)):
        last += 1
        taken[last] = n
    wb = Workbook()
    ws = wb.active
    ws.title = "공지사항"
    for c, h in enumerate(cols, 1):
        if h:
            ws.cell(1, c, h).font = Font(bold=True)
    at = {h: cols.index(h) + 1 for h in HEADERS}
    for r, n in sorted(taken.items()):
        for h, v in notice_cells(n).items():
            if v not in ("", None):
                ws.cell(r, at[h], v)
    widths = dict(zip(HEADERS, (10, 17, 40, 80, 12, 6, 30, 40, 30, 30, 17, 30, 17)))
    from openpyxl.utils import get_column_letter
    for h, w in widths.items():
        ws.column_dimensions[get_column_letter(at[h])].width = w
    for r in range(2, ws.max_row + 1):
        ws.cell(r, at["내용"]).alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"
    wb.save(path)


class NoticeBoard:
    """The notice file in the Drive folder. Edits show at once and are sent to Drive in
    batches by sync() (see synced_file); a change re-applies on whatever is newest there,
    so notices written by someone else meanwhile are kept."""

    def __init__(self, remote, cache_dir: Path, file_id: str = ""):
        from .synced_file import SyncedFile
        self.file = SyncedFile(remote, Path(cache_dir) / "notices.xlsx", file_id, NOTICE_NAME,
                               read_notices, write_notices, list)

    @property
    def remote(self):
        return self.file.remote

    @property
    def file_id(self) -> str:
        return self.file.file_id

    @property
    def path(self) -> Path:
        return self.file.path

    @property
    def notices(self) -> list[Notice]:
        return self.file.state

    @notices.setter
    def notices(self, value: list[Notice]) -> None:
        self.file.state = value

    def load(self) -> list[Notice]:
        return self.file.load()

    def sync(self) -> bool:
        return self.file.sync()

    def dirty(self) -> bool:
        return self.file.dirty()

    def _save(self, change) -> list[Notice]:
        import copy
        change(copy.deepcopy(self.notices))  # raises VoteError for the person, before anything is queued

        def apply(ns):
            try:
                return sort_notices(change(copy.deepcopy(ns)))
            except VoteError:  # replayed onto a newer copy that no longer allows it: drop this edit
                return ns
        return self.file.edit(apply)

    def upsert(self, notice: Notice) -> list[Notice]:
        """Save a written or edited notice. Ballots already cast are kept from the newest copy."""
        def change(ns):
            import copy
            new = copy.deepcopy(notice)
            old = next((n for n in ns if n.id == new.id), None)
            new.poll = merge_poll(old.poll if old else None, new.poll)
            if old is not None:
                new.row, new.cols = old.row, old.cols
                new.readers = list(dict.fromkeys(old.readers + new.readers))
                new.mailed = old.mailed  # the server's stamp: never mail twice
            return [n for n in ns if n.id != new.id] + [new]
        return self._save(change)

    def vote(self, notice_id: str, name: str, choices: list[int], lab_key: str = "",
             now: str | None = None) -> list[Notice]:
        """Cast, change (choices) or take back (empty choices) `name`'s vote, until the deadline."""
        name = (name or "").strip()
        if not name:
            raise VoteError("누가 투표하는지 먼저 골라 주세요.")

        def change(ns):
            n = next((x for x in ns if x.id == notice_id), None)
            if n is None:
                raise VoteError("그 사이에 지워진 공지입니다.")
            p = n.poll
            if p is None:
                raise VoteError("투표가 없는 공지입니다.")
            if p.closed(now):
                raise VoteError("마감된 투표입니다.")
            picks = [c for c in dict.fromkeys(choices) if 0 <= c < len(p.options)]
            if not p.multi:
                picks = picks[-1:]
            key = voter_key(n, name, lab_key)
            p.ballots.pop(key, None)
            if picks:
                p.ballots[key] = picks
            p.voters = [v for v in p.voters if v != name] + ([name] if picks else [])
            if name not in n.readers:
                n.readers.append(name)
            return ns
        return self._save(change)

    def set_read(self, notice_id: str, name: str, read: bool = True) -> list[Notice]:
        def change(ns):
            for n in ns:
                if n.id == notice_id:
                    n.readers = [r for r in n.readers if r != name] + ([name] if read else [])
            return ns
        return self._save(change)

    def delete(self, notice_id: str) -> list[Notice]:
        return self._save(lambda ns: [n for n in ns if n.id != notice_id])
