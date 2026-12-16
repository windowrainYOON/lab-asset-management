"""파일 열 맞추기 (2026-12-10): guesses, Q1 include rule, Q2 위치 warning, Q3 head only, save."""
import os

import pytest

from app.core import column_map as CM
from app.core import people, settings
from app.core import personal_assets as PA
from app.core.project import Project

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    p = Project.create(tmp_path / "t.labproj", "t")
    reag = p.add_category("common", "Reagents")
    fp = p.add_category("common", "FP database")
    mouse = p.add_category("common", "Mouse 관리")
    a = p.add_category("personal", "김누리 개인 품목")
    b = p.add_category("personal", "박서준 개인 품목")
    rn = p.add_field(reag.id, "Name", role="name")
    p.add_field(reag.id, "Box")
    rl = p.add_field(reag.id, "Stock Location", role="location")
    p.add_field(reag.id, "Vials", "number", "quantity")
    fn = p.add_field(fp.id, "Name", role="name")
    fl = p.add_field(fp.id, "Location (Lab stock No.)", role="location")
    p.add_field(mouse.id, "Cage")
    for c in (a, b):
        p.add_field(c.id, "Name", role="name")
        p.add_field(c.id, "위치")
    p.add_item(reag.id, {rn.id: "Q5", rl.id: "-20℃"})
    for i in range(3):
        p.add_item(fp.id, {fn.id: f"mScarlet-{i}", fl.id: f"No.{750 + i}"})
    yield p, reag, fp, mouse, a, b
    p.close()


def test_guess_and_q1(lab):
    p, reag, fp, mouse, a, b = lab
    g = CM.guessed(p, reag.id)
    assert g["name"].name == "Name" and g["location"].name == "Stock Location" and g["quantity"].name == "Vials"
    assert CM.default_include(p, reag.id)
    assert not CM.default_include(p, fp.id)      # only 이름 (the stock-number column is no place)
    assert not CM.default_include(p, mouse.id)
    assert CM.status(p, reag) == "check" and CM.status(p, mouse) == "off"
    assert CM.samples(p, reag.id, g["location"]) == ["-20℃"]
    assert CM.signature(p, a.id) == CM.signature(p, b.id)


def test_save_sets_roles_and_wins(lab):
    p, reag, fp, mouse, a, b = lab
    CM.save(p, fp, True, {"name": "Name", "location": "Location (Lab stock No.)"})
    loc = PA.location_field(p, fp.id)
    assert loc is not None and loc.name == "Location (Lab stock No.)"  # the person's choice wins
    assert CM.status(p, fp) == "check"                                    # Q2: warned, not blocked
    assert "FP database" in [c.name for c in PA.categories(p, "common")]
    CM.save(p, reag, True, {"name": "Name", "location": "Box", "quantity": ""})
    assert p.field_by_role(reag.id, "location").name == "Box"
    assert p.field_by_role(reag.id, "quantity") is None
    assert CM.status(p, reag) == "ok"
    CM.save(p, a, False, {"name": "Name"})
    assert [c.name for c in PA.categories(p, "personal")] == ["박서준 개인 품목"]
    assert CM.unmatched(p, p.categories("common")) == [mouse]


def test_only_head_edits(lab):
    p = lab[0]
    p.set_members([{"name": "랩장", "email": "h@x", "manager": True}, {"name": "학생", "email": "s@x"}]) \
        if hasattr(p, "set_members") else None
    # 2026-12-10 (persona paths P13): a shared Mac no longer counts as the head once a manager is set
    has_head = any(m.get("manager") for m in p.members())
    assert CM.can_edit(p, people.SHARED_USER) == (not has_head)
    if hasattr(p, "set_members"):
        assert not CM.can_edit(p, "학생") and CM.can_edit(p, "랩장")


def test_dialog(lab):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app.ui.colmap_ui import ColumnMapDialog
    p, reag, fp, mouse, a, b = lab
    dlg = ColumnMapDialog(p)
    titles = [e.title for e in dlg.items]
    assert titles == ["Reagents", "FP database", "Mouse 관리", "개인 품목 파일 2개"]
    assert dlg.cur is not None and dlg.cur.title == "Reagents"   # the first file to check
    dlg.list.setCurrentRow(1)
    assert not dlg.include.isChecked()  # Q1: only 이름 found, so out until someone turns it on
    dlg.include.setChecked(True)
    box = dlg.pops["location"]
    box.setCurrentIndex(box.findData("Location (Lab stock No.)"))
    dlg._role_changed("location")
    assert dlg.warn.text()  # Q2 warning shown
    dlg.finish()
    assert all(CM.entry(p, c)["confirmed"] for c in (reag, fp, mouse, a, b))
    assert CM.entry(p, mouse)["include"] is False
