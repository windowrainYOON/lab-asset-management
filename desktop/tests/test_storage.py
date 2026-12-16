"""Storage providers per role (P1): the set records which storage each role is in,
Drive-only sets behave exactly as before, and a set whose inventory is elsewhere is
read and written through RoutingRemote."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.core import storage
from app.core.locations import LocationSet, detect
from app.integrations import routing
from app.integrations.gdrive.drive import RemoteFile
from app.integrations.gdrive.set_remote import LocationSetRemote

from test_ds20 import FakeClient, _xlsx, drive_tree  # noqa: F401  (fixture)


# ---- a stand-in for a storage synced to this Mac --------------------------------------------
class FakeLocalRemote:
    """Lists the set's inventory roles that live in `provider`, ids prefixed."""

    def __init__(self, base: Path, s: LocationSet, provider: str = storage.DROPBOX):
        self.base, self.set, self.provider = base, s, provider

    def _path(self, file_id: str) -> Path:
        return self.base / storage.local_id(file_id)

    def _rf(self, p: Path, folder: str) -> RemoteFile:
        rel = p.relative_to(self.base).as_posix()
        return RemoteFile(storage.make_id(self.provider, rel), p.name, "application/x",
                          str(p.stat().st_mtime_ns), folder=folder)

    def list_files(self):
        out = []
        for role, label in (("common", ""), ("personal", routing.PERSONAL)):
            if self.set.get(role) and self.set.provider(role) == self.provider:
                d = self.base / self.set.get(role)
                out += [self._rf(p, label) for p in sorted(d.iterdir()) if p.is_file()]
        return out

    def download(self, file_id, dest):
        shutil.copyfile(self._path(file_id), dest)

    def revision(self, file_id):
        return str(self._path(file_id).stat().st_mtime_ns)

    def update(self, file_id, path):
        shutil.copyfile(path, self._path(file_id))
        return self._rf(self._path(file_id), "")

    def upload_new(self, name, path, folder=""):
        role = "personal" if folder.startswith(routing.PERSONAL) else "common"
        dest = self.base / self.set.get(role) / name
        shutil.copyfile(path, dest)
        return self._rf(dest, folder)

    def rename(self, file_id, name):
        p = self._path(file_id)
        p.rename(p.with_name(name))

    def trash(self, file_id):
        self._path(file_id).unlink()

    def move_to_subfolder(self, file_id, name):
        p = self._path(file_id)
        (p.parent / name).mkdir(exist_ok=True)
        p.rename(p.parent / name / p.name)


@pytest.fixture()
def dropbox_tree(tmp_path):
    root = tmp_path / "Dropbox"
    (root / "Lab" / "Common Asset").mkdir(parents=True)
    (root / "Lab" / "Personal Asset").mkdir(parents=True)
    _xlsx(root / "Lab" / "Common Asset" / "Antibody.xlsx", [["Name", "Qty"], ["CD3", 2]])
    _xlsx(root / "Lab" / "Personal Asset" / "김철수 개인 자산.xlsx", [["이름", "수량"], ["Tip", 5]])
    return root


@pytest.fixture()
def no_factories():
    saved = dict(routing.REMOTE_FACTORIES)
    routing.REMOTE_FACTORIES.clear()
    yield routing.REMOTE_FACTORIES
    routing.REMOTE_FACTORIES.clear()
    routing.REMOTE_FACTORIES.update(saved)


# ---- ids and settings -----------------------------------------------------------------------
def test_ids_carry_their_provider():
    fid = storage.make_id(storage.DROPBOX, "Lab/Common Asset/Antibody.xlsx")
    assert fid == "dbx:Lab/Common Asset/Antibody.xlsx"
    assert storage.provider_of(fid) == storage.DROPBOX
    assert storage.local_id(fid) == "Lab/Common Asset/Antibody.xlsx"
    assert storage.provider_of("1AbCdEfGhIjKlMnOp") == storage.GDRIVE
    assert storage.local_id("1AbCdEfGhIjKlMnOp") == "1AbCdEfGhIjKlMnOp"


def test_drive_sets_serialize_exactly_as_before():
    s = LocationSet(name="lab", root_id="r")
    s.set("budget", "b1", "Lab Management/예산")
    d = s.to_dict()
    assert d["locations"]["budget"] == {"id": "b1", "path": "Lab Management/예산"}  # no new key
    old = {"id": "x", "name": "old", "root_id": "r", "locations": {"common": {"id": "c1", "path": "A/"}}}
    again = LocationSet.from_dict(old)
    assert again.provider("common") == storage.GDRIVE and again.on_drive("common")


