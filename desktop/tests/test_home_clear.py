"""HomeCard rows with buttons (내 당번 '완료') must clear without touching a freed widget.

Before the fix _drop_layout called it.widget() three times; after setParent(None) the first
throw-away wrapper deleted the widget, the next call got None or a freed pointer, and the app
crashed at launch (2026-12-09)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_card_rows_with_buttons_clear_again_and_again():
    from PySide6.QtWidgets import QApplication, QPushButton
    app = QApplication.instance() or QApplication([])
    from app.ui.home_view import HomeCard
    from app.ui.widgets import ElidedLabel

    card = HomeCard("내 당번", "work", "업무")
    for _ in range(5):
        card.clear()
        for i in range(4):
            row = card.add("오늘", f"당번 {i}", muted_first=True)
            row.addWidget(QPushButton("완료"))
        card.note("메모")
        app.processEvents()
    card.clear()
    app.processEvents()
    assert card.body.count() == 0
    labels = [ElidedLabel(f"x{i}") for i in range(50)]  # new widgets after the clears are fine
    assert all(lab.text() == f"x{i}" for i, lab in enumerate(labels))
