"""04 字幕校对页：读取成品 MKV、改文字、重新封装、同步外挂 srt。

用 ffmpeg 现场生成 4 秒小黑片，再封上人工写的日文/中文（日文 3 条碎片、
中文 2 条整句）当夹具，不依赖任何测试样片。
"""

from _harness import bootstrap, check, equal, run

JA_SRT = """1
00:00:00,000 --> 00:00:01,200
金魚!?聞いてんのか!?

2
00:00:01,200 --> 00:00:02,000
早く行くぞ!

3
00:00:02,500 --> 00:00:03,800
待ってくれ
"""

ZH_SRT = """1
00:00:00,000 --> 00:00:02,000
金鱼！？你听见了吗！？快走！

2
00:00:02,500 --> 00:00:03,800
等等我
"""


def _make_fixture(work):
    """生成 4 秒小视频，并封出双语成品与仅日文成品。"""
    import subprocess

    import bilingual
    import mux
    import paths

    src = work / "src.mkv"
    result = subprocess.run(
        [
            str(paths.FFMPEG_EXE), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=black:s=160x90:d=4:r=10",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
            "-t", "4", "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "32k",
            "-f", "matroska", str(src),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=paths.quiet_flags(), timeout=60,
    )

    if result.returncode != 0:
        raise RuntimeError("生成夹具视频失败：" + (result.stderr or "")[-200:])

    ja = work / "ja_src.srt"
    zh = work / "zh_src.srt"
    ja.write_text(JA_SRT, encoding="utf-8")
    zh.write_text(ZH_SRT, encoding="utf-8")

    merged = work / "merged_src.srt"
    bilingual.build(ja, zh, merged)

    out = work / "测试片.ja.zh.mkv"
    mux.mux_bilingual(src, ja, zh, out, merged)

    ja_only = work / "日语片.ja.mkv"
    mux.mux_to_mkv(src, ja, ja_only)

    return out, ja_only


def _pump(app, predicate, timeout_ms: int = 30000) -> bool:
    from PySide6.QtCore import QElapsedTimer, QEventLoop

    timer = QElapsedTimer()
    timer.start()

    while not predicate() and timer.elapsed() < timeout_ms:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)

    return predicate()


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
        self.accepted = None

    def mimeData(self):
        return self._mime

    def acceptProposedAction(self) -> None:
        self.accepted = True

    def ignore(self) -> None:
        self.accepted = False


def _deliver(page, path):
    from PySide6.QtCore import QUrl

    urls = [QUrl.fromLocalFile(str(path))]

    enter = FakeDropEvent(urls)
    page.dragEnterEvent(enter)

    drop = FakeDropEvent(urls)
    page.dropEvent(drop)

    return bool(enter.accepted), bool(drop.accepted)


