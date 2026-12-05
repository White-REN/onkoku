"""设置页的各个卡片构造函数。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QWidget

from qtui.theme import (
    ACCENT,
    DANGER,
    LAYER_ALT,
    STROKE_SOFT,
    TEXT,
    TEXT_3,
    font_mono,
    font_ui,
)
from qtui.widgets import Card, Chip

def build_hardware_card(parent: QWidget | None = None) -> Card:
    """构建硬件与运行库状态卡片，并将所有可动态更新的控件引用挂载到返回实例上。"""
    card = Card(parent)
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    card.body.setContentsMargins(14, 12, 14, 12)
    card.body.setSpacing(0)

    def _make_key(text: str) -> QLabel:
        lbl = QLabel(text, card)
        # 40px 装不下 FFMPEG / WHISPER，会裁成 "FFMPE▮"
        lbl.setFixedWidth(68)
        lbl.setFont(font_ui(9))
        lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        lbl.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        return lbl

    def _make_val(text: str) -> QLabel:
        lbl = QLabel(text, card)
        lbl.setFont(font_ui(10))
        lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        lbl.setStyleSheet(f"color: {TEXT}; background: transparent;")
        return lbl

    # 1) 三行键值：显卡 / 显存 / 后端
    kv_specs = [
        ("显卡", "NVIDIA GeForce RTX 4060", "device_value"),
        ("显存", "8 GB  ·  当前可用 6.2 GB", "vram_value"),
        ("后端", "cuda0", "backend_value"),
    ]
    for idx, (k_text, v_text, attr_name) in enumerate(kv_specs):
        if idx > 0:
            card.body.addSpacing(6)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        row.addWidget(_make_key(k_text), 0, Qt.AlignmentFlag.AlignVCenter)
        val_lbl = _make_val(v_text)
        row.addWidget(val_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        setattr(card, attr_name, val_lbl)

        card.body.addLayout(row)

    # 2) 上下留 (14, 12) 后一条 1px 分隔线
    card.body.addSpacing(14)
    sep = QFrame(card)
    sep.setFixedHeight(1)
    sep.setFrameShape(QFrame.Shape.NoFrame)
    sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    sep.setStyleSheet(f"background-color: {STROKE_SOFT};")
    card.body.addWidget(sep)
    card.body.addSpacing(12)

    # 3) 三行运行库状态：FFMPEG / WHISPER / LLAMA
    card.runtime_chips = []
    for idx, name in enumerate(("FFMPEG", "WHISPER", "LLAMA")):
        if idx > 0:
            card.body.addSpacing(6)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        row.addWidget(_make_key(name), 0, Qt.AlignmentFlag.AlignVCenter)

        chip = Chip("OK", parent=card)
        chip.setStyleSheet(f"color: {ACCENT}; background-color: {LAYER_ALT};")
        row.addWidget(chip, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)

        card.runtime_chips.append(chip)
        card.body.addLayout(row)

    # 4) 再一行小字："模型 0 个 · 共 0 B"
    card.body.addSpacing(12)
    card.model_summary = QLabel("模型 0 个 · 共 0 B", card)
    card.model_summary.setFont(font_mono(8))
    card.model_summary.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
    card.body.addWidget(card.model_summary)

    return card


from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from qtui.theme import (
    ACCENT,
    STROKE_SOFT,
    TEXT,
    TEXT_3,
    font_mono,
    font_ui,
)
from qtui.widgets import Btn, Card, Segmented

def build_model_card(parent: QWidget | None = None) -> Card:
    """构建翻译引擎与本地模型管理卡片，并将可动态更新的控件引用挂载到返回实例上。"""
    card = Card(parent)
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    card.body.setContentsMargins(14, 12, 14, 12)
    card.body.setSpacing(0)

    # 1) 顶部行：左 "翻译引擎" + 右旁注 "本地 7B · GGUF"
    top_row = QHBoxLayout()
    top_row.setContentsMargins(0, 0, 0, 0)
    top_row.setSpacing(8)

    lbl_title = QLabel("翻译引擎", card)
    lbl_title.setFont(font_ui(10))
    lbl_title.setStyleSheet(f"color: {TEXT}; background: transparent;")
    top_row.addWidget(lbl_title, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    card.engine_note = QLabel("本地 7B · GGUF", card)
    card.engine_note.setFont(font_ui(9))
    card.engine_note.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
    top_row.addWidget(card.engine_note, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    card.body.addLayout(top_row)

    # 2) 10px 后：Segmented(["本地模型", "API"], 0)
    card.body.addSpacing(10)
    card.segmented = Segmented(["本地模型", "API"], 0, parent=card)
    card.body.addWidget(card.segmented)

    # 3) 14px 后：1px 分隔线（STROKE_SOFT）
    card.body.addSpacing(14)
    sep1 = QFrame(card)
    sep1.setFixedHeight(1)
    sep1.setFrameShape(QFrame.Shape.NoFrame)
    sep1.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    sep1.setStyleSheet(f"background-color: {STROKE_SOFT};")
    card.body.addWidget(sep1)
    card.body.addSpacing(12)

    # 4) 模型列表：两行（日译中 7B / 日译中 14B）
    model_specs = [
        ("日译中 7B", "Q5_K_M · 4.4 GB", "就绪", True),
        ("日译中 14B", "Q4_K_M · 7.9 GB", "未下载", False),
    ]
    card.model_rows = []

    for idx, (m_name, m_detail, m_status, is_ready) in enumerate(model_specs):
        if idx > 0:
            card.body.addSpacing(10)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)

        info_col = QVBoxLayout()
        info_col.setContentsMargins(0, 0, 0, 0)
        info_col.setSpacing(2)

        lbl_name = QLabel(m_name, card)
        lbl_name.setFont(font_ui(10))
        lbl_name.setStyleSheet(f"color: {TEXT}; background: transparent;")
        info_col.addWidget(lbl_name)

        lbl_detail = QLabel(m_detail, card)
        lbl_detail.setFont(font_ui(8))
        lbl_detail.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        info_col.addWidget(lbl_detail)

        row.addLayout(info_col, 1)

        lbl_status = QLabel(m_status, card)
        lbl_status.setFont(font_mono(8))
        lbl_status.setStyleSheet(f"color: {ACCENT}; background: transparent;")
        lbl_status.setVisible(is_ready)
        row.addWidget(lbl_status, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        btn_dl = Btn("下载", style="standard", height=26, padx=12, parent=card)
        btn_dl.setVisible(not is_ready)
        row.addWidget(btn_dl, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        card.body.addLayout(row)
        card.model_rows.append(
            {
                "name": lbl_name,
                "detail": lbl_detail,
                "status": lbl_status,
                "button": btn_dl,
            }
        )

    # 5) 12px 后：模型总占用 + 打开目录按钮
    card.body.addSpacing(12)
    bottom_row = QHBoxLayout()
    bottom_row.setContentsMargins(0, 0, 0, 0)
    bottom_row.setSpacing(12)

    card.total_label = QLabel("模型总占用   12.3 GB", card)
    card.total_label.setFont(font_ui(9))
    card.total_label.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
    bottom_row.addWidget(card.total_label, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    card.open_dir_btn = Btn("打开目录", style="standard", height=26, padx=12, parent=card)
    bottom_row.addWidget(card.open_dir_btn, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    card.body.addLayout(bottom_row)

    return card


from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QWidget,
)

from qtui.theme import (
    ACCENT,
    LAYER_ALT,
    RADIUS_CTRL,
    TEXT,
    TEXT_2,
    TEXT_3,
    font_ui,
)
from qtui.widgets import Card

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


from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from qtui.settings import (
    build_glossary_card,
    build_hardware_card,
    build_model_card,
)
from qtui.theme import (
    BG,
    PAGE_PAD,
    TEXT,
    TEXT_2,
    TEXT_3,
    font_mono,
    font_ui,
)

class SettingsPage(QWidget):
    """设置页：硬件信息、翻译引擎与模型管理、专有名词词表。"""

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
            ("GLOSSARY", build_glossary_card, "glossary"),
        ]

        for title_text, builder, attr_name in sections:
            root.addSpacing(20)
            sec_lbl = QLabel(title_text, container)
            sec_lbl.setFont(font_mono(8, letter_spacing=1.0))
            sec_lbl.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
            root.addWidget(sec_lbl)

            root.addSpacing(8)
            card = builder(container)
            root.addWidget(card)
            setattr(self, attr_name, card)

        root.addStretch(1)


from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QWidget,
)

from qtui.theme import (
    ACCENT,
    LAYER_ALT,
    RADIUS_CTRL,
    TEXT,
    TEXT_3,
    font_ui,
)
from qtui.widgets import Card

def build_api_card(parent: QWidget | None = None) -> Card:
    """构建远程 API 翻译参数配置卡片，并将输入框引用挂载到返回实例上。"""
    card = Card(parent)
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    card.body.setContentsMargins(14, 12, 14, 12)
    card.body.setSpacing(0)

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

    def _make_row(label_text: str, placeholder: str, password: bool = False) -> QLineEdit:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        lbl = QLabel(label_text, card)
        lbl.setFixedWidth(68)
        lbl.setFont(font_ui(9))
        lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        lbl.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        row.addWidget(lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        edit = QLineEdit(card)
        edit.setFixedHeight(30)
        edit.setFont(font_ui(9))
        edit.setPlaceholderText(placeholder)
        edit.setStyleSheet(input_qss)
        edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if password:
            edit.setEchoMode(QLineEdit.EchoMode.Password)
        row.addWidget(edit, 1, Qt.AlignmentFlag.AlignVCenter)

        card.body.addLayout(row)
        return edit

    card.url_edit = _make_row("接口地址", "http://127.0.0.1:8080/v1/chat/completions")
    card.body.addSpacing(10)
    card.key_edit = _make_row("密钥", "sk-...", password=True)
    card.body.addSpacing(10)
    card.model_edit = _make_row("模型名", "gpt-4o-mini")

    card.body.addSpacing(8)
    hint = QLabel("走 OpenAI 兼容协议，地址填到 /v1/chat/completions 为止", card)
    hint.setFont(font_ui(8))
    hint.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
    card.body.addWidget(hint)

    return card
