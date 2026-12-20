from pathlib import Path
import sys

from PySide6.QtCore import QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QVBoxLayout,
    QWidget,
)

from qtui.textutil import short_reason
from qtui.theme import (
    ACCENT,
    BG,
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
from qtui.anim import AnimatedStack
from qtui.widgets import NavItem, StatusDot

def app_icon():
    """窗口 / 任务栏图标。拿不到返回 None，交给系统用默认图标。"""
    from PySide6.QtGui import QIcon

    path = _resolve_asset("assets/logo.png")

    if not path.is_file():
        return None

    icon = QIcon(str(path))
    return None if icon.isNull() else icon


def _resolve_asset(rel_path: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / rel_path

class _BrandHeader(QWidget):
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
                # logo.png 本身就是 32x32 成品，缩放会糊；Tk 版也是按原尺寸贴
                self._logo_pixmap = pm.scaled(
                    32,
                    32,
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

class _PlaceholderPage(QWidget):
    def __init__(self, eyebrow: str, title: str, desc: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"background-color: {BG};")

        root = QVBoxLayout(self)
        root.setContentsMargins(PAGE_PAD, PAGE_PAD, PAGE_PAD, PAGE_PAD)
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
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Onkoku")

        icon = app_icon()
        if icon is not None:
            self.setWindowIcon(icon)
        self.resize(1200, 840)
        self.setMinimumSize(980, 640)
        self.setStyleSheet(f"QMainWindow {{ background-color: {BG}; }}")

        central = QWidget(self)
        central.setStyleSheet(f"background-color: {BG};")
        self.setCentralWidget(central)

        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        sidebar = QWidget(central)
        sidebar.setFixedWidth(SIDEBAR_W)
        sidebar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sidebar.setStyleSheet(f"background-color: {SIDEBAR};")

        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(0, 0, 0, 16)
        sb_layout.setSpacing(0)

        brand = _BrandHeader(sidebar)
        sb_layout.addWidget(brand)
        sb_layout.addSpacing(8)

        nav_wrap = QWidget(sidebar)
        nav_wrap.setStyleSheet("background: transparent;")
        nav_layout = QVBoxLayout(nav_wrap)
        nav_layout.setContentsMargins(8, 0, 8, 0)
        nav_layout.setSpacing(1)

        page_specs = [
            ("home", "01", "工作台", "WORKBENCH", "本地日语字幕流水线"),
            ("japanese", "02", "日语字幕", "JAPANESE SUBTITLE", "视频 → 语音识别 → 断句 → 日语字幕 MKV"),
            ("translate", "03", "字幕翻译", "SUBTITLE TRANSLATION", "日语字幕 → 中文双语 MKV"),
            ("editor", "04", "字幕校对", "SUBTITLE EDITOR", "成品 MKV → 逐条校对 → 重新封装"),
            ("settings", "05", "设置", "SETTINGS", "模型、引擎与专有名词"),
        ]

        self._page_keys: list[str] = []
        self.pages: dict[str, object] = {}
        self._nav_items: dict[str, NavItem] = {}

        self.stack = AnimatedStack(central)
        self.stack.setStyleSheet(f"background-color: {BG};")

        for key, code, title, eyebrow, desc in page_specs:
            self._page_keys.append(key)

            item = NavItem(code, title, nav_wrap)
            item.clicked.connect(lambda k=key: self.goto(k))
            nav_layout.addWidget(item)
            self._nav_items[key] = item

            page = _PlaceholderPage(eyebrow, title, desc, self.stack)
            self.stack.addWidget(page)

        sb_layout.addWidget(nav_wrap)
        sb_layout.addStretch(1)

        footer = QWidget(sidebar)
        footer.setStyleSheet("background: transparent;")
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(20, 0, 20, 0)
        footer_layout.setSpacing(8)

        self.status_dot = StatusDot(footer)
        footer_layout.addWidget(self.status_dot)

        from version import APP_VERSION

        ver_label = QLabel(f"v{APP_VERSION} · OFFLINE", footer)
        ver_label.setFont(font_mono(7))
        ver_label.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
        footer_layout.addWidget(ver_label)

        sb_layout.addWidget(footer)
        main_layout.addWidget(sidebar)

        sep = QFrame(central)
        sep.setFixedWidth(1)
        sep.setFrameShape(QFrame.Shape.NoFrame)
        sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sep.setStyleSheet(f"background-color: {STROKE_SOFT};")
        main_layout.addWidget(sep)

        main_layout.addWidget(self.stack, 1)

        self.current_page: str | None = None
        self.goto("home")
        self._install_pages()

    def _install_pages(self) -> None:
        """把占位页换成真实页面。

        放在这里而不是构造里：占位页保证外壳单独也能起来，
        真实页面导入失败时（依赖缺失等）不至于连窗口都打不开。
        """
        try:
            from qtui.editor import EditorPage
            from qtui.home import HomePage
            from qtui.pages import JapanesePage, TranslatePage
            from qtui.settings import SettingsPage
        except Exception as error:
            print("[ui] 真实页面未加载:", error)
            return

        pages = {
            "home": HomePage(),
            "japanese": JapanesePage(),
            "translate": TranslatePage(),
            "editor": EditorPage(),
            "settings": SettingsPage(),
        }

        # 设置页要接真实数据（硬件探测走后台线程，不阻塞打开）
        try:
            from qtui.settings_data import wire_settings_page

            wire_settings_page(pages["settings"])
        except Exception as error:
            print("[ui] 设置页数据未接入:", error)

        for index, key in enumerate(self._page_keys):
            page = pages.get(key)
            if page is None:
                continue

            old = self.stack.widget(index)
            self.stack.removeWidget(old)
            old.deleteLater()
            self.stack.insertWidget(index, page)

            # 页面状态变化时同步侧边栏底部那个状态点
            if hasattr(page, "status_changed"):
                page.status_changed = (
                    lambda state, key=key: self._on_page_status(key, state)
                )
            self.pages[key] = page

        # 工作台的两张卡要能跳到对应页面
        home = self.pages.get("home")
        if home is not None and hasattr(home, "japanese_clicked"):
            home.japanese_clicked.connect(lambda: self.goto("japanese"))
            home.translate_clicked.connect(lambda: self.goto("translate"))
            self._wire_oneshot(home)

        self.stack.setCurrentIndex(self._page_keys.index(self.current_page or "home"))

    def _wire_oneshot(self, home) -> None:
        """一键出片：横幅按钮跑 main.py --full，进度写回横幅。

        可以一次选 / 拖多部片：它们进 `self.queue`，按顺序一部部跑。
        只有一部时队列卡片不显示，界面和单任务一模一样。
        """
        from PySide6.QtWidgets import QFileDialog

        import paths
        from qtui.controller import JobController
        from qtui.notify import Notifier
        from qtui.pages import parse_oneshot
        from qtui.queue import BatchQueue

        controller = JobController(parse_oneshot, home)
        home.oneshot = controller

        queue = BatchQueue(self)
        self.queue = queue
        self.notifier = Notifier(self, app_icon(), self)

        def on_queue_changed() -> None:
            """队列一变：工作台卡片 + 02 / 03 页的 OUTPUT 看板一起刷新。"""
            home.render_queue(queue)

            for key in ("japanese", "translate"):
                page = self.pages.get(key)

                if page is not None and hasattr(page, "show_queue"):
                    page.show_queue(queue)

        queue.changed.connect(on_queue_changed)
        home.queue_clear.connect(self._clear_queue)
        home.files_dropped.connect(self._on_files_dropped)

        def on_progress(value: float, text: str) -> None:
            # 批量时横幅是整批的总进度：跑完几部 + 当前这部走到哪
            if queue.multi:
                finished = queue.count("done", "failed", "cancelled")
                total = queue.total
                overall = (finished + max(0.0, min(100.0, value)) / 100.0) / total * 100.0
                overall = max(0.0, min(100.0, overall))
                index = queue.current + 1 if queue.current >= 0 else min(finished + 1, total)
                status_text = "第 %d / %d 部 · %s" % (index, total, text)
            else:
                overall = value
                status_text = text

            home.progress.set(overall)
            home.progress_text.setText("%d%%" % round(overall))
            home.progress_status.setText(status_text)

            # 一张卡管识别段，一张管翻译段（批量时这两张卡被队列卡片顶掉）
            japanese = getattr(home, "status_japanese", None)
            translate = getattr(home, "status_translate", None)

            if japanese is not None and translate is not None:
                if value <= 52:
                    japanese.set_status("running", text, min(95.0, value / 52.0 * 95.0))
                elif value < 88:
                    japanese.set_status("done", "日语字幕完成", 100.0)
                    translate.set_status("running", text, (value - 52.0) / 36.0 * 90.0)
                else:
                    japanese.set_status("done", "日语字幕完成", 100.0)
                    translate.set_status("running", text, 92.0)

            # 02 / 03 页各跑各的：传进去的是这一部自己的流水线进度，
            # 由 _sync_oneshot_pages 再拆成 02 只走识别段、03 只走翻译段
            self._sync_oneshot_pages(value, text)

            if queue.running:
                queue.update_progress(value, text)

        def on_status(state: str) -> None:
            self._set_job_state("oneshot", state)

            if state == "running":
                home.set_running(True, batch=queue.multi)
            elif not queue.has_pending():
                # 队列还有下一部时，按钮保持「取消队列」原样
                home.set_running(False)

        controller.progress.connect(on_progress)
        controller.status.connect(on_status)

        def on_finished(ok: bool, reason: str) -> None:
            # 取消不是失败：进度要清、页面要回到可选状态，
            # 否则横幅停在半截进度、02/03 的按钮一直是灰的
            if reason == "已取消":
                queue.mark_running(False, cancelled=True)
                queue.cancel_remaining()
                home.set_running(False)
                self._reset_oneshot_pages()
                return

            japanese = getattr(home, "status_japanese", None)
            translate = getattr(home, "status_translate", None)

            if japanese is not None and translate is not None:
                if ok:
                    japanese.set_status("done", "日语字幕完成", 100.0)
                    translate.set_status("done", "双语 MKV 完成", 100.0)
                else:
                    # 按阶段归属，不能看进度值：翻译刚启动就失败（模型加载失败、
                    # API 密钥无效）时进度还是 0，会被错判到识别页那张卡上
                    failed_phase = getattr(self, "_oneshot_phase", "recognize")
                    target = japanese if failed_phase in ("recognize", "sentence") else translate
                    target.set_status("error", self._short_reason(reason) or "失败")

                self._finish_oneshot_pages(ok, reason)

            queue.mark_running(ok, reason)
            self._advance_queue()

        controller.finished.connect(on_finished)

        def start() -> None:
            if controller.busy:
                # 子进程退出要几百毫秒，这期间按钮还写着「取消出片」就会被连点
                home.set_cancelling()
                controller.cancel()
                return

            # 两部之间的空档（没有子进程在跑）点了「取消队列」：把剩下的作废
            if queue.has_pending():
                self._cancel_queue()
                return

            # 02 / 03 页可能正在跑各自的任务，同时跑会互相覆盖同一批控件的进度
            if not self._other_pages_idle(home):
                return

            files, _ = QFileDialog.getOpenFileNames(
                home, "选择视频（可多选）", "",
                "视频文件 (*.mp4 *.mkv *.avi *.mov *.webm *.flv);;所有文件 (*.*)",
            )

            if not files:
                return

            self._start_batch(files)

        home.start_clicked.connect(start)

    # --------------------------------------------------------
    # 批量队列
    # --------------------------------------------------------

    def _other_pages_idle(self, home) -> bool:
        """02 / 03 页有没有在跑自己的任务。在跑就提示并返回 False。"""
        for key in ("japanese", "translate"):
            page = self.pages.get(key)

            if page is not None and getattr(page, "controller", None) is not None:
                if page.controller.busy:
                    home.progress_status.setText(
                        "「%s」正在运行，先等它结束或取消" % page.title_text
                    )
                    return False

        return True

    def _start_batch(self, files: list[str]) -> None:
        """把一批视频放进队列，从第一部开始。"""
        home = self.pages.get("home")

        if home is None or not files:
            return

        chosen = self._apply_resume_choice(files)

        if chosen is None:
            return

        self.queue.reset(chosen)
        self._start_next_queued()

    def _apply_resume_choice(self, files: list[str]) -> list[str] | None:
        """选中的文件里有上次没跑完的，先问：继续上次 / 从头重来 / 取消。"""
        from qtui.resume import ResumeDialog, discard_resume, inspect_files

        infos = inspect_files(files)

        if not infos:
            return files

        dialog = ResumeDialog(infos, self)
        dialog.exec()

        if dialog.choice == "cancel":
            return None

        if dialog.choice == "restart":
            for info in infos:
                discard_resume(info.path)

        return files

    def _on_files_dropped(self, files: list[str]) -> None:
        """拖进工作台：可能一部，也可能一批。运行中忽略。"""
        home = self.pages.get("home")

        if home is None or not files or self.queue.running:
            return

        if not self._other_pages_idle(home):
            return

        self._start_batch(files)

    def _start_next_queued(self) -> None:
        import paths

        home = self.pages.get("home")

        if home is None:
            return

        controller = getattr(home, "oneshot", None)

        if controller is None:
            return

        item = self.queue.start_next()

        if item is None:
            self._advance_queue()
            return

        home.progress_status.setText("启动…")
        home.set_running(True, batch=self.queue.multi)
        self._set_job_state("oneshot", "running")
        self._begin_oneshot_pages(item.path)
        controller.run("一键出片", paths.script_command("main.py", "--full", item.path))

    def _advance_queue(self) -> None:
        """一部跑完：还有下一部就接着跑，没有就收尾并通知。"""
        home = self.pages.get("home")

        if self.queue.has_pending():
            self._set_job_state("oneshot", "running")
            # 停半秒，让用户看清上一部的结果再切到下一部
            QTimer.singleShot(450, self._start_next_queued)
            return

        if home is not None:
            home.set_running(False)

        self._notify_batch_done()

    def _cancel_queue(self) -> None:
        """取消整批：在跑的子进程交给 controller.cancel，剩下的标已取消。"""
        home = self.pages.get("home")
        controller = getattr(home, "oneshot", None) if home is not None else None

        if controller is not None and controller.busy:
            home.set_cancelling()
            controller.cancel()
            return

        self.queue.mark_running(False, cancelled=True)
        self.queue.cancel_remaining()

        if home is not None:
            home.set_running(False)

        self._set_job_state("oneshot", "cancelled")
        self._reset_oneshot_pages()

    def _clear_queue(self) -> None:
        if self.queue.running:
            return

        self.queue.clear()

    def _notify_batch_done(self) -> None:
        """跑完了：单部报结果，多部报汇总。取消不发。"""
        queue = getattr(self, "queue", None)
        notifier = getattr(self, "notifier", None)

        if queue is None or notifier is None or len(queue) == 0:
            return

        if len(queue) == 1:
            item = queue.items[0]

            if item.state == "done":
                notifier.notify("出片完成", "%s 已生成双语 MKV" % item.name, ok=True)
            elif item.state == "failed":
                notifier.notify(
                    "出片失败",
                    self._short_reason(item.reason or "未知原因", 80),
                    ok=False,
                )
            return

        ok = queue.ok_count
        failed = queue.failed_count

        if failed:
            names = "、".join(item.name for item in queue.failed_items())
            notifier.notify(
                "队列跑完了，%d 部失败" % failed,
                "成功 %d 部；失败：%s" % (ok, names[:80]),
                ok=False,
            )
        else:
            notifier.notify("队列跑完了", "%d 部全部完成" % ok, ok=True)

    # --------------------------------------------------------
    # 一键出片时驱动 02 / 03 两个页面
    # --------------------------------------------------------

    def _begin_oneshot_pages(self, path: str) -> None:
        """一键出片把它跑的文件与运行态同步到「日语字幕」和「字幕翻译」两页。

        这两页各有一份自己的进度条和来源文件，任务由工作台发起时它们原本
        什么都不知道：文件仍显示「未选择视频文件」，进度条也不动。
        """
        from pathlib import Path

        name = Path(path).name

        for key in ("japanese", "translate"):
            page = self.pages.get(key)

            if page is None:
                continue

            page.set_external_file(name)
            page.set_output_dir(Path(path).parent)
            page.reset_stages()
            page.set_progress(0.0, "等待中")
            page.set_state("running")

            # 让用户在 02/03 页也能看到一键出片的日志，失败时能就地排查
            page.log_panel.append(">>> 由工作台的一键出片启动：%s" % name)

        self._oneshot_source = name
        self._oneshot_phase = "recognize"

    def _sync_oneshot_pages(self, value: float, text: str) -> None:
        """总进度换算成各页自己的阶段进度。

        一键出片的骨架：识别 0~52、断句 52~56、翻译 56~88、封装 88~100。
        02 页只负责前半段，03 页负责后半段，所以各自归一化到 0~100。
        """
        japanese = self.pages.get("japanese")
        translate = self.pages.get("translate")

        prefix = ""
        queue = getattr(self, "queue", None)

        if queue is not None and getattr(queue, "multi", False) and queue.current >= 0:
            prefix = "第 %d/%d 部 · " % (queue.current + 1, queue.total)

        if japanese is not None:
            percent = 100.0 if value >= 56 else min(100.0, value / 52.0 * 100.0)
            japanese.set_progress(percent, prefix + (text if value < 56 else "日语字幕完成"))

            if value < 50:
                japanese.set_stage(0, "running")
                japanese.set_stage(1, "pending")
                self._oneshot_phase = "recognize"
            elif value < 56:
                japanese.set_stage(0, "done")
                japanese.set_stage(1, "running")
                self._oneshot_phase = "sentence"
            else:
                japanese.set_stage(0, "done")
                japanese.set_stage(1, "done")
                # 一键出片直接产出双语 MKV，不单独封日语 MKV
                japanese.set_stage(2, "pending", "跳过")

        if translate is not None:
            if value < 56:
                translate.set_progress(0.0, prefix + "等待识别完成")
                translate.set_stage(0, "pending", "跳过")
                translate.set_stage(1, "pending")
            elif value < 88:
                translate.set_progress((value - 56.0) / 32.0 * 100.0, prefix + text)
                translate.set_stage(0, "pending", "跳过")
                translate.set_stage(1, "running")
                self._oneshot_phase = "translate"
            else:
                translate.set_progress(min(99.0, 90.0 + (value - 88.0) * 0.9), prefix + text)
                translate.set_stage(1, "done")
                translate.set_stage(2, "running")
                self._oneshot_phase = "mux"

    def _reset_oneshot_pages(self) -> None:
        """取消之后把界面恢复到"没跑过"的状态。"""
        home = self.pages.get("home")

        if home is not None:
            home.progress.set(0.0)
            home.progress_text.setText("0%")
            home.progress_status.setText("已取消")

            for name in ("status_japanese", "status_translate"):
                card = getattr(home, name, None)

                if card is not None:
                    card.set_status("ready", "等待开始", 0.0)

        for key in ("japanese", "translate"):
            page = self.pages.get(key)

            if page is None:
                continue

            # 清掉"由工作台驱动"的来源，回到本页可自己选文件的状态，
            # 否则用户会看到文件名还在、按钮却是灰的
            page.set_file("")
            page.reset_stages()
            page.set_progress(0.0, "已取消")
            page.set_state("idle")
            page.log_panel.append(">>> 一键出片已取消")

    @staticmethod
    def _short_reason(reason: str, limit: int = 48) -> str:
        return short_reason(reason, limit)

    def _finish_oneshot_pages(self, ok: bool, reason: str) -> None:
        japanese = self.pages.get("japanese")
        translate = self.pages.get("translate")
        phase = getattr(self, "_oneshot_phase", "recognize")

        # 失败时只有"真正跑到的那一页"该变红：识别阶段失败时翻译还没开始，
        # 把两页一起标红会误导用户去翻翻译页
        if not ok:
            failed_page = japanese if phase in ("recognize", "sentence") else translate
            other_page = translate if failed_page is japanese else japanese

            if failed_page is not None:
                failed_page.set_state("error")
                failed_page.progress_text.setText(
                    "失败：" + self._short_reason(reason) if reason else "失败"
                )
                # 完整原因挂在悬停提示上，界面上只留一行
                failed_page.progress_text.setToolTip(reason or "")
                failed_page.log_panel.append("!!! 一键出片失败：%s" % (reason or "未知原因"))

                # 正在跑的那个阶段行标红，别停在绿色「进行中」
                rows = getattr(failed_page, "stage_rows", [])

                for index, row in enumerate(rows):
                    if row._status.text() in ("进行中", "running"):
                        failed_page.set_stage(index, "error")
                        break

            if other_page is not None:
                other_page.set_state("done")

                if failed_page is translate:
                    # 翻译段出错时，识别段其实已经跑完了，别写成"未执行"
                    other_page.progress_text.setText("日语字幕完成")
                    other_page.set_progress(100.0)
                else:
                    other_page.progress_text.setText("未执行（前一段失败）")

            return

        for page in (japanese, translate):
            if page is None:
                continue

            page.set_state("done")
            page.set_progress(100.0, "完成")

        if ok and japanese is not None:
            japanese.set_stage(0, "done")
            japanese.set_stage(1, "done")
            japanese.set_stage(2, "pending", "跳过")

        if ok and translate is not None:
            translate.set_stage(0, "pending", "跳过")
            translate.set_stage(1, "done")
            translate.set_stage(2, "done")

    def _on_page_status(self, key: str, state: str) -> None:
        self._set_job_state(key, state)

    def _set_job_state(self, key: str, state: str) -> None:
        """侧边栏状态点是三个任务共用的，不能各自往上面写。

        以前谁后结束谁覆盖：日语页跑着任务时去工作台点一下一键出片，
        RUNNING 会被直接压成 READY。这里按聚合规则算：
        任一任务在跑 → running；否则任一报错 → error；其余 ready。
        """
        jobs = getattr(self, "_job_states", None)

        if jobs is None:
            jobs = self._job_states = {}

        jobs[key] = state

        busy = any(value == "running" for value in jobs.values())

        if busy:
            self.status_dot.set("running")
        elif any(value == "error" for value in jobs.values()):
            self.status_dot.set("error")
        else:
            self.status_dot.set("ready")

        # 任务在跑时锁住设置页里会改变运行环境的东西（切模型、切本地/API）
        settings_page = self.pages.get("settings")

        if settings_page is not None and hasattr(settings_page, "set_locked"):
            settings_page.set_locked(busy)

    def closeEvent(self, event) -> None:
        """关窗前把还在跑的任务连同子进程一起收掉。

        工作线程是 daemon，进程一退就没了，但它拉起的 main.py / llama-server /
        ffmpeg 不会跟着退出，会继续占着显存。
        """
        controllers = []

        home = self.pages.get("home")
        if home is not None and hasattr(home, "oneshot"):
            controllers.append(home.oneshot)

        for key in ("japanese", "translate"):
            page = self.pages.get(key)
            if page is not None and hasattr(page, "controller"):
                controllers.append(page.controller)

        for controller in controllers:
            try:
                if controller.busy:
                    controller.cancel()
            except Exception:
                pass

        # 字幕校对页可能正在重新封装（线程里跑 mux）：等它收尾再退，
        # 否则销毁运行中的 QThread 会报错甚至崩掉
        editor = self.pages.get("editor")
        save_thread = getattr(editor, "_save_thread", None) if editor is not None else None

        if save_thread is not None and save_thread.isRunning():
            save_thread.wait(60000)

        super().closeEvent(event)

    def goto(self, key: str) -> None:
        if key not in self._nav_items:
            return
        self.current_page = key
        for k, item in self._nav_items.items():
            item.set_active(k == key)
        self.stack.slide_to(self._page_keys.index(key))

def main() -> None:
    app = QApplication(sys.argv)
    apply_theme(app)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
