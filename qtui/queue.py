"""批量队列：一次拖入多部片子，按顺序一部部跑。

只管状态，不碰界面也不碰子进程——开始下一部、标记完成由 window 的
`_wire_oneshot` 调。这样队列逻辑可以单独测，不和 QWidget 缠在一起。

状态流转：

    pending ──→ running ──→ done
                        └─→ failed
    pending ──→ cancelled        （取消整批时剩下的）
    running ──→ cancelled        （取消当前这一部）
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal

PENDING = "pending"
RUNNING = "running"
DONE = "done"
FAILED = "failed"
CANCELLED = "cancelled"


@dataclass
class QueueItem:
    path: str
    state: str = PENDING
    reason: str = ""
    percent: float = 0.0
    detail: str = ""

    @property
    def name(self) -> str:
        # 两种分隔符都认：Windows 上是 \，mac/Linux 上是 /。
        # Path().name 在 mac 上不切反斜杠，喂 Windows 路径（测试里就是）会
        # 把整条路径当文件名。
        return self.path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]

    @property
    def finished(self) -> bool:
        return self.state in (DONE, FAILED, CANCELLED)


class BatchQueue(QObject):
    """一列待处理的视频。同一时刻只有一部在跑。"""

    changed = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.items: list[QueueItem] = []
        self.current: int = -1

    # ------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------

    def __len__(self) -> int:
        return len(self.items)

    @property
    def total(self) -> int:
        return len(self.items)

    @property
    def multi(self) -> bool:
        """两部以上才需要把队列卡片画出来；单部保持原来的界面。"""
        return len(self.items) > 1

    @property
    def running(self) -> bool:
        return 0 <= self.current < len(self.items) and self.items[self.current].state == RUNNING

    def count(self, *states: str) -> int:
        return sum(1 for item in self.items if item.state in states)

    @property
    def ok_count(self) -> int:
        return self.count(DONE)

    @property
    def failed_count(self) -> int:
        return self.count(FAILED)

    @property
    def cancelled_count(self) -> int:
        return self.count(CANCELLED)

    def failed_items(self) -> list[QueueItem]:
        return [item for item in self.items if item.state == FAILED]

    def has_pending(self) -> bool:
        return any(item.state == PENDING for item in self.items)

    def next_pending(self) -> int:
        for index, item in enumerate(self.items):
            if item.state == PENDING:
                return index
        return -1

    # ------------------------------------------------------------
    # 变更
    # ------------------------------------------------------------

    def reset(self, paths: list[str]) -> None:
        """换成新的一批。旧的一批直接丢掉。"""
        self.items = [QueueItem(path=str(path)) for path in paths]
        self.current = -1
        self.changed.emit()

    def clear(self) -> None:
        if not self.items:
            return
        self.items = []
        self.current = -1
        self.changed.emit()

    def start_next(self) -> QueueItem | None:
        """把下一部 pending 的标成 running 并返回它；没有了返回 None。"""
        if self.running:
            return None

        index = self.next_pending()

        if index < 0:
            return None

        item = self.items[index]
        item.state = RUNNING
        item.percent = 0.0
        item.detail = "启动…"
        self.current = index
        self.changed.emit()
        return item

    def update_progress(self, percent: float, detail: str = "") -> None:
        if not self.running:
            return

        item = self.items[self.current]
        item.percent = float(percent)
        item.detail = detail
        self.changed.emit()

    def mark_running(self, ok: bool, reason: str = "", cancelled: bool = False) -> None:
        """收尾当前在跑的那一部。"""
        if not self.running:
            return

        item = self.items[self.current]

        if cancelled:
            item.state = CANCELLED
            item.reason = "已取消"
        elif ok:
            item.state = DONE
            item.percent = 100.0
            item.detail = ""
            item.reason = ""
        else:
            item.state = FAILED
            item.reason = reason or "失败"

        self.current = -1
        self.changed.emit()

    def cancel_remaining(self) -> None:
        """把还没开始的标成已取消。正在跑的那一部由 mark_running 处理。"""
        changed = False

        for item in self.items:
            if item.state == PENDING:
                item.state = CANCELLED
                item.reason = "已取消"
                changed = True

        if changed:
            self.changed.emit()
