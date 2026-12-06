"""Onkoku 的 PySide6 基础控件。

每个控件用 paintEvent 自绘，保持和 Tk 版一致的圆角与配色。
本文件只放可复用的视觉件，不放业务逻辑。
"""

from PySide6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    QTimer,
    Property,
    Signal,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from qtui.theme import (
    ACCENT,
    BG,
    DANGER,
    LAYER,
    LAYER_ALT,
    RADIUS,
    RADIUS_CTRL,
    SIDEBAR,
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
        self._padx = padx
        self._hovered = False
        self._pressed = False

        self.setFixedHeight(height)
        self.setFont(font_ui(9))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFlat(True)

        self._update_min_width(text, padx, height)

    def sizeHint(self):
        """按钮宽度按文字实测。

        不覆写的话走 QPushButton 的默认 sizeHint，它按平台样式算，和我们的
        字体不一致，居中绘制时最后一个字会被省略号吃掉。
        """
        fm = self.fontMetrics()
        width = fm.horizontalAdvance(self._base_text) + self._padx * 2 + 10
        return QSize(max(self.height(), width), self.height() if self.height() else 32)

    def _update_min_width(self, text: str, padx: int = 14, height: int | None = None) -> None:
        h = height if height is not None else self.height()
        fm = self.fontMetrics()
        # +6 的余量：不同字号/缩放下 advance 会算得偏紧，右侧最后一个字常被切
        self.setMinimumWidth(max(h, fm.horizontalAdvance(text) + padx * 2 + 6))

    def setText(self, text: str) -> None:
        self._base_text = text
        if self._state != "busy":
            super().setText(text)
            self._update_min_width(text)
            self.update()

    def set_state(self, state: str) -> None:
        self._state = state
        self._pressed = False
        if state == "normal":
            super().setText(self._base_text)
            self.setEnabled(True)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self._update_min_width(self._base_text)
        elif state == "busy":
            # 忙碌时保留原文、只靠颜色变暗，拼省略号会被误读成「文字被截断」
            busy_label = self._base_text
            super().setText(busy_label)
            self.setEnabled(False)
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self._update_min_width(busy_label)
        else:
            super().setText(self._base_text)
            self.setEnabled(False)
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self._update_min_width(self._base_text)
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._pressed:
            self._pressed = False
            self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        is_disabled = self._state in ("disabled", "busy") or not self.isEnabled()
        border_color: QColor | None = None

        if self._style_kind == "accent":
            if is_disabled:
                bg = QColor("#353c1b")
                fg = QColor(TEXT_3)
            elif self._pressed:
                bg = QColor("#b6d94a")
                fg = QColor("#0a0a0a")
            elif self._hovered:
                bg = QColor("#e9ffa6")
                fg = QColor("#0a0a0a")
            else:
                bg = QColor(ACCENT)
                fg = QColor("#0a0a0a")
        elif self._style_kind == "subtle":
            if is_disabled:
                bg = None
                fg = QColor(TEXT_3)
            elif self._pressed:
                bg = QColor("#252525")
                fg = QColor(TEXT)
            elif self._hovered:
                bg = QColor(LAYER_ALT)
                fg = QColor(TEXT)
            else:
                bg = None
                fg = QColor(TEXT_2)
        else:  # standard
            border_color = QColor(STROKE)
            if is_disabled:
                bg = QColor(LAYER)
                fg = QColor(TEXT_3)
            elif self._pressed:
                bg = QColor("#2b2b2b")
                fg = QColor(TEXT)
            elif self._hovered:
                bg = QColor("#232323")
                fg = QColor(TEXT)
            else:
                bg = QColor(LAYER_ALT)
                fg = QColor(TEXT)

        rect = QRectF(self.rect())
        if border_color is not None:
            rect = rect.adjusted(0.5, 0.5, -0.5, -0.5)
            painter.setPen(QPen(border_color, 1.0))
        else:
            painter.setPen(Qt.PenStyle.NoPen)

        if bg is not None:
            painter.setBrush(bg)
            painter.drawRoundedRect(rect, RADIUS_CTRL, RADIUS_CTRL)
        elif border_color is not None:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, RADIUS_CTRL, RADIUS_CTRL)

        painter.setFont(self.font())
        painter.setPen(fg)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())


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

        painter.setBrush(QColor(TRACK))
        painter.drawRoundedRect(QRectF(0.0, 0.0, w, h), r, r)

        if self._progress > 0.0 and w > 0.0:
            fill_w = w * (self._progress / 100.0)
            if fill_w < h:
                path = QPainterPath()
                path.addRoundedRect(QRectF(0.0, 0.0, w, h), r, r)
                painter.setClipPath(path)
                painter.setBrush(QColor(ACCENT))
                painter.drawRect(QRectF(0.0, 0.0, fill_w, h))
            else:
                painter.setBrush(QColor(ACCENT))
                painter.drawRoundedRect(QRectF(0.0, 0.0, fill_w, h), r, r)


