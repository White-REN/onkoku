"""检查脚本共用的脚手架。

不依赖 pytest：每个脚本自己跑、自己判、失败返回非 0。
在仓库根目录执行：`python tools/checks/run_all.py`

设计上刻意避开进度条的动画值（`Bar` 有 420ms 补间，读到的中间态会飘），
断言一律看**同步写入的标签和状态位**：`progress_value.text()`、按钮是否可用、
阶段行文字。这样检查结果稳定，不会因为机器快慢而闪断。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def setup_env() -> None:
    """把运行期目录指到已安装的位置。e2e 脚本也复用这里，避免两边各写一遍。"""
    local = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))

    runtime = local / "Programs" / "Onkoku" / "runtime"
    models = local / "Programs" / "Onkoku" / "models"
    trans = local / "Onkoku" / "models"

    if runtime.exists():
        os.environ.setdefault("ONKOKU_RUNTIME_DIR", str(runtime))

    if models.exists():
        os.environ.setdefault("ONKOKU_MODEL_DIR", str(models))

    if trans.exists():
        os.environ.setdefault("ONKOKU_TRANSLATE_MODEL_DIR", str(trans))

    # 无显示环境（CI）下退回离屏渲染，免得整片检查因为开不出窗口全红
    if (
        sys.platform not in ("win32", "darwin")
        and not os.environ.get("DISPLAY")
        and not os.environ.get("WAYLAND_DISPLAY")
    ):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def bootstrap():
    """建 QApplication + 主窗口。运行期目录存在就指过去，没有也让界面起来。"""
    setup_env()

    from qtui.app import create_app

    app, window = create_app([])
    window.show()
    return app, window


_results: list[tuple[bool, str, str]] = []


def check(name: str, condition: bool, detail: str = "") -> bool:
    _results.append((bool(condition), name, detail))

    mark = "OK  " if condition else "FAIL"
    line = f"  [{mark}] {name}"

    if detail and not condition:
        line += f"  → {detail}"

    print(line, flush=True)
    return bool(condition)


def equal(name: str, actual, expected) -> bool:
    return check(name, actual == expected, f"实际={actual!r} 期望={expected!r}")


def report() -> int:
    failed = [r for r in _results if not r[0]]

    if not failed:
        print(f"\n{len(_results)} 项全部通过", flush=True)
        return 0

    print(f"\n{len(failed)}/{len(_results)} 项失败：", flush=True)

    for _, name, detail in failed:
        print(f"  - {name} {detail}", flush=True)

    return 1


def run(main_fn) -> int:
    """包一层：把异常也变成失败，而不是抛一堆 traceback。"""
    try:
        main_fn()
    except Exception as exc:  # noqa: BLE001 - 检查脚本，任何异常都算失败
        import traceback

        traceback.print_exc()
        check("脚本执行未抛异常", False, f"{type(exc).__name__}: {exc}")

    return report()
