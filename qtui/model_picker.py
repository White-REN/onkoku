"""模型选择弹窗。

对应 Tk 版的 `_show_model_menu`：点开当前模型框后弹出的选择列表，
每行一个模型，未下载的右侧带「下载」按钮，底部是「打开目录 / 取消」。
"""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QRectF,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QGraphicsOpacityEffect,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from qtui.theme import ACCENT, LAYER, LAYER_ALT, STROKE, TEXT, TEXT_2, TEXT_3, font_mono, font_ui
from qtui.widgets import Btn


def _alive_widget(widget) -> bool:
    """包装对象是否仍指向活着的 C++ 对象（弹窗用了 WA_DeleteOnClose）。"""
    try:
        import shiboken6

        return widget is not None and shiboken6.isValid(widget)
    except Exception:
        return widget is not None


class _DialogFrame(QWidget):
    """弹窗底板：圆角 12、1px 描边、抗锯齿自绘。

    原来直接复用 Card，半径是全局的 10，和弹窗这种"浮层"不匹配；
    而且 Card 的绘制没有为无边框窗口调过边距，边缘会有半像素错位。
    """

    def __init__(self, parent: QWidget | None = None, radius: float = 12.0):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._radius = radius

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 内缩半像素，1px 描边才不会糊成两像素
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(QColor(LAYER))
        painter.setPen(QPen(QColor(STROKE), 1.0))
        painter.drawRoundedRect(rect, self._radius, self._radius)

def _make_divider(parent: QWidget) -> QFrame:
    line = QFrame(parent)
    line.setFixedHeight(1)
    line.setStyleSheet(f"background: {STROKE}; border: none;")
    return line

