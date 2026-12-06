"""模型选择弹窗。

对应 Tk 版的 `_show_model_menu`：点开当前模型框后弹出的选择列表，
每行一个模型，未下载的右侧带「下载」按钮，底部是「打开目录 / 取消」。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from qtui.theme import ACCENT, LAYER, LAYER_ALT, STROKE, TEXT, TEXT_2, TEXT_3, font_mono, font_ui
from qtui.widgets import Btn, Card

def _make_divider(parent: QWidget) -> QFrame:
    line = QFrame(parent)
    line.setFixedHeight(1)
    line.setStyleSheet(f"background: {STROKE}; border: none;")
    return line

class _PickerRow(QWidget):
    """单行模型项：状态指示 / 标题+徽章+说明 / 体积与操作按钮。"""

    clicked = Signal(int)
    download_clicked = Signal(int)

    def __init__(self, index: int, data: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self._index = index
        self._using = bool(data.get("using", False))
        self._installed = bool(data.get("installed", True))
        self._downloading = False
        self._hover = False

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(
            Qt.CursorShape.PointingHandCursor
            if self._installed
            else Qt.CursorShape.ArrowCursor
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(10)

        # 1. 左侧状态指示（统一垂直居中）
        mark_char = "●" if self._using else ("○" if self._installed else "◌")
        mark_color = ACCENT if self._using else (TEXT_2 if self._installed else TEXT_3)

        self.mark = QLabel(mark_char, self)
        self.mark.setFont(font_mono(10))
        self.mark.setFixedWidth(14)
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mark.setStyleSheet(f"color: {mark_color}; background: transparent;")
        row.addWidget(self.mark)

        # 2. 中间信息区：第一行（名称 + 胶囊徽章），第二行（体积 + 备注）
        info_col = QVBoxLayout()
        info_col.setContentsMargins(0, 0, 0, 0)
        info_col.setSpacing(3)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(6)

        title_color = TEXT if (self._using or self._installed) else TEXT_2
        self.title = QLabel(data.get("label", ""), self)
        self.title.setFont(font_ui(10, bold=True))
        self.title.setStyleSheet(f"color: {title_color}; background: transparent;")
        title_row.addWidget(self.title)

        badge = data.get("badge", "")
        if badge:
            badge_color = data.get("badge_color", ACCENT)
            badge_label = QLabel(badge, self)
            badge_label.setFont(font_mono(7, bold=True))
            badge_label.setStyleSheet(
                f"color: {badge_color};"
                f"background: {LAYER_ALT};"
                f"border: 1px solid {STROKE};"
                f"border-radius: 4px;"
                f"padding: 1px 5px;"
            )
            title_row.addWidget(badge_label)

        title_row.addStretch(1)
        info_col.addLayout(title_row)

        # 将体积与副标题合并到同一行，减少右侧视觉杂乱
        size_text = data.get("size", "").strip()
        note_text = data.get("note", "").strip()
        sub_parts = [p for p in (size_text, note_text) if p]

        self.note = QLabel(" · ".join(sub_parts), self)
        self.note.setFont(font_mono(8))
        self.note.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        info_col.addWidget(self.note)

        row.addLayout(info_col, 1)

        # 3. 右侧操作/状态区（定宽对齐，保证整列整齐）
        self.status_label = QLabel("当前使用" if self._using else "", self)
        self.status_label.setFont(font_mono(8))
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.status_label.setStyleSheet(f"color: {ACCENT}; background: transparent;")
        self.status_label.setVisible(self._using)
        row.addWidget(self.status_label)

        self.button = Btn("下载", style="standard", height=24, padx=10, parent=self)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setVisible(not self._installed)
        self.button.clicked.connect(self._on_download_clicked)
        row.addWidget(self.button)

        self._refresh_style()

    def set_progress(self, percent: float) -> None:
        self._downloading = True
        self.button.setVisible(False)
        self.status_label.setVisible(True)
        self.status_label.setText(f"{round(percent * 100)}%")
        self.status_label.setStyleSheet(f"color: {ACCENT}; background: transparent;")

    def set_failed(self) -> None:
        """下载失败：右侧恢复成可点的「重试」，别让用户卡在百分比上。"""
        self._downloading = False
        self.status_label.setVisible(False)
        self.button.setText("重试")
        self.button.setVisible(True)

    def _on_download_clicked(self) -> None:
        if not self._downloading:
            self.download_clicked.emit(self._index)

    def _refresh_style(self) -> None:
        if self._using:
            bg = LAYER_ALT
            border = f"1px solid {STROKE}"
        elif self._hover and self._installed:
            bg = LAYER_ALT
            border = "1px solid transparent"
        else:
            bg = LAYER
            border = "1px solid transparent"

        self.setStyleSheet(
            f"background: {bg}; border: {border}; border-radius: 8px;"
        )

    def enterEvent(self, event) -> None:
        self._hover = True
        self._refresh_style()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self._refresh_style()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            # 已装 → 切换；未装 → 等同于点「下载」，避免整行点了没反应
            if self._installed:
                self.clicked.emit(self._index)
            else:
                self._on_download_clicked()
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
        self.setMinimumWidth(420)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._drag_origin = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.card = Card(self)
        self.card.set_outline(STROKE)
        outer.addWidget(self.card)
        self.card.body.setContentsMargins(0, 0, 0, 0)
        self.card.body.setSpacing(0)

        # ── 顶部标题栏 ──
        head_wrap = QWidget(self.card)
        head = QHBoxLayout(head_wrap)
        head.setContentsMargins(16, 12, 16, 10)
        head.setSpacing(8)

        title = QLabel("选择翻译模型", head_wrap)
        title.setFont(font_ui(10, bold=True))
        title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        head.addWidget(title, 1)

        note = QLabel("本地 GGUF", head_wrap)
        note.setFont(font_mono(8))
        note.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        head.addWidget(note)

        # 无边框窗口默认不能拖；让标题栏不拦截鼠标，交给弹窗自己移动
        head_wrap.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.card.body.addWidget(head_wrap)
        self.card.body.addWidget(_make_divider(self.card))

        # ── 中部模型列表（带最大高度滚动兜底） ──
        self._scroll = QScrollArea(self.card)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("background: transparent;")

        self._list_container = QWidget()
        self._list_container.setStyleSheet("background: transparent;")
        self._rows_layout = QVBoxLayout(self._list_container)
        self._rows_layout.setContentsMargins(8, 8, 8, 8)
        self._rows_layout.setSpacing(4)

        self._scroll.setWidget(self._list_container)
        self.card.body.addWidget(self._scroll)

        self.card.body.addWidget(_make_divider(self.card))

        # ── 底部操作栏 ──
        footer_wrap = QWidget(self.card)
        footer = QHBoxLayout(footer_wrap)
        footer.setContentsMargins(14, 10, 14, 10)
        footer.setSpacing(8)

        self.open_button = Btn("打开目录", style="standard", height=26, padx=12, parent=footer_wrap)
        self.open_button.clicked.connect(self.open_folder_clicked.emit)
        footer.addWidget(self.open_button)

        footer.addStretch(1)

        self.cancel_button = Btn("取消", style="standard", height=26, padx=12, parent=footer_wrap)
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)

        self.card.body.addWidget(footer_wrap)

        self.rows: list[_PickerRow] = []

    def set_items(self, items: list[dict]) -> None:
        while self._rows_layout.count():
            entry = self._rows_layout.takeAt(0)
            widget = entry.widget()
            if widget is not None:
                widget.deleteLater()

        self.rows = []

        for index, data in enumerate(items):
            row = _PickerRow(index, data, self._list_container)
            row.clicked.connect(self._on_row_clicked)
            row.download_clicked.connect(self.download_requested.emit)
            self._rows_layout.addWidget(row)
            self.rows.append(row)

        # 计算列表自然高度，最多展示约 6 行（360px），超出自动滚动
        self._list_container.adjustSize()
        content_h = self._list_container.sizeHint().height()
        self._scroll.setFixedHeight(min(max(content_h, 64), 360))
        self.adjustSize()

    def set_progress(self, index: int, percent: float) -> None:
        if 0 <= index < len(self.rows):
            self.rows[index].set_progress(percent)

    def center_on(self, host: QWidget | None = None) -> None:
        """居中显示在宿主窗口上。

        原来是贴着按钮下方弹，但它本身是模态窗、不是菜单：挂在右下角要么挡住
        按钮，要么碰到屏幕边缘往上翻，每次位置还不一样。
        """
        self.adjustSize()

        target = host.window() if isinstance(host, QWidget) else None

        if target is not None and target.isVisible():
            rect = target.frameGeometry()
        else:
            rect = QGuiApplication.primaryScreen().availableGeometry()

        self.move(
            rect.center().x() - self.width() // 2,
            rect.center().y() - self.height() // 2,
        )
        self.show()
        self.raise_()
        self.activateWindow()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 44:
            self._drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_origin is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_origin)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_origin = None
        super().mouseReleaseEvent(event)

    def _on_row_clicked(self, index: int) -> None:
        self.picked.emit(index)
        self.accept()
