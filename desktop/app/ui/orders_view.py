"""주문 tab: 주문 요청 (every order request, from here or from the cart) · 공용 이력 · 개인 이력.

요청 → shown on the person in charge's dashboard (‘들어온 요청’, mail only when chosen) →
주문함 → 입고됨, or 취소. An order with no person in charge is exported as the lab's
랩 주문서 (.docx). The 이력 views read the Order History ledgers (read only) plus the app's
own ordered requests. The 품목 field of a new order suggests past orders and fills the rest.
"""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..core import order_form, order_history, settings
from ..core.order_requests import KINDS, STATES, VIA_DASH, VIA_MAIL, OrderRequest, OrderRequestBoard, request_mail, state_mail
from ..core.order_requests import LANE_TITLES, LANES, OLD_DAYS, days_label, days_open, is_fresh
from .alerts import confirm_delete
from .inset import InsetGroup, inset_title
from .table_model import compact_rows
from .theme import icons, tokens
from .widgets import (fit_select, Card, EmptyState, InspectorPanel, LaneBoard, PageHeader, Segmented, StageTrack,
                      Switch, status_item)

# StatusIndicator dots: 요청 = waiting (blue), 주문함 = in progress (orange), 입고됨 = done (green), 취소 = gray
STATE_TOKEN = {"요청": "blue", "주문함": "orange", "입고됨": "green", "취소": "gray"}
COLS = ["단계", "상태", "요청일", "구분", "요청자", "품목", "제조사", "Cat#", "수량", "담당자", "알림"]
LANE_ICONS = {"doing": "shippingbox", "mine": "paperplane", "incoming": "tray.and.arrow.down"}
LANE_EMPTY = {"doing": "진행 중인 주문이 없습니다", "mine": "기다리는 내 요청이 없습니다",
              "incoming": "들어온 요청이 없습니다"}
LANE_CHIP = {"doing": "내가 진행 중인 주문만", "mine": "내 요청만", "incoming": "나에게 들어온 요청만"}
HIST_COLS = ["주문일", "제품명", "회사", "Cat#", "수량", "가격", "주문자", "시트", "출처"]
MODES = [("requests", "주문 요청"), ("common", "공용 이력"), ("personal", "개인 이력")]
PERIODS = [("3m", "최근 3개월"), ("year", "올해"), ("all", "전체")]


def me() -> str:
    from ..core import people
    return people.me()


def same(a: str, b: str) -> bool:
    return (a or "").strip().lower() == (b or "").strip().lower() and bool((a or "").strip())


def email_of(project, name: str) -> str:
    n = (name or "").strip().lower()
    for m in project.members() if project else []:
        if (m.get("name") or "").strip().lower() == n:
            return m.get("email", "")
    return ""


def owner_for_category(project, category: str) -> dict:
    for c in project.categories() if project else []:
        if c.name == category:
            o = project.owner(c.id)
            if o.get("email") or o.get("name"):
                return o
    return project.order_contact() if project else {}


def me_email(project) -> str:
    from ..core import people
    m = people.member(project.members(), me()) if project is not None else None
    return ((m or {}).get("email") or email_of(project, me()) or "").strip()


def _md(v: str) -> str:
    v = (v or "")[:10]
    try:
        d = date.fromisoformat(v)
        return f"{d.month}/{d.day}"
    except ValueError:
        return v[5:].replace("-", "/")


def lane_groups(lanes: dict, today: date | None = None) -> list[dict]:
    """The order lanes (OrderRequestBoard.lanes) as LaneBoard groups, in the order
    진행 중 · 내 요청 · 들어온 요청. Same colors as the 웹앱: STATE_TOKEN."""
    today = today or date.today()
    out = []
    for k in LANES:
        g = lanes.get(k) or {"open": [], "arrived": 0, "arrived_list": [], "old": 0}
        opened = g["open"]
        dots = [(STATE_TOKEN.get(r.state, "gray"), False, is_fresh(r, today)) for r in opened]
        dots += [(STATE_TOKEN["입고됨"], True, False) for _ in g.get("arrived_list", [])]
        if k == "incoming":
            memo, warn = (f"{OLD_DAYS}일 넘은 것 {g['old']}", True) if g["old"] else ("", False)
        else:
            memo, warn = (f"입고 {g['arrived']} (7일)" if g["arrived"] else ""), False
        rows = []
        for r in opened:
            n = days_open(r, today)
            who = f"{r.owner or '담당 없음'} 담당" if k == "mine" else f"{r.requester or '요청자'} 요청"
            stage = f"{_md(r.ordered)} 주문" if r.state == "주문함" and r.ordered else f"{_md(r.date)} 요청"
            rows.append({"id": r.id, "title": (r.item or r.catalog) + (f" ×{r.qty}" if r.qty not in ("", "1") else ""),
                         "state": r.state, "sub": f"{who} · {stage}", "trail": days_label(n),
                         "warn": k == "incoming" and n > OLD_DAYS, "tooltip": f"{r.state} · {r.item}"})
        n_new = sum(1 for d in dots if d[2])
        tip = f"{len(opened)}건" + (f" · 입고 {g['arrived']}건 (7일)" if g["arrived"] else "") \
            + (f" · 새로 {n_new}건" if n_new else "")
        out.append({"key": k, "title": LANE_TITLES[k], "icon": LANE_ICONS[k], "count": len(opened), "memo": memo,
                    "memo_warn": warn, "dots": dots, "dots_tip": tip, "rows": rows, "empty": LANE_EMPTY[k]})
    return out