class _PickerRow(QWidget):
    """单行模型项：状态指示 / 标题+徽章+说明 / 体积与操作按钮。"""

    clicked = Signal(int)
    download_clicked = Signal(int)
    cancel_clicked = Signal(int)

    def __init__(self, index: int, data: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self._index = index
        self._using = bool(data.get("using", False))
        self._installed = bool(data.get("installed", True))
        self._downloading = False
        self._cancelling = False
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
            # 只上颜色，不加底和框——之前每个字都被圈在圆角矩形里，很吵
            badge_label.setStyleSheet(f"color: {badge_color}; background: transparent;")
            title_row.addWidget(badge_label)

        title_row.addStretch(1)
        info_col.addLayout(title_row)

        # 将体积与副标题合并到同一行，减少右侧视觉杂乱
        size_text = data.get("size", "").strip()
        note_text = data.get("note", "").strip()
        sub_parts = [p for p in (size_text, note_text) if p]

        self._base_note = " · ".join(sub_parts)
        self.note = QLabel(self._base_note, self)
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

        self._partial = int(data.get("partial") or 0)

        self.button = Btn("继续" if self._partial else "下载",
                          style="standard", height=24, padx=10, parent=self)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setVisible(not self._installed)
        self.button.clicked.connect(self._on_button_clicked)
        row.addWidget(self.button)

        self._refresh_style()

    def set_progress(self, percent: float, detail: str = "") -> None:
        self._downloading = True
        self.button.setText("取消")
        self.button.setVisible(True)
        self.status_label.setVisible(False)

        # 3.6GB 下前几分钟百分比还是 0，显示一位小数才看得出在动
        pct = "%.1f%%" % (percent * 100) if percent < 0.01 else "%d%%" % round(percent * 100)
        self.note.setText("%s · %s" % (pct, detail) if detail else pct)
        # 进度行用强调色，和静态说明区分开
        self.note.setStyleSheet(f"color: {ACCENT}; background: transparent;")

    def set_selected(self, selected: bool) -> None:
        """只改视觉选中态，不动配置——应用与否由底部「确定」决定。"""
        self._using = selected
        self.mark.setText("●" if selected else ("○" if self._installed else "◌"))
        self.mark.setStyleSheet(
            f"color: {ACCENT if selected else (TEXT_2 if self._installed else TEXT_3)};"
            "background: transparent;"
        )
        self.title.setStyleSheet(
            f"color: {TEXT if (selected or self._installed) else TEXT_2};"
            "background: transparent;"
        )
        self._refresh_style()

    def set_done(self, text: str = "已下载完成，可以点「确定」启用") -> None:
        """下载成功的正反馈。

        原来下完只是把列表刷一遍，按钮从「取消」变回「下载」——用户看不出
        到底成没成，尤其 4.8GB 的模型下了半小时。这里明确给一句话。
        """
        self._downloading = False
        self._cancelling = False
        self._installed = True
        self.status_label.setVisible(False)
        self.button.setText("已安装")
        self.button.set_state("disabled")
        self.button.setVisible(True)
        self.note.setText(text)
        self.note.setStyleSheet(f"color: {ACCENT}; background: transparent;")

    def set_failed(self) -> None:
        """下载失败：右侧恢复成可点的「重试」，别让用户卡在百分比上。"""
        self._downloading = False
        self.status_label.setVisible(False)
        self.button.setText("重试")
        self.button.set_state("normal")
        self.button.setVisible(True)
        self.note.setText(self._base_note)
        self.note.setStyleSheet(f"color: {TEXT_3}; background: transparent;")

    def _on_button_clicked(self) -> None:
        if self._downloading:
            # 取消只发一次：按钮立刻失效，避免连点堆一串取消信号
            if getattr(self, "_cancelling", False):
                return

            self._cancelling = True
            self.button.setText("正在取消…")
            self.button.set_state("disabled")
            self.cancel_clicked.emit(self._index)
        else:
            self.download_clicked.emit(self._index)

    def set_connecting(self) -> None:
        """已受理、还没开始传数据。必须有反馈，否则按钮看着还像能点。"""
        self._downloading = True
        self.button.setText("取消")
        self.button.setVisible(True)
        self.status_label.setVisible(False)
        self.note.setText("正在连接…")

    def set_cancelling(self) -> None:
        """取消已经点了、但网络还没真正断开。重开弹窗时要能恢复这个状态。"""
        self._downloading = True
        self._cancelling = True
        self.button.setText("正在取消…")
        self.button.set_state("disabled")
        self.button.setVisible(True)
        self.status_label.setVisible(False)

    def set_cancelled(self, partial: int | None = None) -> None:
        if partial is not None:
            # 刚下过一段的文件，磁盘上已经有 .part，按钮要说「继续」而不是「下载」
            self._partial = partial

        self._downloading = False
        self._cancelling = False
        self.button.setText("继续" if self._partial else "下载")
        self.button.set_state("normal")
        self.button.setVisible(True)
        self.status_label.setVisible(False)
        self.note.setText(self._base_note)
        self.note.setStyleSheet(f"color: {TEXT_3}; background: transparent;")

    def _refresh_style(self) -> None:
        if self._using:
            bg = LAYER_ALT
        elif self._hover:
            bg = LAYER_ALT
        else:
            bg = LAYER

        self.setStyleSheet(f"background: {bg}; border-radius: 8px;")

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
                self._on_button_clicked()
        super().mousePressEvent(event)

class ModelPickerDialog(QDialog):
    """无边框选择弹窗。"""

    picked = Signal(int)
    download_requested = Signal(int)
    cancel_requested = Signal(int)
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
        self._closing = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.card = _DialogFrame(self)
        outer.addWidget(self.card)
        # 底板自己排内容，不再借用 Card 的 body 布局
        self.card_layout = QVBoxLayout(self.card)
        self.card_layout.setContentsMargins(0, 0, 0, 0)
        self.card_layout.setSpacing(0)
        body = self.card_layout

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
        self.card_layout.addWidget(head_wrap)
        self.card_layout.addWidget(_make_divider(self.card))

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
        self.card_layout.addWidget(self._scroll)

        self.card_layout.addWidget(_make_divider(self.card))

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

        # 选中不等于应用：点行只是打勾，按这里才写入配置
        self.confirm_button = Btn("确定", style="accent", height=26, padx=16, parent=footer_wrap)
        self.confirm_button.set_state("disabled")
        self.confirm_button.clicked.connect(self._on_confirm)
        footer.addWidget(self.confirm_button)

        self.card_layout.addWidget(footer_wrap)

        self.rows: list[_PickerRow] = []

    def set_items(self, items: list[dict], selected: int | None = None) -> None:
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
            row.cancel_clicked.connect(self.cancel_requested.emit)
            self._rows_layout.addWidget(row)
            self.rows.append(row)

        # 当前生效项 = 打开时显示的「当前使用」；selected 用于下载完成后预选
        self._active = next((i for i, d in enumerate(items) if d.get("using")), -1)
        self._pending = self._active if selected is None else selected
        self._items = items
        self._sync_pending()

        # 计算列表自然高度，最多展示约 6 行（360px），超出自动滚动
        self._list_container.adjustSize()
        content_h = self._list_container.sizeHint().height()
        self._scroll.setFixedHeight(min(max(content_h, 64), 360))
        self.adjustSize()

    def set_progress(self, index: int, percent: float, detail: str = "") -> None:
        if 0 <= index < len(self.rows):
            self.rows[index].set_progress(percent, detail)

    def center_on(self, host: QWidget | None = None) -> None:
        """居中显示在宿主窗口上。

        原来是贴着按钮下方弹，但它本身是模态窗、不是菜单：挂在右下角要么挡住
        按钮，要么碰到屏幕边缘往上翻，每次位置还不一样。
        """
        self.adjustSize()

        target = host.window() if isinstance(host, QWidget) else None

        if target is not None and target.isVisible():
            # 用客户区而不是 frameGeometry：后者含标题栏和边框，会让弹窗整体偏上
            top_left = target.mapToGlobal(QPoint(0, 0))
            center = top_left + QPoint(target.width() // 2, target.height() // 2)
        else:
            center = QGuiApplication.primaryScreen().availableGeometry().center()

        x = center.x() - self.width() // 2
        y = center.y() - self.height() // 2

        self._show_scrim(target)
        self.move(x, y + 10)          # 起手往下压 10px，动画里升到位

        # 用底板自身的透明度做淡入：窗口级 windowOpacity 在部分 Windows
        # 组合环境下首帧会直接给成不透明，看起来就像"没动画"
        effect = QGraphicsOpacityEffect(self.card)
        effect.setOpacity(0.0)
        self.card.setGraphicsEffect(effect)

        self.show()
        self.raise_()
        self.activateWindow()

        # 淡入 + 上浮，150ms 就够；太慢会挡手
        fade = QPropertyAnimation(effect, b"opacity", self)
        fade.setDuration(150)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.Type.OutCubic)

        rise = QPropertyAnimation(self, b"pos", self)
        rise.setDuration(170)
        rise.setStartValue(QPoint(x, y + 10))
        rise.setEndValue(QPoint(x, y))
        rise.setEasingCurve(QEasingCurve.Type.OutCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(fade)
        group.addAnimation(rise)

        def drop_effect() -> None:
            if _alive_widget(self.card):
                self.card.setGraphicsEffect(None)

        group.finished.connect(drop_effect)
        group.start()

        self._enter_animation = group

    def _show_scrim(self, host: QWidget | None) -> None:
        """宿主窗口铺一层半透明遮罩。

        弹窗底色和页面底色都接近纯黑，不遮一下就是"融在一起"，
        用户分不清哪层是模态的。
        """
        if host is None:
            return

        scrim = QWidget(host)
        scrim.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        scrim.setStyleSheet("background: rgba(0, 0, 0, 130);")
        scrim.setGeometry(host.rect())
        scrim.show()
        scrim.raise_()
        self._scrim = scrim
        self._scrim_host = host

        # 宿主最大化/还原时遮罩要跟着变，否则会露出一截没压暗的区域
        host.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        if (
            event.type() == QEvent.Type.Resize
            and getattr(self, "_scrim_host", None) is watched
            and getattr(self, "_scrim", None) is not None
        ):
            self._scrim.setGeometry(watched.rect())

        return super().eventFilter(watched, event)

    def done(self, result: int) -> None:
        """退场也走动画：淡出 + 轻微下沉，结束后才真正关闭。

        进场有动画、退场直接消失会很突兀——尤其是「确定」和「取消」两条路
        视觉上完全一样，用户不容易确认操作生效了。
        """
        if getattr(self, "_closing", False):
            return

        self._closing = True
        self.setEnabled(False)

        effect = QGraphicsOpacityEffect(self.card)
        effect.setOpacity(1.0)
        self.card.setGraphicsEffect(effect)

        fade = QPropertyAnimation(effect, b"opacity", self)
        fade.setDuration(120)
        fade.setStartValue(1.0)
        fade.setEndValue(0.0)
        fade.setEasingCurve(QEasingCurve.Type.InCubic)

        start = self.pos()
        sink = QPropertyAnimation(self, b"pos", self)
        sink.setDuration(140)
        sink.setStartValue(start)
        sink.setEndValue(QPoint(start.x(), start.y() + 8))
        sink.setEasingCurve(QEasingCurve.Type.InCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(fade)
        group.addAnimation(sink)
        group.finished.connect(lambda: self._close_now(result))
        self._exit_animation = group
        group.start()

    def _close_now(self, result: int) -> None:
        host = getattr(self, "_scrim_host", None)

        if host is not None:
            host.removeEventFilter(self)
            self._scrim_host = None

        scrim = getattr(self, "_scrim", None)

        if scrim is not None:
            scrim.deleteLater()
            self._scrim = None

        super().done(result)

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

    @property
    def is_closing(self) -> bool:
        """正在播退场动画：此时 isVisible() 仍是 True，但马上就要销毁。"""
        return bool(getattr(self, "_closing", False))

    def _on_row_clicked(self, index: int) -> None:
        if index == self._pending:
            return

        self._pending = index
        self._sync_pending()

    def _sync_pending(self) -> None:
        for row in self.rows:
            selected = row._index == self._pending
            is_active = row._index == self._active

            row.set_selected(selected)

            # 「当前使用」只给真正在用的那行；新选中的用「将使用」区分
            if is_active:
                text, color = "当前使用", ACCENT
            elif selected:
                text, color = "将使用", TEXT_2
            else:
                text, color = "", TEXT_3

            row.status_label.setText(text)
            row.status_label.setStyleSheet(f"color: {color}; background: transparent;")
            row.status_label.setVisible(bool(text))

        # 选中的就是当前在用的那个，没有可应用的改动
        can_apply = self._pending >= 0 and self._pending != self._active
        self.confirm_button.set_state("normal" if can_apply else "disabled")

    def _on_confirm(self) -> None:
        if self._pending < 0:
            return

        self.picked.emit(self._pending)
        self.accept()
