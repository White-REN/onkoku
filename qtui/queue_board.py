"""02 / 03 页的 OUTPUT 区：批量队列的双栏看板。

左栏「等待队列」：正在跑的那部排最上面（带进度条和百分比），后面是还没轮到的。
右栏「已完成」：按跑完的顺序排；成功用绿，失败整行红字并带原因，取消用灰。

只在批量（队列里超过一部）时顶替日志面板；单任务和空队列时让位给日志。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from qtui.textutil import short_reason
from qtui.theme import (
    ACCENT,
    DANGER,
    STROKE_SOFT,
    TEXT,
    TEXT_2,
    TEXT_3,
    font_mono,
    font_ui,
)
from qtui.widgets import Bar, Card, ElidedLabel


class BoardRow(QWidget):
    """看板上的一行。状态不同，字形和颜色不同。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(3)

        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)

        self._glyph = QLabel("·", self)
        self._glyph.setFont(font_mono(8))
        self._glyph.setFixedWidth(12)
        line.addWidget(self._glyph, 0, Qt.AlignmentFlag.AlignVCenter)

        self._name = ElidedLabel("", self, color=TEXT_2)
        self._name.setFont(font_ui(9))
        line.addWidget(self._name, 1, Qt.AlignmentFlag.AlignVCenter)

        self._state = QLabel("", self)
        self._state.setFont(font_mono(8))
        self._state.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        line.addWidget(self._state, 0, Qt.AlignmentFlag.AlignVCenter)

        outer.addLayout(line)

        # 第二行：运行中放阶段说明，失败放完整原因
        self._sub = QLabel("", self)
        self._sub.setFont(font_ui(8))
        self._sub.setVisible(False)
        outer.addWidget(self._sub)

        self._bar = Bar(height=3, parent=self)
        self._bar.setVisible(False)
        outer.addWidget(self._bar)

    def _paint(self, glyph: str, glyph_color: str, name_color: str,
               state_text: str, state_color: str) -> None:
        self._glyph.setText(glyph)
        self._glyph.setStyleSheet(f"color: {glyph_color}; background: transparent;")
        self._name.set_color(name_color)
        self._state.setText(state_text)
        self._state.setStyleSheet(f"color: {state_color}; background: transparent;")

    def update_item(self, item, kind: str) -> None:
        self._name.setText(item.name)
        self._name.setToolTip(item.path)
        self._sub.setVisible(False)
        self._bar.setVisible(False)

        if kind == "running":
            self._paint("▶", ACCENT, TEXT, f"{int(round(item.percent))}%", ACCENT)
            if item.detail:
                self._sub.setText(item.detail)
                self._sub.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
                self._sub.setVisible(True)
            self._bar.setVisible(True)
            self._bar.set(item.percent)

        elif kind == "failed":
            reason = short_reason(item.reason or "")
            self._paint("✕", DANGER, DANGER, "失败", DANGER)
            if reason:
                self._sub.setText(reason)
                self._sub.setStyleSheet(f"color: {DANGER}; background: transparent;")
                self._sub.setToolTip(item.reason or "")
                self._sub.setVisible(True)

        elif kind == "done":
            self._paint("●", ACCENT, TEXT_2, "完成", ACCENT)

        elif kind == "cancelled":
            self._paint("—", TEXT_3, TEXT_3, "已取消", TEXT_3)

        else:  # pending
            self._paint("·", TEXT_3, TEXT_2, "等待", TEXT_3)


class _Column(QWidget):
    """看板的一栏：标题 + 数量 + 可滚动的行列表。"""

    def __init__(self, title: str, empty_text: str,
                 anchor: str = "top", parent: QWidget | None = None):
        super().__init__(parent)
        # 滚动条停在哪：等待列贴顶（在跑的永远在最上面），已完成列贴底（看最新结果）
        self._anchor = anchor
        self.setStyleSheet("background: transparent;")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)

        self._title = QLabel(title, self)
        self._title.setFont(font_ui(9, bold=True))
        self._title.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        header.addWidget(self._title, 0, Qt.AlignmentFlag.AlignVCenter)

        header.addStretch(1)

        self._count = QLabel("0", self)
        self._count.setFont(font_mono(8))
        self._count.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        header.addWidget(self._count, 0, Qt.AlignmentFlag.AlignVCenter)

        outer.addLayout(header)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        inner = QWidget(self._scroll)
        inner.setStyleSheet("background: transparent;")
        self._rows_layout = QVBoxLayout(inner)
        self._rows_layout.setContentsMargins(0, 0, 4, 0)
        self._rows_layout.setSpacing(9)

        self._empty = QLabel(empty_text, inner)
        self._empty.setFont(font_ui(8))
        self._empty.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        self._rows_layout.addWidget(self._empty)
        self._rows_layout.addStretch(1)

        self._scroll.setWidget(inner)
        outer.addWidget(self._scroll, 1)

        self._rows: list[BoardRow] = []

    def render(self, entries: list[tuple[object, str]]) -> None:
        """entries: [(item, kind)]，kind 是 running / pending / done / failed / cancelled。"""
        count = len(entries)

        while len(self._rows) < count:
            row = BoardRow(self._scroll.widget())
            # 插在空状态标签后面、stretch 前面
            self._rows_layout.insertWidget(len(self._rows) + 1, row)
            self._rows.append(row)

        while len(self._rows) > count:
            row = self._rows.pop()
            self._rows_layout.removeWidget(row)
            row.setParent(None)
            row.deleteLater()

        for row, (item, kind) in zip(self._rows, entries):
            row.update_item(item, kind)

        # 空状态文字：调用方传空串就不显示（已完成列不要「还没有跑完的」）
        self._empty.setVisible(count == 0 and bool(self._empty.text()))
        self._count.setText(str(count))

        scrollbar = self._scroll.verticalScrollBar()

        if scrollbar is not None:
            scrollbar.setValue(0 if self._anchor == "top" else scrollbar.maximum())


