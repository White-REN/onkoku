"""工作台页面用的组件。"""

from pathlib import Path as _Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from qtui.theme import (
    STROKE_SOFT,
    TEXT,
    TEXT_2,
    TEXT_3,
    font_mono,
    font_ui,
)
from qtui.widgets import StatusCard, Btn, Card, Chip, Tile

class HomeCard(Card):
    """可复用的工作台流水线入口卡片。"""

    clicked = Signal()

    def __init__(
        self,
        glyph: str,
        title: str,
        subtitle: str,
        description: str,
        chips: list[str],
        footnote: str,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMinimumHeight(300)

        # 覆盖 Card 默认的 4px 边距为 14px
        self.body.setContentsMargins(14, 14, 14, 14)
        self.body.setSpacing(0)

        # 1. Tile 40x40（左上角）
        tile_row = QHBoxLayout()
        tile_row.setContentsMargins(0, 0, 0, 0)
        tile_row.setSpacing(0)
        self._tile = Tile(glyph, self)
        tile_row.addWidget(self._tile, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        tile_row.addStretch(1)
        self.body.addLayout(tile_row)

        self.body.addSpacing(14)

        # 2. 标题：font_ui 15 bold TEXT
        self._title = QLabel(title, self)
        self._title.setFont(font_ui(15, bold=True))
        self._title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        self.body.addWidget(self._title)

        self.body.addSpacing(4)

        # 3. 副标题：font_mono 8 TEXT_3
        self._subtitle = QLabel(subtitle, self)
        self._subtitle.setFont(font_mono(8))
        self._subtitle.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        self.body.addWidget(self._subtitle)

        self.body.addSpacing(12)

        # 4. 描述：font_ui 9 TEXT_2，左对齐自动换行
        self._description = QLabel(description, self)
        self._description.setFont(font_ui(9))
        self._description.setWordWrap(True)
        self._description.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._description.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._description.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        self.body.addWidget(self._description)

        self.body.addSpacing(14)

        # 5. Chip 行：若干 Chip 横向排列，间距 6
        chips_row = QHBoxLayout()
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(6)
        self._chips: list[Chip] = []
        for text in chips:
            chip = Chip(text, parent=self)
            chips_row.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)
            self._chips.append(chip)
        chips_row.addStretch(1)
        self.body.addLayout(chips_row)

        # 6. 弹性空白，把后面的内容推到底部
        self.body.addStretch(1)

        # 7. 1px 分隔线 STROKE_SOFT，上下各 (14, 10)
        self.body.addSpacing(14)
        sep = QFrame(self)
        sep.setFixedHeight(1)
        sep.setFrameShape(QFrame.Shape.NoFrame)
        sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sep.setStyleSheet(f"background-color: {STROKE_SOFT};")
        self.body.addWidget(sep)
        self.body.addSpacing(10)

        # 8. 底部一行：左侧 footnote，右侧 Btn "进入"
        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(12)

        self._footnote = QLabel(footnote, self)
        self._footnote.setFont(font_ui(8))
        self._footnote.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        bottom_row.addWidget(self._footnote, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self._enter_btn = Btn("进入", style="standard", parent=self)
        self._enter_btn.clicked.connect(self.clicked.emit)
        bottom_row.addWidget(self._enter_btn, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.body.addLayout(bottom_row)


from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from qtui.theme import (
    ACCENT,
    BG,
    DANGER,
    PAGE_PAD,
    STROKE_SOFT,
    TEXT,
    TEXT_2,
    TEXT_3,
    font_mono,
    font_ui,
)
from qtui.widgets import StatusCard, Bar, Btn, Card

class HomePage(QWidget):
    """工作台整页：一键出片横幅 + 双流水线入口卡片 + 页脚。"""

    start_clicked = Signal()
    japanese_clicked = Signal()
    translate_clicked = Signal()
    queue_clear = Signal()
    files_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"background-color: {BG};")
        self.setAcceptDrops(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        outer.addWidget(scroll)

        container = QWidget()
        container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        container.setStyleSheet(f"background-color: {BG};")
        scroll.setWidget(container)

        root = QVBoxLayout(container)
        root.setContentsMargins(PAGE_PAD, 24, PAGE_PAD, 24)
        root.setSpacing(0)

        # 1) 页头
        lbl_eyebrow = QLabel("WORKBENCH  /  01", container)
        lbl_eyebrow.setFont(font_mono(8, letter_spacing=1.0))
        lbl_eyebrow.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        root.addWidget(lbl_eyebrow)

        root.addSpacing(6)

        lbl_title = QLabel("字幕工作台", container)
        lbl_title.setFont(font_ui(20, bold=True))
        lbl_title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        root.addWidget(lbl_title)

        root.addSpacing(6)

        lbl_desc = QLabel("本地离线的日语字幕流水线：识别、断句、翻译、封装", container)
        lbl_desc.setFont(font_ui(9))
        lbl_desc.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        root.addWidget(lbl_desc)

        root.addSpacing(22)

        # 2) 横幅卡片
        banner = Card(container)
        banner.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        banner.body.setContentsMargins(16, 14, 16, 14)
        banner.body.setSpacing(0)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(16)

        banner_info = QVBoxLayout()
        banner_info.setContentsMargins(0, 0, 0, 0)
        banner_info.setSpacing(4)

        b_title = QLabel("一键出片", banner)
        b_title.setFont(font_ui(13, bold=True))
        b_title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        banner_info.addWidget(b_title)

        b_desc = QLabel("选一个视频，识别日语、翻译中文、封成双语 MKV", banner)
        b_desc.setFont(font_ui(9))
        b_desc.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        banner_info.addWidget(b_desc)

        top_row.addLayout(banner_info, 1)

        self.start_btn = Btn("选择视频并开始", style="accent", height=34, padx=20, parent=banner)
        self.start_btn.clicked.connect(self.start_clicked.emit)
        self._running = False
        top_row.addWidget(self.start_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        banner.body.addLayout(top_row)
        banner.body.addSpacing(12)

        self.progress = Bar(height=4, parent=banner)
        banner.body.addWidget(self.progress)

        banner.body.addSpacing(8)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(8)

        self.progress_status = QLabel("等待开始", banner)
        self.progress_status.setFont(font_ui(9))
        self.progress_status.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        status_row.addWidget(self.progress_status, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.progress_text = QLabel("0%", banner)
        self.progress_text.setFont(font_mono(8, bold=True))
        self.progress_text.setStyleSheet(f"color: {ACCENT}; background: transparent;")
        status_row.addWidget(self.progress_text, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        banner.body.addLayout(status_row)
        root.addWidget(banner)

        # 批量队列卡片：两部以上才出现，单部时保持原来的界面不动
        self._queue_wrap = QWidget(container)
        self._queue_wrap.setStyleSheet("background: transparent;")
        wrap_layout = QVBoxLayout(self._queue_wrap)
        wrap_layout.setContentsMargins(0, 14, 0, 0)
        wrap_layout.setSpacing(0)
        self.queue_card = QueueCard(self._queue_wrap)
        self.queue_card.clear_clicked.connect(self.queue_clear.emit)
        wrap_layout.addWidget(self.queue_card)
        self._queue_wrap.setVisible(False)
        root.addWidget(self._queue_wrap)

        root.addSpacing(14)

        # 3) 两张 HomeCard 并排等宽
        cards_row = QHBoxLayout()
        cards_row.setContentsMargins(0, 0, 0, 0)
        cards_row.setSpacing(14)

        self.card_japanese = HomeCard(
            "01",
            "日语字幕",
            "VIDEO → JA",
            "自动识别日语语音、断句并封装为日语字幕 MKV",
            ["WHISPER", "VAD", "SRT", "MKV"],
            "输出  *.ja.mkv",
            parent=container,
        )
        self.card_japanese.clicked.connect(self.japanese_clicked.emit)

        self.card_translate = HomeCard(
            "ZH",
            "字幕翻译",
            "JAPANESE → CHINESE",
            "将已有日语字幕翻译为简体中文，输出双语 MKV",
            ["LOCAL 7B", "API", "BILINGUAL"],
            "输出  *.ja.zh.mkv",
            parent=container,
        )
        self.card_translate.clicked.connect(self.translate_clicked.emit)

        cards_row.addWidget(self.card_japanese, 1)
        cards_row.addWidget(self.card_translate, 1)
        root.addLayout(cards_row, 0)

        # 两张流水线状态卡：一键出片跑的时候，这里分别显示识别段和翻译段的进度
        root.addSpacing(14)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(14)

        self.status_japanese = StatusCard("日语字幕", "VIDEO → JA", container)
        self.status_translate = StatusCard("字幕翻译", "JA → ZH", container)
        status_row.addWidget(self.status_japanese, 1)
        status_row.addWidget(self.status_translate, 1)
        root.addLayout(status_row, 0)

        # 剩余高度交给空白，卡片保持自然高度（和 Tk 版一致）
        root.addStretch(1)

        root.addSpacing(20)

        # 4) 底部页脚
        sep = QFrame(container)
        sep.setFixedHeight(1)
        sep.setFrameShape(QFrame.Shape.NoFrame)
        sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sep.setStyleSheet(f"background-color: {STROKE_SOFT};")
        root.addWidget(sep)

        root.addSpacing(12)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(12)

        lbl_copy = QLabel("© 2026 REN   ·   GPT-5.6 LUNA × DeepSeek-V4.1-Flash", container)
        lbl_copy.setFont(font_ui(8))
        lbl_copy.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        footer.addWidget(lbl_copy, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        root.addLayout(footer)

    def set_running(self, running: bool, batch: bool = False) -> None:
        """一键出片运行中，横幅按钮变成「取消出片」。

        原来按钮一直写着「选择视频并开始」且可点，用户不知道点下去是取消，
        看着就像"任务在跑但按钮还能按"。

        batch=True（队列里不止一部）时文案换成「取消队列」，点一下停掉整批。
        """
        self._running = running
        self.start_btn.setText(
            ("取消队列" if batch else "取消出片") if running else "选择视频并开始"
        )
        self.start_btn.set_state("normal")

    # ------------------------------------------------------------
    # 批量队列
    # ------------------------------------------------------------

    def render_queue(self, queue) -> None:
        """队列有变化就重画那张卡片。空队列 / 单部不显示。"""
        show = len(queue) > 1
        self._queue_wrap.setVisible(show)

        if show:
            self.queue_card.render(queue)

    # ------------------------------------------------------------
    # 拖入多部视频
    # ------------------------------------------------------------

    @staticmethod
    def _video_paths(event) -> list[str]:
        from qtui.pipeline import DROP_VIDEO_EXTS

        paths: list[str] = []

        if not event.mimeData().hasUrls():
            return paths

        for url in event.mimeData().urls():
            if not url.isLocalFile():
                continue
            path = _Path(url.toLocalFile())
            if path.suffix.lower() in DROP_VIDEO_EXTS and path.is_file():
                paths.append(str(path))

        return paths

    def dragEnterEvent(self, event) -> None:
        if self._running:
            event.ignore()
            return

        if self._video_paths(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        self.dragEnterEvent(event)

    def dropEvent(self, event) -> None:
        if self._running:
            event.ignore()
            return

        paths = self._video_paths(event)

        if not paths:
            event.ignore()
            return

        event.acceptProposedAction()
        self.files_dropped.emit(paths)

    def set_cancelling(self) -> None:
        """点了取消、进程还没退干净：按钮先失效，避免连点堆一串 cancel。"""
        self.start_btn.setText("正在取消…")
        self.start_btn.set_state("disabled")


# ------------------------------------------------------------
# 批量队列卡片
# ------------------------------------------------------------

from qtui.textutil import short_reason as _short_reason


class _ElidedLabel(QLabel):
    """文件名太长时中间省略，不把布局撑开。"""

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
        elided = self.fontMetrics().elidedText(
            self._full, Qt.TextElideMode.ElideMiddle, width
        ) if width else self._full
        super().setText(elided)


class QueueRow(QWidget):
    """队列里的一行：序号 + 文件名 + 状态。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        self._index = QLabel("01", self)
        self._index.setFont(font_mono(8))
        self._index.setFixedWidth(16)
        self._index.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        row.addWidget(self._index, 0, Qt.AlignmentFlag.AlignVCenter)

        self._name = _ElidedLabel("", self)
        self._name.setFont(font_ui(9))
        self._name.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        row.addWidget(self._name, 1, Qt.AlignmentFlag.AlignVCenter)

        self._status = QLabel("等待", self)
        self._status.setFont(font_mono(8))
        self._status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._status.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        row.addWidget(self._status, 0, Qt.AlignmentFlag.AlignVCenter)

    def update_item(self, index: int, item) -> None:
        self._index.setText(f"{index + 1:02d}")
        self._name.setText(item.name)
        self._name.setToolTip(item.path)

        state = item.state

        if state == "running":
            pct = int(round(item.percent))
            detail = item.detail or "处理中…"
            text = f"{pct}% · {detail}" if pct else detail
            color = ACCENT
            self._status.setToolTip(detail)
        elif state == "failed":
            reason = _short_reason(item.reason or "", 28)
            text = f"失败 · {reason}" if reason else "失败"
            color = DANGER
            self._status.setToolTip(item.reason or "")
        elif state == "done":
            text = "完成"
            color = ACCENT
            self._status.setToolTip("")
        elif state == "cancelled":
            text = "已取消"
            color = TEXT_3
            self._status.setToolTip("")
        else:
            text = "等待"
            color = TEXT_3
            self._status.setToolTip("")

        self._status.setText(text)
        self._status.setStyleSheet(f"color: {color}; background: transparent;")
        self._name.setStyleSheet(
            f"color: {TEXT if state in ('running', 'done', 'failed') else TEXT_2};"
            "background: transparent;"
        )


class QueueCard(Card):
    """队列卡片：标题行（进度计数 + 清空）+ 若干行。"""

    clear_clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.body.setContentsMargins(16, 12, 16, 12)
        self.body.setSpacing(0)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(10)

        title = QLabel("队列", self)
        title.setFont(font_ui(10, bold=True))
        title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        header.addWidget(title, 0, Qt.AlignmentFlag.AlignVCenter)

        self._count = QLabel("", self)
        self._count.setFont(font_mono(8))
        self._count.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        header.addWidget(self._count, 0, Qt.AlignmentFlag.AlignVCenter)

        header.addStretch(1)

        self._clear_btn = Btn("清空", style="standard", height=24, padx=10, parent=self)
        self._clear_btn.clicked.connect(self.clear_clicked.emit)
        self._clear_btn.setVisible(False)
        header.addWidget(self._clear_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.body.addLayout(header)
        self.body.addSpacing(8)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
        )

        self._inner = QWidget(self._scroll)
        self._inner.setStyleSheet("background: transparent;")
        self._rows_layout = QVBoxLayout(self._inner)
        self._rows_layout.setContentsMargins(0, 0, 4, 0)
        self._rows_layout.setSpacing(8)
        self._rows_layout.addStretch(1)
        self._scroll.setWidget(self._inner)
        self.body.addWidget(self._scroll)

        self._rows: list[QueueRow] = []

    def _ensure_rows(self, count: int) -> None:
        while len(self._rows) < count:
            row = QueueRow(self._inner)
            self._rows_layout.insertWidget(len(self._rows), row)
            self._rows.append(row)

        while len(self._rows) > count:
            row = self._rows.pop()
            self._rows_layout.removeWidget(row)
            row.setParent(None)
            row.deleteLater()

    def render(self, queue) -> None:
        items = queue.items
        self._ensure_rows(len(items))

        for index, item in enumerate(items):
            self._rows[index].update_item(index, item)

        parts = [f"已处理 {queue.count('done', 'failed', 'cancelled')} / {queue.total}"]
        if queue.ok_count:
            parts.append(f"完成 {queue.ok_count}")
        if queue.failed_count:
            parts.append(f"失败 {queue.failed_count}")
        if queue.cancelled_count:
            parts.append(f"已取消 {queue.cancelled_count}")
        parts.append(f"等待 {queue.count('pending')}")
        self._count.setText("  ·  ".join(parts))

        self._clear_btn.setVisible(not queue.running and not queue.has_pending())

        # 最多露出 5 行，更多就滚动；高度按实际行高算，别按估的留空
        visible = min(len(items), 5)
        row_h = self._rows[0].sizeHint().height() if self._rows else 22
        spacing = self._rows_layout.spacing()
        self._scroll.setFixedHeight(
            visible * row_h + max(0, visible - 1) * spacing + 4
        )
