"""外挂字幕导出：三种格式、目标文件名、设置页四选一。

不跑真实流水线：直接喂临时源文件给 subs_export.export_external，
再验证设置页的分段器读写 config。
"""

from _harness import bootstrap, check, equal, run


def main() -> None:
    import shutil
    import tempfile
    from pathlib import Path

    import paths
    import subs_export

    app, win = bootstrap()

    work = Path(tempfile.mkdtemp(prefix="onkoku_export_"))
    try:
        src = work / "src"
        src.mkdir()
        ja = src / "a.ja.srt"
        zh = src / "a.zh.srt"
        merged = src / "a.bilingual.srt"
        ja.write_text("JA", encoding="utf-8")
        zh.write_text("ZH", encoding="utf-8")
        merged.write_text("MERGED", encoding="utf-8")

        out = work / "out"
        out.mkdir()

        # ---- 1) 三种格式 ----
        written = subs_export.export_external(out, "片名", "ja", ja=ja, zh=zh, merged=merged)
        equal("纯日文写出一个文件", [p.name for p in written], ["片名.ja.srt"])
        equal("纯日文内容", (out / "片名.ja.srt").read_text(encoding="utf-8"), "JA")

        written = subs_export.export_external(out, "片名", "zh", ja=ja, zh=zh, merged=merged)
        equal("纯中文文件名", [p.name for p in written], ["片名.zh.srt"])
        equal("纯中文内容", (out / "片名.zh.srt").read_text(encoding="utf-8"), "ZH")

        written = subs_export.export_external(out, "片名", "bilingual", ja=ja, zh=zh, merged=merged)
        equal("双语文件名", [p.name for p in written], ["片名.ja.zh.srt"])
        equal("双语内容是 merged", (out / "片名.ja.zh.srt").read_text(encoding="utf-8"), "MERGED")

        # ---- 2) 关闭 / 未知值 / 缺源文件 ----
        equal("关闭不写", subs_export.export_external(out, "x", "off", ja=ja, zh=zh), [])
        equal("非法值不写", subs_export.export_external(out, "x", "weird", ja=ja, zh=zh), [])
        check("关闭不产生文件", not (out / "x.ja.srt").exists())
        equal("缺中文时不写中文", subs_export.export_external(out, "y", "zh", ja=ja), [])
        equal("双语缺 merged 也没回调时不写",
              subs_export.export_external(out, "z", "bilingual", ja=ja, zh=zh), [])

        # ---- 3) 双语靠 make_merged 现合成（03 页路径） ----
        calls = []

        def make_merged():
            calls.append(1)
            p = src / "built.bilingual.srt"
            p.write_text("BUILT", encoding="utf-8")
            return p

        written = subs_export.export_external(
            out, "现合", "bilingual", ja=ja, zh=zh, make_merged=make_merged,
        )
        equal("回调被调用一次", len(calls), 1)
        equal("现合双语文件", [p.name for p in written], ["现合.ja.zh.srt"])
        equal("现合双语内容", (out / "现合.ja.zh.srt").read_text(encoding="utf-8"), "BUILT")

        # ---- 4) current_mode 读配置 ----
        cfg_file = work / "config.json"
        original_cfg = paths.CONFIG_FILE
        paths.CONFIG_FILE = cfg_file

        try:
            cfg_file.write_text('{"output": {"subtitle": "zh"}}', encoding="utf-8")
            equal("读到 zh", subs_export.current_mode(), "zh")

            cfg_file.write_text('{"output": {"subtitle": "nonsense"}}', encoding="utf-8")
            equal("非法值回默认双语", subs_export.current_mode(), "bilingual")

            cfg_file.write_text("{}", encoding="utf-8")
            equal("缺字段回默认双语", subs_export.current_mode(), "bilingual")

            cfg_file.unlink()
            equal("没配置文件也回默认", subs_export.current_mode(), "bilingual")
        finally:
            paths.CONFIG_FILE = original_cfg

        # ---- 5) 设置页 OUTPUT 分段器读写 config ----
        page = win.pages["settings"]
        card = getattr(page, "output", None)
        check("设置页有 OUTPUT 卡片", card is not None and hasattr(card, "segmented"))

        page_options = ("off", "bilingual", "zh", "ja")
        before = page_options[card.segmented.index()]
        from qtui import config

        equal("分段器与配置一致", before,
              config.read().get("output", {}).get("subtitle", "bilingual"))

        card.segmented.set_index(3, emit=True)    # 纯日文
        equal("选纯日文落盘", config.read()["output"]["subtitle"], "ja")

        card.segmented.set_index(0, emit=True)    # 关闭
        equal("选关闭落盘", config.read()["output"]["subtitle"], "off")

        card.segmented.set_index(1, emit=True)    # 恢复双语
        equal("恢复双语落盘", config.read()["output"]["subtitle"], "bilingual")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(run(main))
