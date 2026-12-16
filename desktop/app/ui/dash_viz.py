"""Dashboard cards built on RowTimeline and HeatGrid (app/ui/viz.py); data from core/dash_data.

- TimelineCard: 연구실 2주 (통합 dashboard) or 내 2주 (나의 오늘), [기간 ‹ 오늘 ›] in its header,
  the legend under it.
- WorkHeatCard: 업무 진행 (통합), person × 업무, 완료율.
- StockHeatCard: 재고 상태 (통합 / 공용 자산 관리) or 재고 (나의 오늘, 내 품목 | 공용).

Cards only show; a click emits `open_target` with a dash_data target tuple and the window
opens that screen.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from ..core import dash_data as D
from ..core import people
from .theme import tokens
from .viz import HCell, HeatGrid, HeatScale, HRow, Legend, RowTimeline, TimelineNav, count_level, pct, ratio_level
from .widgets import Card, Segmented


def _find_label() -> QLabel:
    """The one-line key message under a card title (13/600, the Chart README's ‘핵심 한 줄’)."""
    lab = QLabel()
    lab.setObjectName("vizFind")
    f = lab.font()
    f.setPixelSize(13)
    f.setWeight(f.Weight.DemiBold)
    lab.setFont(f)
    lab.setWordWrap(True)
    return lab


def _sub_label(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("muted")
    return lab


def _dot_note(text: str) -> QLabel:
    """‘● …’ with the dot in red, as the cells draw it (the words say what it means)."""
    lab = QLabel(f'<span style="color:{tokens.css(tokens.color("red"))}">●</span> {text}')
    lab.setObjectName("muted")
    return lab


class EventsLoader(QThread):
    """Calendar events of the timeline window (2 weeks back … 4 weeks on), off the UI thread."""
    done = Signal(object, object)  # events, errors
    _running: set = set()  # loaders without a parent stay referenced until they end

    def __init__(self, setting, today: date, parent=None):
        super().__init__(parent)
        self.setting, self.today = setting, today
        EventsLoader._running.add(self)
        self.finished.connect(lambda: EventsLoader._running.discard(self))

    def run(self):
        errors: list[str] = []
        events = []
        try:
            from ..integrations import gcalendar
            if gcalendar.can_use() and gcalendar.selected_calendars(self.setting):
                lo, hi = D.window(self.today)
                t0 = datetime.combine(lo, time()).astimezone()
                t1 = datetime.combine(hi + timedelta(days=1), time()).astimezone()
                events, errs = gcalendar.list_all(gcalendar.selected_calendars(self.setting), t0, t1)
                errors += errs
        except Exception as exc:  # noqa: BLE001  the card still shows 당번 and 스프린트
            errors.append(str(exc))
        self.done.emit(events, errors)


# ---- 타임라인 ---------------------------------------------------------------------------------
LAB_KINDS = ["휴가", "당번", "일정", "스프린트"]
MY_KINDS = ["일정", "휴가", "공통", "당번", "요청", "스프린트", "요청", "주문함", "입고", "예약"]


class TimelineCard(Card):
    open_target = Signal(object)

    def __init__(self, title: str, sub: str, kinds: list[str], parent=None):
        super().__init__(title, parent=parent)
        self.timeline = RowTimeline()
        self.timeline.activated.connect(self.open_target)
        self.nav = TimelineNav(self.timeline)
        self.add_header_widget(self.nav)
        self.sub = _sub_label(sub)
        self.head.insertWidget(2, self.sub)
        self.add(self.timeline)
        seen = list(dict.fromkeys(kinds))
        self.legend = Legend(seen)
        self.add(self.legend)

    def set_rows(self, rows, today: date | None = None, sub: str | None = None) -> None:
        self.timeline.set_rows(rows, today)
        if sub is not None:
            self.sub.setText(sub)


# ---- 업무 진행 ----------------------------------------------------------------------------------
class WorkHeatCard(Card):
    open_target = Signal(object)

    def __init__(self, parent=None):
        super().__init__("업무 진행", parent=parent)
        self.head.insertWidget(2, _sub_label("사람 × 업무 · 완료율 (이번 달 차례 · 열린 스프린트 · 받은 요청)"))
        self.find = _find_label()
        self.add(self.find)
        self.grid = HeatGrid()
        self.grid.empty_text = "이번 달 차례, 열린 스프린트 목표, 받은 요청이 없습니다."
        self.grid.activated.connect(self.open_target)
        self.add(self.grid)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(HeatScale("완료 많음", "완료 적음"))
        row.addSpacing(tokens.space("space-3"))
        row.addWidget(_dot_note("기한 지남 · 100%는 칠하지 않음"))
        row.addStretch(1)
        holder = QWidget()
        holder.setLayout(row)
        self.add(holder)

    def set_heat(self, heat: D.WorkHeat) -> None:
        cols = [(label, target) for label, target in heat.cols]
        rows = []
        col_done = [0] * len(cols)
        col_total = [0] * len(cols)
        for name, cells in heat.rows:
            hcells = []
            d0 = t0 = 0
            for j, c in enumerate(cells):
                d0 += c.done
                t0 += c.total
                col_done[j] += c.done
                col_total[j] += c.total
                if not c.total:
                    hcells.append(HCell())
                    continue
                label = cols[j][0]
                tip = f"{name} · {label} · {c.done}/{c.total} 완료" + (f" · 기한 지남 {c.late}" if c.late else "")
                target = ("requests",) if label == "받은 요청" else ("work", cols[j][1][1] if cols[j][1] else None)
                hcells.append(HCell(pct(c.done, c.total), ratio_level(c.done, c.total), bool(c.late),
                                    c.done >= c.total, tip, target))
            rows.append(HRow(name, hcells, pct(d0, t0), f"{d0}/{t0}", ("work_person", name),
                             f"{name} · {d0}/{t0} 완료"))
        done, total = heat.totals()
        foot = [pct(d, t) for d, t in zip(col_done, col_total)]
        self.grid.set_data(cols, rows, foot if rows else None, pct(done, total), row_w=80, total_w=84)
        w = heat.worst()
        if w is None:
            self.find.setText("이번 달에 셀 업무가 없어요")
        else:
            name, label, c = w
            self.find.setText(f"{name}의 {label} {c.done}/{c.total} 완료({pct(c.done, c.total)})가 가장 낮아요"
                              f" · 전체 완료율 {pct(done, total)}")


# ---- 재고 상태 -----------------------------------------------------------------------------------
class StockHeatCard(Card):
    """종류 × 보관 위치 · 부족+소진. `scopes`: ['common'] or ['personal', 'common'] (내 품목 | 공용)."""
    open_target = Signal(object)
    scope_changed = Signal(str)

    def __init__(self, title: str = "재고 상태", scopes=("common",), parent=None):
        super().__init__(title, parent=parent)
        self.scope = scopes[0]
        self.head.insertWidget(2, _sub_label("종류 × 보관 위치 · 부족+소진 품목 수"))
        self.switch = None
        if len(scopes) > 1:
            self.switch = Segmented([("personal", "내 품목"), ("common", "공용")])
            self.switch.set_current(self.scope)
            self.switch.changed.connect(self._switched)
            self.add_header_widget(self.switch)
        self.find = _find_label()
        self.add(self.find)
        self.grid = HeatGrid()
        self.grid.empty_text = "재고 품목이 없습니다."
        self.grid.activated.connect(self.open_target)
        self.add(self.grid)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(HeatScale("적음", "많음"))
        row.addSpacing(tokens.space("space-3"))
        row.addWidget(_dot_note("소진 있음 · 칸을 누르면 그 목록이 열립니다"))
        row.addStretch(1)
        holder = QWidget()
        holder.setLayout(row)
        self.add(holder)

    def _switched(self, key: str) -> None:
        self.scope = key
        self.scope_changed.emit(key)

    def set_heat(self, heat: D.StockHeat, scope: str | None = None) -> None:
        scope = scope or self.scope
        states = frozenset({"low", "out"})
        cols = [(label, ("assets", scope, None, places_, None, f"{label} 상자")) for label, places_ in heat.cols]
        rows = []
        col_tot = [0] * len(heat.cols)
        for label, kinds, cells in heat.rows:
            hc = []
            t = 0
            for j, c in enumerate(cells):
                t += c.short
                col_tot[j] += c.short
                if not c.short:
                    hc.append(HCell())
                    continue
                place = heat.cols[j][0]
                hc.append(HCell(str(c.short), count_level(c.short), c.out > 0,
                                tip=f"{label} · {place} · 부족 {c.low} · 소진 {c.out}",
                                target=("assets", scope, kinds, heat.cols[j][1], states,
                                        f"{label} · {place} · 부족·소진")))
            rows.append(HRow(label, hc, str(t), target=("assets", scope, kinds, None, None, label),
                             tip=f"{label} · 부족·소진 {t}"))
        self.grid.set_data(cols, rows, [str(v) for v in col_tot] if rows else None, str(heat.total()),
                           row_w=100 if scope == "personal" else 130)
        b = heat.best()
        if not heat.items:
            self.find.setText("품목이 없어요" if scope == "personal" else "재고 파일에 품목이 없어요")
        elif b is None:
            self.find.setText(f"부족하거나 소진된 품목이 없어요 · 모두 {heat.items:,}개")
        else:
            kind, place, c = b
            self.find.setText(f"{kind}의 {place}에 {c.short}개가 몰려 있어요 · 부족·소진 모두 {heat.total()}개")


def stock_rows(project, scope: str, owner: str | None = None):
    from ..core import personal_assets as PA
    from ..core import places
    rows = PA.collect(project, owner, scope) if project is not None else []
    return D.stock_heat(rows, places.names(project, scope) if project is not None else [])


def me_email(members: list[dict], name: str) -> str:
    return ((people.member(members, name) or {}).get("email") or "").strip()
