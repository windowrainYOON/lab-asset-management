"""Mail features: people in charge (담당자), the scheduled briefing and the order cart."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt, QTime
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QTimeEdit,
    QVBoxLayout, QWidget,
)

from ..core import settings
from .table_model import NUM_ALIGN, compact_rows
from .theme import icons, tokens
from ..core.project import Project
from ..core.services.mail_reports import ItemLine, briefing, item_line, order_requests, owners

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]


def ensure_mail_permission(parent) -> bool:
    """Make sure the signed-in Google account may send mail; sign in again if not."""
    from ..integrations import gmail
    from ..integrations.gdrive import drive
    from .cloud import run_blocking

    if gmail.can_send():
        return True
    if QMessageBox.question(
            parent, "메일 보내기 권한",
            "메일을 보내려면 Google 계정으로 한 번 더 로그인해 ‘Gmail로 메일 보내기’ 권한을 허용해야 합니다.\n"
            "메일은 로그인한 계정 이름으로 보내집니다. 지금 로그인할까요?") != QMessageBox.Yes:
        return False
    try:
        run_blocking(parent, drive.sign_in, "브라우저에서 로그인하고 메일 보내기 권한을 허용해 주세요…")
    except Exception as exc:  # noqa: BLE001
        QMessageBox.warning(parent, "Google 로그인", f"로그인하지 못했습니다.\n{exc}")
        return False
    if not gmail.can_send():
        QMessageBox.warning(parent, "메일 보내기 권한", "메일 보내기 권한이 허용되지 않았습니다. 로그인 화면에서 체크해 주세요.")
        return False
    return True


def send_mails(parent, mails: list[tuple[list[str], str, str, str]], what: str) -> bool:
    """mails: (to, subject, html, text). Shows the result. True if all were sent."""
    from ..integrations import gmail
    from .cloud import run_blocking

    if not mails or not ensure_mail_permission(parent):
        return False

    sent_ids: list[str] = []

    def work():
        for to, subject, html, text in mails:
            mid = gmail.send(to, subject, html, text)
            sent_ids.append(mid)
            _log_mail(what, to, mid)

    try:
        run_blocking(parent, work, f"{what} 메일을 보내는 중…")
    except Exception as exc:  # noqa: BLE001
        QMessageBox.warning(parent, what, f"메일을 보내지 못했습니다.\n{exc}")
        return False
    to = sorted({a for m in mails for a in m[0]})
    sender = gmail.sender_address()
    QMessageBox.information(parent, what, f"메일을 보냈습니다.\n받는 사람: {', '.join(to)}"
                            + (f"\n보낸 계정: {sender} (받은편지함에 없으면 보낸편지함과 스팸함을 확인하세요)" if sender else ""))
    return True


def _log_mail(what: str, to: list[str], message_id: str) -> None:
    """Every mail the app sends is noted in briefing.log (when, what, to whom, Gmail id)."""
    import logging
    log = logging.getLogger("briefing")
    if not log.handlers and not logging.getLogger().handlers:
        try:
            h = logging.FileHandler(str(settings.user_data_dir() / "briefing.log"))
            h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            log.addHandler(h)
            log.setLevel(logging.INFO)
        except OSError:
            return
    log.info("%s sent to %s (id %s)", what, ", ".join(to), message_id or "-")


# ---- members and people in charge ---------------------------------------------
class MembersDialog(QDialog):
    """Lab members with their email. Owners, order contacts and event alerts pick from this list."""

    def __init__(self, project: Project, parent=None):
        super().__init__(parent)
        self.project = project
        self.setWindowTitle("구성원 관리")
        self.resize(560, 460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("구성원을 추가하고 이메일을 적어 두면 담당자 지정, 주문 요청, 일정 알림에서 고를 수 있습니다.\n"
                             "매니저는 앱을 열면 통합 대시보드를, 다른 구성원은 자기 대시보드를 봅니다."))
        members = project.members()
        self._extra = {(m.get("name") or ""): {k: m[k] for k in ("color",) if m.get(k)} for m in members}
        self.table = QTableWidget(len(members), 4)
        self.table.setHorizontalHeaderLabels(["이름", "이메일", "영문 이름 (랩비 표)", "매니저"])
        compact_rows(self.table)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 160)
        for r, m in enumerate(members):
            self.table.setItem(r, 0, QTableWidgetItem(m.get("name", "")))
            self.table.setItem(r, 1, QTableWidgetItem(m.get("email", "")))
            self.table.setItem(r, 2, QTableWidgetItem(m.get("english", "")))
            self.table.setItem(r, 3, self._manager_item(bool(m.get("manager"))))
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        add = icons.set_icon(QPushButton("구성원 추가"), "plus")
        add.clicked.connect(self._add)
        rm = QPushButton("선택 구성원 빼기")  # nothing is saved until 저장, so no alert
        rm.setObjectName("destructive")
        icons.set_icon(rm, "trash")
        rm.clicked.connect(self._remove)
        # Delete never takes the trailing slot and stays apart from the safe action
        row.addWidget(rm)
        row.addStretch(1)
        row.addWidget(add)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        if not members:
            self._add()

    def _add(self) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(""))
        self.table.setItem(r, 1, QTableWidgetItem(""))
        self.table.setItem(r, 2, QTableWidgetItem(""))
        self.table.setItem(r, 3, self._manager_item(False))
        self.table.setCurrentCell(r, 0)
        self.table.editItem(self.table.item(r, 0))

    @staticmethod
    def _manager_item(on: bool) -> QTableWidgetItem:
        it = QTableWidgetItem("")
        it.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        it.setCheckState(Qt.Checked if on else Qt.Unchecked)
        it.setToolTip("켜면 이 사람이 앱을 열 때 통합 대시보드가 열립니다 (통합 | 나 전환 가능)")
        return it

    def _remove(self) -> None:
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)

    def _save(self) -> None:
        out = []
        for r in range(self.table.rowCount()):
            name = (self.table.item(r, 0).text() if self.table.item(r, 0) else "").strip()
            email = (self.table.item(r, 1).text() if self.table.item(r, 1) else "").strip()
            if not name and not email:
                continue
            if not name:
                QMessageBox.warning(self, "구성원 관리", f"{r + 1}번째 줄에 이름을 적어 주세요.")
                return
            if email and not EMAIL_RE.match(email):
                QMessageBox.warning(self, "구성원 관리", f"{name}님의 이메일 주소가 올바르지 않습니다: {email}")
                return
            eng = (self.table.item(r, 2).text() if self.table.item(r, 2) else "").strip()
            mgr = self.table.item(r, 3)
            row = {"name": name, "email": email, "english": eng,
                   "manager": bool(mgr and mgr.checkState() == Qt.Checked)}
            row.update(self._extra.get(name, {}))
            out.append(row)
        self.project.set_members(out)
        self.accept()


def member_combo(project: Project, current: dict | None, none_label: str = "(없음)") -> QComboBox:
    """A picker of lab members; keeps an older owner who is not (or no longer) a member."""
    combo = QComboBox()
    combo.addItem(none_label, {})
    for m in project.members():
        combo.addItem(f"{m['name']} <{m['email']}>" if m.get("email") else m["name"], m)
    if current and (current.get("name") or current.get("email")):
        for i in range(combo.count()):
            d = combo.itemData(i) or {}
            if d and d.get("email", "").lower() == current.get("email", "").lower() and d.get("name") == current.get("name"):
                combo.setCurrentIndex(i)
                break
        else:
            combo.addItem(f"{current.get('name', '')} <{current.get('email', '')}> (구성원 아님)", current)
            combo.setCurrentIndex(combo.count() - 1)
    return combo


class OwnersDialog(QDialog):
    """담당자 for every category (= every Excel file) and the order folder, picked from the members."""

    def __init__(self, project: Project, parent=None, focus_category: int | None = None):
        super().__init__(parent)
        self.project = project
        self.setWindowTitle("담당자 지정")
        self.resize(660, 520)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("엑셀 파일(카테고리)마다 구성원 중에서 담당자를 고릅니다. 주문 요청 메일과 데일리 브리핑의 ‘처리할 주문’이 담당자에게 갑니다.\n"
                             "‘주문 폴더’ 담당자는 담당자가 없는 품목의 주문 요청을 받습니다."))
        self.cats = project.categories()
        self.table = QTableWidget(len(self.cats) + 1, 2)
        self.table.setHorizontalHeaderLabels(["카테고리 (파일)", "담당자"])
        compact_rows(self.table)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._fill(focus_category)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        members_btn = icons.set_icon(QPushButton("구성원 관리…"), "person.crop.circle")
        members_btn.clicked.connect(self._members)
        fill = QPushButton("선택한 줄의 담당자를 모두에 적용")
        fill.clicked.connect(self._fill_all)
        row.addWidget(members_btn)
        row.addWidget(fill)
        row.addStretch(1)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _fill(self, focus: int | None = None, keep: list | None = None) -> None:
        self.combos: list[QComboBox] = []
        rows = [("📦 주문 폴더 (담당자 없는 품목)", self.project.order_contact())] + \
               [(c.name, self.project.owner(c.id)) for c in self.cats]
        for r, (label, cur) in enumerate(rows):
            it = QTableWidgetItem(label)
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.table.setItem(r, 0, it)
            combo = member_combo(self.project, keep[r] if keep else cur)
            self.table.setCellWidget(r, 1, combo)
            self.combos.append(combo)
            if r > 0 and self.cats[r - 1].id == focus:
                self.table.setCurrentCell(r, 1)

    def _members(self) -> None:
        keep = [c.currentData() for c in self.combos]
        if MembersDialog(self.project, self).exec():
            self._fill(keep=keep)

    def _fill_all(self) -> None:
        r = max(self.table.currentRow(), 0)
        value = self.combos[r].currentData()
        for c in self.combos:
            idx = next((i for i in range(c.count()) if c.itemData(i) == value), 0)
            c.setCurrentIndex(idx)

    def _save(self) -> None:
        contact = self.combos[0].currentData() or {}
        if contact != self.project.order_contact():
            self.project.set_order_contact(contact)
        for cat, combo in zip(self.cats, self.combos[1:]):
            o = combo.currentData() or {}
            if self.project.owner(cat.id) != o:
                self.project.set_owner(cat.id, o.get("name", ""), o.get("email", ""))
        self.accept()


# ---- scheduled briefing ------------------------------------------------------------
class BriefingDialog(QDialog):
    """설정 → 데일리 브리핑 (components/SettingsPane): when, what and to whom. Saved on 저장."""

    def __init__(self, project: Project, parent=None, drive_mode: bool = True, sources=None):
        super().__init__(parent)
        from ..core.people import is_manager
        from ..core.services.ops_briefing import LATE_LIMITS, PARTS, config, recipients
        from ..integrations import schedule_mac
        from .appearance_dialog import _note
        from .inset import InsetGroup, inset_title
        from .schedule_view import TimeSelect
        from .widgets import Switch

        self.project = project
        self.sources = sources or (lambda: {})
        self._cache = None
        self.cfg = config(project.briefing())
        self.setWindowTitle("데일리 브리핑")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        m = tokens.space("margin")
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(tokens.space("gap-tight"))
        lay.addWidget(_note("아침마다 사람마다 한 통씩, 그날 챙길 것을 모아 메일로 보냅니다."))
        lay.addSpacing(tokens.space("gap-group"))

        # 보내기
        lay.addWidget(inset_title("보내기"))
        g = InsetGroup()
        self.enabled = Switch()
        self.enabled.setChecked(bool(self.cfg.get("enabled")))
        g.add_row("정해진 시간에 자동으로 보내기", self.enabled)
        self.time = TimeSelect()
        self.time.setTime(QTime.fromString(self.cfg.get("time", "08:00"), "HH:mm"))
        g.add_row("보낼 시각", self.time)
        days = QHBoxLayout()
        days.setSpacing(tokens.space("gap-tight") // 2)
        self.days = []
        for i, d in enumerate(WEEKDAYS):
            btn = QPushButton(d)
            btn.setCheckable(True)
            btn.setChecked(i in self.cfg.get("weekdays", []))
            btn.setFixedWidth(tokens.space("control-md"))
            self.days.append(btn)
            days.addWidget(btn)
        holder = QWidget()
        holder.setLayout(days)
        days.setContentsMargins(0, 0, 0, 0)
        g.add_row("요일", holder)
        self.late = QComboBox()
        for k, label in LATE_LIMITS:
            self.late.addItem(label, k)
        self.late.setCurrentIndex(max(0, self.late.findData(self.cfg.get("late_limit", "10:00"))))
        g.add_row("늦게 켜졌을 때", self.late)
        self.here = Switch()
        self.here.setChecked(schedule_mac.installed())
        self.here.setEnabled(schedule_mac.supported() and drive_mode)
        g.add_row("이 Mac에서 보내기", self.here)
        lay.addWidget(g)
        last = self.cfg.get("last_sent")
        lay.addWidget(_note((f"마지막 발송: {last}. " if last else "")
                            + "앱이 꺼져 있어도 이 Mac이 켜져 있으면 보냅니다. 잠자고 있었다면 깨어날 때 보내고, "
                              "위 한도가 지나면 그날은 건너뜁니다. 보내는 Mac은 한 대만 켜 두세요."))
        lay.addSpacing(tokens.space("gap-group"))

        # 담을 내용
        lay.addWidget(inset_title("담을 내용"))
        g = InsetGroup()
        self.parts = {}
        for key, label, hint in PARTS:
            sw = Switch()
            sw.setChecked(bool(self.cfg["parts"].get(key, True)))
            self.parts[key] = sw
            sub = tokens.color("label-secondary").name()
            lab = QLabel(f"<b>{label}</b>  <span style='color:{sub}'>{hint}</span>" if hint else label)
            lab.setWordWrap(True)
            g.add_row(lab, sw)
        lay.addWidget(g)
        lay.addWidget(_note("매니저 칸은 구성원 관리에서 매니저로 표시한 사람에게만 갑니다. 재고는 처리할 주문 안에만 나옵니다."))
        lay.addSpacing(tokens.space("gap-group"))

        # 받는 사람
        lay.addWidget(inset_title("받는 사람"))
        g = InsetGroup()
        off = {x.lower() for x in self.cfg.get("off") or []}
        members = project.members()
        self.people = []
        for p in recipients(project):
            sw = Switch()
            sw.setChecked(p["email"].lower() not in off)
            tag = " · 매니저" if is_manager(members, p["name"]) else ""
            g.add_row(f"{p['name']}{tag}", sw)
            self.people.append((p, sw))
        if not self.people:
            g.add_row("아직 없음 · 구성원과 이메일을 먼저 등록하세요", QWidget())
        self.skip = Switch()
        self.skip.setChecked(bool(self.cfg.get("skip_empty")))
        g.add_row("내 것이 없으면 보내지 않기", self.skip)
        lay.addWidget(g)

        row = QHBoxLayout()
        self.who = QComboBox()
        for p, _sw in self.people:
            self.who.addItem(p["name"], p["email"])
        preview = QPushButton("미리 보기")
        preview.clicked.connect(self._preview)
        test = QPushButton("나에게 시험 발송")
        test.clicked.connect(self._send_test)
        row.addWidget(self.who)
        row.addWidget(preview)
        row.addWidget(test)
        row.addStretch(1)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        save = QPushButton("저장")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self._save)
        row.addWidget(cancel)
        row.addWidget(save)
        lay.addSpacing(tokens.space("gap-group"))
        lay.addLayout(row)

    def _current(self) -> dict:
        cfg = dict(self.cfg)
        cfg.update({"enabled": self.enabled.isChecked(), "time": self.time.time().toString("HH:mm"),
                    "weekdays": [i for i, b in enumerate(self.days) if b.isChecked()],
                    "late_limit": self.late.currentData() or "",
                    "skip_empty": self.skip.isChecked(),
                    "parts": {k: sw.isChecked() for k, sw in self.parts.items()},
                    "off": [p["email"] for p, sw in self.people if not sw.isChecked()]})
        return cfg

    def _src(self) -> dict:
        if self._cache is None:
            self._cache = self.sources() or {}
        return self._cache

    def _mails(self, only: str | None = None, force: bool = False) -> list[tuple[list[str], str, str, str]]:
        from ..core.services.ops_briefing import all_mails
        return all_mails(self.project, only=only, cfg=self._current(), force=force, **self._src())

    def _preview(self) -> None:
        email = self.who.currentData()
        if not email:
            return
        mails = self._mails(only=email)
        if not mails:
            QMessageBox.information(self, "미리 보기", f"오늘은 {self.who.currentText()}님에게 보낼 내용이 없습니다.")
            return
        show_html(self, f"미리 보기 · {self.who.currentText()}", mails[0][2])

    def _my_email(self) -> str:
        from ..core import people
        me = people.current_user()
        m = people.member(self.project.members(), me) if me else None
        return (m or {}).get("email", "")

    def _send_test(self) -> None:
        email = self._my_email()
        if not email:
            QMessageBox.information(self, "데일리 브리핑", "이 Mac의 사용자를 고르고, 구성원 관리에서 내 이메일을 적어 주세요.")
            return
        mails = self._mails(only=email, force=True)  # a test always goes out, even with nothing in it
        if not mails:
            QMessageBox.information(self, "데일리 브리핑", f"{email} 주소가 받는 사람 목록에 없습니다.")
            return
        send_mails(self, mails, "데일리 브리핑 (시험)")

    def _save(self) -> None:
        from ..integrations import schedule_mac

        cfg = self._current()
        if cfg["enabled"] and not cfg["weekdays"]:
            QMessageBox.warning(self, "데일리 브리핑", "요일을 하나 이상 고르세요.")
            return
        self.project.set_briefing(cfg)
        if schedule_mac.supported():
            try:
                if cfg["enabled"] and self.here.isChecked():
                    if not ensure_mail_permission(self):
                        return
                    schedule_mac.install(cfg["time"], cfg["weekdays"])
                elif schedule_mac.installed():
                    schedule_mac.uninstall()
            except OSError as exc:
                QMessageBox.warning(self, "데일리 브리핑", f"자동 실행을 설정하지 못했습니다.\n{exc}")
                return
        self.accept()


def migrate_briefing(project: Project) -> bool:
    """An old 운영 브리핑 schedule becomes the 데일리 브리핑 at weekdays 8:00 (user, 2026-12-03);
    the Mac's automatic run moves with it. True when something changed."""
    from ..core.services.ops_briefing import VERSION, config
    from ..integrations import schedule_mac

    raw = project.briefing()
    if raw.get("v") == VERSION:
        return False
    cfg = config(raw)
    project.set_briefing(cfg)
    if schedule_mac.supported() and schedule_mac.installed() and cfg.get("enabled"):
        try:
            schedule_mac.install(cfg["time"], cfg["weekdays"])
        except OSError:
            pass
    return True


