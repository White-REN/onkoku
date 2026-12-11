"""一键出片的进度怎么拆给 02 / 03 两页。

骨架：识别 0~52 归 02，翻译 56~88 归 03，封装 88~100 归 03。
边界值最容易出问题（回跳、超过 100、卡在 99），这里逐个钉住。
"""

from _harness import bootstrap, check, equal, run


def main() -> None:
    app, win = bootstrap()
    jp = win.pages["japanese"]
    tr = win.pages["translate"]

    win._begin_oneshot_pages(r"C:\fake\ep01.mkv")
    equal("起始 02 进度", jp.progress_value.text(), "0%")
    equal("起始 03 进度", tr.progress_value.text(), "0%")

    # 识别段中段：02 走，03 不动
    win._sync_oneshot_pages(26.0, "语音识别 40/100")
    check("识别段 02 在走", jp.progress_value.text() not in ("0%", "100%"),
          jp.progress_value.text())
    equal("识别段 03 仍为 0", tr.progress_value.text(), "0%")

    # 识别结束（52）：02 满，03 还没开始
    win._sync_oneshot_pages(52.0, "断句与时间轴…")
    equal("52% 时 02 满", jp.progress_value.text(), "100%")
    equal("52% 时 03 仍为 0", tr.progress_value.text(), "0%")

    # 翻译中段（70）
    win._sync_oneshot_pages(70.0, "翻译 120/300")
    equal("70% 时 02 仍满", jp.progress_value.text(), "100%")
    check("70% 时 03 在走", tr.progress_value.text() not in ("0%", "100%"),
          tr.progress_value.text())

    # 封装段（90）：03 接近满但不越界
    win._sync_oneshot_pages(90.0, "封装双语 MKV…")
    value = int(tr.progress_value.text().rstrip("%"))
    check("90% 时 03 不超过 99", 88 <= value <= 99, tr.progress_value.text())

    # 收尾：两页都满
    win._sync_oneshot_pages(100.0, "完成")
    win._finish_oneshot_pages(True, "")
    equal("完成后 02", jp.progress_value.text(), "100%")
    equal("完成后 03", tr.progress_value.text(), "100%")
    equal("02 阶段行", [r._status.text() for r in jp.stage_rows],
          ["完成", "完成", "跳过"])
    equal("03 阶段行", [r._status.text() for r in tr.stage_rows],
          ["跳过", "完成", "完成"])

    # 断句段（52~56）：02 已满，03 还没起步——这段最容易出现回跳
    for value in (53.0, 54.5, 55.9):
        win._sync_oneshot_pages(value, "断句与时间轴…")
        equal(f"断句 {value}% 时 02 满", jp.progress_value.text(), "100%")
        equal(f"断句 {value}% 时 03 仍为 0", tr.progress_value.text(), "0%")

    # 单调性：喂一串递增进度，两页都不许回退
    win._begin_oneshot_pages(r"C://fake//ep09.mkv")
    last_jp = last_tr = -1
    regress = []

    for value in (0, 10, 30, 52, 54, 56, 70, 88, 95, 100):
        win._sync_oneshot_pages(float(value), "推进")

        jp_now = int(jp.progress_value.text().rstrip("%"))
        tr_now = int(tr.progress_value.text().rstrip("%"))

        if jp_now < last_jp or tr_now < last_tr:
            regress.append((value, jp_now, tr_now))

        last_jp, last_tr = jp_now, tr_now

    check("进度单调不回跳", not regress, f"回跳点 {regress}")

    # 进度不允许超过 100
    win._sync_oneshot_pages(120.0, "越界测试")
    check("越界输入被夹住", jp.progress_value.text() == "100%"
          and tr.progress_value.text() in ("99%", "100%"),
          f"02={jp.progress_value.text()} 03={tr.progress_value.text()}")


if __name__ == "__main__":
    raise SystemExit(run(main))
