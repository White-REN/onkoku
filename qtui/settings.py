"""设置页的各个卡片构造函数。"""

from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from qtui.theme import (
    ACCENT,
    BG,
    DANGER,
    LAYER_ALT,
    PAGE_PAD,
    RADIUS_CTRL,
    STROKE_SOFT,
    TEXT,
    TEXT_2,
    TEXT_3,
    font_mono,
    font_ui,
)
from qtui.widgets import SectionHeading, Btn, Card, Chip, Segmented
def build_hardware_card(parent=None) -> Card:
    card = Card(parent=parent)
    # 竖直方向固定：父级如果没有 addStretch，卡片会被拉长、行距显得很空
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    body = card.body
    body.setContentsMargins(16, 14, 16, 14)
    body.setSpacing(0)

    f_key = font_ui(9)
    f_val = font_ui(10)
    f_foot = font_mono(8)
    h_row = max(QFontMetrics(f_key).height(), QFontMetrics(f_val).height()) + 4

    def _make_key(text: str) -> QLabel:
        lbl = QLabel(text, card)
        lbl.setFont(f_key)
        lbl.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        lbl.setFixedWidth(68)
        lbl.setFixedHeight(h_row)
        return lbl

    def _make_val(text: str) -> QLabel:
        lbl = QLabel(text, card)
        lbl.setFont(f_val)
        lbl.setStyleSheet(f"color: {TEXT}; background: transparent;")
        lbl.setFixedHeight(h_row)
        return lbl

    # 单列五行的键值：显卡 / 显存 / 处理器 / 内存 / 后端
    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(0)
    grid.setVerticalSpacing(6)

    card.device_value = _make_val("NVIDIA GeForce RTX 4060")
    card.vram_value = _make_val("8 GB · 当前可用 6.2 GB")
    card.cpu_value = _make_val("AMD Ryzen 7 7800X3D")
    card.ram_value = _make_val("32 GB · 当前可用 18.4 GB")
    card.backend_value = _make_val("Vulkan(Vulkan0)")

    rows = (
        ("显卡", card.device_value),
        ("显存", card.vram_value),
        ("处理器", card.cpu_value),
        ("内存", card.ram_value),
        ("后端", card.backend_value),
    )

    for index, (label, value) in enumerate(rows):
        grid.addWidget(_make_key(label), index, 0)
        grid.addWidget(value, index, 1)

    grid.setColumnStretch(1, 1)

    wrap = QHBoxLayout()
    wrap.setContentsMargins(0, 0, 0, 0)
    wrap.setSpacing(0)
    wrap.addLayout(grid)
    wrap.addStretch(1)
    body.addLayout(wrap)

    body.addSpacing(14)
    sep = QWidget(card)
    sep.setFixedHeight(1)
    sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    sep.setStyleSheet(f"background: {STROKE_SOFT};")
    body.addWidget(sep)
    body.addSpacing(12)

    rt_grid = QGridLayout()
    rt_grid.setContentsMargins(0, 0, 0, 0)
    rt_grid.setHorizontalSpacing(0)
    rt_grid.setVerticalSpacing(6)

    card.runtime_chips = []
    for row_idx, name in enumerate(("FFMPEG", "WHISPER", "LLAMA")):
        chip = Chip("OK", color=ACCENT, parent=card)
        card.runtime_chips.append(chip)
        rt_grid.addWidget(_make_key(name), row_idx, 0)
        rt_grid.addWidget(chip, row_idx, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    rt_wrap = QHBoxLayout()
    rt_wrap.setContentsMargins(0, 0, 0, 0)
    rt_wrap.setSpacing(0)
    rt_wrap.addLayout(rt_grid)
    rt_wrap.addStretch(1)
    body.addLayout(rt_wrap)

    body.addSpacing(12)
    card.model_summary = QLabel("模型 0 个 · 共 0 B", card)
    card.model_summary.setFont(f_foot)
    card.model_summary.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
    card.model_summary.setFixedHeight(QFontMetrics(f_foot).height() + 4)
    body.addWidget(card.model_summary)

    return card


class _ModelRow(QWidget):
    """可点击的模型选择行。"""

    clicked = Signal(int)

    def __init__(
        self,
        index: int,
        name: str,
        detail: str,
        status: str,
        ready: bool,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._index = index
        self._selected = False

        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        self.mark = QLabel("○", self)
        self.mark.setFixedWidth(12)
        self.mark.setFont(font_mono(7))
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mark.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        row.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignVCenter)

        info_col = QVBoxLayout()
        info_col.setContentsMargins(0, 0, 0, 0)
        info_col.setSpacing(2)

        self.name = QLabel(name, self)
        self.name.setFont(font_mono(8))
        self.name.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        info_col.addWidget(self.name)

        self.detail = QLabel(detail, self)
        self.detail.setFont(font_ui(8))
        self.detail.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        info_col.addWidget(self.detail)

        row.addLayout(info_col, 1)

        self.status = QLabel(status, self)
        self.status.setFont(font_mono(8))
        self.status.setStyleSheet(f"color: {ACCENT}; background: transparent;")
        self.status.setVisible(ready)
        row.addWidget(self.status, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.button = Btn("下载", style="standard", height=26, padx=12, parent=self)
        self.button.setVisible(not ready)
        row.addWidget(self.button, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        if selected:
            self.mark.setText("●")
            self.mark.setStyleSheet(f"color: {ACCENT}; background: transparent;")
            self.name.setStyleSheet(f"color: {TEXT}; background: transparent;")
        else:
            self.mark.setText("○")
            self.mark.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
            self.name.setStyleSheet(f"color: {TEXT_2}; background: transparent;")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._index)
        super().mousePressEvent(event)

class _FitStackedWidget(QStackedWidget):
    """高度自适应当前页的堆叠容器，避免本地/API 切换后底部留白。"""

    def sizeHint(self):
        cur = self.currentWidget()
        return cur.sizeHint() if cur is not None else super().sizeHint()

    def minimumSizeHint(self):
        cur = self.currentWidget()
        return cur.minimumSizeHint() if cur is not None else super().minimumSizeHint()

class _ModelCard(Card):
    """翻译引擎卡片：支持本地 GGUF 模型选择与远程 API 参数切换。"""

    model_selected = Signal(int)
    action_clicked = Signal()
    api_changed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.body.setContentsMargins(14, 12, 14, 12)
        self.body.setSpacing(0)

        # 1) 顶部行：左 "翻译引擎" + 右旁注
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(8)

        lbl_title = QLabel("翻译引擎", self)
        lbl_title.setFont(font_ui(10))
        lbl_title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        top_row.addWidget(lbl_title, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.engine_note = QLabel("本地 GGUF · 离线", self)
        self.engine_note.setFont(font_ui(9))
        self.engine_note.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        top_row.addWidget(self.engine_note, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.body.addLayout(top_row)

        # 2) 10px 后 Segmented(["本地模型", "API"], 0)
        self.body.addSpacing(10)
        self.segmented = Segmented(["本地模型", "API"], 0, parent=self)
        # 拉满整行太长，按内容宽度给一个适中的固定值
        self.segmented.setFixedWidth(260)
        self.segmented.changed.connect(self._on_segmented_changed)
        self.body.addWidget(self.segmented)

        # 3) 14px 后 1px 分隔线（STROKE_SOFT）
        self.body.addSpacing(14)
        sep = QFrame(self)
        sep.setFixedHeight(1)
        sep.setFrameShape(QFrame.Shape.NoFrame)
        sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sep.setStyleSheet(f"background-color: {STROKE_SOFT};")
        self.body.addWidget(sep)
        self.body.addSpacing(12)

        # 4) 主体区：QStackedWidget 装两页
        self.stack = _FitStackedWidget(self)
        self.stack.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        # 页 A：本地模型
        page_local = QWidget(self.stack)
        page_local.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        local_layout = QVBoxLayout(page_local)
        local_layout.setContentsMargins(0, 0, 0, 0)
        local_layout.setSpacing(0)

        # 当前模型：只显示正在用的那个，点开弹窗才看全部（和 Tk 版一致）
        model_row = QHBoxLayout()
        model_row.setContentsMargins(0, 0, 0, 0)
        model_row.setSpacing(12)

        model_left = QVBoxLayout()
        model_left.setContentsMargins(0, 0, 0, 0)
        model_left.setSpacing(4)

        lbl_model = QLabel("翻译模型", page_local)
        lbl_model.setFont(font_ui(10))
        lbl_model.setStyleSheet(f"color: {TEXT}; background: transparent;")
        model_left.addWidget(lbl_model)

        lbl_model_sub = QLabel("本地 GGUF · llama.cpp", page_local)
        lbl_model_sub.setFont(font_ui(9))
        lbl_model_sub.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        model_left.addWidget(lbl_model_sub)

        model_row.addLayout(model_left, 1)

        # 静态信息不画成控件：右对齐两行文字，模型名在上、大小在下
        value_column = QVBoxLayout()
        value_column.setContentsMargins(0, 0, 0, 0)
        value_column.setSpacing(4)

        self.model_name_label = QLabel("未选择模型", page_local)
        self.model_name_label.setFont(font_mono(9))
        self.model_name_label.setStyleSheet(f"color: {TEXT}; background: transparent;")
        self.model_name_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        value_column.addWidget(self.model_name_label)

        self.model_size_label = QLabel("", page_local)
        self.model_size_label.setFont(font_mono(8))
        self.model_size_label.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        self.model_size_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        value_column.addWidget(self.model_size_label)

        model_row.addLayout(value_column)

        local_layout.addLayout(model_row)
        local_layout.addSpacing(12)

        sep_local = QWidget(page_local)
        sep_local.setFixedHeight(1)
        sep_local.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sep_local.setStyleSheet(f"background: {STROKE_SOFT};")
        local_layout.addWidget(sep_local)
        local_layout.addSpacing(10)

        footer_row = QHBoxLayout()
        footer_row.setContentsMargins(0, 0, 0, 0)
        footer_row.setSpacing(8)

        self.total_label = QLabel("模型总占用", page_local)
        self.total_label.setFont(font_ui(9))
        self.total_label.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        footer_row.addWidget(self.total_label, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.open_dir_btn = Btn("打开目录", style="standard", height=26, padx=12, parent=page_local)
        footer_row.addWidget(self.open_dir_btn, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.switch_button = Btn("切换模型", style="accent", height=26, padx=14, parent=page_local)
        footer_row.addWidget(self.switch_button, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        local_layout.addLayout(footer_row)

        self.stack.addWidget(page_local)

        # 页 B：API 配置
        page_api = QWidget(self.stack)
        page_api.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        api_layout = QVBoxLayout(page_api)
        api_layout.setContentsMargins(0, 0, 0, 0)
        api_layout.setSpacing(0)

        input_qss = f"""
            QLineEdit {{
                background-color: {LAYER_ALT};
                color: {TEXT};
                border: none;
                border-radius: {RADIUS_CTRL}px;
                padding: 0px 10px;
                selection-background-color: {ACCENT};
                selection-color: #0a0a0a;
            }}
        """

        def _make_api_row(label_text: str, placeholder: str, password: bool = False) -> QLineEdit:
            r = QHBoxLayout()
            r.setContentsMargins(0, 0, 0, 0)
            r.setSpacing(10)

            lbl = QLabel(label_text, page_api)
            lbl.setFixedWidth(68)
            lbl.setFont(font_ui(9))
            lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            lbl.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
            r.addWidget(lbl, 0, Qt.AlignmentFlag.AlignVCenter)

            edit = QLineEdit(page_api)
            edit.setFixedHeight(30)
            edit.setFont(font_ui(9))
            edit.setPlaceholderText(placeholder)
            edit.setStyleSheet(input_qss)
            edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            if password:
                edit.setEchoMode(QLineEdit.EchoMode.Password)
            edit.textChanged.connect(lambda _t: self.api_changed.emit())
            r.addWidget(edit, 1, Qt.AlignmentFlag.AlignVCenter)

            api_layout.addLayout(r)
            return edit

        self.url_edit = _make_api_row("接口地址", "http://127.0.0.1:8080/v1/chat/completions")
        api_layout.addSpacing(10)
        self.key_edit = _make_api_row("密钥", "sk-...", password=True)
        api_layout.addSpacing(10)
        self.model_edit = _make_api_row("模型名", "gpt-4o-mini")

        for edit in (self.url_edit, self.key_edit, self.model_edit):
            edit.textChanged.connect(lambda _t: self._clear_probe_result())

        api_layout.addSpacing(8)

        probe_row = QHBoxLayout()
        probe_row.setContentsMargins(0, 0, 0, 0)
        probe_row.setSpacing(10)

        self.api_probe_btn = Btn("测试连接", style="standard", height=26, padx=12, parent=page_api)
        self.api_probe_btn.clicked.connect(self._on_probe_api)
        probe_row.addWidget(self.api_probe_btn, 0, Qt.AlignmentFlag.AlignLeft)

        self.api_probe_label = QLabel("", page_api)
        self.api_probe_label.setFont(font_ui(8))
        self.api_probe_label.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        self.api_probe_label.setWordWrap(True)
        probe_row.addWidget(self.api_probe_label, 1)

        api_layout.addLayout(probe_row)
        api_layout.addSpacing(8)

        api_hint = QLabel("走 OpenAI 兼容协议，地址填到 /v1/chat/completions 为止", page_api)
        api_hint.setFont(font_ui(8))
        api_hint.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        api_layout.addWidget(api_hint)

        self.stack.addWidget(page_api)
        self.body.addWidget(self.stack)

        self.set_engine("local")

    def _on_probe_api(self) -> None:
        """测一下眼前的地址/密钥/模型名能不能通。结果直接写在按钮右边。"""
        from qtui.api_probe import ApiProbe

        self.api_probe_btn.setText("测试中…")
        self.api_probe_btn.set_state("disabled")
        self.api_probe_label.setText("正在连接模型服务…")
        self.api_probe_label.setStyleSheet(f"color: {TEXT_3}; background: transparent;")

        probe = ApiProbe(
            self.url_edit.text().strip(),
            self.key_edit.text().strip(),
            self.model_edit.text().strip(),
            self,
        )
        probe.finished.connect(self._on_probe_done)
        self._api_probe = probe
        probe.start()

    def _clear_probe_result(self) -> None:
        """改了地址/密钥/模型，上一次的结论就不作数了。"""
        self.api_probe_label.setText("")

    def _on_probe_done(self, ok: bool, message: str) -> None:
        # 探测要 8 秒，期间控件可能已经随设置页销毁
        try:
            import shiboken6

            if not shiboken6.isValid(self):
                return
        except Exception:
            pass

        self.api_probe_btn.setText("测试连接")
        self.api_probe_btn.set_state("normal")

        color = ACCENT if ok else DANGER
        self.api_probe_label.setText(message)
        self.api_probe_label.setStyleSheet(f"color: {color}; background: transparent;")
        self.api_probe_label.setToolTip(message)

    def _on_segmented_changed(self, index: int) -> None:
        self.set_engine("api" if index == 1 else "local")

    def set_engine(self, engine: str) -> None:
        is_api = engine == "api"
        self.segmented.set_index(1 if is_api else 0, emit=False)
        self.stack.setCurrentIndex(1 if is_api else 0)
        self.engine_note.setText("API · 远程调用" if is_api else "本地 GGUF · 离线")
        self.stack.updateGeometry()
        self.updateGeometry()

def build_model_card(parent: QWidget | None = None) -> Card:
    """构建翻译引擎卡片，支持本地 GGUF 模型与远程 API 配置切换。"""
    return _ModelCard(parent)


def build_glossary_card(parent: QWidget | None = None) -> Card:
    """构建专有名词词表卡片，并将多行编辑器引用挂载到 card.editor。"""
    card = Card(parent)
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    card.body.setContentsMargins(14, 12, 14, 12)
    card.body.setSpacing(0)

    desc = QLabel(
        "每行一个「日文=中文」。左边喂给语音识别纠音，右边用于翻译定名，两边都用得上。",
        card,
    )
    desc.setFont(font_ui(9))
    desc.setWordWrap(True)
    desc.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    desc.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    desc.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
    card.body.addWidget(desc)

    card.body.addSpacing(12)

    editor = QPlainTextEdit(card)
    editor.setFont(font_ui(9))
    editor.setFixedHeight(120)
    editor.setFrameShape(QFrame.Shape.NoFrame)
    editor.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    editor.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    editor.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    editor.setPlaceholderText("例：お嬢ちゃん=大小姐 ミゲル=米格尔 ONE OK ROCK")
    editor.setStyleSheet(f"""
        QPlainTextEdit {{
            background-color: {LAYER_ALT};
            color: {TEXT};
            border: none;
            border-radius: {RADIUS_CTRL}px;
            padding: 10px;
            selection-background-color: {ACCENT};
            selection-color: #0a0a0a;
        }}
    """)
    card.body.addWidget(editor)

    card.editor = editor
    return card


def build_output_card(parent: QWidget | None = None) -> Card:
    """外挂字幕导出选项：出片后在视频同目录额外写一份 .srt。"""
    card = Card(parent)
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    card.body.setContentsMargins(14, 12, 14, 12)
    card.body.setSpacing(0)

    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(12)

    info = QVBoxLayout()
    info.setContentsMargins(0, 0, 0, 0)
    info.setSpacing(3)

    title = QLabel("外挂字幕", card)
    title.setFont(font_ui(10))
    title.setStyleSheet(f"color: {TEXT}; background: transparent;")
    info.addWidget(title)

    hint = QLabel(
        "出片后在视频同目录写出 .srt：双语 = xxx.ja.zh.srt · 纯中文 = xxx.zh.srt · 纯日文 = xxx.ja.srt",
        card,
    )
    hint.setFont(font_ui(8))
    hint.setWordWrap(True)
    hint.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
    info.addWidget(hint)

    row.addLayout(info, 1)

    card.segmented = Segmented(["关闭", "双语", "纯中文", "纯日文"], 1, parent=card)
    card.segmented.setFixedWidth(250)
    row.addWidget(card.segmented, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    card.body.addLayout(row)
    return card


class SettingsPage(QWidget):
    """设置页：硬件信息、翻译引擎与模型管理、专有名词词表。"""

    def set_locked(self, locked: bool) -> None:
        """有任务在跑时，锁住会改变运行环境的设置。

        跑到一半切模型或切本地/API，会让正在进行的识别/翻译用上另一个后端，
        结果对不上，还会和下载/加载抢显存。
        """
        card = getattr(self, "model", None)

        if card is None:
            return

        state = "disabled" if locked else "normal"

        for name in ("switch_button", "open_dir_btn"):
            button = getattr(card, name, None)

            if button is not None:
                button.set_state(state)

        segmented = getattr(card, "segmented", None)

        if segmented is not None:
            segmented.setEnabled(not locked)
            segmented.setToolTip("任务运行中，结束后可切换" if locked else "")

        # 用 setReadOnly 而不是 setEnabled：保留文字可读、可复制，只是不能改
        for name in ("url_edit", "key_edit", "model_edit"):
            editor = getattr(card, name, None)

            if editor is not None:
                editor.setReadOnly(locked)

        glossary = getattr(self, "glossary", None)
        editor = getattr(glossary, "editor", None) if glossary is not None else None

        if editor is not None:
            editor.setReadOnly(locked)

    def __init__(self, parent: QWidget | None = None):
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

        # 页头
        lbl_eyebrow = QLabel("SYSTEM  /  04", container)
        lbl_eyebrow.setFont(font_mono(8, letter_spacing=1.0))
        lbl_eyebrow.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        root.addWidget(lbl_eyebrow)

        root.addSpacing(6)

        lbl_title = QLabel("设置", container)
        lbl_title.setFont(font_ui(20, bold=True))
        lbl_title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        root.addWidget(lbl_title)

        root.addSpacing(6)

        lbl_desc = QLabel("硬件、运行库与模型", container)
        lbl_desc.setFont(font_ui(9))
        lbl_desc.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        root.addWidget(lbl_desc)

        # 三段卡片
        sections = [
            ("HARDWARE", build_hardware_card, "hardware"),
            ("MODEL", build_model_card, "model"),
            ("OUTPUT", build_output_card, "output"),
            ("GLOSSARY", build_glossary_card, "glossary"),
        ]

        for title_text, builder, attr_name in sections:
            root.addSpacing(20)
            root.addWidget(SectionHeading(title_text, "", container))

            root.addSpacing(8)
            card = builder(container)
            root.addWidget(card)
            setattr(self, attr_name, card)

        root.addStretch(1)


