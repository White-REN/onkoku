"""两页共用的流水线页面模板。"""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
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
    PAGE_PAD,
    SHORTCUT_LABEL,
    SHORTCUT_MODIFIER,
    TEXT,
    TEXT_2,
    TEXT_3,
    font_mono,
    font_ui,
)
from qtui.queue_board import QueueBoard
from qtui.widgets import SectionHeading, Bar, Btn, Card, LogPanel, StageRow

DROP_VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv"}

SOURCE_FORMATS = "MP4 · MKV · MOV · AVI · WEBM"
SOURCE_HINT = "把文件拖进来，或点右侧「浏览」"


class PipelinePage(QWidget):
    """日语字幕 / 字幕翻译共用的单任务流水线页面模板。"""

    # 这一页关心流水线的哪一段：子类覆盖（subtitle / translate）
    queue_stage = "all"

    browse_clicked = Signal()
    primary_clicked = Signal()
    open_folder_clicked = Signal()

    def __init__(
        self,
        eyebrow: str,
        title: str,
        description: str,
        stages: list[tuple[str, str]],
        primary_text: str = "开始",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"background-color: {BG};")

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
        lbl_eyebrow = QLabel(eyebrow.upper(), container)
        lbl_eyebrow.setFont(font_mono(8, letter_spacing=1.0))
        lbl_eyebrow.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        root.addWidget(lbl_eyebrow)

        root.addSpacing(6)

        lbl_title = QLabel(title, container)
        lbl_title.setFont(font_ui(20, bold=True))
        lbl_title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        root.addWidget(lbl_title)

        root.addSpacing(6)

        lbl_desc = QLabel(description, container)
        lbl_desc.setFont(font_ui(9))
        lbl_desc.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        root.addWidget(lbl_desc)

        # 2) SOURCE 小节
        root.addSpacing(22)
        root.addWidget(SectionHeading("SOURCE", "", container))

        root.addSpacing(8)

        self.source_card = Card(container)
        self.source_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.source_card.body.setContentsMargins(14, 12, 14, 12)
        self.source_card.body.setSpacing(0)

        src_row = QHBoxLayout()
        src_row.setContentsMargins(0, 0, 0, 0)
        src_row.setSpacing(12)

        src_info = QVBoxLayout()
        src_info.setContentsMargins(0, 0, 0, 0)
        src_info.setSpacing(3)

        self.source_name = QLabel("未选择视频文件", self.source_card)
        self.source_name.setFont(font_ui(10))
        self.source_name.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        src_info.addWidget(self.source_name)

        # 这行平时是格式说明，没选文件时变成引导语（初始就是没选的状态）
        self.source_sub = QLabel(self.source_hint, self.source_card)
        self.source_sub.setFont(font_ui(8))
        self.source_sub.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        src_info.addWidget(self.source_sub)

        src_row.addLayout(src_info, 1)

        self.browse_button = Btn("浏览", style="standard", height=30, padx=14, parent=self.source_card)
        self.browse_button.clicked.connect(self.browse_clicked.emit)
        src_row.addWidget(self.browse_button, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.source_card.body.addLayout(src_row)
        root.addWidget(self.source_card)

        # 3) PIPELINE 小节
        root.addSpacing(18)

        pipe_hdr = QHBoxLayout()
        pipe_hdr.setContentsMargins(0, 0, 0, 0)
        pipe_hdr.setSpacing(8)

        pipe_hdr.addWidget(
            SectionHeading("PIPELINE", f"{len(stages)} STAGES", container),
            1,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        )

        lbl_stage_count = QLabel("", container)
        lbl_stage_count.setFont(font_mono(8))
        lbl_stage_count.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        pipe_hdr.addWidget(lbl_stage_count, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        root.addLayout(pipe_hdr)
        root.addSpacing(8)

        pipe_card = Card(container)
        pipe_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        pipe_card.body.setContentsMargins(14, 10, 14, 10)
        pipe_card.body.setSpacing(2)

        self.stage_rows: list[StageRow] = []
        for idx, (en_name, zh_desc) in enumerate(stages, start=1):
            row_w = StageRow(f"{idx:02d}", en_name, zh_desc, parent=pipe_card)
            pipe_card.body.addWidget(row_w)
            self.stage_rows.append(row_w)

        root.addWidget(pipe_card)

        # 4) PROGRESS 小节
        root.addSpacing(18)

        root.addWidget(SectionHeading("PROGRESS", "", container))

        root.addSpacing(8)

        prog_card = Card(container)
        prog_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        prog_card.body.setContentsMargins(14, 12, 14, 12)
        prog_card.body.setSpacing(0)

        self.progress = Bar(height=4, parent=prog_card)
        prog_card.body.addWidget(self.progress)

        prog_card.body.addSpacing(8)

        prog_status_row = QHBoxLayout()
        prog_status_row.setContentsMargins(0, 0, 0, 0)
        prog_status_row.setSpacing(8)

        self.progress_text = QLabel("等待开始", prog_card)
        self.progress_text.setFont(font_ui(9))
        self.progress_text.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        prog_status_row.addWidget(
            self.progress_text, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )

        self.progress_value = QLabel("0%", prog_card)
        self.progress_value.setFont(font_mono(8, bold=True))
        self.progress_value.setStyleSheet(f"color: {ACCENT}; background: transparent;")
        prog_status_row.addWidget(
            self.progress_value, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        prog_card.body.addLayout(prog_status_row)
        root.addWidget(prog_card)

        # 5) 操作栏
        root.addSpacing(16)

        action_row = QHBoxLayout()
        action_row.setContentsMargins(0, 0, 0, 0)
        action_row.setSpacing(8)

        lbl_shortcut = QLabel(f"{SHORTCUT_LABEL} + ENTER", container)
        lbl_shortcut.setFont(font_mono(8))
        lbl_shortcut.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        action_row.addWidget(lbl_shortcut, 0, Qt.AlignmentFlag.AlignVCenter)

        lbl_shortcut_hint = QLabel("快速开始", container)
        lbl_shortcut_hint.setFont(font_ui(8))
        lbl_shortcut_hint.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        action_row.addWidget(lbl_shortcut_hint, 0, Qt.AlignmentFlag.AlignVCenter)

        action_row.addStretch(1)

        self.open_button = Btn("打开输出目录", style="standard", height=32, padx=14, parent=container)
        self.open_button.clicked.connect(self.open_folder_clicked.emit)
        action_row.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignVCenter)

        self.primary_button = Btn(primary_text, style="accent", height=32, padx=18, parent=container)
        self.primary_button.clicked.connect(self.primary_clicked.emit)
        action_row.addWidget(self.primary_button, 0, Qt.AlignmentFlag.AlignVCenter)

        root.addLayout(action_row)

        # 6) 日志 / 队列看板：批量时 OUTPUT 区换成双栏队列，单任务还是日志
        root.addSpacing(18)
        self.log_panel = LogPanel("OUTPUT", parent=container)
        root.addWidget(self.log_panel)

        self.queue_board = QueueBoard(container)
        self.queue_board.setVisible(False)
        root.addWidget(self.queue_board)

        # 7) 底部弹性空白
        root.addStretch(1)

        # 主键盘回车是 Return，小键盘回车是 Enter，两个都要绑，
        # 否则界面上写着快捷键、用小键盘的人按了没反应。
        # 修饰键按平台取（mac 是 Command / Meta，Windows 是 Ctrl）。
        for sequence in (
            f"{SHORTCUT_MODIFIER}+Return",
            f"{SHORTCUT_MODIFIER}+Enter",
        ):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(self._on_shortcut_start)

        self.setAcceptDrops(True)

        self._has_file = False
        self._running = False
        self._external = False
        self.set_state("idle")

    def _on_shortcut_start(self) -> None:
        if self.primary_button.isEnabled():
            self.primary_clicked.emit()

    def _last_dir(self) -> str:
        """浏览对话框的起始目录：优先用当前文件所在目录。"""
        current = self._current_file_path()

        if current:
            folder = Path(current).parent

            if folder.exists():
                return str(folder)

        last = getattr(self, "_last_output_dir", None)

        if last and Path(last).exists():
            return str(last)

        return ""

    # ---- 拖拽：把视频拖进页面直接选中 ----

    source_formats = SOURCE_FORMATS
    source_hint = SOURCE_HINT

    def _sync_source_sub(self, has_file: bool) -> None:
        """没选文件时那行小字转成引导语。"""
        if has_file:
            self.source_sub.setText(self.source_formats)
            self.source_sub.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        else:
            self.source_sub.setText(self.source_hint)
            self.source_sub.setStyleSheet(f"color: {TEXT_2}; background: transparent;")

    def _current_file_path(self) -> str | None:
        """本页当前选中的文件。子类覆盖（video_path / mkv_path）。"""
        return None

    def _accepts_drop(self, path: Path) -> bool:
        """子类可覆盖：这条流水线接受哪些文件。默认收视频。"""
        return path.suffix.lower() in DROP_VIDEO_EXTS

    def dragEnterEvent(self, event) -> None:
        # 跑着任务的时候不收：两小时的识别跑到一半被换掉源文件，
        # 页面状态和正在跑的进程就对不上了
        if self._running or not event.mimeData().hasUrls():
            event.ignore()
            return

        for url in event.mimeData().urls():
            if url.isLocalFile() and self._accepts_drop(Path(url.toLocalFile())):
                event.acceptProposedAction()
                return

        event.ignore()

    def dragMoveEvent(self, event) -> None:
        self.dragEnterEvent(event)

    def dropEvent(self, event) -> None:
        if self._running or not event.mimeData().hasUrls():
            event.ignore()
            return

        for url in event.mimeData().urls():
            if not url.isLocalFile():
                continue

            path = Path(url.toLocalFile())

            # 只在真正落地时检查是不是文件：dragEnter 阶段查 is_file()
            # 会在网络盘上频繁触发 I/O，拖拽会卡
            if path.is_file() and self._accepts_drop(path):
                self.set_video(str(path))
                event.acceptProposedAction()
                return

        event.ignore()

    def set_file(self, name: str) -> None:
        self._external = False
        clean = (name or "").strip()
        if clean:
            self._has_file = True
            self.source_name.setText(clean)
            self.source_name.setStyleSheet(f"color: {TEXT}; background: transparent;")
        else:
            self._has_file = False
            self.source_name.setText("未选择视频文件")
            self.source_name.setStyleSheet(f"color: {TEXT_2}; background: transparent;")

        self._sync_source_sub(self._has_file)
        # 原来写成「按钮已启用 或 没有文件」才更新，选完文件时按钮恰恰是禁用的，
        # 条件不成立，于是永远是灰的。直接按 _has_file 决定即可，
        # 但正在跑的时候不能被选文件重新点亮。
        if getattr(self, "_running", False):
            self.primary_button.set_state("disabled")
        else:
            self.primary_button.set_state("normal" if self._has_file else "disabled")

    def show_queue(self, queue) -> None:
        """批量（队列里超过一部）时把 OUTPUT 区换成队列看板，否则露出日志。"""
        batch = len(queue) > 1
        self.log_panel.setVisible(not batch)
        self.queue_board.setVisible(batch)

        if batch:
            self.queue_board.update_queue(queue, self.queue_stage)

    def set_cancelling(self) -> None:
        """点了取消、进程还没退干净：按钮先失效，避免连点。"""
        self.primary_button.setText("正在取消…")
        self.primary_button.set_state("disabled")

    def set_external_file(self, name: str) -> None:
        """来源由别的页面（工作台的一键出片）驱动。

        只展示文件名，但不把本页当成"已选好文件"——否则「开始」按钮会亮起，
        点下去却因为 video_path / mkv_path 为空而报错。
        """
        clean = (name or "").strip()

        self._has_file = False
        self.source_name.setText(clean or "未选择视频文件")
        self.source_name.setStyleSheet(f"color: {TEXT}; background: transparent;")
        self.source_name.setToolTip("由工作台的一键出片驱动")
        self._sync_source_sub(True)
        # 外部驱动期间按钮必须一直禁用：set_state("running") 会把主按钮点亮，
        # 用户点下去会走本页自己的 start()，再起一个并发进程
        self._external = True
        self.primary_button.set_state("disabled")

        # 清掉本页上一次单独选的文件：否则「打开输出目录」会按旧的 video_path
        # 打开上一个视频的目录，和界面上显示的文件名对不上
        for attr in ("video_path", "mkv_path"):
            if hasattr(self, attr):
                setattr(self, attr, None)

    def set_progress(self, value: float, text: str = "") -> None:
        """外部（工作台的一键出片）驱动这一页的进度条。"""
        value = max(0.0, min(100.0, float(value)))
        self.progress.set(value)
        self.progress_value.setText("%d%%" % round(value))

        if text:
            self.progress_text.setText(text)

    def set_stage(self, index: int, state: str, text: str | None = None) -> None:
        rows = getattr(self, "stage_rows", [])

        if 0 <= index < len(rows):
            rows[index].set_state(state, text)

    def reset_stages(self) -> None:
        for row in getattr(self, "stage_rows", []):
            row.set_state("pending")

    def set_state(self, state: str) -> None:
        self._running = state == "running"

        if state == "running":
            self.browse_button.set_state("disabled")
            self.open_button.set_state("disabled")
            # 不能用 busy：Btn 在 busy 态会忽略 setText，主按钮就永远显示
            # 「开始生成字幕」，而且被禁用，点不了也就取消不了
            self.primary_button.set_state(
                "disabled" if getattr(self, "_external", False) else "normal"
            )
        elif state in ("done", "error"):
            self.browse_button.set_state("normal")
            self.primary_button.set_state("normal" if self._has_file else "disabled")
            self.open_button.set_state("normal")
        else:  # idle
            self.browse_button.set_state("normal")
            self.primary_button.set_state("normal" if self._has_file else "disabled")
            self.open_button.set_state("normal")
