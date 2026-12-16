"""설정 → 화면 모양: light / dark, contrast, translucency and the title bar (components/SettingsPane).

Every control applies at once (switches = immediate, SelectionControls); the window
behind the dialog changes while it is open.
"""
from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..core import chrome_prefs
from . import theme
from .inset import InsetGroup, inset_title
from .theme import tokens
from .widgets import Segmented, Switch


def _note(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("muted")
    lbl.setWordWrap(True)
    lbl.setContentsMargins(tokens.space("row-pad"), 0, tokens.space("row-pad"), 0)
    return lbl


class AppearanceDialog(QDialog):
    def __init__(self, chrome, parent=None):
        super().__init__(parent)
        self.chrome = chrome
        self.setWindowTitle("화면 모양")
        self.setMinimumWidth(480)
        self._loading = True
        lay = QVBoxLayout(self)
        m = tokens.space("margin")
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(tokens.space("gap-tight"))

        # 모양
        lay.addWidget(inset_title("모양"))
        g = InsetGroup()
        self.mode = QComboBox()
        for k, label in theme.APPEARANCES.items():
            self.mode.addItem(label, k)
        self.contrast = QComboBox()
        for k, label in theme.CONTRASTS.items():
            self.contrast.addItem(label, k)
        g.add_row("라이트 · 다크", self.mode)
        g.add_row("대비", self.contrast)
        lay.addWidget(g)
        self.mode.currentIndexChanged.connect(lambda _: self._look())
        self.contrast.currentIndexChanged.connect(lambda _: self._look())
        lay.addSpacing(tokens.space("gap-group"))

        # 반투명 배경
        lay.addWidget(inset_title("반투명 배경"))
        g = InsetGroup()
        self.glass = Switch()
        self.sidebar_level = Segmented(list(chrome_prefs.LEVELS.items()))
        self.boxes = Switch()
        self.boxes_level = Segmented(list(chrome_prefs.LEVELS.items()))
        self.inactive = Switch()
        g.add_row("반투명 배경", self.glass)
        self.sidebar_row = g.add_row("사이드바에 바탕화면이 비치는 정도", self.sidebar_level)
        self.boxes_row = g.add_row("표 · 인스펙터 · 검색 띠도 반투명하게", self.boxes)
        self.boxes_level_row = g.add_row("상자에 비치는 정도", self.boxes_level)
        self.inactive_row = g.add_row("다른 창을 쓰는 동안 불투명하게", self.inactive)
        lay.addWidget(g)
        lay.addWidget(_note("맥의 손쉬운 사용에서 '투명도 줄이기'를 켜면 이 설정과 관계없이 불투명하게 보여요. "
                            "대비를 높이면 상자는 덜 비치게 돼요."))
        lay.addSpacing(tokens.space("gap-group"))

        # 제목 막대
        lay.addWidget(inset_title("제목 막대"))
        g = InsetGroup()
        self.hide_bar = Switch()
        self.lights = QComboBox()
        for k, label in chrome_prefs.LIGHTS.items():
            self.lights.addItem(label, k)
        self.drag = Switch()
        self.status = Switch()
        g.add_row("제목 막대 숨기기", self.hide_bar)
        self.lights_row = g.add_row("창 버튼 위치", self.lights)
        self.drag_row = g.add_row("화면 제목 줄의 빈 곳을 끌어 창 옮기기", self.drag)
        g.add_row("아래 상태 막대 보기", self.status)
        lay.addWidget(g)
        lay.addWidget(_note("상태 막대를 끄면 최신화 상태는 사이드바 앱 이름 줄 끝의 점(툴팁)으로, "
                            "'장바구니에 담았습니다' 같은 알림은 화면 위쪽에 잠깐 떠요."))
        if not chrome.available:
            lay.addWidget(_note("이 컴퓨터에서는 반투명 배경과 제목 막대 설정을 쓸 수 없어요 (macOS 전용)."))
        lay.addSpacing(tokens.space("gap-group"))

        foot = QWidget()
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(0, 0, 0, 0)
        reset = QPushButton("기본값으로 되돌리기")
        reset.setToolTip("반투명 배경과 제목 막대를 처음 설정(사이드바와 상자 모두 반투명, 제목 막대 숨김)으로 돌립니다")
        reset.clicked.connect(self._reset)
        fl.addWidget(reset)
        fl.addStretch(1)
        done = QPushButton("완료")
        done.setObjectName("primary")
        done.setDefault(True)
        done.clicked.connect(self.accept)
        fl.addWidget(done)
        lay.addWidget(foot)

        for sw in (self.glass, self.boxes, self.inactive, self.hide_bar, self.drag, self.status):
            sw.toggled.connect(lambda _=False: self._changed())
        self.sidebar_level.changed.connect(lambda _: self._changed())
        self.boxes_level.changed.connect(lambda _: self._changed())
        self.lights.currentIndexChanged.connect(lambda _: self._changed())
        self._load()

    # -- state ---------------------------------------------------------------------
    def _load(self) -> None:
        self._loading = True
        mode, contrast = theme.appearance()
        self.mode.setCurrentIndex(max(0, self.mode.findData(mode)))
        self.contrast.setCurrentIndex(max(0, self.contrast.findData(contrast)))
        p = self.chrome.prefs
        self.glass.setChecked(p["glass"])
        self.sidebar_level.set_current(p["sidebar_level"])
        self.boxes.setChecked(p["boxes_glass"])
        self.boxes_level.set_current(p["boxes_level"])
        self.inactive.setChecked(p["inactive_opaque"])
        self.hide_bar.setChecked(p["hide_titlebar"])
        self.lights.setCurrentIndex(max(0, self.lights.findData(p["lights"])))
        self.drag.setChecked(p["band_drag"])
        self.status.setChecked(p["statusbar"])
        self._loading = False
        self._enable()

    def prefs(self) -> dict:
        return {
            "glass": self.glass.isChecked(),
            "sidebar_level": self._seg(self.sidebar_level),
            "boxes_glass": self.boxes.isChecked(),
            "boxes_level": self._seg(self.boxes_level),
            "inactive_opaque": self.inactive.isChecked(),
            "hide_titlebar": self.hide_bar.isChecked(),
            "lights": self.lights.currentData(),
            "band_drag": self.drag.isChecked(),
            "statusbar": self.status.isChecked(),
        }

    @staticmethod
    def _seg(seg: Segmented) -> str:
        return next((k for k, b in seg.buttons.items() if b.isChecked()), "normal")

    def _enable(self) -> None:
        ok = self.chrome.available
        glass = ok and self.glass.isChecked()
        for w in (self.glass, self.hide_bar):
            w.setEnabled(ok)
        self.sidebar_level.setEnabled(glass)
        self.boxes.setEnabled(glass)
        self.boxes_level.setEnabled(glass and self.boxes.isChecked())
        self.inactive.setEnabled(glass)
        bar = ok and self.hide_bar.isChecked()
        self.lights.setEnabled(bar)
        self.drag.setEnabled(bar)

    def _changed(self) -> None:
        if self._loading:
            return
        self._enable()
        self.chrome.set_prefs(self.prefs())

    def _look(self) -> None:
        if self._loading:
            return
        theme.set_appearance(mode=self.mode.currentData(), contrast=self.contrast.currentData())

    def _reset(self) -> None:
        self.chrome.set_prefs(dict(chrome_prefs.DEFAULTS))
        self._load()
