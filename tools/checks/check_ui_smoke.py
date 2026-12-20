"""界面能不能起来：五个页面、标题、截图。最基础的一道。"""

from _harness import bootstrap, check, equal, run


def main() -> None:
    import tempfile
    from pathlib import Path

    app, win = bootstrap()

    equal("窗口标题", win.windowTitle(), "Onkoku")
    equal("五个页面", sorted(win.pages.keys()),
          ["editor", "home", "japanese", "settings", "translate"])
    check("窗口尺寸合理", win.width() >= 900 and win.height() >= 600,
          f"{win.width()}x{win.height()}")

    # 逐页切一遍，确认没有页面在切换时炸掉
    for key in ("japanese", "translate", "editor", "settings", "home"):
        win.goto(key)
        equal(f"切到 {key}", win.current_page, key)

    shot = Path(tempfile.gettempdir()) / "onkoku_checks_home.png"
    ok = win.grab().save(str(shot))
    good = ok and shot.exists() and shot.stat().st_size > 5000
    check("能截图（说明渲染正常）", good, str(shot))

    # 失败时保留截图方便排查，通过就删掉，别在临时目录里堆垃圾
    if good:
        shot.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(run(main))
