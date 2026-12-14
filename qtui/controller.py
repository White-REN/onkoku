"""任务控制器：起子进程、边读日志边推阶段与进度。

从 Tk 版 `gui.py` 的 `_launch` / `_stream` 迁过来，逻辑等价，差别在于
UI 更新走 Qt 信号而不是 `self.after`。

子进程输出按行处理：每行先打到日志区，再交给解析函数决定要不要动进度条和
阶段灯。解析函数返回一个动作列表，控制器负责发信号——这样解析逻辑是纯函数，
好测，也方便两个页面各自定义自己的标记。
"""

from __future__ import annotations

import os
import subprocess
import threading
from collections.abc import Callable, Iterable

from PySide6.QtCore import QObject, Signal

import paths

# 解析函数：拿到一行，返回若干动作
#   ("progress", 0~100, "说明文字")
#   ("stage", 阶段序号, "running" | "done" | "error")
#   ("status", "running" | "done" | "error")
Action = tuple


class JobController(QObject):
    """一个任务的生命周期。同一个实例可以重复 run。"""

    log = Signal(str)
    progress = Signal(float, str)
    stage = Signal(int, str)
    status = Signal(str)
    finished = Signal(bool, str)

    def __init__(self, parser: Callable[[str], Iterable[Action]] | None = None,
                 parent: QObject | None = None):
        super().__init__(parent)
        self._parser = parser
        self._process: subprocess.Popen | None = None
        self._cancelled = False
        self._busy = False
        self._thread: threading.Thread | None = None

    @property
    def busy(self) -> bool:
        return self._busy

    def set_parser(self, parser: Callable[[str], Iterable[Action]]) -> None:
        self._parser = parser

    # ------------------------------------------------------------
    # 启动与取消
    # ------------------------------------------------------------

    def run(self, name: str, command: list[str],
            env_extra: dict[str, str] | None = None) -> None:
        if self._busy:
            return

        self._busy = True
        self._cancelled = False
        self._process = None

        self.status.emit("running")
        self.progress.emit(0.0, "启动…")
        self.log.emit("")
        self.log.emit(">>> " + " ".join(str(part) for part in command[1:]))

        self._thread = threading.Thread(
            target=self._stream, args=(name, command, env_extra), daemon=True,
        )
        self._thread.start()

    def cancel(self) -> None:
        self._cancelled = True

        process = self._process

        if process is not None:
            try:
                paths.kill_tree(process.pid)
            except Exception:
                pass

    # ------------------------------------------------------------
    # 工作线程
    # ------------------------------------------------------------

    def _stream(self, name: str, command: list[str],
                env_extra: dict[str, str] | None) -> None:
        try:
            self._stream_inner(name, command, env_extra)
        finally:
            # 任何路径（含 BaseException）都要把状态位放掉，
            # 否则按钮会永久停在「取消」上
            self._busy = False

    def _stream_inner(self, name: str, command: list[str],
                      env_extra: dict[str, str] | None) -> None:
        tail: list[str] = []

        env = os.environ.copy()
        # 子进程默认按系统代码页输出，中文 Windows 下是 cp936，
        # 这里统一成 UTF-8，和下面的 decoding 对齐
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        # 不加这个，stdout 是块缓冲的，阶段标记要等缓冲满才出来
        env["PYTHONUNBUFFERED"] = "1"

        if env_extra:
            env.update({str(k): str(v) for k, v in env_extra.items()})

        try:
            process = subprocess.Popen(
                command,
                cwd=str(paths.RESOURCE_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=paths.quiet_flags(),
                env=env,
                # 整条流水线（main.py → whisper-cli / llama-server / ffmpeg）
                # 必须落在同一个新进程组里，取消时 kill_tree 才能一次收干净。
                # 不加的话子进程继承 GUI 的进程组，killpg 会把界面自己杀掉。
                **paths.detached_kwargs(),
            )

            self._process = process

            # 极短的任务可能在 cancel() 之后才走到这里，补一刀
            if self._cancelled:
                paths.kill_tree(process.pid)

            if process.stdout is not None:
                for raw in process.stdout:
                    line = raw.rstrip()

                    if line:
                        tail.append(line)
                        del tail[:-30]
                        self.log.emit(line)

                    self._dispatch(line)

            code = process.wait()

            if self._cancelled:
                self._finish(False, "", cancelled=True)
                return

            if code != 0:
                raise RuntimeError("进程退出，代码 %s" % code)

            self._finish(True, "")

        except Exception as error:
            if self._cancelled:
                self._finish(False, "", cancelled=True)
                return

            self._finish(False, _explain(tail) or str(error))

    def _dispatch(self, line: str) -> None:
        if not self._parser or not line:
            return

        try:
            actions = self._parser(line)
        except Exception:
            return

        for action in actions or ():
            kind = action[0]

            if kind == "progress":
                self.progress.emit(float(action[1]), str(action[2]))
            elif kind == "stage":
                self.stage.emit(int(action[1]), str(action[2]))
            elif kind == "status":
                self.status.emit(str(action[1]))

    def _finish(self, ok: bool, reason: str, cancelled: bool = False) -> None:
        self._busy = False

        if cancelled:
            self.status.emit("cancelled")
            self.finished.emit(False, "已取消")
            return

        self.status.emit("done" if ok else "error")
        self.finished.emit(ok, reason)


def _explain(tail: list[str]) -> str:
    """从最后几十行里挑一句能看懂的原因。"""

    for line in reversed(tail):
        text = line.strip()

        if not text:
            continue

        for marker in ("Error", "error:", "Traceback", "失败", "错误", "Exception"):
            if marker in text:
                return text[:160]

    return tail[-1][:160] if tail else ""
