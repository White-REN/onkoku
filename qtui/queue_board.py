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
from qtui.widgets import Bar, Card


class _ElidedLabel(QLabel):
    """文件名太长时中间省略，不把列撑开。"""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._full = text
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt 命名
        self._full = text
        self._apply()

    def fullText(self) -> str:
        return self._full

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply()

    def _apply(self) -> None:
        width = max(0, self.width())
        elided = (
            self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, width)
            if width
            else self._full
        )
        super().setText(elided)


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

        self._name = _ElidedLabel("", self)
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
        self._name.setStyleSheet(f"color: {name_color}; background: transparent;")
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
            self._paint("✓", ACCENT, TEXT_2, "完成", ACCENT)

        elif kind == "cancelled":
            self._paint("—", TEXT_3, TEXT_3, "已取消", TEXT_3)

        else:  # pending
            self._paint("·", TEXT_3, TEXT_2, "等待", TEXT_3)


class _Column(QWidget):
    """看板的一栏：标题 + 数量 + 可滚动的行列表。"""

    def __init__(self, title: str, empty_text: str, parent: QWidget | None = None):
        super().__init__(parent)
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

        self._empty.setVisible(count == 0)
        self._count.setText(str(count))

        # 新的一行滚到可见处
        if count:
            scrollbar = self._scroll.verticalScrollBar()
            if scrollbar is not None:
                scrollbar.setValue(scrollbar.maximum())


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

        self.waiting_column = _Column("等待队列", "没有等待中的任务", card)
        cols.addWidget(self.waiting_column, 1)

        divider = QFrame(card)
        divider.setFixedWidth(1)
        divider.setFrameShape(QFrame.Shape.NoFrame)
        divider.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        divider.setStyleSheet(f"background-color: {STROKE_SOFT};")
        cols.addWidget(divider)

        self.finished_column = _Column("已完成", "还没有跑完的", card)
        cols.addWidget(self.finished_column, 1)

        card.body.addLayout(cols)
        root.addWidget(card, 1)

    def update_queue(self, queue) -> None:
        waiting: list[tuple[object, str]] = []
        finished: list[tuple[object, str]] = []

        for item in queue.items:
            if item.state in ("pending", "running"):
                waiting.append((item, item.state))
            else:
                finished.append((item, item.state))

        # 正在跑的那部永远排最上面
        waiting.sort(key=lambda pair: 0 if pair[1] == "running" else 1)

        self.waiting_column.render(waiting)
        self.finished_column.render(finished)

        done = queue.count("done", "failed", "cancelled")
        self._summary.setText(f"已处理 {done} / {queue.total}")
