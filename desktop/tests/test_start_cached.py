"""Launch opens from the files kept at the last sync, then fetches only what changed."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core.folder_model import FolderModel  # noqa: E402
from app.core.synced_file import SyncedFile  # noqa: E402
from tests.test_folder import FakeFolder, make_xlsx  # noqa: E402

_APP = None


class Offline:
    def __getattr__(self, name):
        raise AssertionError(f"network used: {name}")


@pytest.fixture
def folder(tmp_path):
    global _APP
    _APP = QApplication.instance() or QApplication([])
    root = tmp_path / "drive"
    root.mkdir()
    f = FakeFolder(root)
    for name in ("A", "B"):
        src = tmp_path / f"{name}.xlsx"
        make_xlsx(src, [["Name", "Quantity"], [f"{name}1", 1], [f"{name}2", 2]])
        f.add(f"{name}.xlsx", src)
    return f


def opened(remote, tmp_path, key="k"):
    m = FolderModel(remote, tmp_path / "cache")
    m.cache_key = key
    return m


def titles(m, tmp_path):
    p = m.build(tmp_path / "s.labproj")
    out = sorted(p.item_title(i.id) for c in p.categories() for i in p.items(c.id))
    return p, out


def test_opens_without_the_network_and_then_fetches_changes(folder, tmp_path):
    m = opened(folder, tmp_path)
    m.load()
    m2 = opened(Offline(), tmp_path)
    assert m2.load_cached()
    p, names = titles(m2, tmp_path)
    assert names == ["A1", "A2", "B1", "B2"]
    p.close()

    m3 = opened(folder, tmp_path)
    assert m3.load_cached() and not m3.refresh_changed()  # nothing changed: nothing to rebuild
    src = tmp_path / "new.xlsx"
    make_xlsx(src, [["Name", "Quantity"], ["A9", 1]])
    folder.update(next(iter(folder.meta)), src)
    assert m3.refresh_changed()
    p, names = titles(m3, tmp_path)
    assert names == ["A9", "B1", "B2"]
    p.close()


def test_kept_files_of_other_locations_are_not_used(folder, tmp_path):
    opened(folder, tmp_path).load()
    assert not opened(Offline(), tmp_path, "other place").load_cached()
    assert not opened(Offline(), tmp_path, "").load_cached()


def test_edit_after_a_cached_start_reaches_the_changed_file(folder, tmp_path):
    opened(folder, tmp_path).load()
    src = tmp_path / "new.xlsx"
    make_xlsx(src, [["Name", "Quantity"], ["A0", 7], ["A1", 1], ["A2", 2]])
    folder.update(next(iter(folder.meta)), src)  # someone added a row while the app was closed

    m = opened(folder, tmp_path)
    assert m.load_cached()
    p = m.build(tmp_path / "s.labproj")
    cat = next(c for c in p.categories() if c.name == "A")
    item = next(i for i in p.items(cat.id) if p.item_title(i.id) == "A1")
    p.set_value(item.id, p.field_by_role(cat.id, "quantity").id, "5")
    m.flush()
    from openpyxl import load_workbook
    with folder.path("A.xlsx").open("rb") as fh:
        rows = list(load_workbook(fh).active.iter_rows(values_only=True))
    assert rows[1:] == [("A0", 7), ("A1", 5), ("A2", 2)]
    p.close()


def board(remote, tmp_path, fid):
    return SyncedFile(remote, tmp_path / "b.txt", fid, "b.txt",
                      lambda p: p.read_text().split(), lambda p, st: p.write_text(" ".join(st)), list)


def test_board_never_starts_from_unsent_edits(folder, tmp_path):
    src = tmp_path / "x.txt"
    src.write_text("one")
    fid = folder.add("b.txt", src)
    b = board(folder, tmp_path, fid)
    b.load()
    b.edit(lambda st: st + ["unsent"])  # the app is killed before this is sent

    c = board(Offline(), tmp_path, fid)
    assert c.load_cached() and c.state == ["one"]
    assert not board(Offline(), tmp_path, "another").load_cached()

    b.sync()                             # sent: the kept copy would be old
    assert not board(Offline(), tmp_path, fid).load_cached()
    b.keep_start()
    d = board(folder, tmp_path, fid)
    assert d.load_cached() and d.state == ["one", "unsent"] and not d.sync()


def test_search_index_after_a_bulk_build(folder, tmp_path):
    m = opened(folder, tmp_path)
    m.load()
    p = m.build(tmp_path / "s.labproj")
    n = p.conn.execute("SELECT COUNT(*), COUNT(DISTINCT item_id) FROM items_fts").fetchone()
    assert tuple(n) == (4, 4)
    for c in p.categories():
        for i in p.items(c.id):
            row = p.conn.execute("SELECT content FROM items_fts WHERE item_id = ?", (i.id,)).fetchone()
            assert row[0] == p._index_text(i)  # same text as when one item is indexed
    p.close()
