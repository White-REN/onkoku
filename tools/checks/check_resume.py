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

        # ---- 5) sweep_stale_temp：7 天 TTL / 按最新文件 / 跳活锁 ----
        import os
        import time

        from paths import RESUME_KEEP_DAYS, sweep_stale_temp

        equal("保留期 7 天", RESUME_KEEP_DAYS, 7)

        sweep_root = work / "sweep_temp"
        sweep_root.mkdir(parents=True)
        paths.TEMP_ROOT = sweep_root

        now = time.time()
        old_t = now - 8 * 86400
        fresh_t = now - 1 * 86400

        def make_tree(name, files, age):
            folder = sweep_root / name
            for rel in files:
                f = folder / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("x", encoding="utf-8")
            for q in sorted(folder.rglob("*"), reverse=True) + [folder]:
                os.utime(q, (age, age))
            return folder

        old_dir = make_tree("old_translate", ["a.zh.srt", "whisper/window_000.json"], old_t)
        fresh_dir = make_tree("fresh_translate", ["b.zh.srt"], fresh_t)
        mixed_dir = make_tree("mixed_dir", ["a.srt", "whisper/recent.json"], old_t)
        # 让嵌套文件是新的（顶层目录还是老的）
        recent_file = mixed_dir / "whisper" / "recent.json"
        os.utime(recent_file, (now, now))
        os.utime(recent_file.parent, (now, now))

        # 活锁：当前进程占着 transcribe；带当前 pid 的冲突目录
        active_base = make_tree("transcribe", ["audio.wav"], old_t)
        (sweep_root / "transcribe.lock").write_text(str(os.getpid()), encoding="utf-8")
        active_pid_dir = make_tree(f"translate-{os.getpid()}", ["c.zh.srt"], old_t)

        # 死锁：pid 不存在 → 锁文件清掉
        dead_lock = sweep_root / "translate.lock"
        dead_lock.write_text("999999", encoding="utf-8")
        check("测试用 999999 不是活进程", not paths._pid_alive(999999))

        old_log = sweep_root / "llama-server.log"
        old_log.write_text("old", encoding="utf-8")
        os.utime(old_log, (old_t, old_t))
        fresh_log = sweep_root / "recent.log"
        fresh_log.write_text("new", encoding="utf-8")

        sweep_stale_temp()

        check("8 天没动的目录被清掉", not old_dir.exists())
        check("1 天内的目录保留", fresh_dir.exists())
        check("顶层老但里面有新文件 → 保留", mixed_dir.exists())
        check("活锁占着的目录保留", active_base.exists() and (sweep_root / "transcribe.lock").exists())
        check("活 pid 的冲突目录保留", active_pid_dir.exists())
        check("死锁文件被清掉", not dead_lock.exists())

        # 冲突退让目录：pid 已死，即使 1 分钟前写的也立即清
        dead_pid_dir = make_tree("translate-999999", ["d.zh.srt"], now)
        sweep_stale_temp()
        check("死 pid 冲突目录立即清", not dead_pid_dir.exists())
        check("1 天目录仍保留（重查）", fresh_dir.exists())
        check("过期散落文件被清掉", not old_log.exists())
        check("新的散落文件保留", fresh_log.exists())

        # days 参数可调：5 天的目录在 days=3 时会被清
        five_dir = make_tree("five_days", ["x.zh.srt"], now - 5 * 86400)
        sweep_stale_temp(days=3)
        check("days=3 时 5 天目录被清", not five_dir.exists())
        check("1 天目录仍保留", fresh_dir.exists())
    finally:
        paths.TEMP_ROOT = real_root
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(run(main))