def _muted(text: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("muted")
    lab.setWordWrap(True)
    return lab


class OrderInspector(QWidget):
    """새 주문 / 주문: the fields, 담당자 and how they hear of it (or the 주문서 when there is none)."""
    AUTO_FIELDS = ("company", "catalog", "qty", "price", "link", "category")
    AUTO_NAMES = {"company": "제조사", "catalog": "Cat#", "qty": "수량", "price": "단가", "link": "링크",
                  "category": "카테고리"}

    def __init__(self, page: "OrdersPage"):
        super().__init__()
        self.page = page
        self.req: OrderRequest | None = None
        self.is_new = True
        self._auto: dict[str, str] = {}   # field -> value it was filled with
        self._sugs: list = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("space-2"))
        bar = QHBoxLayout()
        self.heading = QLabel("새 주문")
        self.heading.setObjectName("sectionTitle")
        bar.addWidget(self.heading, 1)
        close = icons.set_icon(QPushButton(), "xmark", "닫기")
        close.setObjectName("plain")
        close.clicked.connect(self.page.close_inspector)
        bar.addWidget(close)
        lay.addLayout(bar)
        self.kind = Segmented([(k, k) for k in KINDS])
        self.kind.set_current("개인")
        self._kind = "개인"
        self.kind.changed.connect(self._set_kind)
        lay.addWidget(self.kind)
        g = InsetGroup()
        self.item = QLineEdit()
        self.item.setPlaceholderText("품목 이름이나 Cat#")
        self.item.textEdited.connect(self._suggest)
        self.item.installEventFilter(self)
        g.add_row("품목", self.item, expand=True)
        lay.addWidget(g)
        self.found = QListWidget()   # suggestions right under the 품목 field
        self.found.setObjectName("suggestions")
        self.found.setMaximumHeight(9 * tokens.space("control-md"))
        self.found.itemClicked.connect(self._pick)
        self.found.setVisible(False)
        lay.addWidget(self.found)
        self.found_hint = _muted("↑↓ 고르기 · Return 채우기 · Esc 새 품목으로 적기")
        self.found_hint.setVisible(False)
        lay.addWidget(self.found_hint)
        g1 = InsetGroup()
        self.company = QLineEdit()
        self.catalog = QLineEdit()
        self.qty = QLineEdit("1")
        self.price = QLineEdit()
        self.price.setPlaceholderText("₩")
        self.link = QLineEdit()
        self.category = QComboBox()
        self.category.setEditable(True)
        self.category.currentTextChanged.connect(self._category_changed)
        for label, w in (("제조사", self.company), ("Cat#", self.catalog), ("수량", self.qty),
                         ("단가", self.price), ("링크", self.link), ("카테고리", self.category)):
            g1.add_row(label, w, expand=True)
        for w in (self.company, self.catalog, self.qty, self.price, self.link):
            w.textEdited.connect(lambda _t: self._auto_note())
        lay.addWidget(g1)
        self.auto_note = _muted()
        self.auto_note.setVisible(False)
        lay.addWidget(self.auto_note)

        lay.addWidget(inset_title("담당자"))
        g2 = InsetGroup()
        self.owner = QComboBox()
        self.owner.setEditable(True)
        self.owner.currentTextChanged.connect(lambda _t: self._owner_changed())
        g2.add_row("담당자", self.owner, expand=True)
        self.requester = QComboBox()
        self.requester.setEditable(True)
        g2.add_row("요청자", self.requester, expand=True)
        self.state = QComboBox()
        self.state.addItems(STATES)
        self.state_row = g2.add_row("상태", self.state, expand=True)
        lay.addWidget(g2)
        self.owner_note = _muted()
        lay.addWidget(self.owner_note)

        # 알림 (with a person in charge) or 주문서 (without one)
        self.notice_title = inset_title("알림")
        lay.addWidget(self.notice_title)
        self.g_notice = InsetGroup()
        always = QLabel("항상")
        always.setObjectName("muted")
        self.g_notice.add_row("담당자 대시보드에 띄우기", always)
        self.mail = Switch()
        self.mail.toggled.connect(lambda _on: self._buttons())
        self.g_notice.add_row("이메일도 보내기", self.mail)
        self.notify = Switch()
        self.notify.setChecked(True)
        self.g_notice.add_row("상태가 바뀌면 요청자에게 알림", self.notify)
        lay.addWidget(self.g_notice)
        self.notice_note = _muted()
        lay.addWidget(self.notice_note)

        lay.addWidget(inset_title("용도 · 메모"))
        self.note = QLineEdit()
        self.note.setPlaceholderText("예: WB loading control, 급하지 않음 (주문서의 Project Relevance)")
        lay.addWidget(self.note)
        row = QHBoxLayout()
        self.del_btn = QPushButton("삭제…")
        self.del_btn.setObjectName("destructive")
        icons.set_icon(self.del_btn, "trash")
        self.del_btn.clicked.connect(lambda: self.page.delete(self.req))
        row.addWidget(self.del_btn)
        row.addStretch(1)
        self.form_btn = QPushButton("주문서 내보내기…")
        self.form_btn.clicked.connect(lambda: self._save(form=True))
        self.save_btn = QPushButton("주문 만들기")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(lambda: self._save())
        row.addWidget(self.form_btn)
        row.addWidget(self.save_btn)
        lay.addLayout(row)
        lay.addStretch(1)

    # ---- filling ---------------------------------------------------------------------------
    def fill(self, req: OrderRequest, is_new: bool) -> None:
        self.req, self.is_new = req, is_new
        p = self.page.project
        self.heading.setText("새 주문" if is_new else "주문")
        self._hide_found()
        self._auto = {}
        self._set_kind(req.kind or "개인", select=True)
        self.item.setText(req.item)
        self.company.setText(req.company)
        self.catalog.setText(req.catalog)
        self.qty.setText(req.qty)
        self.price.setText(req.price)
        self.link.setText(req.link)
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItems([""] + [c.name for c in p.categories()] if p else [""])
        self.category.setCurrentText(req.category)
        self.category.blockSignals(False)
        names = [m.get("name") or m.get("email", "") for m in p.members()] if p else []
        self.owner.blockSignals(True)
        self.owner.clear()
        self.owner.addItems([""] + names)
        self.owner.setCurrentText(req.owner)
        self.owner.blockSignals(False)
        self.requester.clear()
        self.requester.addItems(names if me() in names or not me() else [me()] + names)
        self.requester.setCurrentText(req.requester or me())
        self.state.setCurrentText(req.state)
        self.state_row.setVisible(not is_new)
        self.note.setText(req.note)
        self.notify.setChecked(req.notify)
        self.mail.setChecked(False)
        self.mail.setEnabled(True)
        self.del_btn.setVisible(not is_new)
        self.owner_note.setText("")
        if is_new and req.category and not req.owner:
            self._category_changed(req.category)
        self._auto_note()
        self._owner_changed()
        if is_new:
            self.item.setFocus()

    def _set_kind(self, kind: str, select: bool = False) -> None:
        self._kind = kind if kind in KINDS else "개인"
        if select:
            self.kind.set_current(self._kind)

    def _owner_changed(self) -> None:
        has = bool(self.owner.currentText().strip())
        for w in (self.notice_title, self.g_notice):
            w.setVisible(has)
        r = self.req
        if has:
            sent = (r.mailed if r is not None and not self.is_new else "")
            self.notice_note.setText(
                f"{self.owner.currentText().strip()}의 ‘들어온 요청’에 새 주문으로 뜹니다."
                + (f" 메일 보냄: {sent}." if sent else " 메일은 켤 때만 갑니다."))
        else:
            done = r.form if r is not None and not self.is_new else ""
            self.notice_note.setText(
                "담당자가 없으면 랩 주문서(.docx)로 내보냅니다. ‘주문 만들기’만 하면 표에 ‘주문서 대기’로 남고, "
                "나중에 여러 줄을 골라 한 장으로 내보낼 수 있습니다."
                + (f" 주문서 내보냄: {done}." if done else ""))
        self._buttons()

    def _buttons(self) -> None:
        has = bool(self.owner.currentText().strip())
        self.form_btn.setVisible(not has)
        if self.is_new:
            self.save_btn.setText("만들고 메일 보내기" if has and self.mail.isChecked() else "주문 만들기")
        else:
            self.save_btn.setText("저장하고 메일 보내기" if has and self.mail.isChecked() else "저장")

    # ---- suggestions -----------------------------------------------------------------------
    def eventFilter(self, obj, ev) -> bool:  # noqa: N802
        if obj is self.item and ev.type() == QEvent.KeyPress and self.found.isVisible():
            k = ev.key()
            n = self.found.count()
            row = self.found.currentRow()
            if k in (Qt.Key_Down, Qt.Key_Up) and n:
                step = 1 if k == Qt.Key_Down else -1
                nxt = row
                for _ in range(n):  # skip the section headings
                    nxt = (nxt + step) % n
                    if self.found.item(nxt).flags() & Qt.ItemIsSelectable:
                        break
                self.found.setCurrentRow(nxt)
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter) and self.found.currentItem() is not None:
                self._pick(self.found.currentItem())
                return True
            if k == Qt.Key_Escape:
                self._hide_found()
                return True
        return super().eventFilter(obj, ev)

    def _hide_found(self) -> None:
        self.found.setVisible(False)
        self.found_hint.setVisible(False)

    def _suggest(self, text: str) -> None:
        if not self.is_new:
            return
        pg = self.page
        self._sugs = order_history.suggestions(text, pg.index, pg.board, pg.project)
        self.found.clear()
        if not self._sugs:
            self._hide_found()
            return
        head_done = set()
        for i, s in enumerate(self._sugs):
            if s.source not in head_done:
                head_done.add(s.source)
                h = QListWidgetItem("지난 주문" if s.source == "order" else "재고 목록")
                h.setFlags(Qt.NoItemFlags)
                h.setForeground(tokens.text("label-secondary", "region-box"))
                self.found.addItem(h)
            if s.source == "order":
                meta = " · ".join(x for x in (s.company, s.catalog, s.kind,
                                              s.orderer if s.kind == "개인" else "",
                                              f"마지막 {s.last_date}" if s.last_date else "") if x)
                trail = s.qty
            else:
                meta = " · ".join(x for x in (s.category, s.company, s.catalog) if x)
                trail = s.stock
            it = QListWidgetItem(f"{s.name}" + (f"   {trail}" if trail else "") + f"\n{meta}")
            it.setData(Qt.UserRole, i)
            it.setToolTip(f"{s.name}\n{meta}")
            self.found.addItem(it)
        first = next(r for r in range(self.found.count()) if self.found.item(r).flags() & Qt.ItemIsSelectable)
        self.found.setCurrentRow(first)
        self.found.setVisible(True)
        self.found_hint.setVisible(True)

    def _pick(self, it: QListWidgetItem) -> None:
        i = it.data(Qt.UserRole)
        if i is None:
            return
        s = self._sugs[i]
        self._hide_found()
        self.item.setText(s.name)
        vals = {"company": s.company, "catalog": s.catalog, "qty": s.qty or "1", "price": s.price,
                "link": s.link, "category": s.category}
        self._auto = {}
        for key, v in vals.items():
            if not v:
                continue
            w = getattr(self, key)
            if isinstance(w, QComboBox):
                w.setCurrentText(v)
            else:
                w.setText(v)
            self._auto[key] = v
        if s.kind:
            self._set_kind(s.kind, select=True)
        self._last = s
        if s.category and not self.owner.currentText().strip():
            self._category_changed(s.category)
        self._auto_note()

    def _value(self, key: str) -> str:
        w = getattr(self, key)
        return (w.currentText() if isinstance(w, QComboBox) else w.text()).strip()

    def _auto_note(self) -> None:
        """Which fields still hold what the suggestion put there (‘자동’), and the last order."""
        kept = [self.AUTO_NAMES[k] for k, v in self._auto.items() if self._value(k) == v]
        parts = []
        if kept:
            parts.append("자동으로 채움: " + " · ".join(kept) + " (고치면 그대로 씁니다)")
        s = getattr(self, "_last", None)
        if s is not None and self._auto and s.source == "order" and s.last_date:
            who = f" · {s.orderer}" if s.orderer else ""
            parts.append(f"마지막 주문 {s.last_date}{who} · {s.count}번 주문")
        self.auto_note.setText("\n".join(parts))
        self.auto_note.setVisible(bool(parts))

    def _category_changed(self, name: str) -> None:
        if self._auto.get("category") and name != self._auto.get("category"):
            self._auto_note()
        o = owner_for_category(self.page.project, name)
        if o.get("name") or o.get("email"):
            self.owner.setCurrentText(o.get("name") or o.get("email"))
            self.owner_note.setText(f"{name} 담당자 (자동)" if name else "주문 담당 (자동)")
        else:
            self.owner_note.setText("이 카테고리는 담당자가 없습니다 · 직접 고르거나 비워 두고 주문서로 내보내세요")

    # ---- saving ------------------------------------------------------------------------------
    def _save(self, form: bool = False) -> None:
        r = self.req
        if r is None:
            return
        if not self.item.text().strip():
            QMessageBox.warning(self, "주문", "품목 이름을 적어 주세요.")
            return
        p = self.page.project
        old_state = r.state
        r.item, r.company, r.catalog = self.item.text().strip(), self.company.text().strip(), self.catalog.text().strip()
        r.qty, r.price, r.link = self.qty.text().strip() or "1", self.price.text().strip(), self.link.text().strip()
        r.category, r.note, r.notify = self.category.currentText().strip(), self.note.text().strip(), self.notify.isChecked()
        r.kind = self._kind
        r.owner = self.owner.currentText().strip()
        o = owner_for_category(p, r.category)
        r.owner_email = (email_of(p, r.owner) or (o.get("email", "") if (o.get("name") or o.get("email")) == r.owner else "")
                         if r.owner else "")
        r.requester = self.requester.currentText().strip()
        r.requester_email = email_of(p, r.requester) or r.requester_email
        send = bool(r.owner) and self.mail.isChecked()
        if self.is_new or send:
            r.via = VIA_MAIL if send or r.mailed else VIA_DASH
        if not self.is_new:
            r.state = self.state.currentText()
        if not r.requester:
            QMessageBox.warning(self, "주문", "요청자를 골라 주세요.")
            return
        self.page.save(r, send=send, old_state=old_state if not self.is_new else "", form=form)


