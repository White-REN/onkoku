"""拖拽选文件。

要点：
- 02 收全部视频扩展名，03 只收 .mkv（拖 mp4 进去 --translate 会报难懂的错）
- 运行中一律拒收（否则两小时任务跑到一半被换掉源文件）
- 名为 xxx.mkv 的**文件夹**不能通过（后缀对，但不是文件）

不构造真实的 QDragEnterEvent：在事件循环没跑起来的时候构造它会让进程
段错误（实测退出码 139）。页面代码只用到 mimeData / acceptProposedAction /
ignore 三个方法，用假事件足够，而且结果稳定。
"""

from _harness import bootstrap, check, equal, run


class FakeMime:
    def __init__(self, urls):
        self._urls = list(urls)

    def hasUrls(self) -> bool:
        return bool(self._urls)

    def urls(self):
        return list(self._urls)


class FakeDropEvent:
    """只实现被调用到的那几个方法。"""

    def __init__(self, urls):
        self._mime = FakeMime(urls)
        self.accepted: bool | None = None

    def mimeData(self):
        return self._mime

    def acceptProposedAction(self) -> None:
        self.accepted = True

    def ignore(self) -> None:
        self.accepted = False


def deliver(page, path):
    """模拟一次拖入：先 dragEnter 再 drop，返回两步是否被接受。"""
    from PySide6.QtCore import QUrl

    urls = [QUrl.fromLocalFile(str(path))]

    enter = FakeDropEvent(urls)
    page.dragEnterEvent(enter)

    drop = FakeDropEvent(urls)
    page.dropEvent(drop)

    return bool(enter.accepted), bool(drop.accepted)


def main() -> None:
    import tempfile
    from pathlib import Path

    app, win = bootstrap()
    jp = win.pages["japanese"]
    tr = win.pages["translate"]

    work = Path(tempfile.mkdtemp(prefix="onkoku_drop_"))
    video = work / "sample.mkv"
    video.write_bytes(b"\x00" * 16)
    text = work / "note.txt"
    text.write_text("x", encoding="utf-8")
    mp4 = work / "clip.mp4"
    mp4.write_bytes(b"\x00" * 16)
    fake_dir = work / "trap.mkv"
    fake_dir.mkdir()

    # 02：视频接受
    enter_ok, drop_ok = deliver(jp, video)
    check("02 拖视频：进入与落地都接受", enter_ok and drop_ok)
    equal("02 来源已更新", jp.source_name.text(), "sample.mkv")
    check("02 选完文件按钮可用", jp.primary_button.isEnabled())

    # 02：txt 拒绝
    enter_ok, drop_ok = deliver(jp, text)
    check("02 拖 txt 被拒", not enter_ok and not drop_ok)
    equal("02 来源未被改", jp.source_name.text(), "sample.mkv")

    # 03：只收 mkv
    enter_ok, _ = deliver(tr, mp4)
    check("03 拖 mp4 被拒", not enter_ok)
    enter_ok, drop_ok = deliver(tr, video)
    check("03 拖 mkv 接受", enter_ok and drop_ok)

    # 文件夹伪装成 .mkv：进入阶段放行（不查磁盘），落地阶段必须拒
    enter_ok, drop_ok = deliver(jp, fake_dir)
    check("文件夹落地被拒", not drop_ok)
    equal("02 来源未被文件夹改", jp.source_name.text(), "sample.mkv")

    # 03 拖文件夹：后缀是 .mkv 但不是文件，落地必须拒
    enter_ok, drop_ok = deliver(tr, fake_dir)
    check("03 拖文件夹落地被拒", not drop_ok)

    # 运行中拒收
    jp._running = True
    enter_ok, drop_ok = deliver(jp, work / "other.mkv")
    check("运行中拒收拖拽", not enter_ok and not drop_ok)
    jp._running = False

    # 多文件一次拖入（常见误操作：把两集一起拖进来）
    from PySide6.QtCore import QUrl

    ep1 = work / "ep01.mkv"
    ep2 = work / "ep02.mkv"
    ep1.write_bytes(b"\x00" * 16)
    ep2.write_bytes(b"\x00" * 16)

    multi = FakeDropEvent([
        QUrl.fromLocalFile(str(ep1)),
        QUrl.fromLocalFile(str(ep2)),
    ])
    jp.dragEnterEvent(multi)
    jp.dropEvent(multi)
    check("多文件拖入：取第一个且不崩", multi.accepted is True)
    equal("多文件取第一个", jp.source_name.text(), "ep01.mkv")

    # 清理：用 rmtree，别让新增的测试文件把 rmdir 卡住
    import shutil

    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(run(main))
