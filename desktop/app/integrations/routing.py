"""One remote for FolderModel when a location set's files sit in more than one storage.

The Drive remote (LocationSetRemote) keeps everything it always had: the settings
file, 공지사항, 업무, and any inventory role still on Drive. Each other storage
gets its own remote that lists the inventory roles living there, with the same
folder labels FolderModel expects ("" for 공용 재고, "Personal Asset/…" for 개인 자산)
and file ids carrying the storage's prefix (core.storage).

RoutingRemote merges their file lists and sends every per-file call to the remote
the id belongs to. New files go where their role lives. Nothing above this layer
(FolderModel, sync, the views) knows how many storages there are.

`folder_remote_for` is the one place a set's remote is built. When every role is on
Drive it returns the plain LocationSetRemote, exactly as before.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from ..core import storage
from ..core.locations import DEFAULT_NAMES, LocationSet, nfc

PERSONAL = "Personal Asset"
_ROLE_FILE_NAMES = {nfc(v) for v in DEFAULT_NAMES.values()}

# provider key -> factory(location_set) -> FolderRemote for that set's roles in it.
# Filled by the storages this build supports (integrations/localfs.py: the Dropbox
# folder and any folder on this Mac).
REMOTE_FACTORIES: dict[str, Callable[[LocationSet], object]] = {}


def register(provider: str, factory: Callable[[LocationSet], object]) -> None:
    REMOTE_FACTORIES[provider] = factory


def role_for_new_file(name: str, folder: str) -> str:
    """Which role a file FolderModel is about to create belongs to."""
    if not folder and nfc(name) in _ROLE_FILE_NAMES:
        return "lab"
    if folder == PERSONAL or folder.startswith(PERSONAL + "/"):
        return "personal"
    return "common"


class RoutingRemote:
    def __init__(self, location_set: LocationSet, primary, others: dict[str, object]):
        self.set = location_set
        self.primary = primary   # Drive: settings, boards, inventory roles still on Drive
        self.others = others     # provider key -> remote

    # ---- which remote --------------------------------------------------------------------
    def _for_id(self, file_id: str):
        return self.others.get(storage.provider_of(file_id), self.primary)

    def _for_role(self, role: str):
        if role in storage.MOVABLE_ROLES:
            p = self.set.provider(role)
            if role == "personal" and not self.set.get("personal"):
                p = self.set.provider("common")  # no personal folder: personal files sit with common
            return self.others.get(p, self.primary)
        return self.primary

    # ---- listing -------------------------------------------------------------------------
    def list_files(self) -> list:
        files = list(self.primary.list_files())
        for remote in self.others.values():
            files += remote.list_files()
        return files

    # ---- per file ------------------------------------------------------------------------
    def download(self, file_id: str, dest: Path) -> None:
        self._for_id(file_id).download(file_id, dest)

    def revision(self, file_id: str) -> str:
        return self._for_id(file_id).revision(file_id)

    def update(self, file_id: str, path: Path):
        return self._for_id(file_id).update(file_id, path)

    def rename(self, file_id: str, name: str) -> None:
        self._for_id(file_id).rename(file_id, name)

    def trash(self, file_id: str) -> None:
        self._for_id(file_id).trash(file_id)

    def move_to_subfolder(self, file_id: str, name: str) -> None:
        self._for_id(file_id).move_to_subfolder(file_id, name)

    def is_native(self, file_id: str) -> bool:
        fn = getattr(self._for_id(file_id), "is_native", None)
        return bool(fn and fn(file_id))

    def sheet_meta(self, file_id: str) -> dict:
        return self._for_id(file_id).sheet_meta(file_id)

    def sheet_batch(self, file_id: str, requests: list[dict]) -> None:
        self._for_id(file_id).sheet_batch(file_id, requests)

    # ---- sync clients' conflicted copies (folder storages) ----------------------------------
    def conflict_copies(self) -> list[tuple[str, str]]:
        out = []
        for remote in self.others.values():
            fn = getattr(remote, "conflict_copies", None)
            if fn is not None:
                out += fn()
        return out

    def archive_copy(self, file_id: str):
        return self._for_id(file_id).archive_copy(file_id)

    # ---- new files -----------------------------------------------------------------------
    def upload_new(self, name: str, path: Path, folder: str = ""):
        return self._for_role(role_for_new_file(name, folder)).upload_new(name, path, folder)

    # ---- the rest is the Drive remote's (folder_name, reserved_ids, folder_id, …) -------
    def __getattr__(self, name):
        return getattr(self.primary, name)


def folder_remote_for(client, location_set: LocationSet):
    """The remote FolderModel uses for a (non-legacy) location set."""
    from .gdrive.set_remote import LocationSetRemote

    primary = LocationSetRemote(client, location_set)
    wanted = {location_set.provider(r) for r in storage.MOVABLE_ROLES if location_set.get(r)}
    wanted.discard(storage.GDRIVE)
    if not wanted:
        return primary
    others = {}
    for p in sorted(wanted):
        factory = REMOTE_FACTORIES.get(p)
        if factory is None:
            raise storage.StorageUnavailable(
                f"이 위치 세트의 재고는 {storage.label(p)}에 있는데, 이 버전의 앱은 {storage.label(p)}를 아직 열 수 없습니다.")
        others[p] = factory(location_set)
    return RoutingRemote(location_set, primary, others)


def _register_builtin() -> None:
    from .localfs import dropbox_factory, local_factory
    REMOTE_FACTORIES.setdefault(storage.DROPBOX, dropbox_factory)  # locked until allowed on this Mac
    REMOTE_FACTORIES.setdefault(storage.LOCAL, local_factory)


_register_builtin()
