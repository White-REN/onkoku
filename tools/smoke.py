"""移植冒烟测试：30 秒内判断"这台机器上还能不能跑"。

为什么要有它：mac 版和 Windows 版是同一套代码，上游每次更新后都要确认平台层
没被改坏。人肉记不住检查哪几项，所以固化成脚本。

跑法：

    python3 tools/smoke.py            # 全部检查
    python3 tools/smoke.py --quick    # 跳过界面构建（无 Qt 环境时用）

退出码 0 全过，1 有失败项。任何一项失败都会打印具体路径/原因。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FAILED: list[str] = []
PASSED = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASSED

    if ok:
        PASSED += 1
        print("  \033[32m✓\033[0m %-34s %s" % (name, detail))
    else:
        FAILED.append(name)
        print("  \033[31m✗\033[0m %-34s %s" % (name, detail))


def section(title: str) -> None:
    print("\n\033[1m%s\033[0m" % title)


def main() -> int:
    quick = "--quick" in sys.argv

    import paths

    section("路径")
    check("APP_DATA 可写", paths.APP_DATA.parent.exists() or paths.APP_DATA.exists(),
          str(paths.APP_DATA))
    check("TEMP_ROOT 路径正常", "Onkoku" in str(paths.TEMP_ROOT), str(paths.TEMP_ROOT))
    check("二进制名不带 .exe", not str(paths.FFMPEG_EXE).endswith(".exe"),
          paths.FFMPEG_EXE.name)

    section("运行时二进制")
    for label, exe in (
        ("ffmpeg", paths.FFMPEG_EXE),
        ("whisper-cli", paths.WHISPER_EXE),
        ("whisper-vad-speech-segments", paths.WHISPER_VAD_EXE),
        ("llama-server", paths.LLAMA_EXE),
    ):
        exists = exe.exists()
        executable = exists and os.access(exe, os.X_OK)
        check(label, executable, str(exe))

    section("模型")
    model = paths.transcribe_model()
    # 只看 exists() 不够：断点续传下了一半的文件也在那儿，whisper 会以
    # "failed to load model" 收场。这里按体积兜一道，50MB 以下的 whisper 模型
    # 不可能是完整的（最小的 tiny 也有 75MB）。
    size_mb = model.stat().st_size / 1024 / 1024 if model.exists() else 0
    check("识别模型", size_mb > 50,
          "%s %.0f MB (%s)" % (model.name, size_mb, paths.transcribe_tier()))
    vad_mb = paths.VAD_MODEL.stat().st_size / 1024 / 1024 if paths.VAD_MODEL.exists() else 0
    check("VAD 模型", vad_mb > 0.1, "%s %.1f MB" % (paths.VAD_MODEL.name, vad_mb))

    section("进程管理")
    # 独立会话的孙进程必须能被连带杀掉；同组进程不能被误杀（否则点取消会退程序）
    spawner = (
        "import subprocess, sys, time;"
        "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']);"
        "print(c.pid, flush=True); time.sleep(60)"
    )
    proc = subprocess.Popen(
        [sys.executable, "-u", "-c", spawner],
        stdout=subprocess.PIPE, text=True, **paths.detached_kwargs(),
    )
    grandchild = int(proc.stdout.readline().strip())
    paths.kill_tree(proc.pid)
    proc.wait(timeout=5)

    def alive(pid: int) -> bool:
        """进程是否还在。

        用信号 0 探活。注意它对**僵尸**也返回成功，但这里查的是孙进程：
        它的父进程已经被杀、会被 launchd 收养并回收，不会长期停在僵尸态。
        （我们自己的直接子进程才需要 waitpid，那种情况不能用这个判据。）
        """
        import time

        for _ in range(30):
            try:
                os.kill(pid, 0)
            except OSError:
                return False
            time.sleep(0.1)
        return True

    check("kill_tree 连带孙进程", not alive(grandchild), "pid %d" % grandchild)

    section("界面")
    if quick:
        print("  （--quick，跳过）")
    else:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from qtui.app import create_app

            app, win = create_app([])
            pages = win._page_keys
            check("四个页面都加载", len(win.pages) == 4,
                  " / ".join("%s:%s" % (k, type(v).__name__) for k, v in win.pages.items()))
            check("字体解析命中", _font_ok(), "见 qtui/theme.py")
            win.close()
            app.quit()
        except Exception as error:  # noqa: BLE001
            check("界面构建", False, repr(error))

    print()
    if FAILED:
        print("\033[31m%d 项失败：%s\033[0m" % (len(FAILED), ", ".join(FAILED)))
        return 1

    print("\033[32m全部 %d 项通过\033[0m" % PASSED)
    return 0


def _font_ok() -> bool:
    from PySide6.QtGui import QFontInfo

    from qtui import theme

    # 判据用"解析出来的族名是否等于请求的名字"，不用 exactMatch：
    # 离屏平台（QT_QPA_PLATFORM=offscreen）下 Menlo 的 exactMatch 会是 False，
    # 但族名是对的，属于离屏模式的怪癖，不代表字体没命中。
    ui = QFontInfo(theme.font_ui(9)).family()
    mono = QFontInfo(theme.font_mono(8)).family()
    return ui == theme.FONT_UI and mono == theme.FONT_MONO


if __name__ == "__main__":
    sys.exit(main())
