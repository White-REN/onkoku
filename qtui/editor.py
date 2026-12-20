"""04 字幕校对页：打开成品 MKV，按条看原文/译文并改文字，保存时重新封装。

只改文本，不改时间轴、不增删条目。成品的字幕从 mkv 内嵌轨提取；保存时把
改后的字幕重新封装回同一个 mkv（音视频 copy，只换字幕轨），并同步同目录
里已经存在的外挂 srt。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel,
    QModelIndex,
    QRectF,
    QSize,
    Qt,
    QThread,
    Signal,
)
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPlainTextEdit,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

import bilingual
from qtui import subedit
from qtui.textutil import short_reason
from qtui.theme import (
    ACCENT,
    BG,
    DANGER,
    LAYER_ALT,
    PAGE_PAD,
    STROKE_SOFT,
    TEXT,
    TEXT_2,
    TEXT_3,
    font_mono,
    font_ui,
)
from qtui.widgets import Btn, Card, ElidedLabel, SectionHeading, Segmented

SOURCE_HINT = "把成品 MKV 拖进来，或点右侧「选择 MKV…」"
EMPTY_HINT = "还没有打开文件。选一个成品 MKV 开始校对。"


# ------------------------------------------------------------
# 列表模型与绘制
# ------------------------------------------------------------

class EditModel(QAbstractListModel):
    """把 SubtitleDoc 的条目按搜索词 / 只看已修改过滤后给列表用。"""

    ROLE_ENTRY = Qt.ItemDataRole.UserRole + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries: list[subedit.Entry] = []
        self._visible: list[subedit.Entry] = []

    def set_doc(self, doc: subedit.SubtitleDoc | None) -> None:
        self.beginResetModel()
        self._entries = list(doc.entries) if doc is not None else []
        self._visible = list(self._entries)
        self.endResetModel()

    def set_filter(self, keyword: str, only_modified: bool) -> int:
        self.beginResetModel()
        kw = (keyword or "").strip().lower()

        if kw or only_modified:
            self._visible = [
                entry for entry in self._entries
                if (not only_modified or entry.modified)
                and (
                    not kw
                    or kw in entry.text.lower()
                    or kw in entry.original.lower()
                    or kw in entry.ja.lower()
                )
            ]
        else:
            self._visible = list(self._entries)

        self.endResetModel()
        return len(self._visible)

    def rowCount(self, parent=QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._visible)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._visible)):
            return None
        if role == self.ROLE_ENTRY:
            return self._visible[index.row()]
        return None

    def entry_at(self, row: int):
        if 0 <= row < len(self._visible):
            return self._visible[row]
        return None

    def row_of(self, entry) -> int:
        if entry is None:
            return -1
        try:
            return self._visible.index(entry)
        except ValueError:
            return -1

    def entry_changed(self, entry) -> None:
        row = self.row_of(entry)
        if row >= 0:
            index = self.index(row)
            self.dataChanged.emit(index, index, [self.ROLE_ENTRY])


class EditDelegate(QStyledItemDelegate):
    """一行 = 序号/时间轴 +（双语时）日文原文 + 可编辑文本。"""

    def __init__(self, mode_getter, parent=None):
        super().__init__(parent)
        self._mode_getter = mode_getter
        self._fm_mono = QFontMetrics(font_mono(8))
        self._fm_ja = QFontMetrics(font_ui(9))
        self._fm_zh = QFontMetrics(font_ui(10))

    def _bilingual(self) -> bool:
        return self._mode_getter() == "bilingual"

    def sizeHint(self, option, index) -> QSize:
        height = 8 + self._fm_mono.height() + 3
        if self._bilingual():
            height += self._fm_ja.height() + 2
        height += self._fm_zh.height() + 9
        return QSize(80, int(height))

    def paint(self, painter: QPainter, option, index) -> None:
        entry = index.data(EditModel.ROLE_ENTRY)
        if entry is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)

        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(LAYER_ALT))
            painter.drawRoundedRect(QRectF(rect.adjusted(4, 2, -4, -2)), 8.0, 8.0)

        if entry.modified:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(ACCENT))
            painter.drawRoundedRect(
                QRectF(rect.left() + 7.0, rect.top() + 10.0, 2.5,
                       max(4.0, rect.height() - 20.0)),
                1.2, 1.2,
            )

        x = float(rect.left() + 16)
        width = max(1.0, float(rect.width() - 32))
        y = float(rect.top() + 8)

        # 第一行：序号 + 时间轴；已修改的右侧挂个标记
        header = "%04d    %s  -->  %s" % (
            entry.number,
            bilingual.format_timestamp(entry.start),
            bilingual.format_timestamp(entry.end),
        )
        h1 = float(self._fm_mono.height())
        painter.setFont(font_mono(8))
        painter.setPen(QColor(TEXT_3))
        painter.drawText(
            QRectF(x, y, width, h1),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            header,
        )

        if entry.modified:
            painter.setPen(QColor(ACCENT))
            painter.drawText(
                QRectF(x, y, width, h1),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                "已修改",
            )

        y += h1 + 3.0

        # 双语时：日文原文（只读参考，单行省略）
        if self._bilingual():
            h2 = float(self._fm_ja.height())
            painter.setFont(font_ui(9))
            painter.setPen(QColor(TEXT_3))
            ja = self._fm_ja.elidedText(
                entry.ja.replace("\n", " "),
                Qt.TextElideMode.ElideRight,
                max(1, int(width - 4)),
            )
            painter.drawText(
                QRectF(x, y, width, h2),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                ja,
            )
            y += h2 + 2.0

        # 可编辑文本（单行省略显示；完整内容在下方编辑框）
        h3 = float(self._fm_zh.height())
        text = entry.text or entry.original
        shown = " ".join(text.split())
        elided = self._fm_zh.elidedText(
            shown, Qt.TextElideMode.ElideRight, max(1, int(width - 4))
        )
        painter.setFont(font_ui(10))
        painter.setPen(QColor(TEXT))
        painter.drawText(
            QRectF(x, y, width, h3),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elided,
        )

        if not selected:
            painter.setPen(QPen(QColor(STROKE_SOFT), 1.0))
            painter.drawLine(
                int(x), int(rect.bottom()) - 1,
                int(rect.right() - 16), int(rect.bottom()) - 1,
            )

        painter.restore()


# ------------------------------------------------------------
# 放弃修改确认
# ------------------------------------------------------------

class DiscardDialog(QDialog):
    def __init__(self, count: int, parent=None):
        super().__init__(parent)
        self.choice = False

        self.setWindowTitle("放弃未保存的修改？")
        self.setModal(True)
        self.setMinimumWidth(400)
        self.setStyleSheet(f"QDialog {{ background-color: {BG}; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(0)

        title = QLabel("放弃未保存的修改？", self)
        title.setFont(font_ui(13, bold=True))
        title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        root.addWidget(title)

        root.addSpacing(6)

        msg = QLabel(
            f"当前有 {count} 条修改还没保存，打开新文件会丢掉它们。", self
        )
        msg.setFont(font_ui(9))
        msg.setWordWrap(True)
        msg.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        root.addWidget(msg)

        root.addSpacing(16)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(8)
        buttons.addStretch(1)

        self.keep_btn = Btn("继续编辑", style="standard", parent=self)
        self.keep_btn.clicked.connect(self.reject)
        buttons.addWidget(self.keep_btn)

        self.discard_btn = Btn("放弃修改", style="accent", parent=self)
        self.discard_btn.clicked.connect(self._discard)
        buttons.addWidget(self.discard_btn)

        root.addLayout(buttons)

    def _discard(self) -> None:
        self.choice = True
        self.accept()


# ------------------------------------------------------------
# 保存线程
# ------------------------------------------------------------

class _SaveThread(QThread):
    """重新封装可能要几十秒（大盘 / 慢盘），放线程里跑，别卡界面。"""

    done = Signal(bool, str, object)

    def __init__(self, doc: subedit.SubtitleDoc, parent=None):
        super().__init__(parent)
        self._doc = doc

    def run(self) -> None:
        try:
            info = subedit.save_edits(self._doc)
            self.done.emit(True, "", info)
        except Exception as exc:  # noqa: BLE001 - 失败原因要显示给用户
            self.done.emit(False, str(exc) or type(exc).__name__, None)


# ------------------------------------------------------------
# 页面
# ------------------------------------------------------------

class EditorPage(QWidget):
    title_text = "字幕校对"

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"background-color: {BG};")
        self.setAcceptDrops(True)

        self.doc: subedit.SubtitleDoc | None = None
        self._current_entry: subedit.Entry | None = None
        self._syncing = False
        self._busy = False
        self._save_thread: _SaveThread | None = None
        self._last_dir = str(Path.home())

        root = QVBoxLayout(self)
        root.setContentsMargins(PAGE_PAD, 24, PAGE_PAD, 24)
        root.setSpacing(0)

        # 1) 页头
        lbl_eyebrow = QLabel("SUBTITLE EDITOR", self)
        lbl_eyebrow.setFont(font_mono(8, letter_spacing=1.0))
        lbl_eyebrow.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        root.addWidget(lbl_eyebrow)

        root.addSpacing(6)

        lbl_title = QLabel("字幕校对", self)
        lbl_title.setFont(font_ui(20, bold=True))
        lbl_title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        root.addWidget(lbl_title)

        root.addSpacing(6)

        lbl_desc = QLabel(
            "逐条查看并修改成品 MKV 的内嵌字幕；改完重新封装并同步外挂 srt。", self
        )
        lbl_desc.setFont(font_ui(9))
        lbl_desc.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        root.addWidget(lbl_desc)

        # 2) SOURCE
        root.addSpacing(18)
        root.addWidget(SectionHeading("SOURCE", "", self))
        root.addSpacing(8)

        self.source_card = Card(self)
        self.source_card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.source_card.body.setContentsMargins(14, 12, 14, 12)
        self.source_card.body.setSpacing(0)

        src_row = QHBoxLayout()
        src_row.setContentsMargins(0, 0, 0, 0)
        src_row.setSpacing(12)

        src_info = QVBoxLayout()
        src_info.setContentsMargins(0, 0, 0, 0)
        src_info.setSpacing(3)

        self.source_name = ElidedLabel("未选择成品 MKV", self.source_card, color=TEXT_2)
        self.source_name.setFont(font_ui(10))
        src_info.addWidget(self.source_name)

        self.source_sub = QLabel(SOURCE_HINT, self.source_card)
        self.source_sub.setFont(font_ui(8))
        self.source_sub.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        src_info.addWidget(self.source_sub)

        src_row.addLayout(src_info, 1)

        self.open_btn = Btn(
            "选择 MKV…", style="standard", height=28, padx=12, parent=self.source_card
        )
        self.open_btn.clicked.connect(self._on_browse)
        src_row.addWidget(self.open_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.source_card.body.addLayout(src_row)
        root.addWidget(self.source_card)

        # 3) SUBTITLES 小节 + 过滤栏
        root.addSpacing(16)

        self.heading = SectionHeading("SUBTITLES", "—", self)
        root.addWidget(self.heading)

        root.addSpacing(8)

        filter_row = QHBoxLayout()
        filter_row.setContentsMargins(0, 0, 0, 0)
        filter_row.setSpacing(10)

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("搜索日文或译文…")
        self.search_edit.setFont(font_ui(9))
        self.search_edit.setFixedHeight(32)
        self.search_edit.textChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self.search_edit, 1)

        self.filter_seg = Segmented(["全部", "只看已修改"], 0, parent=self)
        self.filter_seg.setFixedWidth(196)
        self.filter_seg.changed.connect(self._on_filter_changed)
        filter_row.addWidget(self.filter_seg, 0)

        root.addLayout(filter_row)

        root.addSpacing(8)

        # 4) 列表
        self.list_card = Card(self)
        self.list_card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.list_card.body.setContentsMargins(6, 6, 6, 6)
        self.list_card.body.setSpacing(0)

        self.model = EditModel(self)
        self.list_view = QListView(self.list_card)
        self.list_view.setModel(self.model)
        self.list_view.setItemDelegate(
            EditDelegate(
                lambda: self.doc.kind if self.doc is not None else "ja_only",
                self.list_view,
            )
        )
        self.list_view.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.list_view.setUniformItemSizes(True)
        self.list_view.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.list_view.setVerticalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        self.list_view.setStyleSheet(
            "QListView { background: transparent; border: none; outline: none; }"
        )
        self.list_view.selectionModel().currentRowChanged.connect(self._on_current_row)
        self.list_view.doubleClicked.connect(self._focus_editor)
        self.list_view.activated.connect(self._focus_editor)

        self.hint_label = QLabel(EMPTY_HINT, self.list_card)
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint_label.setFont(font_ui(9))
        self.hint_label.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        self.hint_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )

        self.list_card.body.addWidget(self.hint_label, 1)
        self.list_card.body.addWidget(self.list_view, 1)
        root.addWidget(self.list_card, 1)

        # 5) 编辑区
        root.addSpacing(12)

        self.edit_card = Card(self)
        self.edit_card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        edit_body = self.edit_card.body
        edit_body.setContentsMargins(14, 10, 14, 12)
        edit_body.setSpacing(6)

        pos_row = QHBoxLayout()
        pos_row.setContentsMargins(0, 0, 0, 0)
        pos_row.setSpacing(10)

        self.edit_pos = QLabel("选择一条开始校对", self.edit_card)
        self.edit_pos.setFont(font_mono(8))
        self.edit_pos.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        pos_row.addWidget(self.edit_pos, 1, Qt.AlignmentFlag.AlignVCenter)

        self.revert_one_btn = Btn(
            "还原本条", style="subtle", height=24, padx=10, parent=self.edit_card
        )
        self.revert_one_btn.clicked.connect(self._revert_current)
        pos_row.addWidget(self.revert_one_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        edit_body.addLayout(pos_row)

        self.ref_row = QWidget(self.edit_card)
        self.ref_row.setStyleSheet("background: transparent;")
        ref_layout = QHBoxLayout(self.ref_row)
        ref_layout.setContentsMargins(0, 0, 0, 0)
        ref_layout.setSpacing(8)

        self.ref_caption = QLabel("日文", self.ref_row)
        self.ref_caption.setFont(font_mono(8))
        self.ref_caption.setFixedWidth(30)
        self.ref_caption.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        ref_layout.addWidget(self.ref_caption, 0, Qt.AlignmentFlag.AlignVCenter)

        self.edit_ref = ElidedLabel("", self.ref_row, color=TEXT_2)
        self.edit_ref.setFont(font_ui(9))
        ref_layout.addWidget(self.edit_ref, 1, Qt.AlignmentFlag.AlignVCenter)

        edit_body.addWidget(self.ref_row)

        edit_row = QHBoxLayout()
        edit_row.setContentsMargins(0, 0, 0, 0)
        edit_row.setSpacing(8)

        self.edit_caption = QLabel("译文", self.edit_card)
        self.edit_caption.setFont(font_mono(8))
        self.edit_caption.setFixedWidth(30)
        self.edit_caption.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        edit_row.addWidget(self.edit_caption, 0, Qt.AlignmentFlag.AlignTop)

        self.edit_input = QPlainTextEdit(self.edit_card)
        self.edit_input.setFixedHeight(56)
        self.edit_input.setFont(font_ui(10))
        self.edit_input.setPlaceholderText("选中一条后在这里修改文字")
        self.edit_input.setTabChangesFocus(True)
        self.edit_input.textChanged.connect(self._on_text_changed)
        edit_row.addWidget(self.edit_input, 1)

        edit_body.addLayout(edit_row)
        root.addWidget(self.edit_card)

        # 6) 底部操作行
        root.addSpacing(10)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)

        self.status_label = ElidedLabel("", self, color=TEXT_3)
        self.status_label.setFont(font_ui(8))
        actions.addWidget(self.status_label, 1, Qt.AlignmentFlag.AlignVCenter)

        self.revert_all_btn = Btn(
            "还原全部", style="subtle", height=30, padx=14, parent=self
        )
        self.revert_all_btn.clicked.connect(self._revert_all)
        actions.addWidget(self.revert_all_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.save_btn = Btn(
            "保存并重新封装", style="accent", height=32, padx=16, parent=self
        )
        self.save_btn.clicked.connect(self._on_save)
        actions.addWidget(self.save_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        root.addLayout(actions)

        # 初始状态
        self._sync_hint()
        self._show_entry(None)
        self._update_state()

    # ------------------------------------------------------------
    # 打开文件
    # ------------------------------------------------------------

    def _on_browse(self) -> None:
        if self._busy:
            return

        path, _ = QFileDialog.getOpenFileName(
            self, "选择成品 MKV", self._last_dir,
            "MKV 视频 (*.mkv);;所有文件 (*.*)",
        )

        if path:
            self._open_path(path)

    def _open_path(self, path: str) -> None:
        if self._busy:
            return

        if self.doc is not None and self.doc.modified_count > 0:
            dialog = DiscardDialog(self.doc.modified_count, self)
            dialog.exec()
            if not dialog.choice:
                return

        self.load_file(path)

    def load_file(self, path: str) -> bool:
        """读成品 MKV；失败时在状态行报原因，返回 False。"""
        try:
            doc = subedit.load_doc(path)
        except Exception as exc:  # noqa: BLE001 - 要给用户看原因
            message = str(exc) or type(exc).__name__
            self._set_status("读取失败：" + short_reason(message, 60), DANGER, message)
            return False

        self.doc = doc
        self._current_entry = None
        self._last_dir = str(Path(path).parent)

        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        self.filter_seg.set_index(0)

        self.model.set_doc(doc)

        self.source_name.setText(doc.mkv_path.name)
        self.source_name.set_color(TEXT)
        self.source_name.setToolTip(str(doc.mkv_path))

        if doc.kind == "bilingual":
            self.source_sub.setText(
                f"{len(doc.entries)} 条  ·  可改中文译文（日文只读参考）"
            )
            self.edit_caption.setText("译文")
            self.ref_caption.setText("日文")
        else:
            self.source_sub.setText(f"{len(doc.entries)} 条  ·  可改日文字幕")
            self.edit_caption.setText("日文")

        self.source_sub.setStyleSheet(f"color: {TEXT_3}; background: transparent;")

        self._apply_filter(prefer=None)
        self._set_status(f"已读取 {len(doc.entries)} 条字幕", TEXT_3, str(doc.mkv_path))
        return True

    # ------------------------------------------------------------
    # 拖入 MKV
    # ------------------------------------------------------------

    @staticmethod
    def _mkv_from_event(event) -> str | None:
        if not event.mimeData().hasUrls():
            return None

        for url in event.mimeData().urls():
            if not url.isLocalFile():
                continue

            path = Path(url.toLocalFile())

            if path.suffix.lower() == ".mkv" and path.is_file():
                return str(path)

        return None

    def dragEnterEvent(self, event) -> None:
        if self._busy or self._mkv_from_event(event) is None:
            event.ignore()
            return
        event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        self.dragEnterEvent(event)

    def dropEvent(self, event) -> None:
        if self._busy:
            event.ignore()
            return

        path = self._mkv_from_event(event)

        if not path:
            event.ignore()
            return

        event.acceptProposedAction()
        self._open_path(path)

    # ------------------------------------------------------------
    # 列表 / 过滤 / 选择
    # ------------------------------------------------------------

    def _apply_filter(self, prefer=None) -> None:
        entry = prefer if prefer is not None else self._current_entry
        only_modified = self.filter_seg.index() == 1
        self.model.set_filter(self.search_edit.text(), only_modified)

        shown = self.model.rowCount()
        self._sync_hint()

        row = self.model.row_of(entry) if entry is not None else -1

        if row < 0 and shown > 0:
            row = 0

        if row >= 0:
            index = self.model.index(row)
            self.list_view.setCurrentIndex(index)
            self.list_view.scrollTo(index)
            self._show_entry(self.model.entry_at(row))
        else:
            self._show_entry(None)

        self._update_state()

    def _on_filter_changed(self, *_args) -> None:
        if self._busy:
            return
        self._apply_filter(prefer=self._current_entry)

    def _on_current_row(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if self._busy:
            return

        entry = (
            self.model.entry_at(current.row())
            if current.isValid()
            else None
        )
        self._show_entry(entry)

    def _focus_editor(self, _index) -> None:
        if self._current_entry is None or self._busy:
            return
        self.edit_input.setFocus()
        self.edit_input.selectAll()

    def _show_entry(self, entry: subedit.Entry | None) -> None:
        """把选中的条目填进下方编辑区（不发修改信号）。"""
        self._current_entry = entry
        self._syncing = True

        try:
            if entry is None:
                self.edit_pos.setText("选择一条开始校对")
                self.ref_row.setVisible(False)
                self.edit_ref.setText("")
                self.edit_ref.setToolTip("")
                self.edit_input.setPlainText("")
                self.edit_input.setEnabled(False)
            else:
                self.edit_pos.setText(
                    "第 %d 条  ·  %s --> %s" % (
                        entry.number,
                        bilingual.format_timestamp(entry.start),
                        bilingual.format_timestamp(entry.end),
                    )
                )

                bilingual_mode = (
                    self.doc is not None and self.doc.kind == "bilingual"
                )
                self.ref_row.setVisible(bilingual_mode)
                self.edit_ref.setText(entry.ja if bilingual_mode else "")
                self.edit_ref.setToolTip(entry.ja if bilingual_mode else "")

                self.edit_input.setEnabled(not self._busy)
                self.edit_input.setPlainText(entry.text)
        finally:
            self._syncing = False

        self._update_state()

    def _sync_hint(self) -> None:
        has_rows = self.model.rowCount() > 0
        self.list_view.setVisible(has_rows)
        self.hint_label.setVisible(not has_rows)

        if has_rows:
            return

        if self.doc is None:
            self.hint_label.setText(EMPTY_HINT)
        elif not self.doc.entries:
            self.hint_label.setText("没有可编辑的字幕")
        else:
            self.hint_label.setText("没有匹配的条目")

    # ------------------------------------------------------------
    # 修改文本
    # ------------------------------------------------------------

    def _on_text_changed(self) -> None:
        if self._syncing or self._busy:
            return

        entry = self._current_entry

        if entry is None:
            return

        text = self.edit_input.toPlainText()

        if text == entry.text:
            return

        entry.text = text
        self.model.entry_changed(entry)

        if self.status_label.fullText():
            self._set_status("", TEXT_3, "")

        self._update_state()

    def _revert_current(self) -> None:
        entry = self._current_entry

        if entry is None or self._busy:
            return

        entry.text = entry.original
        self._show_entry(entry)
        self.model.entry_changed(entry)
        self._set_status("", TEXT_3, "")

        if self.filter_seg.index() == 1:
            self._apply_filter(prefer=None)
        else:
            self._update_state()

    def _revert_all(self) -> None:
        if self.doc is None or self._busy or self.doc.modified_count == 0:
            return

        self.doc.revert_all()
        self._apply_filter(prefer=self._current_entry)
        self._set_status("已还原全部修改", TEXT_3, "")

    # ------------------------------------------------------------
    # 保存
    # ------------------------------------------------------------

    def _on_save(self) -> None:
        if self._busy or self.doc is None or self.doc.modified_count == 0:
            return

        # 清空的条目先拦下来并跳过去，别让它在后台封装失败
        blank = next(
            (entry for entry in self.doc.entries if not entry.text.strip()), None
        )

        if blank is not None:
            row = self.model.row_of(blank)

            if row < 0:
                self.search_edit.blockSignals(True)
                self.search_edit.clear()
                self.search_edit.blockSignals(False)
                self.filter_seg.set_index(0)
                self.model.set_filter("", False)
                self._sync_hint()
                row = self.model.row_of(blank)

            if row >= 0:
                index = self.model.index(row)
                self.list_view.setCurrentIndex(index)
                self.list_view.scrollTo(index)
                self._show_entry(blank)

            self._set_status(
                f"第 {blank.number} 条文本为空，填上内容或还原后再保存", DANGER
            )
            return

        self._set_status("正在重新封装…", TEXT_2, "")
        self._set_busy(True)

        thread = _SaveThread(self.doc, self)
        thread.done.connect(self._on_save_done)
        thread.finished.connect(thread.deleteLater)
        self._save_thread = thread
        thread.start()

    def _on_save_done(self, ok: bool, message: str, info) -> None:
        try:
            import shiboken6

            if not shiboken6.isValid(self):
                return
        except Exception:  # noqa: BLE001
            pass

        self._save_thread = None

        if ok and self.doc is not None:
            self.doc.mark_saved()

            if self.filter_seg.index() == 1:
                self.filter_seg.set_index(0)

        self._set_busy(False)

        if not ok:
            self._set_status(
                "保存失败：" + short_reason(message, 60), DANGER, message
            )
            return

        self._apply_filter(prefer=self._current_entry)

        info = info or {}
        synced = info.get("synced") or []
        failed = info.get("sync_failed") or []

        parts = ["已保存 · 重新封装完成"]

        if synced:
            parts.append("外挂字幕已同步：" + "、".join(synced))
        if failed:
            parts.append("外挂字幕同步失败：" + "、".join(failed))

        text = "  ·  ".join(parts)
        tooltip = text + ("\n" + str(self.doc.mkv_path) if self.doc else "")
        self._set_status(text, DANGER if failed else ACCENT, tooltip)

    # ------------------------------------------------------------
    # 状态 / 按钮
    # ------------------------------------------------------------

    def _set_status(self, text: str, color: str, tooltip: str = "") -> None:
        self.status_label.setText(text)
        self.status_label.set_color(color)
        self.status_label.setToolTip(tooltip)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy

        self.search_edit.setEnabled(not busy)
        self.filter_seg.setEnabled(not busy)
        self.list_view.setEnabled(not busy)
        self.edit_input.setEnabled(not busy and self._current_entry is not None)

        self._update_state()

    def _update_state(self) -> None:
        doc = self.doc
        dirty = doc.modified_count if doc is not None else 0
        total = len(doc.entries) if doc is not None else 0

        if self._busy:
            self.open_btn.set_state("disabled")
            self.save_btn.setText("正在重新封装…")
            self.save_btn.set_state("busy")
            self.revert_one_btn.set_state("disabled")
            self.revert_all_btn.set_state("disabled")
        else:
            self.open_btn.set_state("normal")
            self.save_btn.setText("保存并重新封装")
            self.save_btn.set_state("normal" if dirty else "disabled")
            self.revert_all_btn.set_state("normal" if dirty else "disabled")

            current = self._current_entry
            self.revert_one_btn.set_state(
                "normal" if (current is not None and current.modified) else "disabled"
            )

        if doc is None:
            note = "—"
        else:
            parts = [f"共 {total} 条"]
            shown = self.model.rowCount()

            if shown != total:
                parts.append(f"显示 {shown}")
            if dirty:
                parts.append(f"已修改 {dirty}")

            note = "  ·  ".join(parts)

        self.heading.set_note(note)
