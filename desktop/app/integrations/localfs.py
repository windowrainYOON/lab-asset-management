"""Inventory spreadsheets in a folder on this Mac: the Dropbox folder, or any folder.

One class serves both storages ("dropbox" and "local", see core.storage). The folder
is shared with people who open the files in Excel directly and with other Macs
through a sync client, so every write is careful:

- never write while Excel has the file open (its lock file "~$name" is there):
  `FileBusy`, the edits stay queued and go out on a later sync;
- never write a file that is still being synced in (it changed in the last seconds);
- compare-and-swap: the write goes through only when the file is still the revision
  the edits were applied on; otherwise `RemoteChanged` and FolderModel re-applies the
  edits on the newer file (the app always yields, it never overwrites a save);
- the new content is written next to the file and swapped in with one rename, so a
  sync client or Excel never sees a half-written file;
- the sync client's conflicted copies are not inventory: they are left out of the
  list and offered to FolderModel to merge (`conflict_copies`);
- nothing extra is kept inside the folder (Dropbox space is short): deleted files,
  merged conflicted copies and .xls originals go to an archive folder on this Mac.

File ids are "<prefix><role>/<path in the role's folder>", the same on every Mac.
"""
from __future__ import annotations

import os
import re
import shutil
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from ..core import storage
from ..core.locations import LocationSet
from .gdrive.drive import RemoteFile

PERSONAL = "Personal Asset"
SHEET_SUFFIXES = {".xlsx", ".xlsm", ".xls", ".csv", ".tsv"}
# "Reagents (Kim's conflicted copy 2026-11-14).xlsx", "Reagents (김철수의 충돌된 사본 …).xlsx",
# Google Drive for desktop's "Reagents (1).xlsx" is NOT treated as one (it may be a real file)
CONFLICT_RE = re.compile(r"\((?:[^()]*?)(conflicted copy|충돌(?:된)? ?사본|충돌 사본)(?:[^()]*?)\)", re.I)
SETTLE_SECONDS = 2.0     # a file touched more recently than this may still be arriving
ROLE_LABEL = {"common": "", "personal": PERSONAL}


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text or "")


def is_conflicted_copy(name: str) -> bool:
    return bool(CONFLICT_RE.search(nfc(name)))


def original_name(name: str) -> str:
    """'Reagents (x's conflicted copy 2026-11-14).xlsx' -> 'Reagents.xlsx'."""
    return CONFLICT_RE.sub("", nfc(name)).replace(" .", ".").strip()


def lock_file(path: Path) -> Path:
    """Excel's owner file while a workbook is open: "~$" + the name (Excel trims long
    names: it keeps the last part, so both forms are checked)."""
    return path.with_name("~$" + path.name)


def excel_has_open(path: Path) -> bool:
    if lock_file(path).exists():
        return True
    if len(path.name) > 2:  # Excel for Mac sometimes drops the first two characters
        return path.with_name("~$" + path.name[2:]).exists()
    return False


def revision_of(path: Path) -> str:
    st = path.stat()
    return f"{st.st_mtime_ns}-{st.st_size}"


