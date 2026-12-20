"""跑全部快速检查。

每个脚本单独起进程：Qt 一个进程只能有一个 QApplication，
共用进程会互相干扰，而且一个脚本崩了不该带崩其它的。

    python tools/checks/run_all.py            # 全部
    python tools/checks/run_all.py states     # 只跑名字里带 states 的
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

CHECKS = [
    "check_ui_smoke.py",
    "check_states.py",
    "check_oneshot_sync.py",
    "check_finish.py",
    "check_dragdrop.py",
    "check_api_probe.py",
    "check_queue.py",
    "check_single_instance.py",
    "check_resume.py",
    "check_export.py",
    "check_editor.py",
]


def _config_digest() -> str:
    """真实 config.json 的指纹。检查跑完必须和跑之前一致。"""
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    config = local / "Onkoku" / "config.json"

    if not config.exists():
        return "missing"

    return hashlib.sha256(config.read_bytes()).hexdigest()


def main() -> int:
    pattern = sys.argv[1] if len(sys.argv) > 1 else ""
    selected = [c for c in CHECKS if pattern in c]

    before = _config_digest()

    if not selected:
        print(f"没有匹配 {pattern!r} 的检查")
        return 2

    results = []

    for name in selected:
        print(f"\n=== {name} ===", flush=True)
        proc = subprocess.run(
            [sys.executable, str(HERE / name)],
            cwd=str(ROOT),
        )
        results.append((name, proc.returncode))

    failed = [(n, c) for n, c in results if c != 0]

    print("\n" + "=" * 46)

    for name, code in results:
        print(f"  {'通过' if code == 0 else '失败'}  {name}")

    if _config_digest() != before:
        print("\n[FAIL] 检查改动了真实的 config.json —— 配置隔离失效")
        return 1

    if failed:
        print(f"\n{len(failed)} 个检查失败")
        return 1

    print(f"\n{len(results)} 个检查全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
