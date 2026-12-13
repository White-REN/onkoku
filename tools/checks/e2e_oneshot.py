"""真跑一次一键出片（**慢，手动跑**，不在 run_all 里）。

    python tools/checks/e2e_oneshot.py "D:\\video\\sample.mkv"

会走真实的 `main.py --full`：识别 → 断句 → 翻译 → 封装，21 分钟的片子约 13 分钟。
跑的过程中打印进度、两页的百分比、设置页是否锁定、横幅文案，
最后核对产物存在、两条字幕轨是否都在。

它验证的是**整条链路**，而 run_all 里的检查只验证界面状态机。
改完 UI 状态相关的代码，跑 run_all 就够；改了流水线参数或进度解析，再跑这个。
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2

    video = Path(sys.argv[1]).expanduser().resolve()

    if not video.is_file():
        print(f"找不到视频：{video}")
        return 2

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    import paths
    from _harness import setup_env
    from qtui.theme import apply_theme
    from qtui.window import MainWindow

    setup_env()

    app = QApplication(sys.argv[:1])
    apply_theme(app)
    win = MainWindow()
    win.show()

    home = win.pages["home"]
    jp = win.pages["japanese"]
    tr = win.pages["translate"]
    st = win.pages["settings"]

    started = time.time()
    last = [-100.0]
    passed = [False]

    def stamp() -> str:
        return "%6.1fs" % (time.time() - started)

    def on_progress(value: float, text: str) -> None:
        if value - last[0] < 5 and value < 99.9:
            return

        last[0] = value
        print("%s  %5.1f%%  %-22s | 02=%3s 03=%3s | 锁=%s" % (
            stamp(), value, text[:22],
            jp.progress_value.text(), tr.progress_value.text(),
            "是" if not st.model.switch_button.isEnabled() else "否",
        ), flush=True)

    def on_finished(ok: bool, reason: str) -> None:
        print("\n=== 结束 ok=%s | %s | %.1f 分钟 ===" % (
            ok, reason or "-", (time.time() - started) / 60), flush=True)

        out = video.with_name(video.stem + ".ja.zh.mkv")
        print("产物:", out.name, "存在:", out.exists(),
              ("%.0f MB" % (out.stat().st_size / 1024 / 1024)) if out.exists() else "",
              flush=True)

        tracks = []

        if out.exists():
            probe = subprocess.run(
                [str(paths.FFMPEG_EXE), "-hide_banner", "-i", str(out)],
                capture_output=True, text=True, errors="replace",
            )
            tracks = [line.strip() for line in (probe.stderr or "").splitlines()
                      if "Subtitle:" in line]
            print("字幕轨:", len(tracks), flush=True)
            for line in tracks:
                print("  " + line, flush=True)

        if not ok:
            # 失败时把最后几行日志打出来，光看「退出代码 1」没法排查
            lines = [l for l in jp.log_panel.text().splitlines() if l.strip()]
            print("--- 日志尾部 ---", flush=True)
            for line in lines[-15:]:
                print("  " + line, flush=True)

        if not ok:
            # 失败时把最后几行日志打出来，光看「退出代码 1」没法排查
            lines = [l for l in home.log_panel.text().splitlines() if l.strip()]
            print("--- 日志尾部 ---", flush=True)
            for line in lines[-15:]:
                print("  " + line, flush=True)

        # 退出码要反映真实结果，否则脚本永远"通过"
        passed[0] = bool(ok) and out.exists() and len(tracks) >= 2
        print("结论:", "通过" if passed[0] else "未通过", flush=True)

        app.quit()

    def go() -> None:
        print("输入:", video, flush=True)
        home.oneshot.progress.connect(on_progress)
        home.oneshot.finished.connect(on_finished)
        win._begin_oneshot_pages(str(video))
        home.oneshot.run("一键出片", paths.script_command("main.py", "--full", str(video)))

    QTimer.singleShot(1500, go)
    app.exec()
    return 0 if passed[0] else 1


if __name__ == "__main__":
    raise SystemExit(main())