class QueueBoard(QWidget):
    """替代 02 / 03 页 OUTPUT 日志区的队列看板。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(220)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)

        title = QLabel("OUTPUT  /  队列", self)
        title.setFont(font_mono(8, letter_spacing=1.0))
        title.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        head.addWidget(title, 0, Qt.AlignmentFlag.AlignVCenter)

        head.addStretch(1)

        self._summary = QLabel("", self)
        self._summary.setFont(font_mono(8))
        self._summary.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        head.addWidget(self._summary, 0, Qt.AlignmentFlag.AlignVCenter)

        root.addLayout(head)

        card = Card(self)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        card.body.setContentsMargins(14, 12, 14, 12)
        card.body.setSpacing(0)

        cols = QHBoxLayout()
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(14)

        self.waiting_column = _Column("等待队列", "没有等待中的任务", anchor="top", parent=card)
        cols.addWidget(self.waiting_column, 1)

        divider = QFrame(card)
        divider.setFixedWidth(1)
        divider.setFrameShape(QFrame.Shape.NoFrame)
        divider.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        divider.setStyleSheet(f"background-color: {STROKE_SOFT};")
        cols.addWidget(divider)

        self.finished_column = _Column("已完成", "", anchor="bottom", parent=card)
        cols.addWidget(self.finished_column, 1)

        card.body.addLayout(cols)
        root.addWidget(card, 1)

    def update_queue(self, queue, stage: str = "all") -> None:
        """把队列投影成这一页关心的阶段状态。

        stage:
          "subtitle" —— 02 页：只关心识别 / 断句；翻译段开始后这部就算「已完成」
          "translate" —— 03 页：识别段里显示「等待」，翻译开始才走百分比
          "all" —— 工作台那种全局视角（目前用 QueueCard，不走这里）
        """
        waiting: list[tuple[object, str]] = []
        finished: list[tuple[object, str]] = []

        for item in queue.items:
            if item.state == "pending":
                waiting.append((_view(item, "pending"), "pending"))

            elif item.state == "running":
                view, kind = _project_running(item, stage)

                if kind == "done":
                    # 02 页：这一部的字幕已经做完，后面是翻译的事
                    finished.append((view, kind))
                else:
                    waiting.append((view, kind))

            else:
                # 02 页：字幕已经做完（进到翻译段，进度 ≥ 56）之后才取消 / 翻译阶段失败，
                # 这一部的字幕仍然是已完成的，不要跟着变成「已取消 / 失败」
                done_subtitle = (
                    stage == "subtitle"
                    and item.state in ("cancelled", "failed")
                    and getattr(item, "percent", 0.0) >= 56
                )

                if done_subtitle:
                    finished.append((_View(item, "done", 100.0, ""), "done"))
                else:
                    finished.append((_view(item, item.state), item.state))

        # 正在跑的那部永远排最上面（翻译页识别阶段它是「等待」，也排最上）
        waiting.sort(key=lambda pair: 0 if pair[1] == "running" else 1)

        self.waiting_column.render(waiting)
        self.finished_column.render(finished)

        # 「已处理」按本页的投影算：02 页在翻译阶段把字幕做完的也算已处理
        self._summary.setText(f"已处理 {len(finished)} / {queue.total}")


class _View:
    """给 BoardRow 用的只读投影，字段和 QueueItem 对齐。"""

    __slots__ = ("name", "path", "state", "reason", "percent", "detail")

    def __init__(self, item, state: str, percent: float = 0.0, detail: str = ""):
        self.name = item.name
        self.path = item.path
        self.state = state
        self.reason = getattr(item, "reason", "")
        self.percent = percent
        self.detail = detail


def _view(item, state: str) -> _View:
    return _View(item, state, getattr(item, "percent", 0.0), getattr(item, "detail", ""))


def _project_running(item, stage: str):
    """当前这一部在本页看来是什么状态。返回 (view, kind)。

    流水线骨架：识别 0~52、断句 52~56、翻译 56~88、封装 88~100。
    """
    value = item.percent

    if stage == "subtitle":
        if value < 56:
            # 02 页的进度条只走识别段：0~52 映射到 0~100，断句段直接算满
            percent = 100.0 if value >= 52 else min(100.0, value / 52.0 * 100.0)
            return _View(item, "running", percent, item.detail), "running"
        # 字幕已经做完了，剩下是翻译的事——02 页把它算进「已完成」
        return _View(item, "done", 100.0, ""), "done"

    if stage == "translate":
        if value < 56:
            # 语音识别 / 断句还没结束：翻译这边就是等，不显示别人的阶段文字
            return _View(item, "pending"), "pending"
        if value < 88:
            percent = (value - 56.0) / 32.0 * 100.0
        else:
            percent = min(99.0, 90.0 + (value - 88.0) * 0.9)
        return _View(item, "running", percent, item.detail), "running"

    # all / 未知：原样
    return _view(item, "running"), "running"
