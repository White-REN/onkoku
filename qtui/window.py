from pathlib import Path
import sys

from PySide6.QtCore import (
QEasingCurve,
QPropertyAnimation,
QRect,
QRectF,
Qt,
Property,
Signal,
)
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
QApplication,
QFrame,
QHBoxLayout,
QLabel,
QMainWindow,
QStackedWidget,
QVBoxLayout,
QWidget,
)

from qtui.theme import (
ACCENT,
BG,
LAYER_ALT,
PAGE_PAD,
SIDEBAR,
SIDEBAR_W,
STROKE_SOFT,
TEXT,
TEXT_2,
TEXT_3,
apply_theme,
font_mono,
font_ui,
)
from qtui.widgets import StatusDot

def _lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
t = max(0.0, min(1.0, t))
return QColor(
int(c1.red() + (c2.red() - c1.red()) * t),
int(c1.green() + (c2.green() - c1.green()) * t),
int(c1.blue() + (c2.blue() - c1.blue()) * t),
)

def _resolve_asset(rel_path: str) -> Path:
"""兼容源码运行与 PyInstaller _MEIPASS 打包路径。"""
base = Path(getattr(sys, "_MEIPASS", Path(file).resolve().parent.parent))
return base / rel_path

class BrandHeader(QWidget):
"""侧边栏顶部品牌区（固定高度 62px，精确坐标排版）。"""

def __init__(self, parent: QWidget | None = None):
    super().__init__(parent)
    self.setFixedHeight(62)
    self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    self.setStyleSheet(f"background-color: {SIDEBAR};")

    self._logo_pixmap: QPixmap | None = None
    logo_path = _resolve_asset("assets/logo.png")
    if logo_path.is_file():
        pm = QPixmap(str(logo_path))
        if not pm.isNull():
            self._logo_pixmap = pm.scaled(
                20,
                20,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )

    title = QLabel("Onkoku", self)
    title.setFont(font_ui(13, bold=True))
    title.setStyleSheet(f"color: {TEXT}; background: transparent;")
    title.move(56, 8)
    title.adjustSize()

    sub = QLabel("LOCAL PIPELINE", self)
    sub.setFont(font_mono(7))
    sub.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
    sub.move(57, 35)
    sub.adjustSize()

def paintEvent(self, _event) -> None:
    painter = QPainter(self)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if self._logo_pixmap is not None:
        painter.drawPixmap(18, 13, self._logo_pixmap)
    else:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(ACCENT))
        painter.drawRoundedRect(QRectF(18.0, 13.0, 20.0, 20.0), 5.0, 5.0)


class NavItem(QWidget):
"""自绘侧边栏导航项：左侧动态指示条 + 悬停 200ms 混色 + 选中 300ms 缓出。"""

clicked = Signal(int)

def __init__(self, index: int, code: str, title: str, parent: QWidget | None = None):
    super().__init__(parent)
    self._index = index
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
    # 50% 混色（约 #161616）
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

def set_active(self, active: bool, animate: bool = True) -> None:
    if self._active == active and animate:
        return
    self._active = active

    target_bar = 22.0 if active else 0.0
    target_sel = 1.0 if active else 0.0

    self._bar_anim.stop()
    self._select_anim.stop()

    if animate:
        self._bar_anim.setStartValue(self._bar_h)
        self._bar_anim.setEndValue(target_bar)
        self._bar_anim.start()

        self._select_anim.setStartValue(self._select_t)
        self._select_anim.setEndValue(target_sel)
        self._select_anim.start()
    else:
        self._bar_h = target_bar
        self._select_t = target_sel
        self.update()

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
        self.clicked.emit(self._index)
    super().mousePressEvent(event)

def paintEvent(self, _event) -> None:
    painter = QPainter(self)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    w = float(self.width())
    h = float(self.height())

    # 背景色插值：未选中 SIDEBAR -> 悬停 50% 混色 -> 选中 LAYER_ALT
    base_bg = _lerp_color(self._c_sidebar, self._c_hover, self._hover_t)
    bg = _lerp_color(base_bg, self._c_layer_alt, self._select_t)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(bg)
    painter.drawRoundedRect(QRectF(0.0, 0.0, w, h), 6.0, 6.0)

    # 左侧 3px 宽、动态高度 0->22px 居中竖条
    if self._bar_h > 0.2:
        bar_y = (h - self._bar_h) / 2.0
        painter.setBrush(QColor(ACCENT))
        painter.drawRoundedRect(QRectF(0.0, bar_y, 3.0, self._bar_h), 1.5, 1.5)

    # 编号 FONT_MONO 8 bold，x=18 垂直居中
    code_color = _lerp_color(QColor(TEXT_3), QColor(ACCENT), self._select_t)
    painter.setFont(font_mono(8, bold=True))
    painter.setPen(code_color)
    painter.drawText(
        QRect(18, 0, 30, int(h)),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        self._code,
    )

    # 标题 FONT_UI 10，x=48 垂直居中
    title_color = _lerp_color(QColor(TEXT_2), QColor(TEXT), self._select_t)
    painter.setFont(font_ui(10))
    painter.setPen(title_color)
    painter.drawText(
        QRect(48, 0, int(w) - 56, int(h)),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        self._title,
    )


class PlaceholderPage(QWidget):
"""第一阶段占位页面，包含规范页头布局。"""