class LocalFolderRemote:
    def __init__(self, location_set: LocationSet, provider: str, folders: dict[str, Path],
                 archive_dir: Path, read_only: bool = False, settle: float = SETTLE_SECONDS):
        self.set = location_set
        self.provider = provider
        self.folders = {r: Path(p) for r, p in folders.items() if p}
        self.archive_dir = Path(archive_dir)
        self.read_only = read_only
        self.settle = settle
        self._seen: dict[str, str] = {}   # id -> revision last read (compare-and-swap base)
        self._conflicts: list[tuple[str, str]] = []

    # ---- ids ------------------------------------------------------------------------
    def _id(self, role: str, path: Path) -> str:
        rel = path.relative_to(self.folders[role]).as_posix()
        return storage.make_id(self.provider, f"{role}/{nfc(rel)}")

    def path_of(self, file_id: str) -> Path:
        role, _, rel = storage.local_id(file_id).partition("/")
        if role not in self.folders or not rel or ".." in Path(rel).parts:
            raise FileNotFoundError(file_id)
        p = self.folders[role] / rel
        if not p.exists():  # macOS keeps names decomposed (NFD) on some volumes
            for cand in p.parent.glob("*") if p.parent.exists() else []:
                if nfc(cand.name) == nfc(p.name):
                    return cand
        return p

    def _rf(self, role: str, path: Path, label: str) -> RemoteFile:
        st = path.stat()
        return RemoteFile(self._id(role, path), nfc(path.name), "", f"{st.st_mtime_ns}-{st.st_size}",
                          datetime.fromtimestamp(st.st_mtime).isoformat(), st.st_size, folder=label)

    # ---- listing --------------------------------------------------------------------
    @staticmethod
    def _skip(p: Path) -> bool:
        n = p.name
        return n.startswith((".", "~$", "_")) or n.endswith((".tmp", ".partial"))

    def _sheets_in(self, d: Path) -> list[Path]:
        try:
            entries = sorted(d.iterdir(), key=lambda p: nfc(p.name))
        except OSError:
            return []
        return [p for p in entries if p.is_file() and not self._skip(p) and p.suffix.lower() in SHEET_SUFFIXES]

    def list_files(self) -> list[RemoteFile]:
        out: list[RemoteFile] = []
        self._conflicts = []
        roots = {r: d for r, d in self.folders.items()
                 if r in storage.MOVABLE_ROLES and self.set.provider(r) == self.provider}
        other_roots = {d.resolve() for d in roots.values()}
        for role, root in roots.items():
            if not root.is_dir():
                raise storage.StorageUnavailable(
                    f"{storage.label(self.provider)} 폴더를 찾을 수 없습니다: {root}")
            base = ROLE_LABEL[role]
            dirs = [(root, base)]
            for sub in sorted(root.iterdir(), key=lambda p: nfc(p.name)):
                if sub.is_dir() and not self._skip(sub) and sub.resolve() not in other_roots:
                    dirs.append((sub, f"{base}/{nfc(sub.name)}" if base else nfc(sub.name)))
            for d, label in dirs:
                files = self._sheets_in(d)
                names = {nfc(p.name): p for p in files}
                for p in files:
                    if is_conflicted_copy(p.name):
                        orig = names.get(original_name(p.name))
                        self._conflicts.append((self._id(role, p), self._id(role, orig) if orig else ""))
                        continue
                    out.append(self._rf(role, p, label))
        return out

    def conflict_copies(self) -> list[tuple[str, str]]:
        """(copy id, original id or "") for the sync client's conflicted copies seen by
        the last list_files()."""
        return list(self._conflicts)

    # ---- reading --------------------------------------------------------------------
    def revision(self, file_id: str) -> str:
        return revision_of(self.path_of(file_id))

    def _settled(self, p: Path) -> bool:
        return time.time() - p.stat().st_mtime >= self.settle

    def download(self, file_id: str, dest: Path) -> None:
        """Copy the file out, making sure it was not changing while being copied."""
        p = self.path_of(file_id)
        for attempt in range(4):
            before = revision_of(p)
            if not self._settled(p) and attempt < 3:
                time.sleep(min(self.settle, 1.0))
                continue
            shutil.copyfile(p, dest)
            if revision_of(p) == before:
                self._seen[file_id] = before
                return
        self._seen[file_id] = revision_of(p)  # kept changing: use the last copy

    # ---- writing --------------------------------------------------------------------
    def _check_writable(self, p: Path) -> None:
        if self.read_only:
            raise storage.ReadOnlyStorage(f"{storage.label(self.provider)}는 읽기 전용으로 연결되어 있습니다.")
        if excel_has_open(p):
            raise storage.FileBusy(f"{nfc(p.name)}: Excel에서 열려 있어 닫힌 뒤 저장합니다.")
        if p.exists() and not self._settled(p):
            raise storage.FileBusy(f"{nfc(p.name)}: 동기화 중이라 잠시 뒤 저장합니다.")

    def _swap_in(self, src: Path, p: Path) -> None:
        tmp = p.with_name(f".~am-{os.getpid()}-{p.name}")
        shutil.copyfile(src, tmp)
        try:
            os.replace(tmp, p)
        finally:
            tmp.unlink(missing_ok=True)

    def update(self, file_id: str, path: Path) -> RemoteFile:
        p = self.path_of(file_id)
        self._check_writable(p)
        base = self._seen.get(file_id)
        if base is not None and revision_of(p) != base:
            raise storage.RemoteChanged(f"{nfc(p.name)} changed since it was read")
        self._swap_in(path, p)
        role = storage.local_id(file_id).partition("/")[0]
        rf = self._rf(role, p, "")
        self._seen[file_id] = rf.version
        return rf

    def _dest_dir(self, folder: str) -> tuple[str, Path]:
        if folder == PERSONAL or folder.startswith(PERSONAL + "/"):
            role = "personal" if "personal" in self.folders else "common"
            rest = folder[len(PERSONAL):].strip("/")
        else:
            role, rest = "common", folder
        d = self.folders[role] / rest if rest else self.folders[role]
        return role, d

    def upload_new(self, name: str, path: Path, folder: str = "") -> RemoteFile:
        if self.read_only:
            raise storage.ReadOnlyStorage(f"{storage.label(self.provider)}는 읽기 전용으로 연결되어 있습니다.")
        role, d = self._dest_dir(folder)
        d.mkdir(parents=True, exist_ok=True)
        dest = d / name
        n = 2
        while dest.exists():  # never overwrite somebody's file with a new one
            dest = d / f"{Path(name).stem} {n}{Path(name).suffix}"
            n += 1
        self._swap_in(path, dest)
        rf = self._rf(role, dest, folder)
        self._seen[rf.id] = rf.version
        return rf

    def rename(self, file_id: str, name: str) -> None:
        p = self.path_of(file_id)
        self._check_writable(p)
        dest = p.with_name(name)
        if dest.exists():
            raise FileExistsError(name)
        p.rename(dest)

    def _archive(self, p: Path, why: str) -> Path:
        """Move a file out of the shared folder into this Mac's archive (keeps the
        shared folder small; nothing is deleted for good)."""
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        d = self.archive_dir / self.provider / why
        d.mkdir(parents=True, exist_ok=True)
        dest = d / f"{stamp} {nfc(p.name)}"
        shutil.copy2(p, dest)
        p.unlink()
        return dest

    def trash(self, file_id: str) -> None:
        p = self.path_of(file_id)
        self._check_writable(p)
        self._archive(p, "삭제됨")

    def archive_copy(self, file_id: str) -> Path:
        """A merged conflicted copy leaves the shared folder."""
        if self.read_only:
            raise storage.ReadOnlyStorage(f"{storage.label(self.provider)}는 읽기 전용으로 연결되어 있습니다.")
        return self._archive(self.path_of(file_id), "충돌 사본")

    def move_to_subfolder(self, file_id: str, name: str) -> None:
        # used for "_원본 xls": kept on this Mac instead of in the shared folder
        p = self.path_of(file_id)
        self._check_writable(p)
        self._archive(p, name.strip("_ ") or "보관")

    def is_native(self, file_id: str) -> bool:
        return False