def show_html(parent, title: str, html: str) -> None:
    from PySide6.QtWidgets import QTextBrowser
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.resize(900, 620)
    lay = QVBoxLayout(dlg)
    view = QTextBrowser()
    view.setHtml(html)
    lay.addWidget(view)
    bb = QDialogButtonBox(QDialogButtonBox.Close)
    bb.rejected.connect(dlg.reject)
    lay.addWidget(bb)
    dlg.exec()


# ---- cart -----------------------------------------------------------------------------
class Cart:
    """Items picked for an order request. Lines are snapshots, so they survive a folder reload."""

    def __init__(self):
        self.lines: list[ItemLine] = []

    def __len__(self) -> int:
        return len(self.lines)

    def add(self, project: Project, item_ids: list[int]) -> int:
        added = 0
        have = {(ln.category, ln.name, ln.catalog) for ln in self.lines}
        cache: dict = {}
        for iid in item_ids:
            item = project.item(iid)
            if item is None:
                continue
            ln = item_line(project, project.category(item.category_id), item, cache)
            if (ln.category, ln.name, ln.catalog) in have:
                continue
            ln.request_qty = "1"
            self.lines.append(ln)
            have.add((ln.category, ln.name, ln.catalog))
            added += 1
        return added

    def refresh_owners(self, project: Project) -> None:
        """Owner of each line's category; the order folder's contact when it has none."""
        by_name = {c.name: project.owner(c.id) for c in project.categories()}
        fallback = project.order_contact()
        for ln in self.lines:
            o = by_name.get(ln.category) or fallback
            ln.owner_name, ln.owner_email = o.get("name", ""), o.get("email", "")