class _DotIndicator(QWidget):
    """8px 状态圆点，支持透明度闪烁。"""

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
    """状态指示器：左侧 8px 圆点 + 右侧标签（font_mono 8 bold，间距 8px）。"""

    _STATE_MAP = {
        "ready": (TEXT_3, "READY"),
        "running": (ACCENT, "RUNNING"),
        "done": (ACCENT, "DONE"),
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
        self._blink_timer.setInterval(620)
        self._blink_timer.timeout.connect(self._on_blink)

        self.set("ready")

    def _on_blink(self) -> None:
        self._blink_on = not self._blink_on
        self._dot.set_alpha(1.0 if self._blink_on else 0.22)

    def set(self, state: str, text: str | None = None) -> None:
        color_hex, default_text = self._STATE_MAP.get(state, (TEXT_3, state.upper()))
        self._dot.set_color(QColor(color_hex))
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


def _lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(c1.red() + (c2.red() - c1.red()) * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue() + (c2.blue() - c1.blue()) * t),
    )


class NavItem(QWidget):
    """侧边栏导航项。"""

    clicked = Signal()

    def __init__(self, code: str, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self._code = code
        self._title = title
        self._active = False
        self._hovered = False

        self._bar_h = 0.0
        self._hover_t = 0.0
        self._select_t = 0.0

        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._c_sidebar = QColor(SIDEBAR)
        self._c_layer_alt = QColor(LAYER_ALT)
        self._c_hover = _lerp_color(self._c_sidebar, self._c_layer_alt, 0.5)

        self._bar_anim = QPropertyAnimation(self, b"bar_height", self)
        self._bar_anim.setDuration(300)
        self._bar_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._select_anim = QPropertyAnimation(self, b"select_progress", self)
        self._select_anim.setDuration(300)
        self._select_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._hover_anim = QPropertyAnimation(self, b"hover_progress", self)
        self._hover_anim.setDuration(200)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _get_bar_h(self) -> float:
        return self._bar_h

    def _set_bar_h(self, val: float) -> None:
        self._bar_h = val
        self.update()

    bar_height = Property(float, _get_bar_h, _set_bar_h)

    def _get_select_t(self) -> float:
        return self._select_t

    def _set_select_t(self, val: float) -> None:
        self._select_t = val
        self.update()

    select_progress = Property(float, _get_select_t, _set_select_t)

    def _get_hover_t(self) -> float:
        return self._hover_t

    def _set_hover_t(self, val: float) -> None:
        self._hover_t = val
        self.update()

    hover_progress = Property(float, _get_hover_t, _set_hover_t)

    def set_active(self, active: bool) -> None:
        if self._active == active:
            return
        self._active = active

        target_bar = 22.0 if active else 0.0
        target_sel = 1.0 if active else 0.0

        self._bar_anim.stop()
        self._select_anim.stop()

        self._bar_anim.setStartValue(self._bar_h)
        self._bar_anim.setEndValue(target_bar)
        self._bar_anim.start()

        self._select_anim.setStartValue(self._select_t)
        self._select_anim.setEndValue(target_sel)
        self._select_anim.start()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())

        base_bg = _lerp_color(self._c_sidebar, self._c_hover, self._hover_t)
        bg = _lerp_color(base_bg, self._c_layer_alt, self._select_t)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(QRectF(0.0, 0.0, w, h), 6.0, 6.0)

        if self._bar_h > 0.2:
            bar_y = (h - self._bar_h) / 2.0
            painter.setBrush(QColor(ACCENT))
            painter.drawRoundedRect(QRectF(0.0, bar_y, 3.0, self._bar_h), 1.5, 1.5)

        code_color = _lerp_color(QColor(TEXT_3), QColor(ACCENT), self._select_t)
        painter.setFont(font_mono(8, bold=True))
        painter.setPen(code_color)
        painter.drawText(
            QRect(18, 0, 30, int(h)),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._code,
        )

        title_color = _lerp_color(QColor(TEXT_2), QColor(TEXT), self._select_t)
        painter.setFont(font_ui(10))
        painter.setPen(title_color)
        painter.drawText(
            QRect(48, 0, int(w) - 56, int(h)),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._title,
        )