# ---- building the remotes for a location set -------------------------------------------------
def archive_root() -> Path:
    from ..core import settings
    return settings.user_data_dir() / "storage-archive"


def find_dropbox_root() -> Path | None:
    """The Dropbox folder on this Mac (only looked up once Dropbox is allowed)."""
    import json
    override = storage.dropbox_root_override()
    if override and Path(override).is_dir():
        return Path(override)
    info = Path.home() / ".dropbox" / "info.json"
    try:
        data = json.loads(info.read_text(encoding="utf-8"))
        for kind in ("business", "personal"):
            p = data.get(kind, {}).get("path")
            if p and Path(p).is_dir():
                return Path(p)
    except (OSError, ValueError):
        pass
    cloud = Path.home() / "Library" / "CloudStorage"
    if cloud.is_dir():
        for d in sorted(cloud.glob("Dropbox*")):
            if d.is_dir():
                return d
    return None


def dropbox_factory(location_set: LocationSet) -> LocalFolderRemote:
    # hard gate: the lab's real data is in Dropbox; nothing touches it before it is allowed
    if not storage.dropbox_enabled():
        raise storage.StorageUnavailable("Dropbox 연결은 아직 허가되지 않았습니다. (설정에서 켜기 전까지 잠겨 있습니다)")
    root = find_dropbox_root()
    if root is None:
        raise storage.StorageUnavailable("이 Mac에서 Dropbox 폴더를 찾지 못했습니다.")
    folders = {r: root / location_set.get(r) for r in storage.MOVABLE_ROLES
               if location_set.get(r) and location_set.provider(r) == storage.DROPBOX}
    read_only = bool(storage._mac_settings().get("dropbox_read_only", True))
    return LocalFolderRemote(location_set, storage.DROPBOX, folders, archive_root(), read_only=read_only)


def local_factory(location_set: LocationSet) -> LocalFolderRemote:
    folders = {}
    for r in storage.MOVABLE_ROLES:
        if location_set.get(r) and location_set.provider(r) == storage.LOCAL:
            p = storage.local_path(location_set.id, r)
            if not p:
                raise storage.StorageUnavailable(
                    "이 Mac에서 쓸 재고 폴더가 아직 정해지지 않았습니다. 위치 설정에서 폴더를 골라 주세요.")
            folders[r] = Path(p)
    return LocalFolderRemote(location_set, storage.LOCAL, folders, archive_root())


def register_all() -> None:  # (routing registers these itself)
    from . import routing
    routing.register(storage.DROPBOX, dropbox_factory)
    routing.register(storage.LOCAL, local_factory)