class CartDialog(QDialog):
    COLS = ["이름", "제조사", "Cat#", "요청 수량", "마지막 주문일", "카테고리", "담당자"]

    def __init__(self, project: Project, cart: Cart, parent=None, on_sent=None):
        super().__init__(parent)
        self.project = project
        self.cart = cart
        self.on_sent = on_sent  # (lines, requester, note, mailed): recorded in 주문 요청
        self.cart.refresh_owners(project)
        self.setWindowTitle(f"장바구니 · {len(cart)}개")
        self.resize(980, 520)
        lay = QVBoxLayout(self)
        hint = QLabel("요청 수량을 정하고 ‘주문 만들기’로 주문 탭에 요청을 올리거나, ‘주문서 내보내기…’로 "
                      "랩 주문서(.docx)를 만듭니다. 담당자가 없는 품목도 요청으로 올라가요 (주문서 대기). "
                      "줄을 고르면 고른 줄만 내보냅니다.")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        compact_rows(self.table, numeric=(3,))  # 요청 수량
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        lay.addWidget(self.table, 1)
        self._fill()
        row = QHBoxLayout()
        rm = icons.set_icon(QPushButton("선택 빼기"), "xmark")
        rm.clicked.connect(self._remove)
        clear = QPushButton("모두 비우기")
        clear.clicked.connect(self._clear)
        owner_btn = QPushButton("담당자 지정…")
        owner_btn.clicked.connect(self._owners)
        row.addWidget(rm)
        row.addWidget(clear)
        row.addWidget(owner_btn)
        row.addStretch(1)
        lay.addLayout(row)
        form = QFormLayout()
        # 요청자 = this Mac's user (people.me), picked from the members (2026-12-10: no typed name)
        from ..core import people
        self.requester = QComboBox()
        self.requester.setEditable(True)
        names = people.names(project.members())
        mine = people.me()
        for n in ([mine] if mine and mine not in names else []) + names:
            self.requester.addItem(n)
        self.requester.setCurrentText(mine or "")
        self.requester.lineEdit().setPlaceholderText("요청자를 고르세요")
        form.addRow("요청자", self.requester)
        self.note = QLineEdit()
        self.note.setPlaceholderText("선택: 급한 이유, 배송 위치 등")
        form.addRow("메모", self.note)
        self.mail = QCheckBox("담당자에게 메일도 보내기")
        self.mail.setChecked(False)
        self.mail.setToolTip("끄면 주문 탭에만 올라갑니다. 담당자가 없는 품목은 메일 없이 올라가요.")
        form.addRow("", self.mail)
        lay.addLayout(form)
        # [닫기] [주문서 내보내기…] [주문 요청 보내기]: the primary stays at the trailing end
        bb = QHBoxLayout()
        bb.addStretch(1)
        close = QPushButton("닫기")
        close.clicked.connect(self._close)
        self.export_btn = QPushButton("주문서 내보내기…")
        self.export_btn.setToolTip("랩 주문서(.docx)로 내보냅니다. 개인·공용 주문서를 따로 만들고, 내보낸 품목은 주문 탭에 ‘주문함’으로 기록됩니다.")
        self.export_btn.clicked.connect(self._export)
        self.send_btn = QPushButton("주문 만들기")
        self.send_btn.setObjectName("primary")
        self.send_btn.setDefault(True)
        self.send_btn.clicked.connect(self._send)
        for b in (close, self.export_btn, self.send_btn):
            bb.addWidget(b)
        lay.addLayout(bb)

    def _fill(self) -> None:
        self.table.setRowCount(len(self.cart.lines))
        for r, ln in enumerate(self.cart.lines):
            owner = f"{ln.owner_name} <{ln.owner_email}>" if ln.owner_email else "담당자 없음"
            values = [ln.name, ln.company, ln.catalog, ln.request_qty, ln.last_order or "기록 없음", ln.category, owner]
            for c, v in enumerate(values):
                it = QTableWidgetItem(v)
                if c != 3:
                    it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                else:
                    it.setToolTip("요청할 수량 (예: 2, 3 box)")
                    it.setTextAlignment(NUM_ALIGN)
                if c == 6 and not ln.owner_email:  # warning: symbol plus the words, not color alone
                    it.setIcon(icons.icon("exclamationmark.triangle", tokens.text("orange", large=True)))
                self.table.setItem(r, c, it)
        self.setWindowTitle(f"장바구니 · {len(self.cart)}개")

    def _sync_qty(self) -> None:
        for r, ln in enumerate(self.cart.lines):
            ln.request_qty = self.table.item(r, 3).text().strip()

    @staticmethod
    def _manager_item(on: bool) -> QTableWidgetItem:
        it = QTableWidgetItem("")
        it.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        it.setCheckState(Qt.Checked if on else Qt.Unchecked)
        it.setToolTip("켜면 이 사람이 앱을 열 때 통합 대시보드가 열립니다 (통합 | 나 전환 가능)")
        return it

    def _remove(self) -> None:
        self._sync_qty()
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            del self.cart.lines[r]
        self._fill()

    def _clear(self) -> None:
        self.cart.lines.clear()
        self._fill()

    def _owners(self) -> None:
        self._sync_qty()
        if OwnersDialog(self.project, self).exec():
            self.cart.refresh_owners(self.project)
            self._fill()

    def _close(self) -> None:
        self._sync_qty()
        self.reject()

    def _order_board(self):
        """The 주문 요청 board of the open data folder (the main window's session), if any."""
        win = self.parent()
        session = getattr(win, "session", None)
        return getattr(session, "order_requests", None) if session else None

    def _export(self) -> None:
        """장바구니 → 랩 주문서: 개인 and 공용 lines on their own forms; the lines become 주문함
        orders in the 주문 tab and leave the cart (user, 2026-12-08)."""
        from ..core import order_form
        from ..core.order_requests import from_form_lines
        from .orders_view import FormDialog, email_of, show_saved_forms
        self._sync_qty()
        if not self.cart.lines:
            return
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        picked = [self.cart.lines[r] for r in rows] if rows else list(self.cart.lines)
        requester = self.requester.currentText().strip()
        if not requester:
            QMessageBox.warning(self, "주문서", "요청자를 골라 주세요. 주문서의 주문자 성명이 됩니다.")
            return
        note = self.note.text().strip()
        dlg = FormDialog(self, lines=order_form.cart_lines(picked, note), requester=requester)
        if dlg.exec() != QDialog.Accepted:
            return
        who = dlg.who.text().strip() or requester
        board = self._order_board()
        recorded = 0
        if board is not None:
            try:
                for req in from_form_lines(picked, dlg.lines, who, email_of(self.project, who), note):
                    board.save(req)
                    recorded += 1
            except Exception as exc:  # noqa: BLE001  the forms are saved; only the record failed
                QMessageBox.warning(self, "주문서", f"주문서는 저장했지만 주문 탭에 기록하지 못했습니다.\n{exc}")
            page = getattr(self.parent(), "orders_page", None)
            if page is not None:
                page.refresh()
        show_saved_forms(self, dlg.saved_paths, recorded)
        gone = {id(ln) for ln in picked}
        self.cart.lines[:] = [ln for ln in self.cart.lines if id(ln) not in gone]
        self._fill()
        if not self.cart.lines:
            self.accept()

    def _send(self) -> None:
        """주문 만들기 (2026-12-10, same as 새 주문): every line becomes a 요청 in the 주문 tab. A line with no
        담당자 still goes in (주문서 대기); mail goes out only when ‘메일도 보내기’ is on."""
        self._sync_qty()
        if not self.cart.lines:
            return
        bad = [ln.name for ln in self.cart.lines if not ln.request_qty]
        if bad:
            QMessageBox.warning(self, "주문 만들기", "요청 수량을 적어 주세요: " + ", ".join(bad[:5]))
            return
        requester = self.requester.currentText().strip()
        if not requester:
            QMessageBox.warning(self, "주문 만들기", "요청자를 골라 주세요.")
            return
        note = self.note.text().strip()
        mail = self.mail.isChecked()
        if mail:
            with_owner = [ln for ln in self.cart.lines if ln.owner_email]
            reqs = order_requests(with_owner, requester, note) if with_owner else {}
            mails = [([email], *body) for email, body in reqs.items()]
            if mails and not send_mails(self, mails, "주문 요청"):
                return
        if self.on_sent is not None:
            try:
                self.on_sent(list(self.cart.lines), requester, note, mail)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "주문 만들기", f"주문 탭에 기록하지 못했습니다.\n{exc}")
                return
        self.cart.lines.clear()
        self.accept()
