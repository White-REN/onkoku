"""Qt 界面的启动入口。

`app.py` 会调 `run()`；保留成一个函数是为了让 `--internal-run` 的分派逻辑
不用改——流水线子进程仍然走同一个 exe。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from qtui.theme import apply_theme
from qtui.window import MainWindow


def create_app(argv: list[str] | None = None) -> tuple[QApplication, MainWindow]:
    """建应用与主窗口，供启动和测试共用。"""
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Onkoku")
    app.setApplicationDisplayName("Onkoku")
    app.setAttribute(Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings, True)

    apply_theme(app)

    # 任务栏图标：应用级也设一次，否则某些情况下（比如窗口还没显示）
    # 任务栏会用 Qt 的默认图标
    try:
        from qtui.window import app_icon

        icon = app_icon()
        if icon is not None:
            app.setWindowIcon(icon)
    except Exception:
        pass

    window = MainWindow()
    return app, window


def run() -> int:
    app, window = create_app()
    window.show()
    return app.exec()
