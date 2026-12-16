"""랩 주문서 (.docx) for orders with no person in charge.

The form is the lab's own Word file (order_form_template, or a file chosen in 설정 → 주문).
A copy is made and only the cells are filled:

  주문자 성명 / 주문 일시   → requester / today
  Item rows (1, 2, 3, …)    → 품목 · 제조사 · Cat# · 수량 · Date of last order · 용도·메모
  ‘Approved by … Date …’    → Date = today; Approved by stays blank

More rows than the form has are added by copying its last row. No library beyond the
standard one: the XML is edited with xml.dom.minidom, which keeps Word's prefixes as they are.
"""
from __future__ import annotations

import base64
import re
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from xml.dom import minidom

W = "w:"


@dataclass
class FormLine:
    item: str
    company: str = ""
    catalog: str = ""
    amount: str = ""
    last_order: str = ""   # YYYY-MM-DD or ''
    relevance: str = ""
    kind: str = "개인"     # 개인 | 공용: which of the two forms the line goes on


KINDS = ("개인", "공용")


def by_kind(lines: list[FormLine]) -> dict[str, list[FormLine]]:
    """개인 lines and 공용 lines, each for its own form; a kind with no lines is left out."""
    out = {k: [ln for ln in lines if (ln.kind if ln.kind in KINDS else "개인") == k] for k in KINDS}
    return {k: v for k, v in out.items() if v}


def dotted(day: str | date) -> str:
    """2026-12-03 → '2026. 12. 03' (the form's own style)."""
    if isinstance(day, date):
        day = day.isoformat()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", day or "")
    return f"{m.group(1)}. {m.group(2)}. {m.group(3)}" if m else (day or "")


def template_bytes(path: str | Path | None = None) -> bytes:
    if path and Path(path).is_file():
        return Path(path).read_bytes()
    from .order_form_template import DATA
    return base64.b64decode("".join(DATA))


def _kids(node, name: str) -> list:
    return [n for n in node.childNodes if n.nodeName == name]


def _text(node) -> str:
    return "".join(t.firstChild.data for t in node.getElementsByTagName(W + "t") if t.firstChild)


def _set_cell(doc, tc, text: str) -> None:
    """Replace a cell's text, keeping its first paragraph's look."""
    paras = _kids(tc, W + "p")
    if not paras:
        paras = [tc.appendChild(doc.createElement(W + "p"))]
    p = paras[0]
    for extra in paras[1:]:
        tc.removeChild(extra)
    runs = _kids(p, W + "r")
    rpr = None
    for r in runs:
        got = _kids(r, W + "rPr")
        if got and rpr is None:
            rpr = got[0].cloneNode(True)
        p.removeChild(r)
    if rpr is None:  # an empty cell: use the paragraph mark's run look
        ppr = _kids(p, W + "pPr")
        mark = _kids(ppr[0], W + "rPr") if ppr else []
        rpr = mark[0].cloneNode(True) if mark else None
    for other in [n for n in p.childNodes if n.nodeName in (W + "hyperlink", W + "smartTag")]:
        p.removeChild(other)
    if not text:
        return
    r = doc.createElement(W + "r")
    if rpr is not None:
        r.appendChild(rpr)
    for i, part in enumerate(str(text).split("\n")):
        if i:
            r.appendChild(doc.createElement(W + "br"))
        t = doc.createElement(W + "t")
        t.setAttribute("xml:space", "preserve")
        t.appendChild(doc.createTextNode(part))
        r.appendChild(t)
    p.appendChild(r)


