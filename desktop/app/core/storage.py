"""Storage providers: which storage a role's files live in.

A location set records, per role, *where* its file or folder is. Until now that was
always a Google Drive id. A role may now name another storage (a *provider*); the
inventory roles are the ones meant to move (공용 재고, 개인 자산), the others stay
on Drive because the mobile web app reads them there.

    role ── provider ── location
    common   dropbox     Lab/Assets/Common Asset      (a path inside the Dropbox folder)
    budget   gdrive      1AbC…                        (a Drive file id, as before)

File ids from a provider other than Drive carry its prefix ("dbx:Lab/…/Reagents.xlsx"),
so one FolderModel can hold files from both and every read or write finds its way
back (`provider_of`). Drive ids have no prefix, so existing settings files, caches and
the per-category settings keyed by Drive id keep working unchanged.

Adding a storage = one `Provider` entry here + a remote class that implements
`FolderRemote` (see integrations/routing.py for how remotes are combined).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

GDRIVE = "gdrive"
DROPBOX = "dropbox"
LOCAL = "local"   # any folder on this Mac (a NAS mount too); its path is kept per Mac


@dataclass(frozen=True)
class Provider:
    key: str
    label: str          # shown to people
    id_prefix: str = ""  # put before every file id from this storage ("" = Drive)
    local: bool = False  # read through a folder synced to this Mac


PROVIDERS: dict[str, Provider] = {
    GDRIVE: Provider(GDRIVE, "Google Drive"),
    DROPBOX: Provider(DROPBOX, "Dropbox", id_prefix="dbx:", local=True),
    LOCAL: Provider(LOCAL, "이 Mac 폴더", id_prefix="loc:", local=True),
}

# roles whose location may be in a storage other than Drive
MOVABLE_ROLES = ("common", "personal")


def provider_of(file_id: str) -> str:
    """The provider a file id belongs to (Drive when it has no known prefix)."""
    for p in PROVIDERS.values():
        if p.id_prefix and (file_id or "").startswith(p.id_prefix):
            return p.key
    return GDRIVE


def make_id(provider: str, local_id: str) -> str:
    return PROVIDERS[provider].id_prefix + local_id


def local_id(file_id: str) -> str:
    """The id without its provider prefix (a Drive id is returned as is)."""
    prefix = PROVIDERS[provider_of(file_id)].id_prefix
    return file_id[len(prefix):] if prefix else file_id


def label(provider: str) -> str:
    p = PROVIDERS.get(provider)
    return p.label if p else provider


class StorageUnavailable(RuntimeError):
    """A role points at a storage this Mac cannot reach (not set up or not supported)."""


class FileBusy(RuntimeError):
    """The file cannot be written right now (open in Excel, still syncing). Its edits
    stay queued and go out on a later sync."""


class RemoteChanged(RuntimeError):
    """The file changed between reading its revision and writing it: read it again
    and re-apply the edits on top (never overwrite someone else's save)."""


class ReadOnlyStorage(RuntimeError):
    """The role is connected read-only (first connection to real data)."""


# ---- kept on this Mac only (never in the shared settings file) -------------------------
def _mac_settings() -> dict:
    from . import settings
    return settings.load_settings().get("storage", {})


def _save_mac_settings(data: dict) -> None:
    from . import settings
    all_ = settings.load_settings()
    all_["storage"] = data
    settings.save_settings(all_)


def dropbox_enabled() -> bool:
    """Dropbox stays locked until it is switched on on this Mac on purpose (the lab's
    real data lives there; nothing reads or writes it before that)."""
    return bool(_mac_settings().get("dropbox_enabled", False))


def set_dropbox_enabled(on: bool) -> None:
    d = _mac_settings()
    d["dropbox_enabled"] = bool(on)
    _save_mac_settings(d)


def local_path(set_id: str, role: str) -> str:
    """The folder this Mac uses for a role stored in "이 Mac 폴더"."""
    return _mac_settings().get("local_paths", {}).get(set_id, {}).get(role, "")


def set_local_path(set_id: str, role: str, path: str) -> None:
    d = _mac_settings()
    d.setdefault("local_paths", {}).setdefault(set_id, {})[role] = path
    _save_mac_settings(d)


def dropbox_root_override() -> str:
    return _mac_settings().get("dropbox_root", "")


def set_dropbox_root(path: str) -> None:
    d = _mac_settings()
    d["dropbox_root"] = path
    _save_mac_settings(d)


@runtime_checkable
class FolderRemote(Protocol):
    """What FolderModel needs from the place its spreadsheets live.

    `RemoteFile.folder` is the subfolder label FolderModel groups by ("" = top,
    "Personal Asset/…" = personal). `revision` must change whenever the content does.
    Optional extras, used when present: `is_native`, `sheet_meta`, `sheet_batch`
    (cell-by-cell writes to Google Sheets), `reserved_ids`, `folder_name`."""

    def list_files(self) -> list: ...
    def download(self, file_id: str, dest: Path) -> None: ...
    def revision(self, file_id: str) -> str: ...
    def update(self, file_id: str, path: Path): ...
    def upload_new(self, name: str, path: Path, folder: str = ""): ...
    def rename(self, file_id: str, name: str) -> None: ...
    def trash(self, file_id: str) -> None: ...
    def move_to_subfolder(self, file_id: str, name: str) -> None: ...
