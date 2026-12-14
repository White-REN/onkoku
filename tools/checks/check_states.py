"""按钮与锁定状态机。

这几个坑都是真实踩过的：
- 选完文件按钮反而变灰（判断条件写反）
- 运行中按钮不显示「取消」（Btn 在 busy 态吞掉 setText）
- 一键出片运行时 02/03 主按钮被点亮，点下去会再起一个进程
"""

from _harness import bootstrap, check, equal, run


def main() -> None:
    app, win = bootstrap()
    jp = win.pages["japanese"]
    tr = win.pages["translate"]
    st = win.pages["settings"]
    home = win.pages["home"]

    # 1) 初始：没有文件 → 按钮禁用
    check("初始主按钮禁用", not jp.primary_button.isEnabled())

    # 2) 选完文件 → 按钮可用
    jp.set_file("demo.mkv")
    check("选完文件主按钮可用", jp.primary_button.isEnabled(),
          "这条曾经因为条件写反而一直灰着")

    # 3) 单页运行中：文案变「取消」，仍然可点（要能取消）
    jp._on_status("running")
    equal("运行中文案", jp.primary_button.text(), "取消")
    check("运行中主按钮可点（用于取消）", jp.primary_button.isEnabled())
    check("运行中浏览按钮禁用", not jp.browse_button.isEnabled())

    # 4) 设置页锁定
    win._set_job_state("japanese", "running")
    check("运行中锁切模型", not st.model.switch_button.isEnabled())
    check("运行中锁引擎切换", not st.model.segmented.isEnabled())
    check("运行中 API 输入框只读", st.model.url_edit.isReadOnly())

    # 5) 结束后恢复
    jp._on_status("done")
    win._set_job_state("japanese", "done")
    equal("结束后文案", jp.primary_button.text(), "开始生成字幕")
    check("结束后解锁切模型", st.model.switch_button.isEnabled())
    check("结束后 API 可编辑", not st.model.url_edit.isReadOnly())

    # 6) 一键出片运行中：02/03 主按钮必须禁用（否则会再起一个进程）
    home.set_running(True)
    win._begin_oneshot_pages(r"C:\fake\ep01.mkv")
    win._set_job_state("oneshot", "running")
    check("出片中 02 主按钮禁用", not jp.primary_button.isEnabled())
    check("出片中 03 主按钮禁用", not tr.primary_button.isEnabled())
    equal("出片中横幅文案", home.start_btn.text(), "取消出片")

    # 7) 取消 → 复位
    win._reset_oneshot_pages()
    home.set_running(False)
    win._set_job_state("oneshot", "cancelled")
    equal("取消后横幅", home.start_btn.text(), "选择视频并开始")
    equal("取消后 02 来源", jp.source_name.text(), "未选择视频文件")
    check("取消后 02 可重新选文件", jp.browse_button.isEnabled())
    equal("取消后首页进度", home.progress_text.text(), "0%")

    # 空状态引导：没选文件给操作提示，选了给格式说明
    equal("02 空状态提示", jp.source_sub.text(), jp.source_hint)
    jp.set_file("demo.mkv")
    equal("选完文件显示格式", jp.source_sub.text(), jp.source_formats)

    win._begin_oneshot_pages(r"C://fake//ep02.mkv")
    equal("外部驱动时显示格式", jp.source_sub.text(), jp.source_formats)
    win._reset_oneshot_pages()
    equal("取消后回到空状态提示", jp.source_sub.text(), jp.source_hint)

    # 03 页只吃 MKV，格式文案不能写成 MP4
    check("03 页格式文案只提 MKV", "MP4" not in tr.source_formats, tr.source_formats)

    # 8) 模型下载完成的反馈：按钮要能表达「已经下好了」，
    #    否则 4.8GB 下完只是把列表刷一遍，用户看不出成没成
    from qtui.model_picker import _PickerRow

    row = _PickerRow(0, {"label": "测试模型", "size": "4.8 GB", "note": "", "installed": False})
    equal("未安装时按钮文案", row.button.text(), "下载")

    row.set_done()
    equal("下载完成后按钮文案", row.button.text(), "已安装")
    check("下载完成后按钮禁用", not row.button.isEnabled())
    check("下载完成后有正反馈文案", "完成" in row.note.text(), row.note.text())


if __name__ == "__main__":
    raise SystemExit(run(main))