class Chip(QWidget):
    """小标签：圆角 5px，自适应文字宽度，高度 20。"""

    def __init__(
        self,
        text: str = "",
        outline: bool = False,
        parent: QWidget | None = None,
        color: str | None = None,
    ):
        super().__init__(parent)
        self._text = text
        self._outline = outline
        self._color = color
        self._pad_x = 8

        self.setFixedHeight(20)
        self.setFont(font_mono(8))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.updateGeometry()

    def text(self) -> str:
        return self._text

    def set_color(self, color: str | None) -> None:
        if self._color != color:
            self._color = color
            self.update()

    def set_text(self, text: str) -> None:
        if self._text != text:
            self._text = text
            self.updateGeometry()
            self.update()

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        w = fm.horizontalAdvance(self._text) + self._pad_x * 2
        return QSize(max(20, w), 20)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect())
        if self._outline:
            rect = rect.adjusted(0.5, 0.5, -0.5, -0.5)
            painter.setPen(QPen(QColor(STROKE), 1.0))
        else:
            painter.setPen(Qt.PenStyle.NoPen)

        painter.setBrush(QColor(LAYER_ALT))
        painter.drawRoundedRect(rect, 5.0, 5.0)

        painter.setFont(self.font())
        painter.setPen(QColor(self._color or TEXT_3))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._text)





class Tile(QWidget):
    """卡片左上角的方块图标：40x40，圆角 8px。"""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._text = text

        self.setFixedSize(40, 40)
        self.setFont(font_mono(10, bold=True))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_text(self, text: str) -> None:
        if self._text != text:
            self._text = text
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(LAYER_ALT))
        painter.drawRoundedRect(QRectF(0.0, 0.0, 40.0, 40.0), 8.0, 8.0)

        painter.setFont(self.font())
        painter.setPen(QColor(ACCENT))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._text)


def _lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(c1.red() + (c2.red() - c1.red()) * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue() + (c2.blue() - c1.blue()) * t),
    )

