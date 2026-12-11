"""单实例锁。

覆盖四种情况：
1. 第一个实例拿到锁
2. 第二个实例拿不到
3. 释放后可以重新拿到
4. 上次崩溃留下的僵尸锁（pid 已不存在）能被清掉，不把用户挡在外面

**锁目录指到临时目录**：直接操作真实的 `paths.APP_DATA` 有两个问题——
开发机上正开着应用时会把它的锁删掉，或者反过来被它的锁干扰导致检查失败。
"""

from _harness import bootstrap, check, run

import shutil
import socket
import tempfile
from pathlib import Path


def _write_stale_lock(path: Path) -> None:
    """伪造一个"上个进程崩了"的锁文件。

    QLockFile 的格式是 pid / hostname / appname 三行。pid 取一个几乎不可能
    存在的值，removeStaleLockFile() 判定进程不在就会清掉它。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"999999\n{socket.gethostname()}\nonkoku\n", encoding="utf-8")


def main() -> None:
    app, win = bootstrap()

    import paths
    from qtui.single_instance import SingleInstance

    real_app_data = paths.APP_DATA
    sandbox = Path(tempfile.mkdtemp(prefix="onkoku_lock_"))
    paths.APP_DATA = sandbox
    lock_path = sandbox / "onkoku.lock"

    try:
        first = SingleInstance()
        check("第一个实例拿到锁", first.try_acquire())

        second = SingleInstance()
        check("第二个实例拿不到锁", not second.try_acquire())

        first.release()
        third = SingleInstance()
        check("释放后可以重新拿到", third.try_acquire())
        third.release()

        # 僵尸锁（模拟进程被强杀后留下的文件）
        lock_path.unlink(missing_ok=True)
        _write_stale_lock(lock_path)
        check("伪造的僵尸锁已写入", lock_path.exists())

        fourth = SingleInstance()
        check("僵尸锁能被清掉并抢到锁", fourth.try_acquire(),
              "清不掉的话用户崩溃一次就再也打不开")
        fourth.release()
    finally:
        paths.APP_DATA = real_app_data
        shutil.rmtree(sandbox, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(run(main))
