"""Cell-level comparison of spreadsheet versions, for files that other people also
edit directly (a Dropbox folder, a folder on this Mac).

- `three_way(base, ours, theirs)`: what `theirs` changed relative to `base` that can be
  put onto `ours` without touching anything `ours` changed (a sync client's conflicted
  copy merged back into the file). Same cell changed on both sides differently = a
  conflict: the file keeps its value and the conflict is reported.
- `apply_changes(path, changes)`: write those cells into the file (formatting kept).
- `lost_cells(path, sent)`: which of the cells this app wrote were put back to their
  old value by a later save (someone saved a copy they opened before our edit).

Only values are compared. Rows added at the end are carried over; a sheet whose rows
were inserted or removed in the middle is not merged by position (reported instead).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

Grid = dict[str, list[list[str]]]


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def read_values(path: Path) -> Grid:
    path = Path(path)
    if path.suffix.lower() in (".csv", ".tsv"):
        import csv
        delim = "\t" if path.suffix.lower() == ".tsv" else ","
        with open(path, newline="", encoding="utf-8-sig") as f:
            return {"": [list(r) for r in csv.reader(f, delimiter=delim)]}
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=False, read_only=True)
    try:
        out: Grid = {}
        for ws in wb.worksheets:
            rows = [[_text(v) for v in r] for r in ws.iter_rows(values_only=True)]
            while rows and not any(rows[-1]):
                rows.pop()
            out[ws.title] = rows
        return out
    finally:
        wb.close()


def _cell(grid: list[list[str]], r: int, c: int) -> str:
    return grid[r][c] if r < len(grid) and c < len(grid[r]) else ""


def distance(a: Grid, b: Grid) -> int:
    """How many cells differ (to pick the version a copy most likely started from)."""
    n = 0
    for sheet in set(a) | set(b):
        ga, gb = a.get(sheet, []), b.get(sheet, [])
        for r in range(max(len(ga), len(gb))):
            ra = ga[r] if r < len(ga) else []
            rb = gb[r] if r < len(gb) else []
            n += sum(1 for c in range(max(len(ra), len(rb))) if _cell(ga, r, c) != _cell(gb, r, c))
    return n


@dataclass
class Merge:
    changes: list[tuple[str, int, int, str]] = field(default_factory=list)   # sheet, row, col, value (0-based)
    conflicts: list[tuple[str, int, int, str, str]] = field(default_factory=list)  # ..., ours, theirs
    appended: dict[str, list[list[str]]] = field(default_factory=dict)        # rows theirs added at the end
    structural: list[str] = field(default_factory=list)                       # sheets not merged (why)

    @property
    def empty(self) -> bool:
        return not (self.changes or self.appended)

    @property
    def clean(self) -> bool:
        return not (self.conflicts or self.structural)


def _shifted(base: list[list[str]], other: list[list[str]]) -> bool:
    """Rows inserted/removed in the middle look like most rows changing at once."""
    n = min(len(base), len(other))
    if n < 4:
        return len(other) < len(base)
    changed = sum(1 for r in range(n) if base[r] != other[r][:len(base[r])] + [""] * (len(base[r]) - len(other[r])))
    return len(other) < len(base) or changed > max(3, n // 2)


def three_way(base: Grid, ours: Grid, theirs: Grid) -> Merge:
    m = Merge()
    for sheet, t in theirs.items():
        b, o = base.get(sheet), ours.get(sheet)
        if b is None or o is None:
            if b is None and o is None:
                m.structural.append(f"{sheet}: 새 시트")
            elif t != (b or o):
                m.structural.append(f"{sheet}: 한쪽에서 시트가 없어짐")
            continue
        if _shifted(b, t) or _shifted(b, o):
            if t != b:
                m.structural.append(f"{sheet}: 행이 중간에 추가/삭제됨")
            continue
        rows = len(b)
        for r in range(rows):
            width = max(len(b[r]), len(t[r]) if r < len(t) else 0, len(o[r]) if r < len(o) else 0)
            for c in range(width):
                bv, ov, tv = _cell(b, r, c), _cell(o, r, c), _cell(t, r, c)
                if tv == bv or tv == ov:
                    continue
                if ov == bv:
                    m.changes.append((sheet, r, c, tv))
                else:
                    m.conflicts.append((sheet, r, c, ov, tv))
        extra = [row for row in t[rows:] if any(row)]
        if extra:
            have = {tuple(row) for row in o[rows:]}
            extra = [row for row in extra if tuple(row) not in have]
            if extra:
                m.appended[sheet] = extra
    for sheet in ours:
        if sheet in base and sheet not in theirs:
            m.structural.append(f"{sheet}: 사본에 시트가 없음")
    return m


def apply_changes(path: Path, merge: Merge) -> None:
    from openpyxl import load_workbook
    from .sheet_io import to_cell_value
    path = Path(path)
    wb = load_workbook(path, keep_vba=path.suffix.lower() == ".xlsm")
    try:
        for sheet, r, c, v in merge.changes:
            if sheet in wb.sheetnames:
                wb[sheet].cell(row=r + 1, column=c + 1).value = to_cell_value(v)
        for sheet, rows in merge.appended.items():
            if sheet not in wb.sheetnames:
                continue
            ws = wb[sheet]
            last = ws.max_row
            while last > 0 and all(cell.value in (None, "") for cell in ws[last]):
                last -= 1
            for i, row in enumerate(rows, 1):
                for c, v in enumerate(row, 1):
                    if v != "":
                        ws.cell(row=last + i, column=c).value = to_cell_value(v)
        wb.save(path)
    finally:
        wb.close()


def lost_cells(path: Path, sent: list[dict]) -> list[dict]:
    """The "set" edits we wrote whose cell now holds the value from before them again."""
    from openpyxl import load_workbook
    from .sheet_io import _relocate
    if not sent or Path(path).suffix.lower() in (".csv", ".tsv"):
        return []
    wb = load_workbook(Path(path), read_only=False)
    try:
        lost = []
        for op in sent:
            if op.get("op") != "set" or "old" not in op:
                continue
            new, old = _text(op.get("value")), _text(op.get("old"))
            if new == old:
                continue
            sheet = op.get("sheet")
            ws = wb[sheet] if sheet in wb.sheetnames else (wb.worksheets[0] if len(wb.sheetnames) == 1 else None)
            if ws is None:
                continue
            row = op["row"]
            if op.get("anchor"):
                row = _relocate(ws, op["anchor"], row)
                if row is None and op.get("anchor_new"):
                    row = _relocate(ws, op["anchor_new"], op["row"])
                if row is None:
                    continue
            now = _text(ws.cell(row=row + 1, column=op["col"] + 1).value)
            if now == old and now != new:
                lost.append(op)
        return lost
    finally:
        wb.close()
