"""模型选择弹窗。

对应 Tk 版的 `_show_model_menu`：点开当前模型框后弹出的选择列表，
每行一个模型，未下载的右侧带「下载」按钮，底部是「打开目录 / 取消」。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from qtui.theme import ACCENT, BG, LAYER, LAYER_ALT, STROKE, TEXT, TEXT_2, TEXT_3, font_mono, font_ui
from qtui.widgets import Btn, Card


class _PickerRow(QWidget):
    """一行模型：标记 / 标题 + 徽章 / 副标题 / 大小 / 下载按钮。"""

    clicked = Signal(int)
    download_clicked = Signal(int)

    def __init__(self, index: int, data: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self._index = index
        self._hover = False

        self.setFixedHeight(52)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(10)

        self.mark = QLabel("●" if data.get("using") else "○", self)
        self.mark.setFont(font_mono(9))
        self.mark.setFixedWidth(12)
        self.mark.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.mark.setStyleSheet(
            "color: %s; background: transparent;" % (ACCENT if data.get("using") else TEXT_3)
        )
        row.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)

        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        column.addSpacing(9)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)

        self.title = QLabel(data.get("label", ""), self)
        self.title.setFont(font_ui(10, bold=True))
        self.title.setStyleSheet(
            "color: %s; background: transparent;" % (TEXT if data.get("using") else TEXT_2)
        )
        head.addWidget(self.title, 0, Qt.AlignmentFlag.AlignLeft)

        badge = data.get("badge", "")

        if badge:
            badge_label = QLabel(badge, self)
            badge_label.setFont(font_mono(7, bold=True))
            badge_label.setStyleSheet(
                "color: %s; background: transparent;" % data.get("badge_color", TEXT_2)
            )
            head.addWidget(badge_label, 0, Qt.AlignmentFlag.AlignLeft)

        head.addStretch(1)
        column.addLayout(head)

        self.note = QLabel(data.get("note", ""), self)
        self.note.setFont(font_mono(8))
        self.note.setStyleSheet("color: %s; background: transparent;" % TEXT_3)
        column.addWidget(self.note)

        row.addLayout(column, 1)

        self.size = QLabel(data.get("size", ""), self)
        self.size.setFont(font_mono(8))
        self.size.setStyleSheet("color: %s; background: transparent;" % TEXT_2)
        row.addWidget(self.size, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.button = Btn("下载", style="standard", height=24, padx=10, parent=self)
        self.button.setVisible(not data.get("installed", True))
        self.button.clicked.connect(lambda: self.download_clicked.emit(self._index))
        row.addWidget(self.button, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self._apply_background(False)

    def set_progress(self, percent: float) -> None:
        self.button.setVisible(False)
        self.size.setText("%d%%" % round(percent * 100))
        self.size.setStyleSheet("color: %s; background: transparent;" % ACCENT)

    def _apply_background(self, hover: bool) -> None:
        fill = LAYER_ALT if (self._hover or hover) else LAYER
        self.setStyleSheet("background: %s; border-radius: 8px;" % fill)

    def enterEvent(self, event) -> None:
        self._hover = True
        self._apply_background(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self._apply_background(False)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        self.clicked.emit(self._index)
        super().mousePressEvent(event)


class ModelPickerDialog(QDialog):
    """无边框选择弹窗。"""

    picked = Signal(int)
    download_requested = Signal(int)
    open_folder_clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setMinimumWidth(440)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.card = Card(self)
        self.card.set_outline(STROKE)
        outer.addWidget(self.card)
        self.card.body.setContentsMargins(14, 12, 14, 12)
        self.card.body.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)

        title = QLabel("选择翻译模型", self.card)
        title.setFont(font_ui(10, bold=True))
        title.setStyleSheet("color: %s; background: transparent;" % TEXT)
        head.addWidget(title, 1, Qt.AlignmentFlag.AlignLeft)

        note = QLabel("本地 GGUF", self.card)
        note.setFont(font_mono(8))
        note.setStyleSheet("color: %s; background: transparent;" % TEXT_3)
        head.addWidget(note, 0, Qt.AlignmentFlag.AlignRight)

        self.card.body.addLayout(head)
        self.card.body.addSpacing(10)

        self._rows_layout = QVBoxLayout()
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(2)
        self.card.body.addLayout(self._rows_layout)

        self.card.body.addSpacing(10)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(8)

        self.open_button = Btn("打开目录", style="standard", height=26, padx=12, parent=self.card)
        self.open_button.clicked.connect(self.open_folder_clicked.emit)
        footer.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignLeft)

        footer.addStretch(1)

        self.cancel_button = Btn("取消", style="standard", height=26, padx=12, parent=self.card)
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button, 0, Qt.AlignmentFlag.AlignRight)

        self.card.body.addLayout(footer)

        self.rows: list[_PickerRow] = []

    def set_items(self, items: list[dict]) -> None:
        while self._rows_layout.count():
            entry = self._rows_layout.takeAt(0)
            widget = entry.widget()
            if widget is not None:
                widget.deleteLater()

        self.rows = []

        for index, data in enumerate(items):
            row = _PickerRow(index, data, self.card)
            row.clicked.connect(self._on_row_clicked)
            row.download_clicked.connect(self.download_requested.emit)
            self._rows_layout.addWidget(row)
            self.rows.append(row)

        self.adjustSize()

    def set_progress(self, index: int, percent: float) -> None:
        if 0 <= index < len(self.rows):
            self.rows[index].set_progress(percent)

    def popup_near(self, anchor: QWidget) -> None:
        """贴着触发的控件下方弹出，放不下就往上翻。"""
        self.adjustSize()

        pos = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        screen = anchor.screen().availableGeometry() if anchor.screen() else None

        if screen is not None:
            if pos.y() + self.height() > screen.bottom():
                pos = anchor.mapToGlobal(QPoint(0, -self.height() - 4))

            pos.setX(min(pos.x(), screen.right() - self.width()))

        self.move(pos)
        self.show()

    def _on_row_clicked(self, index: int) -> None:
        self.picked.emit(index)
        self.accept()
