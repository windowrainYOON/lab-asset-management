"""통합검색창 정리 (2026-12-08): the sidebar field's own ✕, and oligo / plasmid results in
their own section at the bottom of 검색 (inventory categories + Sequence Map maps)."""
import os

import pytest

from app.core import settings
from app.core.project import Project


@pytest.fixture
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def proj(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    monkeypatch.setattr(settings, "remember_project", lambda *_: None)
    p = Project.create(tmp_path / "t.labproj", "t")
    for name in ("Reagents", "Oligos", "Plasmid"):
        cat = p.add_category("common", name)
        p.add_field(cat.id, "Name", "text", "name")
        f = p.field_by_role(cat.id, "name")
        p.set_value(p.add_item(cat.id, {}), f.id, f"GFP {name.lower()} thing")
    yield p
    p.close()


def _summary(name, group="Common Plasmid", length=5400, circular=True):
    from app.core.sequence.summary import PlasmidSummary
    return PlasmidSummary(key=f"k-{name}", name=name, group=group, length=length, circular=circular,
                          features=7, cutting={"BamHI": 1, "EcoRI": 2}, oligos=["GFP-F"])


def test_is_seq_category():
    from app.ui.search_view import is_seq_category
    for name in ("Oligos", "oligo stock", "올리고", "Primer box", "프라이머", "Plasmid", "플라스미드 DNA"):
        assert is_seq_category(name), name
    for name in ("Reagents", "Antibody", "", None):
        assert not is_seq_category(name)


def test_clear_button(app, proj):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from app.ui.main_window import MainWindow, SEARCH_CLEAR, SEARCH_CLEAR_INSET
    w = MainWindow(proj)
    w.show()
    app.processEvents()
    edit, btn = w.search_edit, w._search_clear
    assert not edit.isClearButtonEnabled()
    assert btn.parent() is edit and btn.objectName() == "searchClear"
    assert btn.isHidden()                       # empty: no ✕
    edit.setText("GFP")
    w.run_search()
    assert btn.isVisible()
    assert w.stack.currentWidget() is w.search_page
    # inside the field, 7 from its end
    assert btn.geometry().right() + 1 == edit.width() - SEARCH_CLEAR_INSET
    assert btn.width() == SEARCH_CLEAR and edit.textMargins().right() == SEARCH_CLEAR + SEARCH_CLEAR_INSET + 6
    QTest.mouseClick(btn, Qt.LeftButton, Qt.NoModifier, QPoint(SEARCH_CLEAR // 2, SEARCH_CLEAR // 2))
    assert edit.text() == "" and btn.isHidden()
    assert w.stack.currentWidget() is not w.search_page   # back to the screen before
    w.close()


def _top_texts(tree):
    return [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]


def test_seq_section_is_last(app, proj):
    from app.core.services.record_search import RecordHit
    from app.ui.search_view import SEQ_SECTION, SearchPage
    page = SearchPage(proj)
    page.sources = lambda: {}
    page.plasmids = lambda: [("seq:common", "Common", _summary("pGFP-N1")),
                             ("seq:personal", "Personal", _summary("pRFP", "Personal Plasmid"))]
    notice = RecordHit("notice", "GFP 공지", "today", [("제목", "GFP 공지")], 1)
    import app.ui.search_view as sv
    orig = sv.search_records
    sv.search_records = lambda sources, text: [notice]
    try:
        total = page.run("GFP")
    finally:
        sv.search_records = orig
    tree = page.tree
    tops = _top_texts(tree)
    # inventory (non-seq) → records → spacer → section
    assert tops[0].startswith("공용") or "Reagents" in tops[0]
    assert "Reagents" in tops[0] and tops[1].startswith("공지")
    assert tops[-1].startswith(SEQ_SECTION) and tops[-2] == ""
    section = tree.topLevelItem(tree.topLevelItemCount() - 1)
    from PySide6.QtCore import Qt
    assert not section.flags() & Qt.ItemIsSelectable
    kids = [section.child(i).text(0) for i in range(section.childCount())]
    assert any("Oligos" in k for k in kids) and any("Plasmid" in k and "서열 지도" not in k for k in kids)
    assert any(k.startswith("Common Plasmid (서열 지도)") for k in kids)
    assert section.isExpanded()
    # pRFP does not match GFP; pGFP-N1 does
    assert total == 1 + 2 + 1 + 1
    assert f"({2 + 1})" in tops[-1]
    # plasmid row: content and read-only inspector
    grp = next(section.child(i) for i in range(section.childCount())
               if section.child(i).text(0).startswith("Common Plasmid (서열 지도)"))
    row = grp.child(0)
    assert row.text(0) == "pGFP-N1" and row.text(2) == "5,400 bp · 원형 · 단일 절단 1"
    page._selected(row)
    hit = page.inspector.hit
    assert hit.kind == "plasmid" and hit.tab == "seq:common" and hit.ref == "k-pGFP-N1"
    assert dict(hit.fields)["단일 절단 효소"] == "BamHI" and dict(hit.fields)["결합 올리고"] == "GFP-F"
    assert page.inspector.open_btn.text() == "플라스미드 탭에서 열기"


def test_seq_segment_counts(app, proj):
    from app.ui.search_view import SearchPage
    page = SearchPage(proj)
    page.sources = lambda: {}
    page.plasmids = lambda: [("seq:common", "Common", _summary("pGFP-N1"))]
    page.run("GFP")
    labels = dict(page._kinds(page.hits, page.records, page.plasmid_hits))
    assert labels["stock"] == "재고 1"
    assert labels["seq"] == "올리고·플라스미드 3"
    assert labels[""] == "전체 4"
    page._kind_changed("seq")
    tops = _top_texts(page.tree)
    assert len(tops) == 1 and tops[0].startswith("올리고 · 플라스미드")
    page._kind_changed("stock")
    tops = _top_texts(page.tree)
    assert len(tops) == 1 and "Reagents" in tops[0]
    # one category chosen: no split, and no plasmid maps
    cid = proj.categories("common")[1].id
    page.scope.setCurrentIndex(page.scope.findData(cid))
    tops = _top_texts(page.tree)
    assert len(tops) == 1 and "Oligos" in tops[0]
    assert "seq" not in dict(page._kinds(page.hits, [], [], split=False))


def test_plasmid_filters_and_open(app, proj, monkeypatch):
    from app.ui.search_view import search_plasmids
    entries = [("seq:common", "Common", _summary("pcDNA3.1 Flag"))]
    assert [h.title for h in search_plasmids(entries, "flag PCDNA")] == ["pcDNA3.1 Flag"]
    assert search_plasmids(entries, "state:소진 flag") == []
    assert search_plasmids(entries, "myc") == []
    from app.ui.main_window import MainWindow
    w = MainWindow(proj)
    opened = []
    monkeypatch.setattr(w, "show_sequences", lambda key: opened.append(("tab", key)))
    monkeypatch.setattr(w.sequence_pages["seq:common"], "open_plasmid", lambda key: opened.append(("map", key)))
    w.open_record_hit(search_plasmids(entries, "flag")[0])
    assert opened == [("tab", "seq:common"), ("map", "k-pcDNA3.1 Flag")]
    w.close()