class HistoryInspector(QWidget):
    """One item of the 이력: how often and when it was ordered, and ‘다시 주문…’."""

    def __init__(self, page: "OrdersPage"):
        super().__init__()
        self.page = page
        self.row: order_history.HistoryRow | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.space("space-2"))
        bar = QHBoxLayout()
        self.heading = QLabel()
        self.heading.setObjectName("sectionTitle")
        self.heading.setWordWrap(True)
        bar.addWidget(self.heading, 1)
        close = icons.set_icon(QPushButton(), "xmark", "닫기")
        close.setObjectName("plain")
        close.clicked.connect(self.page.close_inspector)
        bar.addWidget(close, 0, Qt.AlignTop)
        lay.addLayout(bar)
        self.sub = _muted()
        lay.addWidget(self.sub)
        self.summary = InsetGroup()
        self.n = QLabel()
        self.last = QLabel()
        self.gap = QLabel()
        for label, w in (("주문 횟수", self.n), ("마지막", self.last), ("평균 간격", self.gap)):
            w.setWordWrap(True)
            self.summary.add_row(label, w, expand=True)
        lay.addWidget(self.summary)
        lay.addWidget(inset_title("지난 주문"))
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        self.list.setFocusPolicy(Qt.NoFocus)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        again = QPushButton("다시 주문…")
        again.setObjectName("primary")
        again.clicked.connect(self._again)
        row.addWidget(again)
        lay.addLayout(row)

    def fill(self, row: order_history.HistoryRow, rows: list[order_history.HistoryRow]) -> None:
        self.row = row
        same = order_history.same_item(rows, row)
        self.heading.setText(row.product or row.catalog)
        self.sub.setText(" · ".join(x for x in (row.company, row.catalog, row.kind) if x))
        first = same[-1].date[:7] if same and same[-1].date else ""
        self.n.setText(f"{len(same)}번" + (f" ({first} 이후)" if first else ""))
        self.last.setText(" · ".join(x for x in (same[0].date, same[0].qty, same[0].orderer) if x) if same else "—")
        gaps = []
        for a, b in zip(same, same[1:]):
            try:
                gaps.append((date.fromisoformat(a.date) - date.fromisoformat(b.date)).days)
            except ValueError:
                pass
        gaps = [g for g in gaps if g > 0]
        self.gap.setText(f"약 {round(sum(gaps) / len(gaps) / 7)}주" if gaps else "—")
        self.list.clear()
        for h in same[:40]:
            price = f" · {h.price}" if h.price else ""
            who = f" · {h.orderer}" if h.orderer else ""
            self.list.addItem(f"{h.date}   {h.qty}{price}{who}   [{h.source}]")

    def _again(self) -> None:
        h = self.row
        if h is None:
            return
        s = order_history.suggestions(h.catalog or h.product, self.page.index, self.page.board, None, limit=20)
        s = next((x for x in s if (x.catalog and x.catalog == h.catalog) or x.name == h.product), None)
        qty = order_history._bare_qty(h.qty) or "1"
        req = OrderRequest(requester=me(), item=h.product, company=h.company, catalog=h.catalog, qty=qty,
                           price=h.price, link=(s.link if s else h.link), category=(s.category if s else h.category),
                           kind=h.kind)
        self.page.new_order(req)


