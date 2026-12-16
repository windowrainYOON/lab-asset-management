"""Inventory in a folder other people also edit directly (Excel, a sync client):
the app always yields, never overwrites a save, and says what it could not do.

Every test runs on DUMMY files in a temporary folder. No test reads or writes a real
Dropbox folder: Dropbox stays locked (test_dropbox_is_locked_by_default) and the
`no_real_dropbox` fixture fails any test that tries to look for it."""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app.core import storage
from app.core.folder_model import FolderModel
from app.core.locations import detect
from app.integrations import localfs, routing
from app.integrations.gdrive.set_remote import LocationSetRemote
from app.integrations.localfs import LocalFolderRemote

from test_ds20 import FakeClient, _xlsx, drive_tree  # noqa: F401  (fixture)

ROWS = [["Name", "Qty", "Location"], ["Tris", 3, "A"], ["NaCl", 5, "B"], ["EDTA", 2, "C"],
        ["Glycine", 1, "D"], ["HEPES", 4, "E"]]


@pytest.fixture(autouse=True)
def no_real_dropbox(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a test tried to find the real Dropbox folder")
    monkeypatch.setattr(localfs, "find_dropbox_root", refuse)
    monkeypatch.setattr(storage, "_mac_settings", lambda: {})
    monkeypatch.setattr(storage, "_save_mac_settings", lambda d: None)


@pytest.fixture()
def inv(tmp_path):
    root = tmp_path / "dummy-inventory"   # an ordinary temp folder standing in for a shared one
    (root / "Common Asset").mkdir(parents=True)
    (root / "Personal Asset").mkdir()
    _xlsx(root / "Common Asset" / "Reagents.xlsx", ROWS)
    _xlsx(root / "Personal Asset" / "김철수 개인 자산.xlsx", [["이름", "수량"], ["Tip", 5]])
    return root


class Mac:
    """One copy of the app (one Mac) on the shared dummy folder."""

    def __init__(self, drive_tree, inv, tmp_path, name="a", read_only=False):
        c = FakeClient(drive_tree)
        s = detect(c, c._id(drive_tree))
        s.set("common", "Common Asset", "Common Asset/", provider=storage.LOCAL)
        s.set("personal", "Personal Asset", "Personal Asset/", provider=storage.LOCAL)
        self.local = LocalFolderRemote(s, storage.LOCAL, {"common": inv / "Common Asset",
                                                          "personal": inv / "Personal Asset"},
                                       tmp_path / f"archive-{name}", read_only=read_only, settle=0)
        self.remote = routing.RoutingRemote(s, LocationSetRemote(c, s), {storage.LOCAL: self.local})
        self.model = FolderModel(self.remote, tmp_path / f"cache-{name}")
        self.model.load()
        self.p = self.model.build(tmp_path / f"cache-{name}" / "p.labproj", "x")

    def cat(self, name="Reagents"):
        return next(c for c in self.p.categories() if c.name == name)

    def set(self, item: str, role: str, value: str):
        cid = self.cat().id
        f = self.p.field_by_role(cid, role) if role != "Location" else \
            next(f for f in self.p.fields(cid) if f.name == "Location")
        it = next(i for i in self.p.items(cid) if str(i.get(self.p.field_by_role(cid, "name").id)) == item)
        self.p.set_value(it.id, f.id, value)

    def close(self):
        self.p.close()


def rows(path: Path) -> list[list]:
    wb = load_workbook(path)
    out = [list(r) for r in wb.active.iter_rows(values_only=True)]
    wb.close()
    return out


def excel_save(path: Path, edits: dict, start_from: bytes | None = None) -> None:
    """Someone edits in Excel and saves the whole file. start_from: the content their
    Excel window opened (an older version means a stale copy)."""
    if start_from is not None:
        path.write_bytes(start_from)
    wb = load_workbook(path)
    for ref, v in edits.items():
        wb.active[ref] = v
    tmp = path.with_name("excel-tmp.xlsx")
    wb.save(tmp)
    os.replace(tmp, path)
    time.sleep(0.002)


def cell(path: Path, ref: str):
    wb = load_workbook(path)
    v = wb.active[ref].value
    wb.close()
    return v


# ---- the app and Excel at the same time ------------------------------------------------------
def test_app_edit_and_excel_edit_both_kept(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    f = inv / "Common Asset" / "Reagents.xlsx"
    mac.set("Tris", "quantity", "9")
    excel_save(f, {"C3": "냉장고 2"})            # someone changed NaCl's location meanwhile
    res = mac.model.flush()
    assert res.remote_changed and not res.waiting
    assert cell(f, "B2") == 9 and cell(f, "C3") == "냉장고 2"
    mac.close()


def test_excel_inserting_rows_does_not_misplace_app_edits(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    f = inv / "Common Asset" / "Reagents.xlsx"
    mac.set("EDTA", "quantity", "7")
    wb = load_workbook(f)
    wb.active.insert_rows(2)
    wb.active["A2"] = "MgCl2"
    wb.save(f)
    mac.model.flush()
    r = rows(f)
    assert r[1][0] == "MgCl2" and r[4][:2] == ["EDTA", 7] and r[2][:2] == ["Tris", 3]
    mac.close()


def test_two_macs_editing_the_same_file(drive_tree, inv, tmp_path):
    a = Mac(drive_tree, inv, tmp_path, "a")
    b = Mac(drive_tree, inv, tmp_path, "b")
    f = inv / "Common Asset" / "Reagents.xlsx"
    a.set("Tris", "quantity", "10")
    b.set("Glycine", "quantity", "0")
    a.model.flush()
    b.model.flush()       # b read the file before a's save: its edit goes on top of a's
    assert cell(f, "B2") == 10 and cell(f, "B5") == 0
    a.close(), b.close()


def test_save_waits_while_excel_has_the_file_open(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    f = inv / "Common Asset" / "Reagents.xlsx"
    before = f.read_bytes()
    (f.parent / "~$Reagents.xlsx").write_bytes(b"owner")
    mac.set("Tris", "quantity", "8")
    res = mac.model.flush()
    assert res.waiting and "Excel" in res.waiting[0]
    assert f.read_bytes() == before and mac.model.pending()      # nothing written, edit kept
    (f.parent / "~$Reagents.xlsx").unlink()
    res = mac.model.flush()
    assert not res.waiting and cell(f, "B2") == 8 and not mac.model.pending()
    mac.close()


def test_other_files_still_save_while_one_waits(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    (inv / "Common Asset" / "~$Reagents.xlsx").write_bytes(b"owner")
    mac.set("Tris", "quantity", "8")
    cid = next(c for c in mac.p.categories() if c.name == "김철수 개인 자산").id
    it = mac.p.items(cid)[0]
    mac.p.set_value(it.id, mac.p.field_by_role(cid, "quantity").id, "2")
    res = mac.model.flush()
    assert len(res.waiting) == 1
    assert cell(inv / "Personal Asset" / "김철수 개인 자산.xlsx", "B2") == 2
    mac.close()


def test_a_save_landing_mid_write_is_not_overwritten(drive_tree, inv, tmp_path, monkeypatch):
    mac = Mac(drive_tree, inv, tmp_path)
    f = inv / "Common Asset" / "Reagents.xlsx"
    real = LocalFolderRemote.update
    calls = []

    def racing(self, file_id, path):
        if not calls:                 # someone saves just between our read and our write
            excel_save(f, {"C6": "선반 3"})
        calls.append(1)
        return real(self, file_id, path)
    monkeypatch.setattr(LocalFolderRemote, "update", racing)
    mac.set("HEPES", "quantity", "6")
    mac.model.flush()
    assert len(calls) == 2           # refused once (changed), applied again on the new file
    assert cell(f, "B6") == 6 and cell(f, "C6") == "선반 3"
    mac.close()


def test_write_is_atomic_and_leaves_nothing_behind(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    d = inv / "Common Asset"
    ino = (d / "Reagents.xlsx").stat().st_ino
    mac.set("Tris", "quantity", "1")
    mac.model.flush()
    assert (d / "Reagents.xlsx").stat().st_ino != ino   # swapped in whole, never half-written
    assert sorted(p.name for p in d.iterdir()) == ["Reagents.xlsx"]
    mac.close()


def test_file_still_syncing_in_is_not_written(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    mac.local.settle = 30           # the file changed seconds ago (a sync client is writing it)
    mac.set("Tris", "quantity", "1")
    res = mac.model.flush()
    assert res.waiting and "동기화" in res.waiting[0] and mac.model.pending()
    mac.close()


def test_read_only_connection_never_writes(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path, read_only=True)
    f = inv / "Common Asset" / "Reagents.xlsx"
    before = f.read_bytes()
    mac.set("Tris", "quantity", "1")
    res = mac.model.flush()
    assert res.waiting and f.read_bytes() == before
    with pytest.raises(storage.ReadOnlyStorage):
        mac.remote.upload_new("New.xlsx", f, "")
    mac.close()


# ---- someone saves an old copy over the app's edits -------------------------------------------
def test_overwritten_app_edits_are_detected_and_can_be_reapplied(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    f = inv / "Common Asset" / "Reagents.xlsx"
    opened = f.read_bytes()                 # Excel window opened before the app's edit
    mac.set("Tris", "quantity", "9")
    mac.model.flush()
    assert cell(f, "B2") == 9
    excel_save(f, {"B4": 12}, start_from=opened)   # saves the old copy (+ their own edit)
    assert cell(f, "B2") == 3
    assert mac.model.refresh_changed()
    lost = mac.model.lost
    assert list(lost) and len(next(iter(lost.values()))) == 1
    alerts = mac.model.take_alerts()
    assert any("되돌아갔습니다" in a for a in alerts)
    fid = next(iter(lost))
    assert mac.model.reapply_lost(fid) == 1
    mac.model.flush()
    assert cell(f, "B2") == 9 and cell(f, "B4") == 12     # ours back, theirs kept
    mac.close()


def test_overwrite_can_be_discarded(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    f = inv / "Common Asset" / "Reagents.xlsx"
    opened = f.read_bytes()
    mac.set("Tris", "quantity", "9")
    mac.model.flush()
    excel_save(f, {}, start_from=opened)
    mac.model.refresh_changed()
    fid = next(iter(mac.model.lost))
    mac.model.discard_lost(fid)
    assert not mac.model.lost and not mac.model.pending()
    assert cell(f, "B2") == 3
    mac.close()


def test_other_people_editing_other_cells_is_not_an_overwrite(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    f = inv / "Common Asset" / "Reagents.xlsx"
    mac.set("Tris", "quantity", "9")
    mac.model.flush()
    excel_save(f, {"B4": 12})               # opened after our save: our 9 stays
    mac.model.refresh_changed()
    assert not mac.model.lost and not mac.model.take_alerts()
    mac.close()


# ---- the sync client's conflicted copies ------------------------------------------------------
def _copy(inv: Path, name: str, edits: dict, start_from: bytes) -> Path:
    p = inv / "Common Asset" / name
    p.write_bytes(start_from)
    excel_save(p, edits)
    return p


@pytest.mark.parametrize("copy_name", ["Reagents (Kim's conflicted copy 2026-11-14).xlsx",
                                       "Reagents (김철수의 충돌된 사본 2026-11-14).xlsx"])
def test_conflicted_copy_is_not_a_category(drive_tree, inv, tmp_path, copy_name):
    f = inv / "Common Asset" / "Reagents.xlsx"
    _copy(inv, copy_name, {"B2": 1}, f.read_bytes())
    mac = Mac(drive_tree, inv, tmp_path)
    assert [c.name for c in mac.p.categories() if c.scope == "common"] == ["Reagents"]
    assert localfs.original_name(copy_name) == "Reagents.xlsx"
    mac.close()


def test_conflicted_copy_is_merged_into_the_file(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    f = inv / "Common Asset" / "Reagents.xlsx"
    base = f.read_bytes()
    time.sleep(0.01)
    excel_save(f, {"C3": "냉장고 2"})                                   # the version that won
    copy = _copy(inv, "Reagents (Kim's conflicted copy 2026-11-14).xlsx",
                 {"B4": 20, "A7": "Urea", "B7": 2, "C7": "F"}, base)     # the one that lost
    assert mac.model.refresh_changed()
    r = rows(f)
    assert r[2][2] == "냉장고 2" and r[3][1] == 20 and r[6] == ["Urea", 2, "F"]
    assert not copy.exists()                                    # left the shared folder…
    assert list((tmp_path / "archive-a").rglob("*conflicted copy*"))   # …kept on this Mac
    assert any("합쳤습니다" in a for a in mac.model.take_alerts())
    mac.close()


def test_same_cell_conflict_keeps_the_file_and_asks(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    f = inv / "Common Asset" / "Reagents.xlsx"
    base = f.read_bytes()
    time.sleep(0.01)
    excel_save(f, {"B2": 4})
    copy = _copy(inv, "Reagents (Lee's conflicted copy 2026-11-14).xlsx", {"B2": 7, "C5": "G"}, base)
    mac.model.refresh_changed()
    assert cell(f, "B2") == 4 and cell(f, "C5") == "G"     # their other edit merged, the clash not
    assert copy.exists()                                   # kept for a person to look at
    alerts = mac.model.take_alerts()
    assert len(alerts) == 1 and "'4'" in alerts[0] and "'7'" in alerts[0]
    mac.model.refresh_changed()
    assert not mac.model.take_alerts()                     # said once, not every sync
    mac.close()


def test_copy_older_than_anything_seen_is_left_to_a_person(drive_tree, inv, tmp_path):
    f = inv / "Common Asset" / "Reagents.xlsx"
    copy = _copy(inv, "Reagents (Kim's conflicted copy 2026-11-14).xlsx", {"B2": 1}, f.read_bytes())
    time.sleep(0.01)
    mac = Mac(drive_tree, inv, tmp_path)       # first launch: no earlier version to compare with
    mac.model.refresh_changed()
    assert copy.exists() and cell(f, "B2") == 3
    assert any("직접 확인" in a for a in mac.model.take_alerts())
    mac.close()


# ---- the shared folder stays small ------------------------------------------------------------
def test_deleted_category_goes_to_this_macs_archive(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    mac.p.delete_category(mac.cat().id)
    mac.model.flush()
    assert not (inv / "Common Asset" / "Reagents.xlsx").exists()
    assert list((tmp_path / "archive-a").rglob("*Reagents.xlsx"))
    mac.close()


def test_new_file_never_replaces_an_existing_one(drive_tree, inv, tmp_path):
    mac = Mac(drive_tree, inv, tmp_path)
    src = tmp_path / "new.xlsx"
    _xlsx(src, [["Name"]])
    rf = mac.local.upload_new("Reagents.xlsx", src, "")
    assert rf.name == "Reagents 2.xlsx" and rows(inv / "Common Asset" / "Reagents.xlsx")[1][0] == "Tris"
    mac.close()


# ---- Dropbox stays locked --------------------------------------------------------------------
def test_dropbox_is_locked_by_default(drive_tree):
    c = FakeClient(drive_tree)
    s = detect(c, c._id(drive_tree))
    s.set("common", "Lab/Common Asset", provider=storage.DROPBOX)
    assert storage.dropbox_enabled() is False
    with pytest.raises(storage.StorageUnavailable, match="허가"):
        routing.folder_remote_for(c, s)      # and find_dropbox_root was never called


def test_local_folder_needs_a_path_on_this_mac(drive_tree):
    c = FakeClient(drive_tree)
    s = detect(c, c._id(drive_tree))
    s.set("common", "Common Asset", provider=storage.LOCAL)
    with pytest.raises(storage.StorageUnavailable, match="폴더"):
        routing.folder_remote_for(c, s)


# ---- the 데이터 위치 table ----------------------------------------------------------------------
def test_location_table_shows_the_storage(drive_tree, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    from app.ui import locations_ui
    QApplication.instance() or QApplication([])
    c = FakeClient(drive_tree)
    s = detect(c, c._id(drive_tree))
    folder = tmp_path / "Common Asset"
    folder.mkdir()
    monkeypatch.setattr(storage, "local_path", lambda sid, role: str(folder) if role == "common" else "")
    s.set("common", "Common Asset", "Common Asset/", provider=storage.LOCAL)
    s.set("personal", "Lab/Personal Asset", provider=storage.DROPBOX)
    t = locations_ui._location_table(with_change=True)
    locations_ui.fill_location_table(t, s, with_change=True)
    shown = {t.item(r, 0).data(0x0100): (t.item(r, 2).text(), t.item(r, 3).text()) for r in range(t.rowCount())}
    assert shown["common"] == (f"이 Mac 폴더 · {folder}", "찾음")
    assert shown["personal"] == ("Dropbox · Lab/Personal Asset", "잠김 (허가 전)")
    assert shown["budget"][0].startswith("Lab Management") or "예산" in shown["budget"][0]


@pytest.mark.parametrize("path,hit", [("~/Dropbox/Lab", True), ("~/Library/CloudStorage/Dropbox-Lab/x", True),
                                      ("~/Dropbox (Personal)/x", True), ("~/Documents/Lab copy", False)])
def test_a_dropbox_folder_cannot_be_connected_as_a_plain_folder(path, hit):
    from app.ui.locations_ui import looks_like_dropbox
    assert looks_like_dropbox(path) is hit
