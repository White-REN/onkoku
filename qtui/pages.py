"""两个流水线页面的实例化与事件接线。

页面结构完全由 `PipelinePage` 提供，这里只做三件事：
1. 定义各自的日志解析规则（纯函数，方便单测）
2. 把控制器信号接到界面控件
3. 处理「按主按钮」这一动作（选文件 → 跑任务 / 取消）
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
import sys

import paths
from PySide6.QtWidgets import QFileDialog

from qtui import config
from qtui.controller import JobController
from qtui.textutil import short_reason
from qtui.pipeline import PipelinePage


# ------------------------------------------------------------
# 日志解析：纯函数，拿到一行返回动作列表
# ------------------------------------------------------------

def parse_japanese(line: str) -> Iterable[tuple]:
    if "=== 第 1 步" in line:
        yield ("stage", 0, "running")
        yield ("progress", 2.0, "语音识别…")

    elif "[WHISPER_PROGRESS]" in line:
        ratio = _ratio(line, "[WHISPER_PROGRESS]")
        if ratio is not None:
            current, total = _counter(line, "[WHISPER_PROGRESS]")
            yield ("progress", 2.0 + ratio * 76.0, "Whisper %s / %s" % (current, total))

    elif "=== 第 2 步" in line:
        yield ("stage", 0, "done")
        yield ("stage", 1, "running")
        yield ("progress", 80.0, "生成 SRT…")

    elif "=== 第 3 步" in line:
        yield ("stage", 1, "done")
        yield ("stage", 2, "running")
        yield ("progress", 90.0, "封装 MKV…")

    elif "=== 封装完成 ===" in line:
        yield ("progress", 97.0, "写入文件…")


def parse_translate(line: str) -> Iterable[tuple]:
    if "=== 第 1 步" in line:
        yield ("stage", 0, "running")
        yield ("progress", 5.0, "提取日文字幕…")

    elif "=== 第 2 步" in line:
        yield ("stage", 0, "done")
        yield ("stage", 1, "running")
        yield ("progress", 10.0, "启动翻译引擎…")

    elif "[TRANSLATE_PROGRESS]" in line:
        ratio = _ratio(line, "[TRANSLATE_PROGRESS]")
        if ratio is not None:
            current, total = _counter(line, "[TRANSLATE_PROGRESS]")
            yield ("progress", 12.0 + ratio * 68.0, "翻译 %s / %s" % (current, total))

    elif "=== 第 4 步" in line or "=== 添加中文字幕" in line:
        yield ("stage", 1, "done")
        yield ("stage", 2, "running")
        yield ("progress", 88.0, "封装双语 MKV…")

    elif "双字幕封装完成" in line:
        yield ("progress", 96.0, "写入文件…")


def _counter(line: str, marker: str) -> tuple[str, str]:
    payload = line.split(marker, 1)[1].strip()
    current, _, total = payload.partition("/")
    return current.strip(), total.strip()


def _ratio(line: str, marker: str) -> float | None:
    try:
        current, total = _counter(line, marker)
        return int(current) / max(1, int(total))
    except Exception:
        return None


# ------------------------------------------------------------
# 页面
# ------------------------------------------------------------

class _JobPage(PipelinePage):
    """两条流水线共用的接线逻辑。"""

    stages_text = ""

    def __init__(self, eyebrow: str, title: str, description: str,
                 stages: list[tuple[str, str]], primary_text: str,
                 parser, parent=None):
        super().__init__(eyebrow, title, description, stages, primary_text, parent)

        self.controller = JobController(parser, self)
        self.controller.log.connect(self.log_panel.append)
        self.controller.progress.connect(self._on_progress)
        self.controller.stage.connect(self._on_stage)
        self.controller.status.connect(self._on_status)
        self.controller.finished.connect(self._on_finished)

        self.primary_button.clicked.connect(self._on_primary)
        self.open_button.clicked.connect(self._on_open_folder)
        self.browse_clicked.connect(self._on_browse)

        self.status_changed = None   # 外部可挂回调，用于同步侧边栏状态点

    # --------------------------------------------------------

    def _on_progress(self, value: float, text: str) -> None:
        self.progress.set(value)
        self.progress_value.setText("%d%%" % round(value))
        self.progress_text.setText(text)

    def _on_stage(self, index: int, state: str) -> None:
        if 0 <= index < len(self.stage_rows):
            # 控制器用 running/done/error，StageRow 用 running/done/pending
            self.stage_rows[index].set_state(state)

    def _on_status(self, state: str) -> None:
        if state == "running":
            self.set_state("running")
            self.primary_button.setText("取消")
        else:
            self.set_state(state)
            self.primary_button.setText(self.primary_text)

        if callable(self.status_changed):
            self.status_changed(state)

    def _on_finished(self, ok: bool, reason: str) -> None:
        if ok:
            self.progress.set(100.0)
            self.progress_value.setText("100%")
            self.progress_text.setText("完成")
            for index in range(len(self.stage_rows)):
                self.stage_rows[index].set_state("done")
        elif reason == "已取消":
            self.progress_text.setText("已取消")
        else:
            short = short_reason(reason)

            self.progress_text.setText("失败：" + short if short else "失败")
            self.progress_text.setToolTip(reason or "")

            if reason:
                self.log_panel.append("!!! " + reason)

    def _oneshot_busy(self) -> bool:
        """工作台的一键出片是否正在跑。

        三个任务各有独立 controller，但都会往同一批页面上写状态；
        同时跑会互相覆盖进度条，所以启动前要互相避让。
        """
        host = self.window()
        home = getattr(host, "pages", {}).get("home") if hasattr(host, "pages") else None
        oneshot = getattr(home, "oneshot", None)

        return bool(oneshot is not None and oneshot.busy)

    def _on_primary(self) -> None:
        if not self.controller.busy and self._oneshot_busy():
            self.log_panel.append("!!! 工作台的一键出片正在运行，等它结束或取消后再开始")
            return

        if self.controller.busy:
            # 子进程真正退出要几百毫秒，这期间按钮还写着「取消」就会一直被点，
            # 每次点都再补一刀 kill_tree。先把它置灰并改文案。
            self.set_cancelling()
            self.controller.cancel()
            return

        self.start()

    def _on_browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, self.dialog_title, self._last_dir(), self.dialog_filter,
        )

        if path:
            self.set_video(path)

    def set_output_dir(self, folder) -> None:
        """记住产物会落在哪个目录。

        产物是写在源文件旁边的（main.py 用 input_video.parent），
        所以「打开输出目录」应该打开源视频/字幕所在目录，
        而不是应用数据目录——那里只有配置和临时文件。
        """
        if folder:
            self._last_output_dir = folder

    def _output_target(self):
        from pathlib import Path

        # 1) 本页当前选中的文件所在目录（产物就落在这里）
        for attr in ("video_path", "mkv_path"):
            value = getattr(self, attr, None)

            if value:
                folder = Path(value).parent

                if folder.exists():
                    return folder

        # 2) 上一次任务用过的目录（一键出片也写这里）
        last = getattr(self, "_last_output_dir", None)

        if last:
            folder = Path(last)

            if folder.exists():
                return folder

        # 3) 兜底：用户视频目录，没有再退到家目录
        for candidate in (Path.home() / "Videos", Path.home()):
            if candidate.exists():
                return candidate

        return Path.home()

    def _on_open_folder(self) -> None:
        import os
        import subprocess

        target = self._output_target()

        try:
            if sys.platform.startswith("win"):
                os.startfile(str(target))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target)])
        except Exception:
            subprocess.Popen(["explorer", str(target)])

    # 子类实现
    def start(self) -> None:
        raise NotImplementedError

    def start_command(self, command: list[str], env: dict[str, str] | None = None) -> None:
        """直接跑一条命令（调试与冒烟测试用）。"""
        self.controller.run(self.title_text, command, env)


class JapanesePage(_JobPage):
    title_text = "日语字幕"
    queue_stage = "subtitle"

    def __init__(self, parent=None):
        super().__init__(
            "JAPANESE  /  02",
            "日语字幕",
            "视频 → 语音识别 → 断句 → 日语字幕 MKV",
            [("WHISPER", "语音识别"), ("SENTENCE", "断句"), ("MUX", "封装 MKV")],
            "开始生成字幕",
            parse_japanese,
            parent,
        )
        self.primary_text = "开始生成字幕"
        self.video_path: str | None = None

    dialog_title = "选择视频"
    dialog_filter = "视频文件 (*.mp4 *.mkv *.avi *.mov *.webm *.flv);;所有文件 (*.*)"

    def _current_file_path(self):
        return self.video_path

    def set_video(self, path: str) -> None:
        self.video_path = path
        self.set_output_dir(Path(path).parent)
        target = Path(path)
        self.set_file(target.name)
        self.log_panel.append("已选择：%s（%s）" % (target.name, _human_size(target)))

    def start(self) -> None:
        if not self.video_path:
            self.log_panel.append("!!! 请先选择视频文件")
            return

        self.start_command(paths.script_command("main.py", self.video_path))


class TranslatePage(_JobPage):
    title_text = "字幕翻译"
    queue_stage = "translate"

    def __init__(self, parent=None):
        super().__init__(
            "TRANSLATION  /  03",
            "字幕翻译",
            "日语字幕 → 中文双语 MKV",
            [("EXTRACT", "提取日文字幕"), ("TRANSLATE", "翻译"), ("MUX", "封装 MKV")],
            "开始翻译",
            parse_translate,
            parent,
        )
        self.primary_text = "开始翻译"
        self.mkv_path: str | None = None

    dialog_title = "选择日语字幕 MKV"
    dialog_filter = "MKV 视频 (*.mkv);;所有文件 (*.*)"
    # 这页只吃日语字幕 MKV，格式说明别再写「MP4 · MOV」
    source_formats = "MKV · 含日语字幕"
    source_hint = "把日语字幕 MKV 拖进来，或点右侧「浏览」"

    def _accepts_drop(self, path) -> bool:
        # 翻译段吃的是日语字幕 MKV，拖个 mp4 进来 --translate 会报难懂的错
        return path.suffix.lower() == ".mkv"

    def _current_file_path(self):
        return self.mkv_path

    def set_video(self, path: str) -> None:
        self.mkv_path = path
        self.set_output_dir(Path(path).parent)
        target = Path(path)
        self.set_file(target.name)
        self.log_panel.append("已选择：%s（%s）" % (target.name, _human_size(target)))

    def start(self) -> None:
        if not self.mkv_path:
            self.log_panel.append("!!! 请先选择日语字幕 MKV")
            return

        self.start_command(
            paths.script_command("main.py", "--translate", self.mkv_path)
        )


def _human_size(path: Path) -> str:
    try:
        size = path.stat().st_size
    except OSError:
        return "未知大小"

    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return "%.1f %s" % (size, unit) if unit != "B" else "%d B" % size
        size /= 1024

    return ""


def parse_oneshot(line: str) -> Iterable[tuple]:
    """一键出片：语音识别 → 断句 → 翻译 → 双语封装，一条命令跑完。"""

    if "=== 第 1 步：语音识别" in line:
        yield ("progress", 2.0, "语音识别…")

    elif "[WHISPER_PROGRESS]" in line:
        ratio = _ratio(line, "[WHISPER_PROGRESS]")
        if ratio is not None:
            current, total = _counter(line, "[WHISPER_PROGRESS]")
            yield ("progress", 2.0 + ratio * 48.0, "语音识别 %s / %s" % (current, total))

    elif "=== 第 2 步：生成 SRT" in line:
        yield ("progress", 52.0, "断句与时间轴…")

    elif "复用已生成的日文字幕" in line:
        yield ("progress", 56.0, "启动翻译引擎…")

    elif "[TRANSLATE_PROGRESS]" in line:
        ratio = _ratio(line, "[TRANSLATE_PROGRESS]")
        if ratio is not None:
            current, total = _counter(line, "[TRANSLATE_PROGRESS]")
            yield ("progress", 56.0 + ratio * 30.0, "翻译 %s / %s" % (current, total))

    elif "最后一步：封装双语 MKV" in line:
        yield ("progress", 88.0, "封装双语 MKV…")

    elif "=== 一键出片完成" in line:
        yield ("progress", 100.0, "完成")
