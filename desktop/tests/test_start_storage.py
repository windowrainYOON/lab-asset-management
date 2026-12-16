"""데이터 파일 window: connects the inventory folder itself; launch opens the last set."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QFileDialog  # noqa: E402


_APP = None


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSET_MANAGER_HOME", str(tmp_path / "state"))
    global _APP
    _APP = QApplication.instance() or QApplication([])
    return tmp_path


def test_start_window_connects_a_mac_folder(home, monkeypatch):
    from app.core import locations, storage
    from app.core.locations import LocationSet
    from app.ui import locations_ui

    s = LocationSet.legacy_folder("root123", "Lab")
    locations.remember_set(s)
    stock = home / "Common Asset"
    stock.mkdir()
    monkeypatch.setattr(locations_ui, "choose_storage", lambda parent: storage.LOCAL)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(stock)))

    dlg = locations_ui.DataFilesDialog()
    assert dlg.table.isEnabled()
    dlg._change_role("common")

    saved = next(x for x in locations.saved_sets() if x.id == s.id)
    assert saved.provider("common") == storage.LOCAL
    assert storage.local_path(s.id, "common") == str(stock)
    assert "이 Mac 폴더" in dlg.table.item(list(locations.ROLES).index("common"), 2).text()
    dlg.deleteLater()


def test_dropbox_folder_is_refused_as_a_mac_folder(home, monkeypatch):
    from app.core import storage
    from app.core.locations import LocationSet
    from app.ui import locations_ui

    s = LocationSet.legacy_folder("root123", "Lab")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: str(home / "Dropbox" / "Lab")))
    monkeypatch.setattr(locations_ui.QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    assert not locations_ui.pick_outside_drive(None, s, "common", storage.LOCAL)
    assert s.provider("common") == storage.GDRIVE


def test_change_keeps_the_last_opened_set(home, monkeypatch):
    from app.core import locations, storage
    from app.core.locations import LocationSet
    from app.ui import locations_ui

    a = LocationSet.legacy_folder("rootA", "A")
    b = LocationSet.legacy_folder("rootB", "B")
    locations.remember_set(b)
    locations.remember_set(a)          # A was opened last
    stock = home / "Stock"
    stock.mkdir()
    monkeypatch.setattr(locations_ui, "choose_storage", lambda parent: storage.LOCAL)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(stock)))
    dlg = locations_ui.DataFilesDialog(current_id=a.id)
    dlg._fill(select=b.id)
    assert dlg.open_btn.text() == "이 세트로 열기"
    dlg._change_role("common")
    assert locations.last_set().id == a.id                     # editing B does not reopen it
    assert next(x for x in locations.saved_sets() if x.id == b.id).provider("common") == storage.LOCAL
    dlg._fill(select=a.id)
    assert dlg.badge.isVisibleTo(dlg) and not dlg.open_btn.isEnabled()  # open set, nothing changed
    dlg.deleteLater()


def test_launch_opens_the_last_set_without_asking(home, monkeypatch):
    from app import main as app_main
    from app.core import locations
    from app.core.locations import LocationSet
    from app.integrations.gdrive import drive
    from app.ui import locations_ui

    s = LocationSet.legacy_folder("root123", "Lab")
    locations.remember_set(s)
    monkeypatch.setattr(drive, "load_credentials", lambda: object())
    assert app_main._launch_set().id == s.id
    locations_ui.set_ask_at_launch(True)
    assert app_main._launch_set() is None                       # 켤 때 이 창 먼저 보여주기
    locations_ui.set_ask_at_launch(False)
    monkeypatch.setattr(drive, "load_credentials", lambda: None)
    assert app_main._launch_set() is None                       # signed out: the window asks
