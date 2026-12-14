"""单实例保护。

这个应用有两个全局资源：临时目录（`ONKOKU_TEMP_DIR`，所有子进程共用）和
llama-server 的固定端口（默认 8080）。同时开两个窗口会互相踩——第二个实例的
识别任务会写进第一个实例的临时目录，翻译时又抢不到端口，报错还很难看懂。

做法：在用户数据目录放一个锁文件。抢不到就说明已经有实例在跑，提示一句然后退出。

> 试过用 QLocalServer 做单实例 + 唤出已有窗口，Windows 上走不通：
> 客户端 `connectToServer` 会成功返回，但服务端始终 `hasPendingConnections()`
> 为假、写入也失败（命名管道还没被 accept）。跨平台差异太大，换成文件锁。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QLockFile, QObject

import paths


class SingleInstance(QObject):
    """抢一个进程级锁文件；`try_acquire()` 为 False 时调用方应提示并退出。"""

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._path = paths.APP_DATA / "onkoku.lock"
        self._lock = QLockFile(str(self._path))

        # 崩溃退出后锁文件会留下，QLockFile 靠 pid 判断是不是僵尸。
        # 默认 30 秒宽限期对长任务太短（跑着的时候会被误判成过期），
        # 这里关掉自动过期，只依赖 removeStaleLockFile() 的 pid 检测。
        self._lock.setStaleLockTime(0)

    def try_acquire(self) -> bool:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            # 目录建不出来就别挡着用户用
            return True

        if self._lock.tryLock(200):
            return True

        # 上次异常退出留下的僵尸锁：确认进程不在了就清掉重试
        if self._lock.removeStaleLockFile() and self._lock.tryLock(200):
            return True

        # 权限问题不等于"已有实例"。网络盘、只读目录、被安全软件占用时
        # 锁写不进去，这时候把用户挡在外面是最糟的结果——宁可多开一个窗口。
        if self._lock.error() == QLockFile.LockError.PermissionError:
            # 留痕：以后排查"为什么用户双开了"能对上
            print(
                "[single-instance] 锁文件权限不足，放行启动：%s" % self._path,
                file=sys.stderr,
            )
            return True

        return False

    def release(self) -> None:
        try:
            self._lock.unlock()
        except Exception:
            pass
