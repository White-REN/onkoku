"""批量队列与完成通知。

队列状态（纯模型）+ 工作台队列卡片 + 拖入多部 + 通知汇总。

不真起子进程：队列的推进由 window 驱动，这里直接操作模型和界面方法，
只验证「状态对不对、卡片画得对不对、通知内容对不对」。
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
    def __init__(self, urls):
        self._mime = FakeMime(urls)
        self.accepted: bool | None = None

    def mimeData(self):
        return self._mime

    def acceptProposedAction(self) -> None:
        self.accepted = True

    def ignore(self) -> None:
        self.accepted = False


def main() -> None:
    import tempfile
    from pathlib import Path

    from PySide6.QtCore import QUrl

    from qtui.queue import BatchQueue, CANCELLED, DONE, FAILED, PENDING, RUNNING

    # ---- 1) 纯模型 ----
    q = BatchQueue()
    q.reset([r"C:\v\a.mkv", r"C:\v\b.mkv", r"C:\v\c.mkv"])

    equal("重置后总数", q.total, 3)
    check("多部时 multi", q.multi)
    equal("初始都 pending", q.count(PENDING), 3)
    check("初始没有 running", not q.running)
    check("has_pending", q.has_pending())

    first = q.start_next()
    equal("先跑第一部", first.name, "a.mkv")
    equal("第一部 running", q.items[0].state, RUNNING)
    check("running 标记", q.running)
    check("running 时再 start_next 返回 None", q.start_next() is None)

    q.update_progress(42.0, "翻译 10 / 20")
    equal("进度写进当前项", q.items[0].percent, 42.0)
    equal("说明写进当前项", q.items[0].detail, "翻译 10 / 20")

    q.mark_running(True)
    equal("成功后 done", q.items[0].state, DONE)
    check("done 后不在 running", not q.running)
    equal("完成数", q.ok_count, 1)

    second = q.start_next()
    equal("接着第二部", second.name, "b.mkv")
    q.mark_running(False, "whisper 崩了")
    equal("失败后 failed", q.items[1].state, FAILED)
    equal("失败原因保留", q.items[1].reason, "whisper 崩了")
    equal("失败计数", q.failed_count, 1)

    third = q.start_next()
    equal("第三部", third.name, "c.mkv")
    q.mark_running(False, cancelled=True)
    equal("取消标 cancelled", q.items[2].state, CANCELLED)
    equal("取消原因", q.items[2].reason, "已取消")
    check("没有待处理", not q.has_pending())

    # 取消整批：pending 的都要变 cancelled
    q.reset([r"C:\v\x.mkv", r"C:\v\y.mkv", r"C:\v\z.mkv"])
    q.start_next()
    q.cancel_remaining()
    equal("取消整批：x 仍在跑", q.items[0].state, RUNNING)
    equal("取消整批：y 已取消", q.items[1].state, CANCELLED)
    equal("取消整批：z 已取消", q.items[2].state, CANCELLED)

    # ---- 2) 界面：队列卡片 ----
    app, win = bootstrap()
    home = win.pages["home"]

    check("初始队列卡片隐藏", home.queue_card.isHidden())
    check("初始状态卡可见", not home._status_wrap.isHidden())

    win.queue.reset([r"C:\fake\ep01.mkv", r"C:\fake\ep02.mkv", r"C:\fake\ep03.mkv"])
    check("三部时卡片出现", not home.queue_card.isHidden())
    check("三部时状态卡被顶掉", home._status_wrap.isHidden())
    equal("三行", len(home.queue_card._rows), 3)
    equal("第一行初始状态", home.queue_card._rows[0]._status.text(), "等待")

    win.queue.start_next()
    win.queue.update_progress(45.2, "翻译 100 / 300")
    first_status = home.queue_card._rows[0]._status.text()
    check("运行行显示百分比", "45%" in first_status, first_status)
    check("运行行显示阶段", "翻译" in first_status, first_status)

    win.queue.mark_running(True)
    equal("完成行", home.queue_card._rows[0]._status.text(), "完成")
    win.queue.start_next()
    win.queue.mark_running(False, "whisper 崩了")
    failed_status = home.queue_card._rows[1]._status.text()
    check("失败行有原因", "失败" in failed_status and "崩了" in failed_status, failed_status)

    win.queue.cancel_remaining()
    equal("剩余行已取消", home.queue_card._rows[2]._status.text(), "已取消")
    check("全结束后出现清空按钮", home.queue_card._clear_btn.isVisibleTo(home.queue_card))

    # 清空 → 卡片隐藏
    win.queue.clear()
    check("清空后卡片隐藏", home.queue_card.isHidden())
    check("清空后状态卡回来", not home._status_wrap.isHidden())

    # 单部不显示卡片（保持原来的界面）
    win.queue.reset([r"C:\fake\only.mkv"])
    check("单部不显示队列卡片", home.queue_card.isHidden())
    check("单部保留状态卡", not home._status_wrap.isHidden())
    win.queue.clear()

    # ---- 2b) 02 / 03 页的 OUTPUT 看板 ----
    jp = win.pages["japanese"]
    tr = win.pages["translate"]
    board = jp.queue_board

    check("空队列时看板隐藏、日志可见", board.isHidden() and not jp.log_panel.isHidden())

    win.queue.reset([r"C://fake//q1.mkv", r"C://fake//q2.mkv", r"C://fake//q3.mkv"])
    check("批量时 02 看板出现、日志隐藏",
          not board.isHidden() and jp.log_panel.isHidden())
    check("批量时 03 看板出现、日志隐藏",
          not tr.queue_board.isHidden() and tr.log_panel.isHidden())
    check("03 看板与 02 同步渲染", len(tr.queue_board.waiting_column._rows) == 3)

    equal("等待列三行", len(board.waiting_column._rows), 3)
    equal("已完成列零行", len(board.finished_column._rows), 0)
    check("已完成列空时不显示提示文字", board.finished_column._empty.isHidden())
    equal("等待列第一行状态", board.waiting_column._rows[0]._state.text(), "等待")

    win.queue.start_next()
    win.queue.update_progress(26.0, "语音识别 40 / 100")
    first = board.waiting_column._rows[0]
    equal("02 看板运行行只走识别段（26 → 50%）", first._state.text(), "50%")
    check("运行行有进度条", not first._bar.isHidden())
    check("运行行有阶段说明", not first._sub.isHidden() and "语音识别" in first._sub.text(),
          first._sub.text())

    # 03 页：识别阶段运行项只显示「等待」，不显示「语音识别」
    tr_wait = tr.queue_board.waiting_column._rows[0]
    equal("03 看板识别阶段显示等待", tr_wait._state.text(), "等待")
    tr_names = [r._name.fullText() for r in tr.queue_board.waiting_column._rows]
    check("03 看板三行都在等待列", len(tr_names) == 3, tr_names)

    # 翻译段：02 看板把这部算作字幕已完成；03 看板开始走翻译百分比
    win.queue.update_progress(70.0, "翻译 120 / 300")
    equal("02 看板翻译阶段字幕算完成", board.finished_column._rows[-1]._state.text(), "完成")
    equal("02 看板等待列只剩没开始的", len(board.waiting_column._rows), 2)
    tr_run = tr.queue_board.waiting_column._rows[0]
    equal("03 看板翻译段百分比（70 → 44%）", tr_run._state.text(), "44%")
    check("03 看板出现翻译说明", not tr_run._sub.isHidden() and "翻译" in tr_run._sub.text(),
          tr_run._sub.text())

    win.queue.update_progress(30.0, "语音识别 60 / 100")
    win.queue.update_progress(70.0, "翻译 120 / 300")

    win.queue.mark_running(True)
    equal("完成后已完成列一行", len(board.finished_column._rows), 1)
    done_row = board.finished_column._rows[0]
    equal("完成行文案", done_row._state.text(), "完成")
    equal("完成行是绿圆点", done_row._glyph.text(), "●")
    check("绿圆点用强调色", "d9ff64" in done_row._glyph.styleSheet().lower(),
          done_row._glyph.styleSheet())
    check("完成行用强调色", "d9ff64" in done_row._state.styleSheet().lower(),
          done_row._state.styleSheet())
    equal("等待列剩两行", len(board.waiting_column._rows), 2)

    win.queue.start_next()
    win.queue.mark_running(False, "HTTP 401 invalid api key")
    fail_row = board.finished_column._rows[-1]
    equal("失败行文案", fail_row._state.text(), "失败")
    check("失败行整行红字",
          all("ff6b6b" in lbl.styleSheet().lower()
              for lbl in (fail_row._glyph, fail_row._state, fail_row._sub))
          and fail_row._name.color().lower() == "#ff6b6b",
          f"name={fail_row._name.color()} state={fail_row._state.styleSheet()}")
    check("失败行带原因", "401" in fail_row._sub.text(), fail_row._sub.text())

    win.queue.cancel_remaining()
    equal("取消行进已完成列", len(board.finished_column._rows), 3)
    equal("取消行文案", board.finished_column._rows[-1]._state.text(), "已取消")
    equal("看板汇总", board._summary.text(), "已处理 3 / 3")

    win.queue.clear()
    check("清空后看板让位给日志", board.isHidden() and not jp.log_panel.isHidden())

    win.queue.reset([r"C://fake//solo.mkv"])
    check("单部时仍是日志面板", not jp.log_panel.isHidden() and board.isHidden())
    win.queue.clear()

    # ---- 2c) 长列表：滚动锚点 + 反复更新不崩 ----
    from qtui.queue_board import QueueBoard

    b2 = QueueBoard()
    b2.resize(700, 320)
    b2.show()

    q2 = BatchQueue()
    long_name = "“投資の神様”バフェット氏 死去 96歳 国内外から追悼 非常に長いファイル名のテスト.mp4"
    q2.reset([f"C:/v/{long_name}"] + [f"C:/v/ep{i:02d}.mp4" for i in range(2, 12)])
    q2.start_next()
    q2.update_progress(50, "翻译 1 / 2")
    b2.update_queue(q2)
    app.processEvents()
    app.processEvents()   # 第一次跑布局，第二次滚动条范围才落定

    bar2 = b2.waiting_column._scroll.verticalScrollBar()
    check("等待列出现滚动条", bar2.maximum() > 0, f"max={bar2.maximum()}")
    equal("等待列滚动条贴顶（运行项可见）", bar2.value(), 0)

    # 反复更新 + 改宽度：曾因 QLabel 在 resizeEvent 里 setText 递归到 1.9MB 栈溢出闪退
    for i in range(120):
        q2.update_progress(i % 100, "翻译 %d / 100" % i)
        if i % 20 == 0:
            b2.resize(500 + (i % 2) * 220, 240 + (i % 3) * 40)
            app.processEvents()

    q2.mark_running(True)
    b2.update_queue(q2)
    app.processEvents()
    check("长列表反复更新不崩", True)
    b2.close()
    b2.deleteLater()

    # ---- 2d) 批量总进度 vs 02 / 03 各管各的阶段进度 ----
    win.queue.reset([r"C://fake//p1.mkv", r"C://fake//p2.mkv"])
    win.queue.start_next()
    win.queue.mark_running(True)      # 第 1 部完成
    win.queue.start_next()            # 第 2 部在跑

    win.pages["home"].oneshot.progress.emit(26.0, "语音识别 40 / 100")

    # 整批 =（已完成 1 部 + 当前部 26%）/ 2 = 63%
    equal("批量横幅总进度", home.progress_text.text(), "63%")
    check("批量横幅文字带部序号",
          home.progress_status.text() == "第 2 / 2 部 · 语音识别 40 / 100",
          home.progress_status.text())
    equal("02 页只走识别段（26% → 50%）", jp.progress_value.text(), "50%")
    equal("03 页识别阶段仍是 0", tr.progress_value.text(), "0%")
    check("02 页进度文字带部序号",
          jp.progress_text.text().startswith("第 2/2 部 · "), jp.progress_text.text())

    win.pages["home"].oneshot.progress.emit(70.0, "翻译 120 / 300")
    # 整批 =（1 + 70%）/ 2 = 85%
    equal("批量横幅总进度（翻译段）", home.progress_text.text(), "85%")
    equal("02 页识别段已满", jp.progress_value.text(), "100%")
    equal("03 页只走翻译段（70 → 44%）", tr.progress_value.text(), "44%")
    check("03 页进度文字带部序号",
          tr.progress_text.text().startswith("第 2/2 部 · "), tr.progress_text.text())

    # 单部：横幅就是这一部自己的进度，不带部序号
    win.queue.clear()
    win.queue.reset([r"C://fake//solo.mkv"])
    win.queue.start_next()
    win.pages["home"].oneshot.progress.emit(26.0, "语音识别 40 / 100")
    equal("单部横幅进度", home.progress_text.text(), "26%")
    equal("单部横幅文字不加前缀", home.progress_status.text(), "语音识别 40 / 100")
    win.queue.clear()

    # ---- 2e) 取消 / 失败后：02 页已做完字幕的仍算完成 ----
    win.queue.reset([r"C://fake//c1.mkv", r"C://fake//c2.mkv", r"C://fake//c3.mkv"])
    win.queue.start_next()
    win.queue.update_progress(70.0, "翻译 100 / 300")      # 字幕已完成，正在翻译
    win.queue.mark_running(False, cancelled=True)          # 翻译中途取消
    win.queue.start_next()
    win.queue.update_progress(10.0, "语音识别 5 / 100")    # 识别中途取消
    win.queue.mark_running(False, cancelled=True)

    jp_rows = [(r._glyph.text(), r._state.text()) for r in board.finished_column._rows]
    tr_rows = [(r._glyph.text(), r._state.text()) for r in tr.queue_board.finished_column._rows]
    check("02 页：翻译段取消的那部仍是完成",
          jp_rows[0] == ("●", "完成"), jp_rows)
    check("02 页：识别段取消的那部是已取消",
          jp_rows[1] == ("—", "已取消"), jp_rows)
    check("03 页：翻译中途取消的是已取消",
          tr_rows[0] == ("—", "已取消"), tr_rows)

    # 失败同理：字幕做完后在翻译段失败，02 页仍显示完成
    win.queue.reset([r"C://fake//f1.mkv", r"C://fake//f2.mkv"])
    win.queue.start_next()
    win.queue.update_progress(70.0, "翻译 100 / 300")
    win.queue.mark_running(False, "HTTP 401")
    jp_fail = [(r._glyph.text(), r._state.text()) for r in board.finished_column._rows]
    tr_fail = [(r._glyph.text(), r._state.text()) for r in tr.queue_board.finished_column._rows]
    check("02 页：翻译段失败的字幕仍算完成", jp_fail[0] == ("●", "完成"), jp_fail)
    check("03 页：翻译段失败显示失败", tr_fail[0] == ("✕", "失败"), tr_fail)
    win.queue.clear()

    # 进度条：线性缓动
    from PySide6.QtCore import QEasingCurve
    from qtui.widgets import Bar

    bar = Bar()
    check("进度条线性缓动", bar._anim.easingCurve().type() == QEasingCurve.Type.Linear,
          str(bar._anim.easingCurve().type()))
    equal("进度条过渡时长", bar._anim.duration(), 600)

    # ---- 3) 横幅按钮的批量文案 ----
    home.set_running(True, batch=True)
    equal("批量运行文案", home.start_btn.text(), "取消队列")
    home.set_running(True, batch=False)
    equal("单部运行文案", home.start_btn.text(), "取消出片")
    home.set_running(False)
    equal("结束后文案", home.start_btn.text(), "选择视频并开始")

    # ---- 4) 拖入多部 ----
    work = Path(tempfile.mkdtemp(prefix="onkoku_queue_drop_"))
    v1 = work / "a.mkv"
    v2 = work / "b.mp4"
    note = work / "note.txt"
    for f in (v1, v2, note):
        f.write_bytes(b"\x00" * 8)

    captured = []
    original = win._start_batch
    win._start_batch = lambda files: captured.append(list(files))

    try:
        enter = FakeDropEvent([QUrl.fromLocalFile(str(v1)), QUrl.fromLocalFile(str(v2))])
        home.dragEnterEvent(enter)
        drop = FakeDropEvent([QUrl.fromLocalFile(str(v1)), QUrl.fromLocalFile(str(v2))])
        home.dropEvent(drop)
        check("多部拖入被接受", bool(enter.accepted) and bool(drop.accepted))
        equal("拖入两部都进队列", captured[-1] if captured else None, [str(v1), str(v2)])

        # 混着 txt：只取视频
        before = len(captured)
        mix = FakeDropEvent([QUrl.fromLocalFile(str(note))])
        home.dragEnterEvent(mix)
        check("只有 txt 时拒收", not mix.accepted)

        before = len(captured)
        mix2 = FakeDropEvent([QUrl.fromLocalFile(str(v1)), QUrl.fromLocalFile(str(note))])
        home.dragEnterEvent(mix2)
        home.dropEvent(mix2)
        equal("混入 txt 只取视频", captured[-1] if len(captured) > before else None, [str(v1)])

        # 运行中拒收
        before = len(captured)
        home.set_running(True)
        busy = FakeDropEvent([QUrl.fromLocalFile(str(v1))])
        home.dragEnterEvent(busy)
        home.dropEvent(busy)
        check("运行中拖入被拒", not busy.accepted)
        equal("运行中不触发新批次", len(captured), before)
        home.set_running(False)
    finally:
        win._start_batch = original

    # ---- 5) 通知内容 ----
    sent = []
    original_notify = win.notifier.notify
    win.notifier.notify = lambda title, body, ok=True: sent.append((title, body, ok))

    try:
        # 单部成功
        win.queue.reset([r"C:\fake\ep01.mkv"])
        win.queue.start_next()
        win.queue.mark_running(True)
        win._notify_batch_done()
        check("单部成功有通知", sent and sent[-1][2] is True and "完成" in sent[-1][0],
              sent[-1] if sent else None)

        # 单部失败：标题带失败、正文是原因
        win.queue.reset([r"C:\fake\ep02.mkv"])
        win.queue.start_next()
        win.queue.mark_running(False, "API 密钥无效")
        win._notify_batch_done()
        check("单部失败通知", "失败" in sent[-1][0] and "API" in sent[-1][1], sent[-1])

        # 多部有失败：汇总里点名
        win.queue.reset([r"C:\fake\a.mkv", r"C:\fake\b.mkv"])
        win.queue.start_next()
        win.queue.mark_running(True)
        win.queue.start_next()
        win.queue.mark_running(False, "boom")
        win._notify_batch_done()
        title, body, ok = sent[-1]
        check("多部汇总标题", "1 部失败" in title, title)
        check("多部汇总正文点名", "成功 1 部" in body and "b.mkv" in body, body)
        check("多部有失败时 ok=False", ok is False)
        # 接线：真实的 finished 信号能否把队列推进并收尾
        win.queue.reset([r"C://fake//wired.mkv"])
        win.queue.start_next()
        win._begin_oneshot_pages(r"C://fake//wired.mkv")
        win.pages["home"].oneshot.finished.emit(True, "")
        equal("收到信号后队列项 done", win.queue.items[0].state, DONE)
        equal("横幅恢复", win.pages["home"].start_btn.text(), "选择视频并开始")
        check("收尾时发了通知", sent and sent[-1][0] == "出片完成", sent[-1] if sent else None)
    finally:
        win.notifier.notify = original_notify
        win.queue.clear()


if __name__ == "__main__":
    raise SystemExit(run(main))