def _fill_document(xml: bytes, requester: str, day: date, lines: list[FormLine]) -> bytes:
    doc = minidom.parseString(xml)
    tbl = doc.getElementsByTagName(W + "tbl")[0]
    rows = _kids(tbl, W + "tr")
    head_i = next((i for i, tr in enumerate(rows) if "item" in _text(tr).lower()), 2)
    for tr in rows[:head_i]:  # 주문자 성명 / 주문 일시: the value is the last cell
        label = _text(_kids(tr, W + "tc")[0])
        value = requester if "성명" in label or "name" in label.lower() else dotted(day)
        _set_cell(doc, _kids(tr, W + "tc")[-1], value)
    item_rows = rows[head_i + 1:]
    while len(item_rows) < len(lines):
        new = item_rows[-1].cloneNode(True)
        for el in [new] + list(new.getElementsByTagName("*")):  # ids must stay unique
            for a in ("w14:paraId", "w14:textId"):
                if el.hasAttribute(a):
                    el.removeAttribute(a)
        tbl.appendChild(new)
        item_rows.append(new)
    for n, tr in enumerate(item_rows):
        cells = _kids(tr, W + "tc")
        ln = lines[n] if n < len(lines) else None
        _set_cell(doc, cells[0], str(n + 1))
        vals = ([ln.item, ln.company, ln.catalog, ln.amount, dotted(ln.last_order), ln.relevance]
                if ln else [""] * 6)
        for c, v in zip(cells[1:], vals):
            _set_cell(doc, c, v)
    # ‘Approved by ____ Date 2026. 11. 30’: the date runs after "Date" become today
    for p in doc.getElementsByTagName(W + "p"):
        if "approved" not in _text(p).lower():
            continue
        runs = [r for r in p.getElementsByTagName(W + "r")]
        idx = next((i for i, r in enumerate(runs) if _text(r).strip().lower() == "date"
                    or _text(r).strip().lower().endswith("date")), None)
        if idx is None:
            break
        digits = [r for r in runs[idx + 1:] if re.search(r"[\d.]", _text(r))]
        for k, r in enumerate(digits):
            for t in r.getElementsByTagName(W + "t"):
                if t.firstChild:
                    t.firstChild.data = ""
            if k == 0:
                ts = r.getElementsByTagName(W + "t")
                if ts and ts[0].firstChild is not None:
                    ts[0].firstChild.data = dotted(day)
                elif ts:
                    ts[0].appendChild(doc.createTextNode(dotted(day)))
        break
    out = doc.toxml(encoding="UTF-8")
    return re.sub(rb"^<\?xml[^>]*\?>", b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', out)


def fill(lines: list[FormLine], requester: str, day: date | None = None, template: str | Path | None = None) -> bytes:
    """The filled form as .docx bytes."""
    day = day or date.today()
    src = zipfile.ZipFile(__import__("io").BytesIO(template_bytes(template)))
    buf = __import__("io").BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "word/document.xml":
                data = _fill_document(data, requester, day, lines)
            dst.writestr(info, data)
    return buf.getvalue()


def save(path: str | Path, lines: list[FormLine], requester: str, day: date | None = None,
         template: str | Path | None = None) -> Path:
    path = Path(path)
    path.write_bytes(fill(lines, requester, day, template))
    return path


def file_name(requester: str, day: date | None = None, kind: str = "") -> str:
    """랩 주문서-김다온-20261203.docx, or 랩 주문서-개인-김다온-20261203.docx with a kind."""
    day = day or date.today()
    safe = re.sub(r'[\\/:*?"<>|]', "", requester or "주문자").strip() or "주문자"
    return f"랩 주문서-{kind + '-' if kind else ''}{safe}-{day:%Y%m%d}.docx"


def free_path(path: str | Path) -> Path:
    """path, or ‘name (2).docx’ … when a file of that name is already there."""
    path = Path(path)
    stem, n = path.stem, 2
    while path.exists():
        path = path.with_name(f"{stem} ({n}){path.suffix}")
        n += 1
    return path


def cart_lines(lines, note: str = "") -> list[FormLine]:
    """Cart lines (mail_reports.ItemLine) → form lines; Date of last order is the item's own."""
    from .orders import norm_date
    out = []
    for ln in lines:
        amount = (ln.request_qty or "1").strip()
        if re.fullmatch(r"\d+(\.\d+)?", amount):
            amount += " ea"
        out.append(FormLine(ln.name, ln.company, ln.catalog, amount, norm_date(ln.last_order or "") or "",
                            note, getattr(ln, "kind", "") or "개인"))
    return out


def lines_for(reqs, index=None, board=None) -> list[FormLine]:
    """Order requests → form lines; Date of last order from the order history."""
    from .order_history import last_order_date
    out = []
    for r in reqs:
        amount = (r.qty or "").strip()
        if re.fullmatch(r"\d+(\.\d+)?", amount):
            amount += " ea"
        out.append(FormLine(r.item, r.company, r.catalog, amount,
                            last_order_date(r.catalog, r.item, index, board, before=r.day), r.note,
                            r.kind if r.kind in KINDS else "개인"))
    return out
