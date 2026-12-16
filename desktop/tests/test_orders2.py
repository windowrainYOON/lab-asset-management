"""주문 이력 · 새 주문 자동 채우기 · 담당자 알림 · 랩 주문서 (.docx)."""
import io
import re
import zipfile
from datetime import date

from openpyxl import Workbook

from app.core import order_form, order_history
from app.core.order_requests import OrderRequest, OrderRequestBoard, VIA_DASH, VIA_MAIL
from app.core.orders import read_orders

HEAD = ["날짜", "제품명", "용량", "단위", "회사", "# cat", "수량", "구분", "주문자", "업체명", "주문일자", "단가", "가격이벤트"]


def _ledger(path, sheet, rows):
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(HEAD)
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


def _index(tmp_path):
    common = _ledger(tmp_path / "공용주문 (Common order).xlsx", "공용", [
        ["2026-11-28", "Fetal Bovine Serum, qualified", "500", "ml", "Gibco", "26140079", "2", "ea", "이라온", "", "", "590,000", "x"],
        ["2026-09-30", "Fetal Bovine Serum, qualified", "500", "ml", "Gibco", "26140079", "2", "ea", "박서준", "", "", "575,000", ""],
        ["2026-03-04", "Fetal Bovine Serum, heat-inactivated", "", "", "Gibco", "10082147", "1", "ea", "이라온", "", "", "", ""],
        ["2026-10-02", "DPBS", "", "", "Gibco", "14190144", "6", "ea", "이라온", "", "", "12,000", ""],
    ])
    personal = _ledger(tmp_path / "개인주문 (Personal order).xlsx", "Th-17", [
        ["2026-06-12", "Anti-β-Actin antibody (AC-15)", "", "", "Sigma-Aldrich", "A5441", "1", "ea", "김다온", "", "", "415,000", ""],
        ["2025-11-12", "Fetal Bovine Serum (Korea origin)", "", "", "Welgene", "S001-01", "1", "ea", "이라온", "", "", "", ""],
    ])
    return read_orders([common, personal])


def test_old_rows_read_as_common_and_new_default_personal(tmp_path):
    b = OrderRequestBoard(None, tmp_path)
    b.load()
    old = {"ID": "a1", "요청일": "2026-11-01 10:00", "요청자": "김다온", "품목": "DMEM", "담당자": "박서준",
           "상태": "요청", "담당자 메일": "2026-11-01 10:01"}
    b.upsert("주문 요청", old)
    got = b.get("a1")
    assert got.kind == "공용" and got.via == VIA_MAIL and got.notice == "대시보드 · 메일"
    assert OrderRequest().kind == "개인" and OrderRequest().via == VIA_DASH
    new = OrderRequest(requester="김다온", item="Lipofectamine 3000")
    b.save(new)
    again = OrderRequestBoard(None, tmp_path)
    again.load()
    r = again.get(new.id)
    assert r.kind == "개인" and r.needs_form and r.notice == "주문서 대기"
    again.mark_form([r.id])
    assert again.get(r.id).form and again.get(r.id).notice.startswith("주문서 내보냄")


def test_new_for_owner_until_seen(tmp_path):
    b = OrderRequestBoard(None, tmp_path)
    b.load()
    r = OrderRequest(requester="김다온", item="DMEM", owner="박서준", owner_email="p@x.org")
    b.save(r)
    assert [o.id for o in b.new_for("박서준")] == [r.id]
    assert b.get(r.id).notice == "대시보드"
    b.mark_seen(r.id)
    assert b.new_for("박서준") == [] and b.for_owner("박서준")[0].seen


def test_history_split_by_kind_with_app_rows(tmp_path):
    idx = _index(tmp_path)
    b = OrderRequestBoard(None, tmp_path)
    b.load()
    done = OrderRequest(requester="김다온", item="Opti-MEM", catalog="31985070", kind="개인", owner="", qty="2")
    b.save(done)
    b.set_state(done.id, "입고됨")
    common = order_history.history(idx, b, "공용")
    personal = order_history.history(idx, b, "개인")
    assert [h.date for h in common] == sorted((h.date for h in common), reverse=True)
    assert {h.source for h in personal} == {"장부", "앱"}
    assert common[0].price == "590,000"  # 단가, not the 가격이벤트 column
    assert any(h.sheet == "Th-17" for h in personal)
    fbs = next(h for h in common if h.catalog == "26140079")
    assert len(order_history.same_item(common, fbs)) == 2


