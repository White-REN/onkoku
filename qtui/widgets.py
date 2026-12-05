from PySide6.QtCore import (
QEasingCurve,
QPropertyAnimation,
QRectF,
Qt,
QTimer,
Property,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
QHBoxLayout,
QLabel,
QPushButton,
QVBoxLayout,
QWidget,
)

from qtui.theme import (
ACCENT,
DANGER,
LAYER,
LAYER_ALT,
RADIUS,
RADIUS_CTRL,
STROKE,
TEXT,
TEXT_2,
TEXT_3,
TRACK,
font_mono,
font_ui,
)

class Card(QWidget):
"""圆角深色卡片容器，默认无描边，支持动态切换外框描边颜色。"""

def __init__(self, parent: QWidget | None = None):
    super().__init__(parent)
    self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    self._outline_color: QColor | None = None

    self.body = QVBoxLayout(self)
    self.body.setContentsMargins(4, 4, 4, 4)
    self.body.setSpacing(0)

def set_outline(self, color: str | QColor | None) -> None:
    if color is None or color == "":
        self._outline_color = None
    elif isinstance(color, QColor):
        self._outline_color = color
    else:
        self._outline_color = QColor(color)
    self.update()

def paintEvent(self, _event) -> None:
    painter = QPainter(self)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    rect = QRectF(self.rect())
    if self._outline_color is not None and self._outline_color.isValid():
        # 半像素内缩确保 1px 描边不被裁剪
        rect = rect.adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(self._outline_color, 1.0))
    else:
        painter.setPen(Qt.PenStyle.NoPen)

    painter.setBrush(QColor(LAYER))
    painter.drawRoundedRect(rect, RADIUS, RADIUS)


class Btn(QPushButton):
"""三种样式的自绘圆角按钮：accent / standard / subtle。"""

def __init__(
    self,
    text: str,
    style: str = "standard",
    height: int = 32,
    padx: int = 14,
    parent: QWidget | None = None,
):
    super().__init__(text, parent)
    self._style_kind = style
    self._state = "normal"
    self._base_text = text

    self.setFixedHeight(height)
    self.setFont(font_ui(9))
    self.setCursor(Qt.CursorShape.PointingHandCursor)

    fm = self.fontMetrics()
    min_w = fm.horizontalAdvance(text) + padx * 2
    self.setMinimumWidth(max(height, min_w))

    self._apply_style()

def _apply_style(self) -> None:
    is_disabled = self._state in ("disabled", "busy")

    if self._style_kind == "accent":
        bg = "#353c1b" if is_disabled else ACCENT
        fg = TEXT_3 if is_disabled else "#0a0a0a"
        hover_bg = bg if is_disabled else "#e9ffa6"
        pressed_bg = bg if is_disabled else "#b6d94a"
        border = "none"
    elif self._style_kind == "subtle":
        bg = "transparent"
        fg = TEXT_3 if is_disabled else TEXT_2
        hover_bg = "transparent" if is_disabled else LAYER_ALT
        hover_fg = fg if is_disabled else TEXT
        pressed_bg = "transparent" if is_disabled else "#252525"
        border = "none"
    else:  # standard
        bg = LAYER if is_disabled else LAYER_ALT
        fg = TEXT_3 if is_disabled else TEXT
        hover_bg = bg if is_disabled else "#232323"
        pressed_bg = bg if is_disabled else "#2b2b2b"
        border = f"1px solid {STROKE}"

    if self._style_kind == "subtle":
        self.setStyleSheet(f"""
            QPushButton {{
                background-color: {bg};
                color: {fg};
                border: {border};
                border-radius: {RADIUS_CTRL}px;
                padding: 0px 14px;
            }}
            QPushButton:hover {{
                background-color: {hover_bg};
                color: {hover_fg};
            }}
            QPushButton:pressed {{
                background-color: {pressed_bg};
                color: {hover_fg};
            }}
        """)
    else:
        self.setStyleSheet(f"""
            QPushButton {{
                background-color: {bg};
                color: {fg};
                border: {border};
                border-radius: {RADIUS_CTRL}px;
                padding: 0px 14px;
            }}
            QPushButton:hover {{
                background-color: {hover_bg};
            }}
            QPushButton:pressed {{
                background-color: {pressed_bg};
            }}
        """)

