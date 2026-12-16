"""Dashboard card layouts (2026-12-16): move, hide, resize, saved per person."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.core import dash_layout

DEF = [{"key": "a", "w": 3, "h": 1}, {"key": "b", "w": 2, "h": 2}, {"key": "c", "w": 1, "h": 1},
       {"key": "d", "w": 1, "h": 1}]


def test_pack_dense_and_narrow():
    cards = [(d["key"], d["w"], d["h"]) for d in DEF]
    assert dash_layout.pack(cards, 3) == {"a": (0, 0, 3, 1), "b": (1, 0, 2, 2), "c": (1, 2, 1, 1),
                                          "d": (2, 2, 1, 1)}
    one = dash_layout.pack(cards, 1)
    assert one["a"] == (0, 0, 1, 1) and one["b"] == (1, 0, 1, 2) and one["d"] == (4, 0, 1, 1)


def test_merge_keeps_saved_and_adds_new():
    saved = [{"key": "c", "w": 9, "h": 2, "hidden": True}, {"key": "gone", "w": 1, "h": 1},
             {"key": "a", "w": 2, "h": 1}]
    m = dash_layout.merge(DEF, saved)
    assert [x["key"] for x in m] == ["c", "a", "b", "d"]
    assert m[0] == {"key": "c", "w": 3, "h": 2, "hidden": True}
    assert m[2]["w"] == 2 and not m[2]["hidden"]


class Proj:
    def __init__(self):
        self.s = {}

    def setting(self, key, default=None):
        return self.s.get(key, default)

    def set_setting(self, key, value, notify=True):
        self.s[key] = value


def test_board_edit_save_per_person():
    from PySide6.QtWidgets import QApplication, QLabel
    QApplication.instance() or QApplication([])
    from app.ui.card_board import ROW_H, CardBoard

    proj = Proj()
    board = CardBoard("me")
    for d in DEF:
        board.add_card(d["key"], d["key"].upper(), QLabel(d["key"]), d["w"], d["h"])
    extra = QLabel("assets")
    board.add_pinned("z", "자산 관리", extra)
    board.resize(1000, 800)
    board.set_owner(proj, "가나")
    board.show()
    board.set_editing(True)
    assert board.tiles["a"].overlay.isVisible()
    board.move_card("d", "a")
    board.resize_card("b", 3, 1)
    board.hide_card("c")
    board.hide_card("z")
    assert [k for k, _t in board.hidden_titles()] == ["c", "z"] and extra.isHidden()
    assert board.tiles["b"].height() == ROW_H and board.tiles["c"].isHidden()
    board.set_editing(False)
    saved = proj.s["dash_layout"]["가나"]["me"]
    assert [x["key"] for x in saved] == ["d", "a", "b", "c", "z"] and saved[2]["w"] == 3
    assert not board.tiles["a"].overlay.isVisible()
    board.set_owner(proj, "다라")                      # someone else: the default layout
    assert [x["key"] for x in board.order] == ["a", "b", "c", "d", "z"] and not extra.isHidden()
    board.set_owner(proj, "가나")
    assert board.order[0]["key"] == "d" and board._entry("c")["hidden"]
    board.set_editing(True)
    board.reset()
    board.set_editing(False)                           # back to the default: the entry is removed
    assert "me" not in proj.s["dash_layout"]["가나"]


def test_card_hidden_by_its_page_leaves_no_gap():
    from PySide6.QtWidgets import QApplication, QLabel
    app = QApplication.instance() or QApplication([])
    from app.ui.card_board import CardBoard
    board = CardBoard("lab")
    cards = {k: QLabel(k) for k in "ab"}
    for k, w in cards.items():
        board.add_card(k, k, w, 1, 1)
    board.resize(1000, 600)
    board.show()
    board.relayout()
    cards["a"].hide()            # e.g. 공지 with nothing to show
    app.processEvents()
    assert board.tiles["a"].isHidden() and board.grid.getItemPosition(board.grid.indexOf(board.tiles["b"]))[:2] == (0, 0)