def test_suggestions_latest_per_item_and_fill(tmp_path):
    idx = _index(tmp_path)
    s = order_history.suggestions("fetal bo", idx)
    names = [x.name for x in s]
    assert names[0].startswith("Fetal Bovine Serum") and len(names) == 3  # one per item
    q = next(x for x in s if x.catalog == "26140079")
    assert (q.last_date, q.qty, q.price, q.count, q.company) == ("2026-11-28", "2", "590,000", 2, "Gibco")
    assert order_history.suggestions("f", idx) == []
    assert [x.catalog for x in order_history.suggestions("2614", idx)] == ["26140079"]


def test_last_order_date(tmp_path):
    idx = _index(tmp_path)
    assert order_history.last_order_date("A5441", "", idx) == "2026-06-12"
    assert order_history.last_order_date("", "DPBS", idx) == ""  # no Cat# given: by name; DPBS has one
    assert order_history.last_order_date("26140079", "", idx, before="2026-11-28") == "2026-09-30"
    assert order_history.last_order_date("NOPE", "", idx) == ""


def _doc_text(data: bytes) -> str:
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8")
    return xml


def test_order_form_fills_the_lab_template():
    lines = [order_form.FormLine("Anti-β-Actin <AC-15>", "Sigma-Aldrich", "A5441", "1 ea", "2026-06-12", "WB & loading")]
    lines += [order_form.FormLine(f"item {i}", "co", f"C{i}", "2 ea") for i in range(5)]
    data = order_form.fill(lines, "김다온", date(2026, 12, 3))
    xml = _doc_text(data)
    assert xml.startswith('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>')
    assert "김다온" in xml and "홍길동" not in xml and "Sample item" not in xml  # the sample row is gone
    assert "Anti-β-Actin &lt;AC-15&gt;" in xml and "WB &amp; loading" in xml
    assert "2026. 06. 12" in xml and "2026. 12. 03" in xml and "2026. 01. 01" not in xml
    assert "item 4" in xml  # rows added past the form's four
    assert len(re.findall(r"<w:tr[ >]", xml)) == 3 + 6
    ids = re.findall(r'w14:paraId="([0-9A-F]+)"', xml)
    assert len(ids) == len(set(ids))
    with zipfile.ZipFile(io.BytesIO(data)) as z:  # every other part copied unchanged
        assert "word/styles.xml" in z.namelist()


def test_form_lines_from_requests(tmp_path):
    idx = _index(tmp_path)
    r = OrderRequest(requester="김다온", item="Anti-β-Actin antibody (AC-15)", catalog="A5441", qty="1", note="WB")
    ln = order_form.lines_for([r], idx)[0]
    assert (ln.amount, ln.last_order, ln.relevance) == ("1 ea", "2026-06-12", "WB")
    assert order_form.file_name("김다온", date(2026, 12, 3)) == "랩 주문서-김다온-20261203.docx"


def test_orders_page_modes(tmp_path, qtbot=None):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])  # noqa: F841
    from app.ui.orders_view import OrdersPage
    idx = _index(tmp_path)
    b = OrderRequestBoard(None, tmp_path)
    b.load()
    b.save(OrderRequest(requester="김다온", item="DMEM", owner="박서준"))
    b.save(OrderRequest(requester="김다온", item="Lipofectamine 3000"))
    page = OrdersPage()
    page.set_board(b, None, idx)
    assert page.table.rowCount() == 2
    hh = page.table.horizontalHeader()
    assert hh.sectionSize(0) >= hh.sectionSizeHint(0)   # 단계 header is not cut
    page.set_mode("common")
    page.f_period.setCurrentIndex(page.f_period.findData("all"))
    assert page.table.rowCount() == 4 and page.table.horizontalHeaderItem(1).text() == "제품명"
    page._clicked(0, 0)
    assert page.inspectors.currentWidget() is page.history_inspector
    page.set_mode("personal")
    page.f_orderer.setCurrentIndex(0)
    page.f_period.setCurrentIndex(page.f_period.findData("all"))
    assert page.table.rowCount() == 2
    page.set_mode("requests")
    page.new_order()
    ins = page.inspector
    assert ins._kind == "개인" and not ins.form_btn.isHidden()  # no 담당자 yet: 주문서 button
    ins.item.setText("fetal bo")
    ins._suggest("fetal bo")
    assert ins.found.count() >= 4  # heading + 3 past orders
    ins._pick(ins.found.item(1))
    assert ins.catalog.text() == "26140079" and ins.qty.text() == "2" and ins.price.text() == "590,000"
    assert "자동으로 채움" in ins.auto_note.text()
    ins.catalog.setText("X1")
    ins._auto_note()
    assert "Cat#" not in ins.auto_note.text()