def set_state(self, state: str) -> None:
    """设置按钮状态：'normal' | 'busy' | 'disabled'。"""
    self._state = state
    if state == "normal":
        self.setEnabled(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
    else:
        self.setEnabled(False)
        self.setCursor(Qt.CursorShape.ArrowCursor)
    self._apply_style()


class Bar(QWidget):
"""圆头平滑补间进度条，0~100 范围，420ms 缓动过渡。"""

def __init__(self, height: int = 4, parent: QWidget | None = None):
    super().__init__(parent)
    self.setFixedHeight(height)
    self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    self._progress = 0.0

    self._anim = QPropertyAnimation(self, b"progress", self)
    self._anim.setDuration(420)
    self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

def _get_progress(self) -> float:
    return self._progress

def _set_progress(self, val: float) -> None:
    self._progress = max(0.0, min(100.0, float(val)))
    self.update()

progress = Property(float, _get_progress, _set_progress)

def set(self, value: float) -> None:
    target = max(0.0, min(100.0, float(value)))
    self._anim.stop()
    self._anim.setStartValue(self._progress)
    self._anim.setEndValue(target)
    self._anim.start()

def paintEvent(self, _event) -> None:
    painter = QPainter(self)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)

    w = float(self.width())
    h = float(self.height())
    r = h / 2.0

    # 轨道
    painter.setBrush(QColor(TRACK))
    painter.drawRoundedRect(QRectF(0.0, 0.0, w, h), r, r)

    # 进度填充
    if self._progress > 0.0 and w > 0.0:
        fill_w = w * (self._progress / 100.0)
        if fill_w < h:
            # 极小进度时用胶囊裁剪保证两端圆头不畸变
            path = QPainterPath()
            path.addRoundedRect(QRectF(0.0, 0.0, w, h), r, r)
            painter.setClipPath(path)
            painter.setBrush(QColor(ACCENT))
            painter.drawRect(QRectF(0.0, 0.0, fill_w, h))
        else:
            painter.setBrush(QColor(ACCENT))
            painter.drawRoundedRect(QRectF(0.0, 0.0, fill_w, h), r, r)


class _DotIndicator(QWidget):
"""8px 状态圆点，支持透明度呼吸闪烁。"""

def __init__(self, parent: QWidget | None = None):
    super().__init__(parent)
    self.setFixedSize(8, 8)
    self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    self._color = QColor(TEXT_3)
    self._alpha = 1.0

def set_color(self, color: QColor) -> None:
    self._color = color
    self.update()

def set_alpha(self, alpha: float) -> None:
    self._alpha = alpha
    self.update()

def paintEvent(self, _event) -> None:
    painter = QPainter(self)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    c = QColor(self._color)
    c.setAlphaF(max(0.15, min(1.0, self._alpha)))
    painter.setBrush(c)
    painter.drawEllipse(QRectF(0.0, 0.0, 8.0, 8.0))


class StatusDot(QWidget):
"""底部引擎状态指示器：ready / running（620ms 闪烁）/ error。"""

_STATE_MAP = {
    "ready": (TEXT_3, "READY"),
    "running": (ACCENT, "RUNNING"),
    "error": (DANGER, "ERROR"),
}

def __init__(self, parent: QWidget | None = None):
    super().__init__(parent)
    self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    layout = QHBoxLayout(self)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    self._dot = _DotIndicator(self)
    self._label = QLabel("READY", self)
    self._label.setFont(font_mono(8, bold=True))
    self._label.setStyleSheet(f"color: {TEXT_3}; background: transparent;")

    layout.addWidget(self._dot, 0, Qt.AlignmentFlag.AlignVCenter)
    layout.addWidget(self._label, 0, Qt.AlignmentFlag.AlignVCenter)
    layout.addStretch(1)

    self._blink_on = True
    self._blink_timer = QTimer(self)
    self._blink_timer.setInterval(310)  # 半周期 310ms，完整闪烁周期 620ms
    self._blink_timer.timeout.connect(self._on_blink)

    self.set("ready")

def _on_blink(self) -> None:
    self._blink_on = not self._blink_on
    self._dot.set_alpha(1.0 if self._blink_on else 0.22)

def set(self, state: str, text: str | None = None) -> None:
    color_hex, default_text = self._STATE_MAP.get(state, (TEXT_3, state.upper()))
    color = QColor(color_hex)
    self._dot.set_color(color)
    self._label.setText(text if text is not None else default_text)
    self._label.setStyleSheet(f"color: {color_hex}; background: transparent;")

    if state == "running":
        self._blink_on = True
        self._dot.set_alpha(1.0)
        if not self._blink_timer.isActive():
            self._blink_timer.start()
    else:
        self._blink_timer.stop()
        self._dot.set_alpha(1.0)


<<>>
