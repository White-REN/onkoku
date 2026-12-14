"""页面容器：切换时上滑归位。

对应 Tk 版的 `_slide_page`：新页从下方 88px 处上滑到 0，300ms 减速曲线
（WinUI 的 EntranceNavigationTransition 观感）。

故意不加淡入效果：页面里大量控件是 paintEvent 自绘的，套
QGraphicsOpacityEffect 会在动画期间把整页栅格化，文字发虚。

实测：QStackedWidget 内部布局只在尺寸变化时重排，动画期间 `move()` 不会被
覆盖，所以不必自己造容器。
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt
from PySide6.QtWidgets import QStackedWidget, QWidget

# Tk 版实测参数：位移够明显，且起始帧底部动作按钮正好落在窗沿外
SLIDE_OFFSET = 88
SLIDE_DURATION = 300


class AnimatedStack(QStackedWidget):
    """带进场动画的页面栈，接口与 QStackedWidget 完全一致。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._animation: QPropertyAnimation | None = None

    def slide_to(self, index: int, animate: bool = True) -> None:
        if index < 0 or index >= self.count():
            return

        if index == self.currentIndex() and self._animation is None:
            return

        self._stop_animation()

        self.setCurrentIndex(index)
        target = self.currentWidget()

        if target is None:
            return

        if not animate:
            target.move(0, 0)
            return

        # 首次切到还没显示过的页面时，宽高可能仍是默认值，先同步一次
        target.setGeometry(0, 0, self.width(), self.height())
        target.move(0, SLIDE_OFFSET)

        animation = QPropertyAnimation(target, b"pos", self)
        animation.setDuration(SLIDE_DURATION)
        animation.setStartValue(QPoint(0, SLIDE_OFFSET))
        animation.setEndValue(QPoint(0, 0))
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda: target.move(0, 0))
        self._animation = animation
        animation.start()

    def setCurrentIndex(self, index: int) -> None:
        """外部直接调用时不带动画，保持 Qt 原有语义。"""
        self._stop_animation()
        super().setCurrentIndex(index)
        widget = self.currentWidget()
        if widget is not None:
            widget.move(0, 0)

    def resizeEvent(self, event) -> None:
        """动画中缩放窗口时，布局会把页面拉回 (0, 0)。

        与其让它跳到一半再被拽回去，不如直接结束动画并归位。
        """
        super().resizeEvent(event)

        if self._animation is None:
            return

        self._animation.stop()
        self._animation = None

        widget = self.currentWidget()

        if widget is not None:
            widget.move(0, 0)

    def _stop_animation(self) -> None:
        if self._animation is None:
            return

        self._animation.stop()
        widget = self.currentWidget()

        if widget is not None:
            widget.move(0, 0)

        self._animation = None