def test_form_kinds_split_and_names(tmp_path):
    a = order_form.FormLine("XhoI", kind="공용")
    b = order_form.FormLine("DMEM", kind="개인")
    c = order_form.FormLine("PBS", kind="")  # no kind reads as 개인
    got = order_form.by_kind([a, b, c])
    assert list(got) == ["개인", "공용"] and got["개인"] == [b, c] and got["공용"] == [a]
    assert order_form.by_kind([a]) == {"공용": [a]}
    assert order_form.file_name("윤가온", date(2026, 12, 8), "공용") == "랩 주문서-공용-윤가온-20261208.docx"
    p = tmp_path / "x.docx"
    assert order_form.free_path(p) == p
    p.write_bytes(b"1")
    assert order_form.free_path(p).name == "x (2).docx"


def test_cart_export_records_ordered(tmp_path):
    from app.core.order_requests import from_form_lines
    from app.core.services.mail_reports import ItemLine
    ln = ItemLine(1, "restriction enzyme", "", "XhoI", "NEB", "R0146S", "1", "2024-08-21", "", "ok",
                  request_qty="2", kind="공용")
    fl = order_form.cart_lines([ln], "cloning")[0]
    assert (fl.amount, fl.last_order, fl.relevance, fl.kind) == ("2 ea", "2024-08-21", "cloning", "공용")
    fl.kind = "개인"  # changed in the export window
    req = from_form_lines([ln], [fl], "윤가온", "", "cloning")[0]
    assert req.state == "주문함" and req.ordered and req.form and req.kind == "개인" and not req.notify
    assert not req.is_new and req.qty == "2"


def test_mark_form_moves_request_to_ordered(tmp_path):
    b = OrderRequestBoard(None, tmp_path)
    b.load()
    r1, r2 = OrderRequest(requester="김다온", item="A"), OrderRequest(requester="김다온", item="B", state="입고됨")
    b.save(r1)
    b.save(r2)
    b.mark_form([r1.id, r2.id], {r1.id: "공용"})
    g1, g2 = b.get(r1.id), b.get(r2.id)
    assert g1.state == "주문함" and g1.ordered and g1.kind == "공용" and g1.form
    assert g2.state == "입고됨" and g2.form  # only an open 요청 moves


def test_form_dialog_saves_personal_and_common(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QFileDialog
    app = QApplication.instance() or QApplication([])  # noqa: F841
    from app.ui import orders_view
    from app.ui.orders_view import FormDialog
    monkeypatch.setattr(orders_view.settings, "load_settings", lambda: {})
    lines = [order_form.FormLine("XhoI", "NEB", "R0146S", "1 ea", kind="공용"),
             order_form.FormLine("DMEM", "Gibco", "11965092", "2 ea", kind="공용")]
    dlg = FormDialog(None, lines=lines, requester="윤가온")
    assert dlg.file_labels["개인"][1].text().startswith("0줄")
    dlg.table.selectRow(1)
    dlg._set_selected("개인")
    assert dlg.kinds == ["공용", "개인"] and dlg.file_labels["개인"][1].text() == "1줄"
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path))
    dlg._save()
    names = sorted(p.name for p in dlg.saved_paths)
    assert len(names) == 2 and names[0].startswith("랩 주문서-개인-윤가온") and names[1].startswith("랩 주문서-공용-윤가온")
    with zipfile.ZipFile(dlg.saved_paths[0]) as z:
        assert "DMEM" in z.read("word/document.xml").decode() or "XhoI" in z.read("word/document.xml").decode()