def test_provider_round_trips():
    s = LocationSet(name="lab", root_id="r")
    s.set("common", "Lab/Common Asset", "Dropbox/Lab/Common Asset/", provider=storage.DROPBOX)
    again = LocationSet.from_dict(s.to_dict())
    assert again.provider("common") == storage.DROPBOX
    assert again.get("common") == "Lab/Common Asset"
    assert again.provider("budget") == storage.GDRIVE


# ---- building the remote ----------------------------------------------------------------------
def test_drive_only_set_gets_the_plain_drive_remote(drive_tree):
    c = FakeClient(drive_tree)
    s = detect(c, c._id(drive_tree))
    assert type(routing.folder_remote_for(c, s)) is LocationSetRemote


def test_unsupported_storage_says_so(drive_tree, no_factories):
    c = FakeClient(drive_tree)
    s = detect(c, c._id(drive_tree))
    s.set("common", "Lab/Common Asset", provider=storage.DROPBOX)
    with pytest.raises(storage.StorageUnavailable, match="Dropbox"):
        routing.folder_remote_for(c, s)


def test_new_file_roles():
    assert routing.role_for_new_file("Asset Manager 설정.json", "") == "lab"
    assert routing.role_for_new_file("업무.xlsx", "") == "lab"
    assert routing.role_for_new_file("Reagents.xlsx", "") == "common"
    assert routing.role_for_new_file("Reagents.xlsx", "Cell") == "common"
    assert routing.role_for_new_file("홍길동.xlsx", "Personal Asset") == "personal"


# ---- inventory in another storage, everything else on Drive -----------------------------------
def _mixed(drive_tree, dropbox_tree, no_factories):
    c = FakeClient(drive_tree)
    s = detect(c, c._id(drive_tree))
    s.set("common", "Lab/Common Asset", "Lab/Common Asset/", provider=storage.DROPBOX)
    s.set("personal", "Lab/Personal Asset", "Lab/Personal Asset/", provider=storage.DROPBOX)
    no_factories[storage.DROPBOX] = lambda ls: FakeLocalRemote(dropbox_tree, ls)
    return c, s, routing.folder_remote_for(c, s)


def test_inventory_comes_from_the_other_storage(drive_tree, dropbox_tree, no_factories, tmp_path):
    from app.core.folder_model import FolderModel
    c, s, remote = _mixed(drive_tree, dropbox_tree, no_factories)
    assert isinstance(remote, routing.RoutingRemote)
    model = FolderModel(remote, tmp_path / "cache")
    model.load()
    names = sorted((f.folder, f.stem) for f in model.files.values())
    # the Drive inventory (Reagents, 홍길동) is no longer read; settings and 업무 still are
    assert names == [("", "Antibody"), ("Personal Asset", "김철수 개인 자산")]
    assert all(storage.provider_of(fid) == storage.DROPBOX for fid in model.files)
    assert model.overlay_id == s.get("overlay") and model.work_id == s.get("work")
    p = model.build(tmp_path / "cache" / "p.labproj", "x")
    scopes = {cat.name: cat.scope for cat in p.categories()}
    assert scopes == {"Antibody": "common", "김철수 개인 자산": "personal"}
    p.close()


def test_new_categories_land_in_their_storage(drive_tree, dropbox_tree, no_factories, tmp_path):
    from app.core.folder_model import FolderModel
    c, s, remote = _mixed(drive_tree, dropbox_tree, no_factories)
    model = FolderModel(remote, tmp_path / "cache")
    model.load()
    p = model.build(tmp_path / "cache" / "p.labproj", "x")
    p.add_category("common", "Primers")
    p.add_category("personal", "이영희 개인 품목")
    p.close()
    assert (dropbox_tree / "Lab" / "Common Asset" / "Primers.xlsx").exists()
    assert (dropbox_tree / "Lab" / "Personal Asset" / "이영희 개인 품목.xlsx").exists()
    assert not (drive_tree / "Assets" / "Common Asset" / "Primers.xlsx").exists()


def test_per_file_calls_go_to_the_owner(drive_tree, dropbox_tree, no_factories, tmp_path):
    c, s, remote = _mixed(drive_tree, dropbox_tree, no_factories)
    fid = "dbx:Lab/Common Asset/Antibody.xlsx"
    remote.rename(fid, "Antibodies.xlsx")
    assert (dropbox_tree / "Lab" / "Common Asset" / "Antibodies.xlsx").exists()
    remote.download(s.get("overlay"), tmp_path / "o.json")  # a Drive id goes to Drive
    assert (tmp_path / "o.json").read_text(encoding="utf-8").startswith("{")
    assert remote.reserved_ids() == LocationSetRemote(c, s).reserved_ids()
    assert remote.is_native(fid) is False