class FormDialog(QDialog):
    """주문서 내보내기: who, which day, the lines and each line's 구분 (개인 · 공용).
    개인 lines and 공용 lines each go on their own filled copy of the lab's form (user, 2026-12-08).
    Give reqs (주문 탭) or lines + requester (장바구니)."""

    TEMPLATE_KEYS = {"개인": "order_form_template", "공용": "order_form_template_common"}

    def __init__(self, parent, reqs: list[OrderRequest] | None = None, index=None, board=None,
                 lines: list | None = None, requester: str = ""):
        super().__init__(parent)
        self.setWindowTitle("주문서 내보내기")
        self.reqs = reqs or []
        self.saved_path = None
        self.saved_paths: list = []
        lay = QVBoxLayout(self)
        m = tokens.space("margin")
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(tokens.space("space-2"))
        t = QLabel("주문서 내보내기")
        t.setObjectName("sectionTitle")
        lay.addWidget(t)
        g = InsetGroup()
        self.who = QLineEdit(requester or (self.reqs[0].requester if self.reqs else ""))
        g.add_row("주문자", self.who, expand=True)
        from PySide6.QtWidgets import QDateEdit
        self.day = QDateEdit(date.today())
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("yyyy. MM. dd")
        g.add_row("날짜", self.day, expand=True)
        self.tpl = QLabel()
        self.tpl.setWordWrap(True)
        change = QPushButton("양식 바꾸기…")
        change.setObjectName("plain")
        change.clicked.connect(lambda: self._template_menu(change))
        g.add_row("양식", self.tpl, change, expand=True)
        lay.addWidget(g)
        self.lines = lines if lines is not None else order_form.lines_for(self.reqs, index, board)
        # 고른 줄을 [개인으로] [공용으로]
        pick = QHBoxLayout()
        pick.setSpacing(tokens.space("gap-tight"))
        pick.addWidget(_muted("고른 줄을"))
        for k in order_form.KINDS:
            b = QPushButton(f"{k}으로")
            b.clicked.connect(lambda _=False, kind=k: self._set_selected(kind))
            pick.addWidget(b)
        pick.addStretch(1)
        lay.addLayout(pick)
        heads = ["구분", "Item", "Company Name", "Catalog number", "Amount", "Date of last order", "Project Relevance"]
        tbl = QTableWidget(len(self.lines), len(heads))
        tbl.setHorizontalHeaderLabels(heads)
        tbl.verticalHeader().setVisible(False)
        tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        compact_rows(tbl)
        self.kind_boxes: list[QComboBox] = []
        for i, ln in enumerate(self.lines):
            box = QComboBox()
            box.addItems(list(order_form.KINDS))
            box.setCurrentText(ln.kind if ln.kind in order_form.KINDS else "개인")
            box.setAccessibleName(f"{ln.item} 구분")
            box.currentTextChanged.connect(lambda v, row=i: self._kind_changed(row, v))
            fit_select(box)
            tbl.setCellWidget(i, 0, box)
            self.kind_boxes.append(box)
            for c, v in enumerate([ln.item, ln.company, ln.catalog, ln.amount, order_form.dotted(ln.last_order),
                                   ln.relevance], start=1):
                tbl.setItem(i, c, QTableWidgetItem(v))
        tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        tbl.resizeColumnToContents(0)
        tbl.itemChanged.connect(self._edited)
        self.table = tbl
        lay.addWidget(tbl, 1)
        # 저장할 파일: one row per form that has lines
        lay.addWidget(inset_title("저장할 파일"))
        self.files = InsetGroup()
        self.file_labels: dict[str, tuple[QLabel, QLabel]] = {}
        for k in order_form.KINDS:
            name, count = QLabel(), _muted()
            count.setWordWrap(False)
            self.files.add_row(name, count)
            self.file_labels[k] = (name, count)
        lay.addWidget(self.files)
        lay.addWidget(_muted("칸을 고치면 주문서에만 반영됩니다. Date of last order는 주문 이력에서 찾았습니다. "
                             "Approved by는 비워 둡니다. 저장하면 이 품목들은 주문 탭에 ‘주문함’으로 기록됩니다."))
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("저장…")
        ok.setObjectName("primary")
        ok.setDefault(True)
        ok.clicked.connect(self._save)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)
        self.who.textChanged.connect(self._show_files)
        self.day.dateChanged.connect(self._show_files)
        self.resize(860, 540)
        self._show_template()
        self._show_files()

    @property
    def kinds(self) -> list[str]:
        return [ln.kind for ln in self.lines]

    def _kind_changed(self, row: int, kind: str) -> None:
        self.lines[row].kind = kind
        self._show_files()

    def _set_selected(self, kind: str) -> None:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        if not rows:
            QMessageBox.information(self, "주문서", "바꿀 줄을 먼저 고르세요.")
            return
        for r in rows:
            self.kind_boxes[r].setCurrentText(kind)

    def _show_files(self, *_) -> None:
        d = self.day.date().toPython()
        who = self.who.text().strip()
        groups = order_form.by_kind(self.lines)
        for k, (name, count) in self.file_labels.items():
            n = len(groups.get(k, []))
            name.setText(order_form.file_name(who, d, k))
            name.setEnabled(bool(n))
            count.setText(f"{n}줄" if n else "0줄 · 만들지 않음")

    def _edited(self, it: QTableWidgetItem) -> None:
        if it.column() == 0:
            return
        ln = self.lines[it.row()]
        attr = ["item", "company", "catalog", "amount", "last_order", "relevance"][it.column() - 1]
        v = it.text().strip()
        if attr == "last_order":
            from ..core.orders import norm_date
            v = norm_date(v) or v
        setattr(ln, attr, v)

    def _template(self, kind: str = "개인") -> str:
        """The form file for a kind; 공용 uses the 개인 form unless one was chosen for it."""
        from pathlib import Path
        data = settings.load_settings()
        path = data.get(self.TEMPLATE_KEYS[kind], "")
        if path and Path(path).is_file():
            return path
        return self._template("개인") if kind == "공용" else ""

    def _show_template(self) -> None:
        from pathlib import Path
        from ..core.order_form_template import NAME
        mine = self._template("개인")
        common = settings.load_settings().get(self.TEMPLATE_KEYS["공용"], "")
        common = common if common and Path(common).is_file() else ""
        self.tpl.setText(f"개인: {Path(mine).name if mine else NAME + ' (기본)'}\n"
                         f"공용: {Path(common).name if common else '개인 양식과 같음'}")

    def _template_menu(self, anchor: QPushButton) -> None:
        menu = QMenu(self)
        menu.addAction("개인 주문서 양식…", lambda: self._choose_template("개인"))
        menu.addAction("공용 주문서 양식…", lambda: self._choose_template("공용"))
        same = menu.addAction("공용도 개인 양식 쓰기", self._common_same)
        same.setEnabled(bool(settings.load_settings().get(self.TEMPLATE_KEYS["공용"])))
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _common_same(self) -> None:
        data = settings.load_settings()
        data.pop(self.TEMPLATE_KEYS["공용"], None)
        settings.save_settings(data)
        self._show_template()

    def _choose_template(self, kind: str = "개인") -> None:
        from pathlib import Path
        path, _ = QFileDialog.getOpenFileName(self, f"{kind} 주문서 양식 (.docx)", str(Path.home()), "Word (*.docx)")
        if not path:
            return
        try:
            order_form.fill(self.lines[:1], "확인", date.today(), path)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "주문서", f"이 파일은 주문서 양식으로 쓸 수 없습니다.\n{e}")
            return
        data = settings.load_settings()
        data[self.TEMPLATE_KEYS[kind]] = path
        settings.save_settings(data)
        self._show_template()

    def _save(self) -> None:
        from pathlib import Path
        d = self.day.date().toPython()
        who = self.who.text().strip()
        groups = order_form.by_kind(self.lines)
        if not groups:
            return
        start = Path.home() / "Downloads"
        start = start if start.is_dir() else Path.home()
        if len(groups) == 1:  # one form: pick the file as before
            kind = next(iter(groups))
            path, _ = QFileDialog.getSaveFileName(self, f"{kind} 주문서 저장",
                                                  str(start / order_form.file_name(who, d, kind)), "Word (*.docx)")
            if not path:
                return
            if not path.lower().endswith(".docx"):
                path += ".docx"
            targets = {kind: Path(path)}
        else:  # 개인 + 공용: one folder, two files
            folder = QFileDialog.getExistingDirectory(self, "주문서 2장을 저장할 폴더", str(start))
            if not folder:
                return
            targets = {k: order_form.free_path(Path(folder) / order_form.file_name(who, d, k)) for k in groups}
        saved = []
        try:
            for k, path in targets.items():
                saved.append(order_form.save(path, groups[k], who, d, self._template(k) or None))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "주문서", f"저장하지 못했습니다.\n{e}")
            return
        self.saved_paths = saved
        self.saved_path = saved[0]
        self.accept()