def main() -> None:
    import shutil
    import tempfile
    from pathlib import Path

    from _harness import setup_env

    setup_env()

    from qtui import subedit

    app, win = bootstrap()

    work = Path(tempfile.mkdtemp(prefix="onkoku_editor_"))

    try:
        out, ja_only = _make_fixture(work)

        # ---- 1) 读取双语成品 ----
        doc = subedit.load_doc(out)
        equal("双语成品识别", doc.kind, "bilingual")
        equal("双语句数", len(doc.entries), 2)
        equal("第一条日文聚合两段碎片", doc.entries[0].ja,
              "金魚!?聞いてんのか!?早く行くぞ!")
        equal("第一条译文", doc.entries[0].text, "金鱼！？你听见了吗！？快走！")
        equal("第二条日文", doc.entries[1].ja, "待ってくれ")
        check("初始无修改", doc.modified_count == 0)
        check("时间轴保留",
              abs(doc.entries[0].start) < 1e-6 and abs(doc.entries[0].end - 2.0) < 1e-6)

        no_sub = work / "无字幕.mkv"
        shutil.copy2(work / "src.mkv", no_sub)

        try:
            subedit.load_doc(no_sub)
            check("没有字幕轨要报错", False)
        except RuntimeError as exc:
            check("没有字幕轨要报错", "没有字幕轨" in str(exc), str(exc))

        # ---- 2) 改字 + 保存（双语） ----
        ext_zh = work / "测试片.zh.srt"
        ext_bi = work / "测试片.ja.zh.srt"
        ext_ja = work / "测试片.ja.srt"
        ext_zh.write_text("OLD", encoding="utf-8")
        ext_bi.write_text("OLD", encoding="utf-8")
        ext_ja.write_text("KEEP", encoding="utf-8")

        doc.entries[1].text = "   "
        blocked = False

        try:
            subedit.save_edits(doc)
        except ValueError as exc:
            blocked = "为空" in str(exc)

        check("空文本拦截", blocked)
        doc.entries[1].text = doc.entries[1].original

        doc.entries[0].text = "金鱼！？听到了吗！？快走！"
        equal("修改计数", doc.modified_count, 1)

        info = subedit.save_edits(doc)
        equal("同步两个外挂（zh + 双语）", sorted(info["synced"]),
              ["测试片.ja.zh.srt", "测试片.zh.srt"])
        equal("没有同步失败", info["sync_failed"], [])
        equal("纯日文外挂不动", ext_ja.read_text(encoding="utf-8"), "KEEP")

        doc2 = subedit.load_doc(out)
        equal("重读条数不变", len(doc2.entries), 2)
        equal("重读看到新译文", doc2.entries[0].text, "金鱼！？听到了吗！？快走！")
        equal("日文轨不变", doc2.entries[0].ja, "金魚!?聞いてんのか!?早く行くぞ!")
        check("时间轴不变",
              abs(doc2.entries[0].start - 0.0) < 1e-6
              and abs(doc2.entries[0].end - 2.0) < 1e-6)
        equal("字幕轨还是 3 条", [lang for _, lang in subedit.probe_subtitles(out)],
              ["jpn", "chi", "chi"])

        zh_ext = ext_zh.read_text(encoding="utf-8")
        check("外挂纯中文含新译文", "听到了吗" in zh_ext and "听见了吗" not in zh_ext)
        bi_ext = ext_bi.read_text(encoding="utf-8")
        check("外挂双语含新译文和日文",
              "听到了吗" in bi_ext and "金魚!?聞いてんのか!?" in bi_ext)

        doc2.mark_saved()
        equal("mark_saved 清 dirty", doc2.modified_count, 0)

        # ---- 3) 文件被占用 ----
        doc3 = subedit.load_doc(out)
        doc3.entries[0].text = "占用测试"

        real_replace = subedit._replace_file

        def locked_replace(_source, _target):
            raise PermissionError(13, "locked")

        subedit._replace_file = locked_replace

        try:
            try:
                subedit.save_edits(doc3)
                locked_ok = False
            except RuntimeError as exc:
                locked_ok = "占用" in str(exc)
            check("被占用时给出可读提示", locked_ok)
        finally:
            subedit._replace_file = real_replace

        check("失败后清理了 .tmp", not (work / "测试片.ja.zh.mkv.tmp").exists())
        doc3.entries[0].text = doc3.entries[0].original

        # ---- 4) 仅日文字幕（02 页产物） ----
        ext_ja_only = work / "日语片.ja.srt"
        ext_ja_only.write_text("OLD", encoding="utf-8")

        jdoc = subedit.load_doc(ja_only)
        equal("仅日文成品识别", jdoc.kind, "ja_only")
        equal("仅日文条数", len(jdoc.entries), 3)
        equal("首条日文", jdoc.entries[0].text, "金魚!?聞いてんのか!?")

        jdoc.entries[0].text = "金魚!? 聞いてるか!?"
        jinfo = subedit.save_edits(jdoc)
        equal("同步日文外挂", jinfo["synced"], ["日语片.ja.srt"])
        equal("仅日文重读", subedit.load_doc(ja_only).entries[0].text,
              "金魚!? 聞いてるか!?")
        equal("仅日文轨数不变", len(subedit.probe_subtitles(ja_only)), 1)

        # ---- 5) 界面 ----
        page = win.pages.get("editor")
        check("编辑页已注册", page is not None)
        win.goto("editor")
        equal("切到编辑页", win.current_page, "editor")

        equal("初始空状态提示", page.hint_label.text(),
              "还没有打开文件。选一个成品 MKV 开始校对。")
        check("初始列表隐藏", page.list_view.isHidden())
        check("初始保存禁用", not page.save_btn.isEnabled())
        check("初始编辑框禁用", not page.edit_input.isEnabled())
        equal("初始来源文案", page.source_name.fullText(), "未选择成品 MKV")

        check("读坏文件返回 False", page.load_file(str(no_sub)) is False)
        check("读失败提示", page.status_label.fullText().startswith("读取失败："),
              page.status_label.fullText())

        ui_mkv = work / "界面片.ja.zh.mkv"
        shutil.copy2(out, ui_mkv)
        ui_zh = work / "界面片.zh.srt"
        ui_bi = work / "界面片.ja.zh.srt"
        ui_zh.write_text("OLD", encoding="utf-8")
        ui_bi.write_text("OLD", encoding="utf-8")

        check("界面读取成功", page.load_file(str(ui_mkv)))
        equal("行数", page.model.rowCount(), 2)
        equal("来源文件名", page.source_name.fullText(), "界面片.ja.zh.mkv")
        check("副标题带句数和可改说明",
              "2 条" in page.source_sub.text() and "可改中文译文" in page.source_sub.text(),
              page.source_sub.text())
        equal("小标题计数", page.heading._note, "共 2 条")
        check("列表显示、提示隐藏",
              not page.list_view.isHidden() and page.hint_label.isHidden())
        check("第一行自动选中", page.list_view.currentIndex().row() == 0)
        equal("编辑区载入第一条", page.edit_input.toPlainText(), "金鱼！？听到了吗！？快走！")
        check("编辑区位置行",
              "第 1 条" in page.edit_pos.text() and "00:00:00,000" in page.edit_pos.text(),
              page.edit_pos.text())
        equal("日文参考行", page.edit_ref.fullText(), "金魚!?聞いてんのか!?早く行くぞ!")
        check("参考行可见", not page.ref_row.isHidden())
        check("未改时保存禁用", not page.save_btn.isEnabled())

        page.edit_input.setPlainText("金鱼！？听得到吗！？快走！")
        app.processEvents()
        equal("界面 dirty 计数", page.doc.modified_count, 1)
        check("保存按钮点亮", page.save_btn.isEnabled())
        check("还原本条可用", page.revert_one_btn.isEnabled())
        check("标题栏显示已修改", "已修改 1" in page.heading._note, page.heading._note)
        check("条目标记为已修改", page.model.entry_at(0).modified)

        page.revert_one_btn.click()
        app.processEvents()
        equal("还原本条恢复原文", page.edit_input.toPlainText(), "金鱼！？听到了吗！？快走！")
        equal("还原本条清 dirty", page.doc.modified_count, 0)
        check("还原后保存禁用", not page.save_btn.isEnabled())

        page.edit_input.setPlainText("金鱼！？听得到吗！？快走！")
        app.processEvents()
        page.search_edit.setText("等等")
        app.processEvents()
        equal("搜索命中一条", page.model.rowCount(), 1)
        check("搜索标题显示条数", "显示 1" in page.heading._note, page.heading._note)
        equal("搜索后选中的是匹配项",
              page.model.entry_at(page.list_view.currentIndex().row()).text, "等等我")
        page.search_edit.setText("")
        app.processEvents()
        equal("清空搜索恢复两行", page.model.rowCount(), 2)

        page.filter_seg.set_index(1, emit=True)
        app.processEvents()
        equal("只看已修改一行", page.model.rowCount(), 1)
        page.filter_seg.set_index(0, emit=True)
        app.processEvents()
        equal("切回全部两行", page.model.rowCount(), 2)

        # 空文本拦截
        page.list_view.setCurrentIndex(page.model.index(1))
        app.processEvents()
        page.edit_input.setPlainText("   ")
        app.processEvents()
        page.save_btn.click()
        app.processEvents()
        check("空文本不启动保存", not page._busy)
        check("空文本提示", "文本为空" in page.status_label.fullText(),
              page.status_label.fullText())
        equal("空文本指到第二条", page._current_entry.number, 2)
        page.revert_one_btn.click()
        app.processEvents()

        # 改一条后保存（线程）
        page.list_view.setCurrentIndex(page.model.index(0))
        app.processEvents()
        page.edit_input.setPlainText("金鱼！？听得到吗！？快走！")
        app.processEvents()
        page.save_btn.click()
        check("点保存后进入忙碌", page._busy)
        equal("保存中按钮文案", page.save_btn.text(), "正在重新封装…")
        check("保存中按钮禁用", not page.save_btn.isEnabled())
        check("保存线程结束", _pump(app, lambda: not page._busy), "超时")
        check("保存成功提示",
              "已保存" in page.status_label.fullText()
              and "重新封装完成" in page.status_label.fullText(),
              page.status_label.fullText())
        equal("成功提示用强调色", page.status_label.color(), "#d9ff64")
        check("提示里列出同步的外挂",
              "界面片.zh.srt" in page.status_label.fullText()
              and "界面片.ja.zh.srt" in page.status_label.fullText(),
              page.status_label.fullText())
        equal("保存后 dirty 清零", page.doc.modified_count, 0)
        check("保存后按钮回到禁用", not page.save_btn.isEnabled())
        equal("保存后标题计数", page.heading._note, "共 2 条")
        equal("重读 mkv 是新译文",
              subedit.load_doc(ui_mkv).entries[0].text, "金鱼！？听得到吗！？快走！")
        check("界面外挂已同步", "听得到吗" in ui_zh.read_text(encoding="utf-8"))
        check("界面双语外挂已同步", "听得到吗" in ui_bi.read_text(encoding="utf-8"))

        # 仅日文的界面表现
        ja_ui = work / "界面日文.ja.mkv"
        shutil.copy2(ja_only, ja_ui)
        check("界面读取仅日文", page.load_file(str(ja_ui)))
        equal("仅日文条数", page.model.rowCount(), 3)
        check("仅日文参考行隐藏", page.ref_row.isHidden())
        equal("仅日文编辑标题", page.edit_caption.text(), "日文")
        check("仅日文副标题", "可改日文字幕" in page.source_sub.text(),
              page.source_sub.text())
        equal("仅日文选第 1 条", page.edit_input.toPlainText(), "金魚!? 聞いてるか!?")
        page.edit_input.setPlainText("金魚!? 聞こえるか!?")
        app.processEvents()
        page.save_btn.click()
        check("仅日文保存完成", _pump(app, lambda: not page._busy), "超时")
        check("仅日文保存提示", "已保存" in page.status_label.fullText(),
              page.status_label.fullText())
        equal("仅日文重读", subedit.load_doc(ja_ui).entries[0].text,
              "金魚!? 聞こえるか!?")

        # 拖入：txt 拒收、mkv 接受
        txt = work / "note.txt"
        txt.write_text("x", encoding="utf-8")

        enter_ok, drop_ok = _deliver(page, txt)
        check("拖 txt 拒收", not enter_ok and not drop_ok)

        enter_ok, drop_ok = _deliver(page, ui_mkv)
        check("拖 mkv 接受", enter_ok and drop_ok)
        equal("拖入后载入", page.source_name.fullText(), "界面片.ja.zh.mkv")

    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(run(main))
