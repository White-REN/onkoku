"""页面级布局辅助：Section 分组、Row 设置行。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from qtui.theme import TEXT_3, font_mono

class Section(QWidget):
    """页面分组：顶部大写 eyebrow + 下方 10px 内容容器（body）。"""

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._eyebrow = QLabel(title.upper(), self)
        self._eyebrow.setFont(font_mono(8, letter_spacing=1.0))
        self._eyebrow.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        root.addWidget(self._eyebrow)

        root.addSpacing(10)

        body_host = QWidget(self)
        body_host.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.body = QVBoxLayout(body_host)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(12)
        root.addWidget(body_host)

    def add(self, widget: QWidget) -> QWidget:
        self.body.addWidget(widget)
        return widget



from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from qtui.theme import TEXT, TEXT_2, font_ui

class Row(QWidget):
    """卡片内的设置项行：左侧标题与可选说明，右侧控件垂直居中。"""

    def __init__(
        self,
        title: str,
        hint: str | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        self._root = QHBoxLayout(self)
        self._root.setContentsMargins(0, 8, 0, 8)
        self._root.setSpacing(16)

        left_host = QWidget(self)
        left_host.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        left_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        left = QVBoxLayout(left_host)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(2)

        self._title = QLabel(title, left_host)
        self._title.setFont(font_ui(10))
        self._title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        left.addWidget(self._title)

        self._hint = QLabel(hint or "", left_host)
        self._hint.setFont(font_ui(9))
        self._hint.setWordWrap(True)
        self._hint.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        self._hint.setVisible(bool(hint))
        left.addWidget(self._hint)

        self._root.addWidget(left_host, 1, Qt.AlignmentFlag.AlignVCenter)

        self._right_host = QWidget(self)
        self._right_host.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._right_layout = QHBoxLayout(self._right_host)
        self._right_layout.setContentsMargins(0, 0, 0, 0)
        self._right_layout.setSpacing(8)
        self._root.addWidget(self._right_host, 0, Qt.AlignmentFlag.AlignVCenter)

    def right(self, widget: QWidget) -> QWidget:
        self._right_layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        return widget

    def set_hint(self, text: str | None) -> None:
        val = text or ""
        self._hint.setText(val)
        self._hint.setVisible(bool(val))