def show_saved_forms(parent, paths: list, n_items: int) -> None:
    """After an export: where the forms went, and that the items are now 주문함."""
    from pathlib import Path
    box = QMessageBox(parent)
    box.setWindowTitle("주문서")
    box.setIcon(QMessageBox.Information)
    box.setText(f"주문서 {len(paths)}장을 저장했습니다.")
    info = "\n".join(Path(p).name for p in paths) + f"\n{Path(paths[0]).parent}"
    if n_items:
        info += f"\n\n{n_items}개 품목을 주문 탭에 ‘주문함’으로 기록했습니다."
    box.setInformativeText(info)
    reveal = box.addButton("Finder에서 보기", QMessageBox.ActionRole)
    box.addButton("확인", QMessageBox.AcceptRole)
    box.exec()
    if box.clickedButton() is reveal:
        import subprocess
        try:
            subprocess.Popen(["open", "-R", str(paths[0])])
        except OSError:
            pass


class OrdersPage(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.board: OrderRequestBoard | None = None
        self.project = None
        self.index = None          # OrderIndex of the Order History folder (read only)
        self.mode = "requests"
        root = QVBoxLayout(self)
        m = tokens.space("margin")
        root.setContentsMargins(m, m, m, m)  # the canvas top: PageHeader at the window margin
        root.setSpacing(tokens.space("space-2"))
        self.header = PageHeader("주문")
        new = icons.set_icon(QPushButton("새 주문"), "plus")
        new.setObjectName("primary")
        new.clicked.connect(lambda: self.new_order())
        self.header.add_action(new)
        self.seg = Segmented(MODES)
        self.seg.set_current("requests")
        self.seg.changed.connect(self.set_mode)
        self.header.add_filter(self.seg)
        # 주문 요청 filters
        self.f_state = QComboBox()
        self.f_owner = QComboBox()
        self.f_req = QComboBox()
        # 이력 filters
        self.f_period = QComboBox()
        for k, label in PERIODS:
            self.f_period.addItem(f"기간: {label}", k)
        self.f_company = QComboBox()
        self.f_orderer = QComboBox()
        self.f_sheet = QComboBox()
        self.req_filters = [self.f_state, self.f_owner, self.f_req]
        self.hist_filters = [self.f_period, self.f_company, self.f_orderer, self.f_sheet]
        for c in self.req_filters + self.hist_filters:
            c.currentIndexChanged.connect(lambda _: self._fill())
            fit_select(c)
            self.header.add_filter(c)
        root.addWidget(self.header)
        root.addSpacing(tokens.space("space-1"))
        # 세 갈래: 진행 중 · 내 요청 · 들어온 요청 (주문 요청 mode only); a lane filters the table
        self.lane = ""
        self._lanes: dict = {}
        self.lane_board = LaneBoard(variant="board", rows=3)
        self.lane_board.lane_clicked.connect(self.set_lane)
        self.lane_board.open_order.connect(self.open)
        root.addWidget(self.lane_board)
        chip_row = QHBoxLayout()
        chip_row.setContentsMargins(0, 0, 0, 0)
        self.lane_chip = QPushButton()
        self.lane_chip.setObjectName("plain")
        self.lane_chip.setToolTip("갈래 필터 해제")
        self.lane_chip.clicked.connect(lambda: self.set_lane(""))
        self.lane_chip.setVisible(False)
        chip_row.addWidget(self.lane_chip)
        chip_row.addStretch(1)
        root.addLayout(chip_row)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        self.table = QTableWidget(0, len(COLS))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.cellClicked.connect(self._clicked)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.addWidget(self.table)
        self.empty = EmptyState("shippingbox", "아직 주문이 없습니다", "장바구니나 ‘새 주문’으로 요청하면 여기에 쌓입니다.")
        self.empty.setVisible(False)
        cl.addWidget(self.empty)
        root.addWidget(card, 1)
        self.flow = QLabel()
        self.flow.setObjectName("sectionFooter")
        self.flow.setWordWrap(True)
        root.addWidget(self.flow)
        self._ids: list[str] = []
        self._hist: list[order_history.HistoryRow] = []
        self._shown: list[order_history.HistoryRow] = []

        self.inspector_panel = InspectorPanel(wanted=False)
        il = QVBoxLayout(self.inspector_panel)
        il.setContentsMargins(0, 0, 0, 0)
        self.inspectors = QStackedWidget()
        self.inspector = OrderInspector(self)
        self.history_inspector = HistoryInspector(self)
        self.inspectors.addWidget(self.inspector)
        self.inspectors.addWidget(self.history_inspector)
        il.addWidget(self.inspectors)
        self.inspector_panel.setMinimumWidth(320)
        self.inspector_panel.setMaximumWidth(380)
        self._apply_mode()

    def set_board(self, board: OrderRequestBoard | None, project, index=None) -> None:
        self.board, self.project = board, project
        if index is not None or board is None:
            self.index = index
        self.inspector_panel.set_wanted(False)
        self.refresh()

    def set_index(self, index) -> None:
        self.index = index
        if self.mode != "requests":
            self.refresh()

    # ---- modes -------------------------------------------------------------------------------
    def set_mode(self, mode: str) -> None:
        if mode == self.mode:
            return
        self.mode = mode
        self.seg.set_current(mode)
        self.inspector_panel.set_wanted(False)
        self._apply_mode()
        self.refresh()

    def set_lane(self, key: str) -> None:
        """Show only one lane's orders in the table ('' = all); the board marks the lane."""
        self.lane = key if key in LANES else ""
        self.lane_board.select(self.lane)
        if self.mode == "requests":
            self._fill()

    def _apply_mode(self) -> None:
        req = self.mode == "requests"
        self.lane_board.setVisible(req)
        self.lane_chip.setVisible(req and bool(self.lane))
        for c in self.req_filters:
            c.setVisible(req)
        for c in self.hist_filters:
            c.setVisible(not req)
        self.f_sheet.setVisible(self.mode == "personal")
        cols = COLS if req else HIST_COLS
        self.table.clear()
        self.table.setRowCount(0)  # drops the StageTrack cell widgets too
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        compact_rows(self.table, numeric=(8,) if req else (4, 5))
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setSectionResizeMode(5 if req else 1, QHeaderView.Stretch)
        if req:
            hh.setSectionResizeMode(0, QHeaderView.Fixed)
            # wide enough for the dots and for the header text with its sort arrow (2026-12-16)
            self.table.setColumnWidth(0, max(StageTrack.WIDTH + 2 * tokens.space("space-2"),
                                             hh.sectionSizeHint(0)))
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection if req else QAbstractItemView.SingleSelection)
        if req:
            self.flow.setText("요청 → 담당자의 ‘들어온 요청’(대시보드 · 메일은 고를 때만) → 주문함 → 요청자에게 알림 → 입고됨. "
                              "담당자가 없는 주문은 줄을 골라 오른쪽 클릭 → ‘주문서 내보내기…’로 랩 주문서를 만듭니다.")
        else:
            self.flow.setText("Order History 폴더의 주문 장부는 읽기만 합니다. ‘앱’ 줄은 이 앱에서 만든 주문 중 "
                              "주문함·입고된 것입니다. 줄을 누르면 그 품목의 지난 주문과 ‘다시 주문…’이 나옵니다.")
        self.empty.set(*(("아직 주문이 없습니다", "장바구니나 ‘새 주문’으로 요청하면 여기에 쌓입니다.", "", "shippingbox")
                         if req else ("주문 이력이 없습니다", "‘Google Drive → 주문 기록 폴더 연결…’로 주문 장부 폴더를 "
                                      "고르거나, 필터를 넓혀 보세요.", "", "clock")))

    # ---- filling -----------------------------------------------------------------------------
    @staticmethod
    def _set_options(combo: QComboBox, label: str, values, first: tuple[str, str] | None = None,
                     keep=None) -> None:
        cur = combo.currentData() if keep is None else keep
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(f"{label}: 전체", "")
        if first:
            combo.addItem(f"{label}: {first[0]}", first[1])
        for v in values:
            if not first or v != first[1]:
                combo.addItem(f"{label}: {v}", v)
        combo.setCurrentIndex(max(0, combo.findData(cur)))
        combo.blockSignals(False)

    def refresh(self) -> None:
        if self.mode == "requests":
            reqs = self.board.requests() if self.board else []
            self._set_options(self.f_state, "상태", STATES)
            self._set_options(self.f_owner, "담당자", sorted({r.owner for r in reqs if r.owner}))
            self._set_options(self.f_req, "요청자", sorted({r.requester for r in reqs if r.requester}))
            month = date.today().strftime("%Y-%m")
            n_open = sum(1 for r in reqs if r.is_open)
            n_in = sum(1 for r in reqs if r.state == "입고됨" and r.received.startswith(month))
            n_form = sum(1 for r in reqs if r.needs_form and not r.form)
            self._lanes = self.board.lanes(me(), me_email(self.project)) if self.board else {}
            self.lane_board.set_groups(lane_groups(self._lanes))
            self.lane_board.select(self.lane)
            self.header.set_meta((f"주문 요청 · 진행 중 {n_open} · 이번 달 입고 {n_in}"
                                  + (f" · 주문서 대기 {n_form}" if n_form else "")) if self.board else
                                 "Google Drive 위치 세트를 열면 쓸 수 있습니다")
        else:
            kind = "공용" if self.mode == "common" else "개인"
            self._hist = order_history.history(self.index, self.board, kind)
            self._set_options(self.f_company, "회사", sorted({h.company for h in self._hist if h.company},
                                                            key=str.lower))
            orderers = sorted({h.orderer for h in self._hist if h.orderer})
            if kind == "개인":
                who = me()
                was = self.f_orderer.currentData() if self.f_orderer.count() and self._kind_shown == kind else who
                self._set_options(self.f_orderer, "주문자", orderers, (f"나 ({who})", who) if who else None,
                                  keep=was)
                self._set_options(self.f_sheet, "시트", sorted({h.sheet for h in self._hist if h.sheet}))
                if self.f_period.currentData() == "3m" and self._kind_shown != kind:
                    self.f_period.blockSignals(True)
                    self.f_period.setCurrentIndex(self.f_period.findData("year"))
                    self.f_period.blockSignals(False)
            else:
                keep = self.f_orderer.currentData() if self._kind_shown == kind else ""
                self._set_options(self.f_orderer, "주문자", orderers, keep=keep)
            self._kind_shown = kind
        self._fill()
        self.changed.emit()

    _kind_shown = ""

    def _fill(self) -> None:
        if self.mode == "requests":
            self._fill_requests()
        else:
            self._fill_history()

    def _fill_requests(self) -> None:
        reqs = self.board.requests() if self.board else []
        st, ow, rq = self.f_state.currentData(), self.f_owner.currentData(), self.f_req.currentData()
        reqs = [r for r in reqs if (not st or r.state == st) and (not ow or r.owner == ow) and (not rq or r.requester == rq)]
        if self.lane:
            g = self._lanes.get(self.lane) or {}
            ids = {r.id for r in g.get("open", [])} | {r.id for r in g.get("arrived_list", [])}
            reqs = [r for r in reqs if r.id in ids]
            self.lane_chip.setText(f"{LANE_CHIP[self.lane]} · {len(reqs)}  ✕")
        self.lane_chip.setVisible(bool(self.lane))
        self.table.setRowCount(len(reqs))
        self._ids = [r.id for r in reqs]
        self.table.setVisible(bool(reqs))
        self.empty.setVisible(not reqs)
        mail_icon = icons.icon("envelope", tokens.text("label-secondary", "region-box"), size=tokens.space("icon-sm"))
        for i, r in enumerate(reqs):
            vals = ["", r.state, r.day[5:].replace("-", "/"), r.kind, r.requester, r.item, r.company, r.catalog, r.qty,
                    r.owner or "없음", r.notice]
            track = QWidget()
            tl = QHBoxLayout(track)
            tl.setContentsMargins(tokens.space("space-2"), 0, 0, 0)
            tl.addWidget(StageTrack(r.state), 0, Qt.AlignVCenter)
            tl.addStretch(1)
            self.table.setCellWidget(i, 0, track)
            for c, v in enumerate(vals):
                it = status_item(v, STATE_TOKEN.get(r.state, "gray")) if c == 1 else QTableWidgetItem(v)
                if c == 0:
                    it.setToolTip(r.state)
                if c == 8:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    it.setFont(tokens.tabular(it.font()))
                if c == 10:
                    if r.mailed:
                        it.setIcon(mail_icon)
                    it.setToolTip(f"담당자에게 메일 보냄: {r.mailed}" if r.mailed else
                                  "담당자 대시보드에만 띄웠습니다" if r.owner else
                                  f"주문서 내보냄: {r.form}" if r.form else "담당자가 없습니다 · 주문서로 내보내세요")
                if (c in (9, 10) and not r.owner) or (r.state == "취소" and c > 1):
                    it.setForeground(tokens.text("label-secondary", "region-box"))
                if c == 9 and r.is_new:
                    it.setText(f"{r.owner} · 새")
                    it.setToolTip("담당자가 아직 열어 보지 않았습니다")
                self.table.setItem(i, c, it)

    def _fill_history(self) -> None:
        period, comp = self.f_period.currentData(), self.f_company.currentData()
        who, sheet = self.f_orderer.currentData(), self.f_sheet.currentData() if self.mode == "personal" else ""
        today = date.today()
        rows = [h for h in self._hist if order_history.in_period(h.date, period, today)
                and (not comp or h.company == comp) and (not who or same(h.orderer, who))
                and (not sheet or h.sheet == sheet)]
        self._shown = rows
        shown = rows[:2000]  # the table stays quick; filters narrow the rest
        self.table.setRowCount(len(shown))
        self.table.setVisible(bool(shown))
        self.empty.setVisible(not shown)
        for i, h in enumerate(shown):
            vals = [h.date[2:].replace("-", "/") if period != "3m" else h.date[5:].replace("-", "/"),
                    h.product, h.company, h.catalog, h.qty, h.price, h.orderer, h.sheet, h.source]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c in (0, 4, 5):
                    it.setFont(tokens.tabular(it.font()))
                if c in (4, 5):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if c in (0, 8):
                    it.setForeground(tokens.text("label-secondary", "region-box"))
                self.table.setItem(i, c, it)
        kind = "공용" if self.mode == "common" else "개인"
        meta = f"{kind} 이력 · {len(rows):,}건"
        if rows:
            meta += f" · {rows[-1].date[:7]} ~ {rows[0].date[:7]}"
        total = _won(rows)
        if total:
            meta += f" · {total:,}원"
        if self.index is None:
            meta += " · 주문 기록 폴더 없음"
        self.header.set_meta(meta)

    # ---- actions -----------------------------------------------------------------------------
    def _ready(self) -> bool:
        if self.board is None:
            QMessageBox.information(self, "주문", "Google Drive 위치 세트를 연 뒤에 쓸 수 있습니다.")
            return False
        return True

    def _clicked(self, row: int, _col: int) -> None:
        if self.mode == "requests":
            if len(self.table.selectionModel().selectedRows()) <= 1:
                self.open(self._ids[row])
        elif 0 <= row < len(self._shown):
            self.history_inspector.fill(self._shown[row], self._hist)
            self.inspectors.setCurrentWidget(self.history_inspector)
            self.inspector_panel.set_wanted(True)

    def new_order(self, prefill: OrderRequest | None = None) -> None:
        if not self._ready():
            return
        if self.mode != "requests":
            self.set_mode("requests")
        self.table.clearSelection()
        self.inspector.fill(prefill or OrderRequest(requester=me()), True)
        self.inspectors.setCurrentWidget(self.inspector)
        self.inspector_panel.set_wanted(True)

    def open(self, rid: str) -> None:
        if self.mode != "requests":
            self.set_mode("requests")
        req = self.board.get(rid) if self.board else None
        if req is None:
            return
        if req.is_new and same(req.owner, me()):  # the person in charge has now seen it
            self.board.mark_seen(rid)
            req = self.board.get(rid)
            self._fill()
            self.changed.emit()
        self.inspector.fill(req, False)
        self.inspectors.setCurrentWidget(self.inspector)
        self.inspector_panel.set_wanted(True)
        if rid in self._ids:
            self.table.selectRow(self._ids.index(rid))

    def close_inspector(self) -> None:
        self.inspector_panel.set_wanted(False)
        self.table.clearSelection()

    def _selected(self) -> list[OrderRequest]:
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [r for r in (self.board.get(self._ids[i]) for i in rows if i < len(self._ids)) if r is not None]

    def _menu(self, pos) -> None:
        if self.mode != "requests":
            return
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        rid = self._ids[idx.row()]
        if rid not in [r.id for r in self._selected()]:
            self.table.selectRow(idx.row())
        sel = self._selected()
        req = self.board.get(rid)
        menu = QMenu(self)
        forms = [r for r in sel if not r.owner]
        if forms:
            menu.addAction(f"주문서 내보내기… ({len(forms)}개)", lambda: self.export_form(forms))
            menu.addSeparator()
        if len(sel) <= 1:
            for s in STATES:
                if s != req.state:
                    menu.addAction(f"{s}(으)로 바꾸기", lambda s=s: self.change_state(rid, s))
            if req.owner:
                menu.addAction("담당자에게 메일 보내기" if not req.mailed else "담당자에게 메일 다시 보내기",
                               lambda: self._send([req]) and self.refresh())
            menu.addSeparator()
            menu.addAction("삭제…", lambda: self.delete(req))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def change_state(self, rid: str, state: str) -> None:
        req = self.board.get(rid)
        if req is None or req.state == state:
            return
        req = self.board.set_state(rid, state)
        self._notify_requester(req)
        self.refresh()
        if state == "입고됨":
            self.offer_stock_add(req)

    def offer_stock_add(self, req: OrderRequest) -> None:
        """입고됨 → straight to ＋ 자산 추가, filled from the order (2026-12-10, persona paths P4).
        The same item already in the file gets its quantity raised (AddAssetDialog's 수량 더하기)."""
        box = QMessageBox(QMessageBox.Information, "입고됨",
                          f"‘{req.item}’이(가) 입고되었어요. 재고에 바로 더할까요?", parent=self)
        add = box.addButton("재고에 더하기…", QMessageBox.AcceptRole)
        box.addButton("나중에", QMessageBox.RejectRole)
        box.setDefaultButton(add)
        box.exec()
        if box.clickedButton() is not add or self.project is None:
            return
        from ..core import people
        from .add_asset_dialog import AddAssetDialog
        members = self.project.members()
        u = people.me()
        user = u if u and people.member(members, u) is not None else None
        manager = user is None or people.is_manager(members, user)
        scope = "common" if req.kind == "공용" else "personal"
        pre = {"name": req.item, "company": req.company, "catalog": req.catalog,
               "qty": order_history._bare_qty(req.qty) or "1", "owner": req.requester}
        dlg = AddAssetDialog(self, self.project, scope, user, manager, pre,
                             lambda: (self.index, self.board))
        if dlg.exec() == AddAssetDialog.Accepted and dlg.result_item is not None:
            self.changed.emit()
            win = self.window()
            if hasattr(win, "sidebar") and hasattr(win, "project"):  # stock counts on the sidebar rows
                win.sidebar.refresh(win.project, getattr(win, "current_category", None), win.sidebar.current_group)

    def _notify_requester(self, req: OrderRequest) -> None:
        if not (req and req.notify):
            return
        to = req.requester_email or email_of(self.project, req.requester)
        if not to:
            return
        from .mail_ui import send_mails
        send_mails(self, [([to], *state_mail(req))], "주문 상태 알림")

    def _send(self, reqs: list[OrderRequest]) -> bool:
        to = reqs[0].owner_email or email_of(self.project, reqs[0].owner)
        if not to:
            QMessageBox.warning(self, "주문", "담당자의 이메일이 없습니다. 메일 → 구성원 관리에서 적어 주세요. "
                                "주문은 담당자 대시보드에는 떠 있습니다.")
            return False
        from datetime import datetime

        from .mail_ui import send_mails
        if not send_mails(self, [([to], *request_mail(reqs))], "주문 요청"):
            return False
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        for r in reqs:
            r.mailed = now
            r.owner_email = to
            r.via = VIA_MAIL
            self.board.save(r)
        return True

    def export_form(self, reqs: list[OrderRequest]) -> bool:
        reqs = [r for r in reqs if r is not None]
        if not reqs:
            return False
        who = {r.requester for r in reqs}
        if len(who) > 1:
            QMessageBox.information(self, "주문서", "주문서는 한 장에 주문자 한 명입니다. 같은 요청자의 줄만 골라 주세요.\n"
                                    f"고른 요청자: {', '.join(sorted(who))}")
            return False
        dlg = FormDialog(self, reqs, self.index, self.board)
        if dlg.exec() != QDialog.Accepted:
            return False
        # exported = ordered: 요청 → 주문함, and 구분 follows the form each line went on
        self.board.mark_form([r.id for r in reqs], {r.id: k for r, k in zip(reqs, dlg.kinds)})
        self.refresh()
        self.changed.emit()
        show_saved_forms(self, dlg.saved_paths, len(reqs))
        return True

    def save(self, req: OrderRequest, send: bool, old_state: str = "", form: bool = False) -> None:
        self.board.save(req)
        if send:
            self._send([req])
        elif old_state and old_state != req.state:
            got = self.board.set_state(req.id, req.state)
            self._notify_requester(got)
        self.inspector_panel.set_wanted(False)
        self.refresh()
        if form:
            self.export_form([self.board.get(req.id)])

    def delete(self, req: OrderRequest | None) -> None:
        if req is None:
            return
        if confirm_delete(self, "주문 삭제", f"‘{req.item}’ 주문 기록을 삭제할까요?") != QMessageBox.Yes:
            return
        self.board.remove(req.id)
        self.inspector_panel.set_wanted(False)
        self.refresh()


