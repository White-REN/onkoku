"""平台差异的唯一出口。

这个项目原本只跑 Windows，平台假设散在 `paths.py` / `main.py` / `transcribe.py`
里。移植 macOS 时把它们收进这一个文件，好处不是"更优雅"，而是**以后合上游时
冲突面小**：Windows 版本继续迭代时，改动大多落在 `paths.py` 的路径逻辑、
`main.py` 的流程、`qtui/` 的界面上；这里只有平台原语，上游不会碰，合并时
最多是调用点那几行。

所以这里的纪律是：

- 只放"平台之间确实不同"的东西，不放业务逻辑
- 每个函数在三个平台上都要有明确行为，不能有"走到这里就 return"的空实现
- 不 import `paths`（`paths` 要 import 本模块，反向依赖会成环）
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"

# Windows 上子进程默认会弹控制台黑窗口，必须显式关掉
CREATE_NO_WINDOW = 0x08000000


# ------------------------------------------------------------
# 路径
# ------------------------------------------------------------

def exe_suffix() -> str:
    """可执行文件后缀。Windows 有 .exe，mac / Linux 没有。"""
    return ".exe" if IS_WIN else ""


def app_data_dir() -> Path:
    """可写数据目录（配置、翻译模型、临时文件）。

    按各平台惯例放，不要往家目录里塞 `AppData`——那在 mac 上既不是隐藏目录，
    也不会被任何清理机制识别，用户只会看到一个莫名多出来的文件夹。
    """
    if IS_WIN:
        return Path.home() / "AppData" / "Local" / "Onkoku"

    if IS_MAC:
        return Path.home() / "Library" / "Application Support" / "Onkoku"

    return Path(
        os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")
    ) / "Onkoku"


def legacy_app_data_dir() -> Path:
    """1.2.0 之前的旧目录名，用于一次性迁移用户数据。"""
    if IS_WIN:
        return Path.home() / "AppData" / "Local" / "SubtitleTool"

    if IS_MAC:
        return Path.home() / "Library" / "Application Support" / "SubtitleTool"

    return Path(
        os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")
    ) / "SubtitleTool"


def temp_root() -> Path:
    """流水线临时目录的根。

    mac 上单独放到 `~/Library/Caches`：那里是系统认可的"可丢弃"位置，用户
    清理磁盘时不会连带删掉配置和 4.8GB 的翻译模型；而 `Application Support`
    是给"需要备份的用户数据"用的，中间产物不该混进去。
    """
    if IS_MAC:
        return Path.home() / "Library" / "Caches" / "Onkoku" / "temp"

    return app_data_dir() / "temp"


def open_path(target) -> bool:
    """在系统文件管理器里打开一个目录/文件。成功返回 True。"""
    target = str(target)

    try:
        if IS_WIN:
            os.startfile(target)  # type: ignore[attr-defined]
        elif IS_MAC:
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["xdg-open", target])
        return True
    except (OSError, AttributeError):
        return False


# ------------------------------------------------------------
# 子进程
# ------------------------------------------------------------

def quiet_flags() -> int:
    """给 subprocess 的 creationflags，Windows 上禁止弹控制台窗口。

    mac / Linux 没有这个概念，返回 0 即可。
    """
    if not IS_WIN:
        return 0
    return getattr(subprocess, "CREATE_NO_WINDOW", CREATE_NO_WINDOW)


def detached_kwargs() -> dict:
    """让子进程自成进程组的 Popen 参数。

    这是 `kill_tree()` 能工作的前提：子进程 `start_new_session=True` 之后
    它就是新进程组的组长，它再拉起的 ffmpeg / whisper-cli / llama-server
    都继承同一个组，取消时 `killpg` 一次收干净。

    不加的话，`os.getpgid(子进程)` 拿到的是 GUI 自己的组，`killpg` 会把
    界面一起杀掉——这个坑很难看出来，表现是"点取消整个程序消失"。
    """
    if IS_WIN:
        # Windows 用 taskkill /T 按进程树收，不需要进程组
        return {}
    return {"start_new_session": True}


def kill_tree(pid) -> None:
    """连子进程一起杀掉。

    llama-server / whisper-cli / ffmpeg 都是流水线的孙进程。只 terminate
    父进程的话它们会变成孤儿：翻译引擎不退出，几 GB 模型就一直占着内存，
    下次启动要么装不下要么撞端口，而且**不会报错**，只表现为"今天特别慢"。

    Windows 用 `taskkill /F /T` 按进程树收；mac / Linux 用进程组。
    """
    if not pid:
        return

    pid = int(pid)

    if IS_WIN:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True,
                creationflags=quiet_flags(),
            )
        except OSError:
            pass
        return

    try:
        pgid = os.getpgid(pid)
    except (ProcessLookupError, PermissionError):
        return

    # 和调用方同组：说明这个子进程当初没加 start_new_session，
    # 此时 killpg 会把调用方自己也杀掉。宁可只杀它本身，也不能自杀。
    try:
        same_group = pgid == os.getpgid(0)
    except OSError:
        same_group = False

    try:
        if same_group:
            os.kill(pid, signal.SIGKILL)
        else:
            os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def find_pids_by_executable(executable) -> list[int]:
    """找出正在运行的、命令行里带这个二进制路径的进程。

    用完整路径匹配而不是按名字匹配：`pgrep -f llama-server` 会误伤别的项目
    编译的同名二进制，而按绝对路径匹配基本不会撞。自己这个进程要排除掉，
    否则调用方会把自己也当成残留清理掉。
    """
    exe = str(executable)
    pids: list[int] = []

    try:
        if IS_WIN:
            # tasklist 只认镜像名，拿不到完整路径，只能按文件名找
            name = Path(exe).name
            result = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq %s" % name, "/NH", "/FO", "CSV"],
                capture_output=True, text=True, errors="replace",
                creationflags=quiet_flags(),
            )
            for line in (result.stdout or "").splitlines():
                parts = [p.strip('" ') for p in line.split('","')]
                if len(parts) >= 2 and parts[0].lower() == name.lower():
                    try:
                        pids.append(int(parts[1]))
                    except ValueError:
                        continue
        else:
            result = subprocess.run(
                ["pgrep", "-f", exe],
                capture_output=True, text=True, errors="replace",
            )
            for token in (result.stdout or "").split():
                try:
                    pids.append(int(token))
                except ValueError:
                    continue
    except (OSError, subprocess.SubprocessError):
        return []

    own = os.getpid()
    return [pid for pid in pids if pid != own]


def _pid_alive(pid: int) -> bool:
    """进程还在不在。用 signal 0 探活，不发信号。"""
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def terminate_pids(pids, grace: float = 3.0) -> int:
    """先礼后兵：SIGTERM，等一会儿，还活着的 SIGKILL。返回处理了几个。"""

    pids = [int(p) for p in pids if p]

    if not pids:
        return 0

    if IS_WIN:
        for pid in pids:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(pid)],
                    capture_output=True,
                    creationflags=quiet_flags(),
                )
            except OSError:
                pass
        return len(pids)

    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass

    deadline = time.time() + grace

    while time.time() < deadline:
        if not any(_pid_alive(pid) for pid in pids):
            return len(pids)
        time.sleep(0.1)

    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    return len(pids)
