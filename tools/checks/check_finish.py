"""收尾：成功 / 失败 / 取消三条路径。

踩过的坑：
- 失败分支里写了 `translate.bar.value()`，Bar 没有 value() → AttributeError，
  整段收尾被跳过，03 页永远停在「进行中」
- 失败在翻译段时，02 页被写成「未执行（前一段失败）」却挂着 100%
- 失败原因是一整段 JSON，原样铺进进度行会撑坏布局
"""

from _harness import bootstrap, check, equal, run

LONG_REASON = (
    '[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] '
    '{"count":182,"threshold":50,"scope":"turn","targets":["C:\\\\tmp\\\\transcribe"]}'
)


def main() -> None:
    app, win = bootstrap()
    jp = win.pages["japanese"]
    tr = win.pages["translate"]

    # --- 成功 ---
    win._begin_oneshot_pages(r"C:\fake\ep01.mkv")
    win._sync_oneshot_pages(70.0, "翻译 120/300")
    win._finish_oneshot_pages(True, "")
    equal("成功 02 阶段", [r._status.text() for r in jp.stage_rows],
          ["完成", "完成", "跳过"])
    equal("成功 03 阶段", [r._status.text() for r in tr.stage_rows],
          ["跳过", "完成", "完成"])
    check("成功后 02 可重新选文件", jp.browse_button.isEnabled())

    # --- 失败在翻译段（长原因）---
    win._begin_oneshot_pages(r"C:\fake\ep01.mkv")
    win._sync_oneshot_pages(70.0, "翻译 120/300")
    win._finish_oneshot_pages(False, LONG_REASON)

    check("失败文案被截断", len(tr.progress_text.text()) <= 56,
          f"长度 {len(tr.progress_text.text())}")
    check("失败文案带前缀", tr.progress_text.text().startswith("失败："),
          tr.progress_text.text())
    equal("完整原因留在 tooltip", tr.progress_text.toolTip(), LONG_REASON)
    equal("识别段已完成（不是未执行）", jp.progress_text.text(), "日语字幕完成")
    equal("失败页阶段行标红", tr.stage_rows[1]._status.text(), "失败")

    # --- 失败在识别段：03 应显示未执行 ---
    win._begin_oneshot_pages(r"C:\fake\ep02.mkv")
    win._sync_oneshot_pages(20.0, "语音识别 10/100")
    win._finish_oneshot_pages(False, "whisper 崩了")
    equal("识别段失败时 03 未执行", tr.progress_text.text(), "未执行（前一段失败）")
    equal("识别段失败时 02 标失败", jp.stage_rows[0]._status.text(), "失败")

    # --- 取消：清空来源与进度 ---
    win._begin_oneshot_pages(r"C:\fake\ep03.mkv")
    win._sync_oneshot_pages(40.0, "语音识别 50/100")
    win._reset_oneshot_pages()
    equal("取消后 02 来源", jp.source_name.text(), "未选择视频文件")
    equal("取消后 02 进度", jp.progress_value.text(), "0%")
    equal("取消后 02 文案", jp.progress_text.text(), "已取消")
    equal("取消后阶段行归位", [r._status.text() for r in jp.stage_rows],
          ["等待", "等待", "等待"])


if __name__ == "__main__":
    raise SystemExit(run(main))