def _won(rows) -> int:
    import re
    total = 0
    for h in rows:
        digits = re.sub(r"[^\d.]", "", h.price or "")
        try:
            total += int(float(digits)) if digits else 0
        except ValueError:
            pass
    return total


class OrderCard(Card):
    """Dashboard: the orders still open (요청 · 주문함). A Card: header pinned at the top."""
    open_order = Signal(str)
    open_tab = Signal()
    COLS = ["상태", "품목", "요청자 → 담당자", "요청일"]

    def __init__(self):
        super().__init__("진행 중인 주문", "모두 보기")
        self.action.connect(self.open_tab.emit)
        self.action_btn.setToolTip("주문 탭 열기")
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        compact_rows(self.table)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.cellClicked.connect(lambda r, _c: self.open_order.emit(self._ids[r]))
        self.add(self.table)
        self._ids: list[str] = []

    def set_board(self, board: OrderRequestBoard | None) -> None:
        self.setVisible(board is not None)
        reqs = [r for r in (board.requests() if board else []) if r.is_open][:8]
        self.set_count(len(reqs) if reqs else None)
        self.set_empty(not reqs, "진행 중인 주문이 없습니다", "", "", "shippingbox")
        self.table.setRowCount(len(reqs))
        self._ids = [r.id for r in reqs]
        for i, r in enumerate(reqs):
            vals = [r.state, f"{r.item}" + (f" ×{r.qty}" if r.qty not in ("", "1") else ""),
                    f"{r.requester} → {r.owner or '주문서'}" + (" · 새" if r.is_new else ""),
                    r.day[5:].replace("-", "/")]
            for c, v in enumerate(vals):
                it = status_item(v, STATE_TOKEN.get(r.state, "gray")) if c == 0 else QTableWidgetItem(v)
                if c == 3:
                    it.setFont(tokens.tabular(it.font()))
                self.table.setItem(i, c, it)
        self.table.setFixedHeight(self.table.horizontalHeader().height()
                                  + max(1, len(reqs)) * self.table.verticalHeader().defaultSectionSize() + 2)
