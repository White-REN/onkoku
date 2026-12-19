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
    """建应用与主窗口，供启动和测试共用。

    复用已有的 QApplication：`run()` 需要先有 app 才能弹「已在运行」的提示框，
    这里再 new 一个会报 "A QApplication instance already exists"。
    """
    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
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
    from PySide6.QtWidgets import QMessageBox

    from qtui.single_instance import SingleInstance

    # 必须先有 QApplication：没有它的时候构造任何 QWidget（包括 QMessageBox）
    # 都会让进程直接崩掉——第二个实例原本就是这样死的，而不是弹提示。
    app = QApplication.instance() or QApplication(sys.argv)

    guard = SingleInstance()

    if not guard.try_acquire():
        box = QMessageBox()
        box.setWindowTitle("Onkoku 已在运行")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText("Onkoku 已经在运行了。")
        box.setInformativeText(
            "同时开两个会抢同一个临时目录和翻译引擎端口，\n"
            "请切换到已经打开的那个窗口。"
        )
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()
        return 0

    try:
        # 开窗前顺手清一次过期的续传缓存（只删 7 天没动过的；有活着的锁就跳过）。
        # 放在判断单实例之后、开窗之前：毫秒级，且不会和刚启动的任务抢目录。
        try:
            import paths

            paths.sweep_stale_temp()
        except Exception:
            pass

        _, window = create_app()
        window.show()
        return app.exec()
    finally:
        # 不用 aboutToQuit：正常退出和异常退出（sys.exit / 未捕获异常）都走这里，
        # 一处收口比两个入口可靠。release() 幂等，重复调用无害。
        guard.release()
