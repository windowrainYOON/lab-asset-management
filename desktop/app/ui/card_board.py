"""CardBoard: dashboard cards a person can move, hide, add back and resize (2026-12-16).

Columns follow the window (3, 2 when narrow, 1 when very narrow); a card is 1–3 columns wide
and 1–3 rows tall (one row = ROW_H). The height is fixed: a longer card scrolls inside.
편집 turns on editing: drag a card to move it, drag its bottom-right corner to resize it
(snaps to columns × rows), ⊖ hides it, '＋ 카드 추가' puts a hidden one back, 완료 saves.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QMimeData, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QDrag, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from ..core import dash_layout
from .theme import tokens

ROW_H = 200
MIME = "application/x-asset-manager-card"
GRIP = 18       # the resize corner
HIDE = 18       # the ⊖ button


class _Overlay(QWidget):
    """Edit mode only: covers a tile, catches the mouse (the card itself is not clickable while
    editing) and draws the dashed frame, ⊖, the size chip and the resize corner."""

    def __init__(self, tile: "_Tile"):
        super().__init__(tile)
        self.tile = tile
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.over = False
        self._press: QPoint | None = None
        self._resize: tuple[QPoint, int, int] | None = None

    def _hide_rect(self) -> QRect:
        return QRect(6, 6, HIDE, HIDE)

    def _grip_rect(self) -> QRect:
        return QRect(self.width() - GRIP - 4, self.height() - GRIP - 4, GRIP, GRIP)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        t = self.tile
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        rad = tokens.radius("radius-group")
        resizing = self._resize is not None
        if t.card.isHidden():  # nothing to show right now: still placeable while editing
            p.setPen(tokens.text("label-secondary", "region-box"))
            p.drawText(self.rect(), Qt.AlignCenter, f"{t.title}\n(지금은 보여 줄 내용이 없음)")
        pen = QPen(tokens.color("accent") if (self.over or resizing) else tokens.color("label-tertiary"))
        pen.setWidthF(2 if (self.over or resizing) else 1)
        if not (self.over or resizing):
            pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, rad, rad)
        # ⊖
        h = QRectF(self._hide_rect())
        p.setPen(Qt.NoPen)
        p.setBrush(tokens.color("red"))
        p.drawEllipse(h)
        pen = QPen(tokens.on_color("red"))
        pen.setWidthF(2)
        p.setPen(pen)
        p.drawLine(h.left() + 5, h.center().y(), h.right() - 5, h.center().y())
        # size chip, bottom right next to the resize corner (the card's own links stay visible)
        text = f"{t.w}칸 × {t.h}단"
        fm = p.fontMetrics()
        cw = fm.horizontalAdvance(text) + 14
        chip = QRectF(self.width() - cw - GRIP - 10, self.height() - 26, cw, 20)
        p.setPen(Qt.NoPen)
        p.setBrush(tokens.accent_fill() if resizing else tokens.mix(tokens.color("region-box"),
                                                                       tokens.color("label"), 0.1))
        p.drawRoundedRect(chip, 10, 10)
        p.setPen(tokens.on_accent_fill() if resizing else tokens.text("label-secondary", "region-box"))
        p.drawText(chip, Qt.AlignCenter, text)
        # resize corner: two short diagonal strokes
        g = QRectF(self._grip_rect())
        pen = QPen(tokens.color("label-secondary"))
        pen.setWidthF(1.6)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawLine(g.right(), g.top() + 4, g.left() + 4, g.bottom())
        p.drawLine(g.right(), g.top() + 10, g.left() + 10, g.bottom())

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        pos = e.position().toPoint()
        if self._resize is not None:
            start, w0, h0 = self._resize
            d = pos - start
            board = self.tile.board
            col = board.col_width() + board.gap
            w = max(1, min(board.cols, w0 + round(d.x() / col)))
            h = max(1, min(dash_layout.MAX_H, h0 + round(d.y() / (ROW_H + board.gap))))
            if (w, h) != (self.tile.w, self.tile.h):
                board.resize_card(self.tile.key, w, h)
            return
        if self._press is not None and (pos - self._press).manhattanLength() > 6:
            self._press = None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME, self.tile.key.encode())
            drag.setMimeData(mime)
            drag.setPixmap(self.tile.grab().scaledToWidth(min(240, self.tile.width()), Qt.SmoothTransformation))
            drag.exec(Qt.MoveAction)
            return
        self.setCursor(Qt.SizeFDiagCursor if self._grip_rect().contains(pos)
                       else Qt.PointingHandCursor if self._hide_rect().contains(pos) else Qt.OpenHandCursor)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() != Qt.LeftButton:
            return
        pos = e.position().toPoint()
        if self._hide_rect().contains(pos):
            self.tile.board.hide_card(self.tile.key)
        elif self._grip_rect().contains(pos):
            self._resize = (pos, self.tile.w, self.tile.h)
            self.update()
        else:
            self._press = pos

    def mouseReleaseEvent(self, _e) -> None:  # noqa: N802
        self._press = None
        if self._resize is not None:
            self._resize = None
            self.update()

    def dragEnterEvent(self, e) -> None:  # noqa: N802
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()
            self.over = bytes(e.mimeData().data(MIME)).decode() != self.tile.key
            self.update()

    def dragLeaveEvent(self, _e) -> None:  # noqa: N802
        self.over = False
        self.update()

    def dropEvent(self, e) -> None:  # noqa: N802
        self.over = False
        self.update()
        src = bytes(e.mimeData().data(MIME)).decode()
        e.acceptProposedAction()
        self.tile.board.move_card(src, self.tile.key)


class _Tile(QFrame):
    """One card on the board: a fixed-height box that scrolls the card inside."""

    def __init__(self, board: "CardBoard", key: str, title: str, card: QWidget):
        super().__init__()
        self.board, self.key, self.title, self.card = board, key, title, card
        self.w = self.h = 1
        self.setObjectName("card")           # the tile is the card's box now
        card.setObjectName("boardCard")      # the card inside draws no box of its own
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("boardScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(card)
        lay.addWidget(self.scroll)
        self.overlay = _Overlay(self)
        self.overlay.hide()
        card.installEventFilter(self)

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802
        if obj is self.card and ev.type() in (QEvent.ShowToParent, QEvent.HideToParent):
            self.board.schedule_layout()
        return False

    def set_size(self, w: int, h: int, cols: int) -> None:
        self.w, self.h = w, h
        self.setFixedHeight(h * ROW_H + (h - 1) * self.board.gap)
        self.overlay.update()

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        self.overlay.setGeometry(self.rect())


class CardBoard(QWidget):
    """The cards of one dashboard page. `page` names it in the saved layouts ('me' | 'lab')."""
    edited = Signal()

    def __init__(self, page: str, parent=None):
        super().__init__(parent)
        self.page = page
        self.project = None
        self.person = ""
        self.gap = tokens.space("region-box-gap")
        self.cols = 3
        self.editing = False
        self.tiles: dict[str, _Tile] = {}
        self.defaults: list[dict] = []
        self.order: list[dict] = []
        self.pinned: list[tuple[str, str, QWidget, QPushButton]] = []
        self._pending = False

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(tokens.space("gap-section"))
        self.hint = QLabel("편집 중 — 카드를 끌어 옮기고, 오른쪽 아래 귀퉁이를 끌어 크기(가로 칸 · 세로 단)를 바꿉니다. "
                           "⊖ 는 숨기기. 완료를 누르면 저장됩니다.")
        self.hint.setObjectName("muted")
        self.hint.setWordWrap(True)
        self.hint.hide()
        v.addWidget(self.hint)
        self.grid = QGridLayout()
        self.grid.setSpacing(self.gap)
        v.addLayout(self.grid)
        self.pin_box = QVBoxLayout()
        self.pin_box.setSpacing(tokens.space("space-2"))
        v.addLayout(self.pin_box)

        # the header buttons: 편집 | ＋ 카드 추가 · 기본값으로 · 완료
        self.bar = QWidget()
        b = QHBoxLayout(self.bar)
        b.setContentsMargins(0, 0, 0, 0)
        b.setSpacing(tokens.space("space-2"))
        self.edit_btn = QPushButton("편집")
        self.add_btn = QPushButton("＋ 카드 추가")
        self.reset_btn = QPushButton("기본값으로")
        self.done_btn = QPushButton("완료")
        self.done_btn.setObjectName("primary")
        for w in (self.add_btn, self.reset_btn, self.done_btn, self.edit_btn):
            b.addWidget(w)
        self.edit_btn.clicked.connect(lambda: self.set_editing(True))
        self.done_btn.clicked.connect(lambda: self.set_editing(False))
        self.reset_btn.clicked.connect(self.reset)
        self.add_btn.clicked.connect(self._add_menu)
        self._sync_bar()

    # -- building ------------------------------------------------------------------------------
    def add_card(self, key: str, title: str, card: QWidget, w: int = 1, h: int = 1) -> None:
        self.tiles[key] = _Tile(self, key, title, card)
        self.defaults.append({"key": key, "w": w, "h": h})
        self.order = dash_layout.merge(self.defaults, self.order)
        self.relayout()

    def add_pinned(self, key: str, title: str, widget: QWidget) -> None:
        """A part below the cards that stays at the bottom: it can only be hidden (자산 관리)."""
        btn = QPushButton(f"⊖ {title} 숨기기")
        btn.setObjectName("plain")
        btn.clicked.connect(lambda: self.hide_card(key))
        btn.hide()
        self.pin_box.addWidget(btn, 0, Qt.AlignLeft)
        self.pin_box.addWidget(widget)
        self.pinned.append((key, title, widget, btn))
        self.defaults.append({"key": key, "w": 3, "h": 1})
        self.order = dash_layout.merge(self.defaults, self.order)
        self.relayout()

    def set_owner(self, project, person: str) -> None:
        """Whose layout this is: read it from the shared settings."""
        self.project, self.person = project, person or ""
        self.order = dash_layout.merge(self.defaults, dash_layout.load(project, self.person, self.page))
        self.relayout()

    # -- state ---------------------------------------------------------------------------------
    def _entry(self, key: str) -> dict:
        return next(c for c in self.order if c["key"] == key)

    def hidden_titles(self) -> list[tuple[str, str]]:
        names = {k: t.title for k, t in self.tiles.items()} | {k: title for k, title, _w, _b in self.pinned}
        return [(c["key"], names[c["key"]]) for c in self.order if c["hidden"]]

    def hide_card(self, key: str) -> None:
        self._entry(key)["hidden"] = True
        self.relayout()

    def show_card(self, key: str) -> None:
        self._entry(key)["hidden"] = False
        self.relayout()

    def move_card(self, src: str, dst: str) -> None:
        """Put src where dst is (dst and the cards after it move one place on)."""
        if src == dst or src not in self.tiles or dst not in self.tiles:
            return
        item = self._entry(src)
        self.order.remove(item)
        self.order.insert(self.order.index(self._entry(dst)), item)
        self.relayout()

    def resize_card(self, key: str, w: int, h: int) -> None:
        e = self._entry(key)
        e["w"], e["h"] = w, h
        self.relayout()

    def reset(self) -> None:
        self.order = dash_layout.merge(self.defaults, None)
        self.relayout()

    def set_editing(self, on: bool) -> None:
        if self.editing and not on:  # 완료: save
            default = dash_layout.merge(self.defaults, None)
            dash_layout.save(self.project, self.person, self.page, None if self.order == default else self.order)
            self.edited.emit()
        self.editing = on
        self._sync_bar()
        self.relayout()

    def _sync_bar(self) -> None:
        self.edit_btn.setVisible(not self.editing)
        for w in (self.add_btn, self.reset_btn, self.done_btn):
            w.setVisible(self.editing)
        self.hint.setVisible(self.editing)
        n = len(self.hidden_titles()) if self.order else 0
        self.add_btn.setText(f"＋ 카드 추가 ({n})" if n else "＋ 카드 추가")

    def _add_menu(self) -> None:
        menu = QMenu(self)
        hidden = self.hidden_titles()
        if not hidden:
            menu.addAction("숨긴 카드가 없습니다").setEnabled(False)
        for key, title in hidden:
            menu.addAction(title, lambda k=key: self.show_card(k))
        menu.exec(self.add_btn.mapToGlobal(QPoint(0, self.add_btn.height())))

    # -- layout --------------------------------------------------------------------------------
    def col_width(self) -> float:
        return (self.width() - (self.cols - 1) * self.gap) / max(1, self.cols)

    def schedule_layout(self) -> None:
        if not self._pending:
            self._pending = True
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self, self.relayout)

    def relayout(self) -> None:
        self._pending = False
        for t in self.tiles.values():
            self.grid.removeWidget(t)
        for r in range(self.grid.rowCount()):
            self.grid.setRowMinimumHeight(r, 0)
        shown = []
        for c in self.order:
            t = self.tiles.get(c["key"])
            if t is None:
                continue
            if t.parent() is None:  # first time: give it a parent before showing (else it opens as a window)
                self.grid.addWidget(t, 0, 0)
                self.grid.removeWidget(t)
            visible = not c["hidden"] and (self.editing or not t.card.isHidden())
            t.setVisible(visible)
            t.overlay.setVisible(self.editing and visible)
            if visible:
                t.overlay.raise_()
                shown.append((c["key"], c["w"], c["h"]))
        places = dash_layout.pack(shown, self.cols)
        rows = 0
        for key, (r, col, w, h) in places.items():
            t = self.tiles[key]
            t.set_size(self._entry(key)["w"], h, self.cols)
            self.grid.addWidget(t, r, col, h, w)
            rows = max(rows, r + h)
        for r in range(rows):
            self.grid.setRowMinimumHeight(r, ROW_H)
        for i in range(3):
            self.grid.setColumnStretch(i, 1 if i < self.cols else 0)
        hidden = {c["key"] for c in self.order if c["hidden"]}
        for key, _title, widget, btn in self.pinned:
            widget.setVisible(key not in hidden)
            btn.setVisible(self.editing and key not in hidden)
        self._sync_bar()

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        w = self.width()
        cols = 3 if w >= 840 else 2 if w >= 520 else 1
        if cols != self.cols:
            self.cols = cols
            self.relayout()