class Segmented(QWidget):
    """胶囊形分段选择器，等宽选项，选中胶囊带 160ms 平滑滑动补间。"""

    changed = Signal(int)

    def __init__(
        self,
        options: list[str],
        index: int = 0,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._options = list(options) if options else [""]
        count = len(self._options)
        self._index = max(0, min(count - 1, index))
        self._pos = float(self._index)
        self._hover_idx = -1

        self.setFixedHeight(30)
        self.setFont(font_ui(9))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        fm = self.fontMetrics()
        max_text_w = max((fm.horizontalAdvance(opt) for opt in self._options), default=24)
        item_w = max(44, max_text_w + 24)
        self.setMinimumWidth(item_w * count + 4)

        self._anim = QPropertyAnimation(self, b"slider_pos", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _get_slider_pos(self) -> float:
        return self._pos

    def _set_slider_pos(self, val: float) -> None:
        self._pos = float(val)
        self.update()

    slider_pos = Property(float, _get_slider_pos, _set_slider_pos)

    def index(self) -> int:
        return self._index

    def set_index(self, index: int, emit: bool = False) -> None:
        count = len(self._options)
        target = max(0, min(count - 1, index))
        changed = target != self._index
        self._index = target

        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(float(target))
        self._anim.start()

        if emit and changed:
            self.changed.emit(target)

    def _hit_index(self, x: float) -> int:
        count = len(self._options)
        inner_w = max(1.0, float(self.width()) - 4.0)
        rel_x = max(0.0, min(inner_w - 0.001, x - 2.0))
        return int(rel_x / (inner_w / count))

    def mouseMoveEvent(self, event) -> None:
        idx = self._hit_index(event.position().x())
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_idx != -1:
            self._hover_idx = -1
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self._hit_index(event.position().x())
            if idx != self._index:
                self.set_index(idx, emit=True)
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        r = h / 2.0

        # 外轨道背景与 1px STROKE 描边
        outer_rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        painter.setPen(QPen(QColor(STROKE), 1.0))
        painter.setBrush(QColor(LAYER_ALT))
        painter.drawRoundedRect(outer_rect, r, r)

        count = len(self._options)
        inner_x = 2.0
        inner_y = 2.0
        inner_w = max(1.0, w - 4.0)
        inner_h = max(1.0, h - 4.0)
        item_w = inner_w / count
        pill_r = inner_h / 2.0

        # 选中项胶囊滑块（背景 STROKE）
        pill_x = inner_x + self._pos * item_w
        pill_rect = QRectF(pill_x, inner_y, item_w, inner_h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(STROKE))
        painter.drawRoundedRect(pill_rect, pill_r, pill_r)

        # 绘制选项文字
        painter.setFont(self.font())
        c_active = QColor(TEXT)
        c_hover = QColor(TEXT_2)
        c_normal = QColor(TEXT_3)

        for i, label in enumerate(self._options):
            dist = abs(self._pos - i)
            if dist < 1.0:
                base = c_hover if i == self._hover_idx else c_normal
                fg = _lerp_color(base, c_active, 1.0 - dist)
            elif i == self._hover_idx:
                fg = c_hover
            else:
                fg = c_normal

            painter.setPen(fg)
            cell_rect = QRectF(inner_x + i * item_w, 0.0, item_w, h)
            painter.drawText(cell_rect, Qt.AlignmentFlag.AlignCenter, label)



class LogPanel(QWidget):
    """日志输出面板：顶部大写标题 + 下方自动滚动只读日志框。"""

    def __init__(self, title: str = "OUTPUT", parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self._title = QLabel(title, self)
        self._title.setFont(font_mono(8, letter_spacing=1.0))
        self._title.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        root.addWidget(self._title)

        self._view = QPlainTextEdit(self)
        self._view.setReadOnly(True)
        self._view.setFont(font_mono(8))
        self._view.setMinimumHeight(160)
        self._view.setFrameShape(QFrame.Shape.NoFrame)
        self._view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._view.setStyleSheet(f"""
            QPlainTextEdit {{
                background-color: {LAYER};
                color: {TEXT_2};
                border: none;
                border-radius: 8px;
                padding: 10px;
                selection-background-color: {ACCENT};
                selection-color: #0a0a0a;
            }}
        """)
        root.addWidget(self._view, 1)

    def text(self) -> str:
        """当前全部日志文本（测试与调试用）。"""
        return self._view.toPlainText()

    def append(self, text: str) -> None:
        self._view.appendPlainText(text)
        self._view.moveCursor(QTextCursor.MoveOperation.End)
        sb = self._view.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())

    def clear(self) -> None:
        self._view.clear()





class StageRow(QWidget):
    """流水线阶段行，固定高度 32px。"""

    _STATE_MAP = {
        "pending": (TEXT_3, "等待"),
        "running": (ACCENT, "进行中"),
        "done": (ACCENT, "完成"),
        "error": (DANGER, "失败"),
    }

    def __init__(
        self,
        index: str,
        name: str,
        desc: str | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setFixedHeight(32)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self._index = QLabel(index, self)
        self._index.setFixedWidth(24)
        self._index.setFont(font_mono(8))
        self._index.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._index.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        row.addWidget(self._index, 0, Qt.AlignmentFlag.AlignVCenter)

        self._name = QLabel(name, self)
        self._name.setFont(font_ui(9))
        self._name.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        row.addWidget(self._name, 0, Qt.AlignmentFlag.AlignVCenter)

        self._desc = QLabel(desc or "", self)
        self._desc.setFont(font_ui(8))
        self._desc.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        self._desc.setVisible(bool(desc))
        if desc:
            row.addSpacing(8)
        row.addWidget(self._desc, 0, Qt.AlignmentFlag.AlignVCenter)

        row.addStretch(1)

        self._status = QLabel("等待", self)
        self._status.setFont(font_mono(8))
        self._status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._status.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        row.addWidget(self._status, 0, Qt.AlignmentFlag.AlignVCenter)

        self.set_state("pending")

    def set_state(self, state: str, text: str | None = None) -> None:
        color_hex, default_text = self._STATE_MAP.get(state, (TEXT_3, state))
        self._status.setText(text if text is not None else default_text)
        self._status.setStyleSheet(f"color: {color_hex}; background: transparent;")


from qtui.widgets import Bar, Card

def _set_fg(label: QLabel, color: str) -> None:
    pal = label.palette()
    pal.setColor(QPalette.ColorRole.WindowText, QColor(color))
    label.setPalette(pal)

class StatusCard(Card):
    _STATE_MAP = {
        "idle": ("IDLE", TEXT_3),
        "running": ("RUNNING", ACCENT),
        "done": ("DONE", ACCENT),
        "error": ("ERROR", DANGER),
    }

    def __init__(self, title: str, subtitle: str = "", parent=None):
        super().__init__(parent=parent)
        self.setFixedHeight(96)

        body = self.body
        body.setContentsMargins(14, 12, 14, 12)
        body.setSpacing(0)

        f_title = font_ui(10, bold=True)
        f_sub = font_mono(7)
        f_state = font_mono(7, bold=True)
        f_step = font_ui(8)

        h_title = QFontMetrics(f_title).height() + 4
        h_sub = QFontMetrics(f_sub).height() + 4
        h_state = QFontMetrics(f_state).height() + 4
        h_step = QFontMetrics(f_step).height() + 4
        h_top = max(h_title, h_sub, h_state)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(0)

        title_lbl = QLabel(title, self)
        title_lbl.setFont(f_title)
        title_lbl.setStyleSheet(f"color: {TEXT}; background: transparent;")
        title_lbl.setFixedHeight(h_title)

        sub_lbl = QLabel(subtitle, self)
        sub_lbl.setFont(f_sub)
        sub_lbl.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        sub_lbl.setFixedHeight(h_sub)

        self.state_label = QLabel("IDLE", self)
        self.state_label.setFont(f_state)
        self.state_label.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        self.state_label.setFixedHeight(h_state)

        top.addWidget(title_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        if subtitle:
            top.addSpacing(8)
            top.addWidget(sub_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            sub_lbl.hide()
        top.addStretch(1)
        top.addWidget(self.state_label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.bar = Bar(height=5, parent=self)

        self.step_label = QLabel("就绪", self)
        self.step_label.setFont(f_step)
        self.step_label.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        self.step_label.setFixedHeight(h_step)

        # 总内容高度 = h_top + 5 + h_step；可用内高 = 96 - 24 = 72
        rem = max(4, 72 - h_top - 5 - h_step)
        gap1 = round(rem * 14 / 23)
        gap2 = rem - gap1

        body.addLayout(top)
        body.addSpacing(gap1)
        body.addWidget(self.bar)
        body.addSpacing(gap2)
        body.addWidget(self.step_label)

    def set_status(self, state: str, text: str | None = None, progress: float | None = None) -> None:
        # 未知状态保持可读性：至少把传入的状态原样大写显示出来
        label, color = self._STATE_MAP.get(state, (str(state).upper(), TEXT_3))
        self.state_label.setText(label)
        self.state_label.setStyleSheet(f"color: {color}; background: transparent;")
        if text is not None:
            self.step_label.setText(text)
        if progress is not None:
            self.bar.set(progress)




import paths

class BrandLogo(QWidget):
    """侧边栏左上角品牌图标，固定 32x32。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(32, 32)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._pixmap: QPixmap | None = None
        logo_file = paths.RESOURCE_DIR / "assets" / "logo.png"
        if logo_file.is_file():
            pm = QPixmap(str(logo_file))
            if not pm.isNull():
                self._pixmap = pm.scaled(
                    32,
                    32,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if self._pixmap is not None:
            x = (32 - self._pixmap.width()) // 2
            y = (32 - self._pixmap.height()) // 2
            painter.drawPixmap(x, y, self._pixmap)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(LAYER_ALT))
            painter.drawRoundedRect(QRectF(0.0, 0.0, 32.0, 32.0), 8.0, 8.0)

            painter.setFont(font_mono(7, bold=True))
            painter.setPen(QColor(ACCENT))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "[ST]")





class SectionHeading(QWidget):
    """分组标题行，固定高度 16。"""

    def __init__(
        self,
        title: str,
        note: str = "",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._title = title.upper()
        self._note = note

        self.setFixedHeight(16)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        """标题 + 注记的实际宽度。

        默认 QWidget 的 sizeHint 是 (-1, -1)，放进带 stretch 的
        QHBoxLayout 里会被压成 0 宽，标题就看不见了。
        """
        fm_bullet = QFontMetrics(font_mono(7))
        fm_title = QFontMetrics(font_mono(8, bold=True))
        fm_note = QFontMetrics(font_mono(8))

        width = fm_bullet.horizontalAdvance("\u25aa") + 7
        width += fm_title.horizontalAdvance(self._title) + 4

        if self._note:
            width += fm_note.horizontalAdvance(self._note) + 16

        return QSize(int(width) + 4, 16)

    def set_note(self, note: str) -> None:
        if self._note != note:
            self._note = note
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())

        # 最左 "▪"（font_mono 7，ACCENT）
        glyph_font = font_mono(7)
        painter.setFont(glyph_font)
        painter.setPen(QColor(ACCENT))
        glyph_w = float(painter.fontMetrics().horizontalAdvance("▪"))
        painter.drawText(
            QRectF(0.0, 0.0, glyph_w + 2.0, h),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "▪",
        )

        # 右侧可选注记（font_mono 8，TEXT_3）
        note_w = 0.0
        if self._note:
            painter.setFont(font_mono(8))
            painter.setPen(QColor(TEXT_3))
            note_w = float(painter.fontMetrics().horizontalAdvance(self._note))
            painter.drawText(
                QRectF(max(0.0, w - note_w), 0.0, note_w, h),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                self._note,
            )

        # 标题（font_mono 8 bold，TEXT_3，全大写）
        title_x = glyph_w + 7.0
        right_bound = (w - note_w - 8.0) if self._note else w
        title_w = max(0.0, right_bound - title_x)
        if title_w > 0.0:
            painter.setFont(font_mono(8, bold=True))
            painter.setPen(QColor(TEXT_3))
            painter.drawText(
                QRectF(title_x, 0.0, title_w, h),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                self._title,
            )


class _ModelRow(QWidget):
    """模型列表的一行：标记 / 标题 / 徽章 / 副标题 / 右侧大小。"""

    clicked = Signal(int)

    def __init__(self, index: int, data: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self._index = index
        self._selected = bool(data.get("selected"))

        self.setFixedHeight(44)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._apply_background()

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 0, 12, 0)
        row.setSpacing(8)

        self.mark = QLabel(data.get("mark", "○"), self)
        self.mark.setFont(font_mono(9))
        self.mark.setFixedWidth(12)
        row.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)

        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)

        self.title = QLabel(data.get("label", ""), self)
        self.title.setFont(font_ui(10, bold=True))
        head.addWidget(self.title, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        badge_text = data.get("badge", "")
        self.badge = QLabel(badge_text, self)
        self.badge.setFont(font_mono(7, bold=True))
        self.badge.setStyleSheet(
            "color: %s; background: transparent;" % data.get("badge_color", TEXT_2)
        )
        self.badge.setVisible(bool(badge_text))
        head.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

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

        self.set_selected(self._selected)

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self.mark.setText("●" if selected else "○")
        self.mark.setStyleSheet(
            "color: %s; background: transparent;" % (ACCENT if selected else TEXT_3)
        )
        self.title.setStyleSheet(
            "color: %s; background: transparent;" % (TEXT if selected else TEXT_2)
        )
        self._apply_background()

    def _apply_background(self) -> None:
        fill = LAYER_ALT if self._selected else LAYER
        self.setStyleSheet("background: %s; border-radius: 6px;" % fill)

    def mousePressEvent(self, event) -> None:
        self.clicked.emit(self._index)
        super().mousePressEvent(event)


class ModelList(QWidget):
    """模型选择列表：若干行 + 底部动作按钮。

    只管显示与交互，不知道模型从哪来——数据由调用方通过 set_items 传入，
    这样换数据源（本地目录 / 下载表）时界面不用改。
    """

    selected_changed = Signal(int)
    action_clicked = Signal()
    open_folder_clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._rows_layout = QVBoxLayout()
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(2)
        root.addLayout(self._rows_layout)

        root.addSpacing(12)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(8)

        self.footer_label = QLabel("", self)
        self.footer_label.setFont(font_ui(9))
        self.footer_label.setStyleSheet("color: %s; background: transparent;" % TEXT_3)
        footer.addWidget(self.footer_label, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.open_button = Btn("打开目录", style="standard", height=26, padx=12, parent=self)
        self.open_button.clicked.connect(self.open_folder_clicked.emit)
        footer.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.action_button = Btn("下载", style="accent", height=26, padx=14, parent=self)
        self.action_button.clicked.connect(self.action_clicked.emit)
        footer.addWidget(self.action_button, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        root.addLayout(footer)

        self.rows: list[_ModelRow] = []
        self._current = -1

    def set_items(self, items: list[dict]) -> None:
        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        self.rows = []

        for index, data in enumerate(items):
            row = _ModelRow(index, data, self)
            row.clicked.connect(self._on_row_clicked)
            self._rows_layout.addWidget(row)
            self.rows.append(row)

            if data.get("selected"):
                self._current = index

    def set_action(self, text: str, enabled: bool = True) -> None:
        self.action_button.setText(text)
        self.action_button.setEnabled(enabled)
        self.action_button.set_state("normal" if enabled else "disabled")

    def set_footer(self, text: str) -> None:
        self.footer_label.setText(text)

    def _on_row_clicked(self, index: int) -> None:
        if index == self._current:
            return

        self._current = index

        for row in self.rows:
            row.set_selected(row._index == index)

        self.selected_changed.emit(index)


class ModelBox(QWidget):
    """当前模型的紧凑选择框：文件名 + 大小 + ▾。

    对应 Tk 版设置页右上角那个小方框——只显示正在用的模型，点开才是完整列表。
    """

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(34)
        self.setMinimumWidth(240)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._hover = False

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 0, 10, 0)
        row.setSpacing(8)

        self.name_label = QLabel("未选择模型", self)
        self.name_label.setFont(font_mono(8))
        self.name_label.setStyleSheet("color: %s; background: transparent;" % TEXT)
        row.addWidget(self.name_label, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.size_label = QLabel("", self)
        self.size_label.setFont(font_mono(7))
        self.size_label.setStyleSheet("color: %s; background: transparent;" % TEXT_3)
        row.addWidget(self.size_label, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.arrow_label = QLabel("▾", self)
        self.arrow_label.setFont(font_mono(8))
        self.arrow_label.setStyleSheet("color: %s; background: transparent;" % TEXT_3)
        row.addWidget(self.arrow_label, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def set_model(self, name: str, size: str = "") -> None:
        self.name_label.setText(name)
        self.size_label.setText(size)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(QColor(BG))
        painter.setPen(QPen(QColor(ACCENT if self._hover else STROKE), 1.0))
        painter.drawRoundedRect(rect, 6.0, 6.0)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        self.clicked.emit()
        super().mousePressEvent(event)