def __init__(self, eyebrow: str, title: str, desc: str, parent: QWidget | None = None):
    super().__init__(parent)
    self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    self.setStyleSheet(f"background-color: {BG};")

    root = QVBoxLayout(self)
    root.setContentsMargins(PAGE_PAD, 28, PAGE_PAD, PAGE_PAD)
    root.setSpacing(0)

    lbl_eyebrow = QLabel(eyebrow.upper(), self)
    lbl_eyebrow.setFont(font_mono(8, letter_spacing=1.0))
    lbl_eyebrow.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
    root.addWidget(lbl_eyebrow)

    root.addSpacing(6)

    lbl_title = QLabel(title, self)
    lbl_title.setFont(font_ui(20, bold=True))
    lbl_title.setStyleSheet(f"color: {TEXT}; background: transparent;")
    root.addWidget(lbl_title)

    root.addSpacing(6)

    lbl_desc = QLabel(desc, self)
    lbl_desc.setFont(font_ui(9))
    lbl_desc.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
    root.addWidget(lbl_desc)

    root.addStretch(1)


class MainWindow(QMainWindow):
"""Onkoku 主窗口外壳。"""

def __init__(self):
    super().__init__()
    self.setWindowTitle("Onkoku")
    self.resize(1200, 840)
    self.setMinimumSize(980, 640)
    self.setStyleSheet(f"QMainWindow {{ background-color: {BG}; }}")

    central = QWidget(self)
    central.setStyleSheet(f"background-color: {BG};")
    self.setCentralWidget(central)

    main_layout = QHBoxLayout(central)
    main_layout.setContentsMargins(0, 0, 0, 0)
    main_layout.setSpacing(0)

    # 1. 左侧边栏（固定 208px）
    sidebar = QWidget(central)
    sidebar.setFixedWidth(SIDEBAR_W)
    sidebar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    sidebar.setStyleSheet(f"background-color: {SIDEBAR};")

    sb_layout = QVBoxLayout(sidebar)
    sb_layout.setContentsMargins(0, 0, 0, 16)
    sb_layout.setSpacing(0)

    # Brand 区
    brand = BrandHeader(sidebar)
    sb_layout.addWidget(brand)
    sb_layout.addSpacing(8)

    # 导航容器（左右各 8 外边距，项间 1px 间隙）
    nav_wrap = QWidget(sidebar)
    nav_wrap.setStyleSheet("background: transparent;")
    nav_layout = QVBoxLayout(nav_wrap)
    nav_layout.setContentsMargins(8, 0, 8, 0)
    nav_layout.setSpacing(1)

    nav_specs = [
        ("01", "工作台"),
        ("02", "日语字幕"),
        ("03", "字幕翻译"),
        ("04", "设置"),
    ]
    self._nav_items: list[NavItem] = []
    for idx, (code, label) in enumerate(nav_specs):
        item = NavItem(idx, code, label, nav_wrap)
        item.clicked.connect(self._switch_page)
        nav_layout.addWidget(item)
        self._nav_items.append(item)

    sb_layout.addWidget(nav_wrap)
    sb_layout.addStretch(1)

    # Sidebar 底部状态区（距底 16，左右 20）
    footer = QWidget(sidebar)
    footer.setStyleSheet("background: transparent;")
    footer_layout = QVBoxLayout(footer)
    footer_layout.setContentsMargins(20, 0, 20, 0)
    footer_layout.setSpacing(8)

    self.status_dot = StatusDot(footer)
    footer_layout.addWidget(self.status_dot)

    ver_label = QLabel("v2.7.0 · OFFLINE", footer)
    ver_label.setFont(font_mono(7))
    ver_label.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
    footer_layout.addWidget(ver_label)

    sb_layout.addWidget(footer)
    main_layout.addWidget(sidebar)

    # 2. 1px 垂直分隔线
    sep = QFrame(central)
    sep.setFixedWidth(1)
    sep.setFrameShape(QFrame.Shape.NoFrame)
    sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    sep.setStyleSheet(f"background-color: {STROKE_SOFT};")
    main_layout.addWidget(sep)

    # 3. 右侧页面栈
    self.stack = QStackedWidget(central)
    self.stack.setStyleSheet(f"background-color: {BG};")

    pages = [
        ("WORKBENCH", "工作台", "本地日语字幕流水线"),
        ("JAPANESE SUBTITLE", "日语字幕", "视频 → 语音识别 → 断句 → 日语字幕 MKV"),
        ("SUBTITLE TRANSLATION", "字幕翻译", "日语字幕 → 中文双语 MKV"),
        ("SETTINGS", "设置", "模型、引擎与专有名词"),
    ]
    for eyebrow, title, desc in pages:
        self.stack.addWidget(PlaceholderPage(eyebrow, title, desc, self.stack))

    main_layout.addWidget(self.stack, 1)

    # 默认选中第 0 项（无动画初始化）
    self._current_index = 0
    self._nav_items[0].set_active(True, animate=False)
    self.stack.setCurrentIndex(0)

def _switch_page(self, index: int) -> None:
    if index == self._current_index:
        return
    self._current_index = index
    for idx, item in enumerate(self._nav_items):
        item.set_active(idx == index, animate=True)
    self.stack.setCurrentIndex(index)


def main() -> None:
app = QApplication(sys.argv)
apply_theme(app)
win = MainWindow()
win.show()
sys.exit(app.exec())

if name == "main":
main()
<<>>
