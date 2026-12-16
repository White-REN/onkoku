"""断点续传提示：检测上次进度、弹窗三选、从头重来清缓存。

不跑真实流水线：在临时目录里伪造 transcribe/whisper 的 job.json + window 缓存
和 translate 的 zh.srt，验证 inspect / discard / 弹窗与主窗口接线。
"""

from _harness import bootstrap, check, equal, run


def main() -> None:
    import json
    import shutil
    import tempfile
    from pathlib import Path

    import paths
    from qtui import resume
    from qtui.resume import ResumeDialog, discard_resume, inspect_file, inspect_files

    app, win = bootstrap()

    real_root = paths.TEMP_ROOT
    work = Path(tempfile.mkdtemp(prefix="onkoku_resume_"))
    paths.TEMP_ROOT = work / "temp"

    try:
        videos = work / "videos"
        videos.mkdir(parents=True)
        v1 = videos / "电影 Ep01.mkv"
        v2 = videos / "电影 Ep02.mkv"
        v1.write_bytes(b"\x00" * 16)
        v2.write_bytes(b"\x00" * 16)

        transcribe = paths.TEMP_ROOT / "transcribe"
        whisper = transcribe / "whisper"
        translate = paths.TEMP_ROOT / "translate"
        whisper.mkdir(parents=True)
        translate.mkdir(parents=True)

        # ---- 1) 识别中：job.json 签名对得上 + 2/3 个窗口有效 ----
        windows = [[0, 30], [30, 60], [60, 90]]
        (whisper / "job.json").write_text(
            json.dumps({"input": str(v1.resolve()), "model": ["m.bin", 1], "windows": windows}),
            encoding="utf-8",
        )
        (whisper / "window_000.json").write_text('{"transcription": []}', encoding="utf-8")
        (whisper / "window_001.json").write_text('{"transcription": []}', encoding="utf-8")
        (whisper / "window_002.json").write_text("broken", encoding="utf-8")

        info = inspect_file(str(v1))
        check("识别缓存被检测到", info is not None and info.stage == "识别",
              f"{info}")
        equal("已识别窗口数", info.done, 2)
        equal("总窗口数", info.total, 3)
        check("提示文字带 2 / 3", "2 / 3" in info.text, info.text)
        equal("文件名保留", info.name, "电影 Ep01.mkv")

        # 别的视频不能命中同一份签名
        check("别的视频不误报", inspect_file(str(v2)) is None)
        equal("批量时只列出有进度的", len(inspect_files([str(v1), str(v2)])), 1)

        # ---- 2) 弹窗三个按钮各自的 choice ----
        d1 = ResumeDialog([info])
        d1.restart_btn.click()
        equal("弹窗：从头重来", d1.choice, "restart")

        d2 = ResumeDialog([info])
        d2.resume_btn.click()
        equal("弹窗：继续上次", d2.choice, "resume")

        d3 = ResumeDialog([info])
        d3.cancel_btn.click()
        equal("弹窗：取消", d3.choice, "cancel")

        # ---- 3) 主窗口接线：替换掉模态弹窗，只验证分支 ----
        original_dialog = resume.ResumeDialog

        def fake_dialog(choice):
            class _Fake:
                def __init__(self, infos, parent=None):
                    self.infos = infos
                    self.choice = choice

                def exec(self):
                    return 0

            return _Fake

        try:
            resume.ResumeDialog = fake_dialog("cancel")
            equal("取消 → 不启动", win._apply_resume_choice([str(v1)]), None)

            resume.ResumeDialog = fake_dialog("resume")
            equal("继续 → 原样返回", win._apply_resume_choice([str(v1)]), [str(v1)])
            check("继续不改缓存", (whisper / "window_000.json").exists())

            resume.ResumeDialog = fake_dialog("restart")
            equal("重来 → 返回列表", win._apply_resume_choice([str(v1)]), [str(v1)])
            check("重来会清 window 缓存", not (whisper / "window_000.json").exists())
            check("重来会清 job.json", not (whisper / "job.json").exists())
        finally:
            resume.ResumeDialog = original_dialog

        # ---- 4) 翻译中：zh.srt 逐条追加，ja.srt 给总数 ----
        (transcribe / f"{v1.stem}.ja.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\nあ\n\n"
            "2\n00:00:03,000 --> 00:00:04,000\nい\n\n"
            "3\n00:00:05,000 --> 00:00:06,000\nう\n\n"
            "4\n00:00:07,000 --> 00:00:08,000\nえ\n\n"
            "5\n00:00:09,000 --> 00:00:10,000\nお\n\n",
            encoding="utf-8",
        )
        (translate / f"{v1.stem}.zh.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\n啊\n\n"
            "2\n00:00:03,000 --> 00:00:04,000\n咦\n\n",
            encoding="utf-8",
        )
        # 另一部片的缓存不能被动到
        (translate / "别的片.zh.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n哦\n\n", encoding="utf-8")

        info2 = inspect_file(str(v1))
        check("翻译缓存优先于识别", info2 is not None and info2.stage == "翻译", f"{info2}")
        equal("已翻译条数", info2.done, 2)
        equal("总条数", info2.total, 5)
        equal("翻译提示文字", info2.text, "翻译 2 / 5 条")

        discard_resume(str(v1))
        check("重来清掉 zh.srt", not (translate / f"{v1.stem}.zh.srt").exists())
        check("重来清掉 ja.srt", not (transcribe / f"{v1.stem}.ja.srt").exists())
        check("不碰别的片的缓存", (translate / "别的片.zh.srt").exists())
        check("清完后不再提示", inspect_file(str(v1)) is None)
    finally:
        paths.TEMP_ROOT = real_root
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(run(main))
