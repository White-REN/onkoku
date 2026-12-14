from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

import sys

# 色彩规范
BG = "#0b0b0b"
SIDEBAR = "#0d0d0d"
LAYER = "#171717"
LAYER_ALT = "#1f1f1f"
STROKE = "#2c2c2c"
STROKE_SOFT = "#232323"
TEXT = "#ededed"
TEXT_2 = "#9b9b9b"
TEXT_3 = "#666666"
ACCENT = "#d9ff64"
ACCENT_DIM = "#55611f"
DANGER = "#ff6b6b"
TRACK = "#262626"

# 字体与尺寸规范
#
# 字体名必须按平台给，否则 Qt 会静默回退到系统默认字体——不报错，但行高和
# 字宽全变，写死 px 的布局会把中文标签裁掉。实测 mac 上回退到
# `.AppleSystemUIFont`，等宽文字（LOCAL PIPELINE / 版本号 / 快捷键提示）
# 会变成比例字体。
#
# 注意：**不要用 "SF Mono"**。这台机器的 QFontDatabase 里查不到这个名字
# （PingFang SC / Menlo / Monaco 都有），写 SF Mono 等于二次回退。Menlo 是
# 系统自带的等宽字体，够用。
if sys.platform == "darwin":
    FONT_UI = "PingFang SC"
    FONT_MONO = "Menlo"
else:
    FONT_UI = "Microsoft YaHei UI"
    FONT_MONO = "Consolas"

RADIUS = 10
RADIUS_CTRL = 6
SIDEBAR_W = 208
PAGE_PAD = 34

# 快捷键的修饰键。mac 惯例是 Command，Qt 里对应 Meta；写 Ctrl 的话用户按的是
# Control 键，和界面上写的不一致（而且 Control+Enter 在 mac 上没有通用含义）。
SHORTCUT_MODIFIER = "Meta" if sys.platform == "darwin" else "Ctrl"
SHORTCUT_LABEL = "⌘" if sys.platform == "darwin" else "CTRL"


def font_ui(size: int, bold: bool = False) -> QFont:
    f = QFont(FONT_UI, size)
    f.setBold(bold)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return f


def font_mono(size: int, bold: bool = False, letter_spacing: float = 0.0) -> QFont:
    f = QFont(FONT_MONO, size)
    f.setBold(bold)
    if letter_spacing > 0:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, letter_spacing)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return f


def apply_theme(app: QApplication) -> None:
    """设置全局深色 QPalette 与基础 QSS，彻底覆盖默认亮色残留。"""
    app.setFont(font_ui(9))

    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(BG))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Base, QColor(LAYER))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(LAYER_ALT))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(LAYER_ALT))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Button, QColor(LAYER_ALT))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.BrightText, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#0a0a0a"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(TEXT_3))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(TEXT_3))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(TEXT_3))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(TEXT_3))
    app.setPalette(pal)

    app.setStyleSheet(f"""
        QMainWindow, QWidget {{
            background-color: {BG};
            color: {TEXT};
            font-family: "{FONT_UI}";
        }}
        QLabel {{
            background-color: transparent;
            color: {TEXT};
        }}
        QToolTip {{
            background-color: {LAYER_ALT};
            color: {TEXT};
            border: 1px solid {STROKE};
            border-radius: {RADIUS_CTRL}px;
            padding: 5px 8px;
            font-family: "{FONT_UI}";
            font-size: 9pt;
        }}
        QLineEdit, QPlainTextEdit, QTextEdit {{
            background-color: {LAYER_ALT};
            color: {TEXT};
            border: 1px solid {STROKE};
            border-radius: {RADIUS_CTRL}px;
            padding: 5px 8px;
            selection-background-color: {ACCENT};
            selection-color: #0a0a0a;
        }}
        QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{
            border: 1px solid {ACCENT};
        }}
        QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled {{
            color: {TEXT_3};
            background-color: {LAYER};
        }}
        QScrollArea {{
            background-color: transparent;
            border: none;
        }}
        QScrollBar:vertical {{
            background: transparent;
            width: 8px;
            margin: 2px 2px 2px 0px;
        }}
        QScrollBar::handle:vertical {{
            background: {STROKE};
            min-height: 32px;
            border-radius: 3px;
        }}
        QScrollBar::handle:vertical:hover {{
            background: {TEXT_3};
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
            background: transparent;
            height: 0px;
        }}
        QScrollBar:horizontal {{
            background: transparent;
            height: 8px;
            margin: 0px 2px 2px 2px;
        }}
        QScrollBar::handle:horizontal {{
            background: {STROKE};
            min-width: 32px;
            border-radius: 3px;
        }}
        QScrollBar::handle:horizontal:hover {{
            background: {TEXT_3};
        }}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
            background: transparent;
            width: 0px;
        }}
    """)