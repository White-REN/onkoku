# 检查脚本

界面状态机的回归检查。不依赖 pytest，每个脚本自己跑自己判，失败返回非 0。

## 怎么跑

```bash
# 全部（约 20 秒）
python tools/checks/run_all.py

# 只跑某个
python tools/checks/run_all.py states
```

## 有哪些

| 脚本 | 管什么 | 耗时 |
|---|---|---|
| `check_ui_smoke.py` | 四个页面能开、能切、能渲染 | 2s |
| `check_states.py` | 按钮启用、运行中「取消」、设置页锁定、横幅文案 | 3s |
| `check_oneshot_sync.py` | 一键出片的进度怎么拆给 02/03，边界值不回跳不越界 | 3s |
| `check_finish.py` | 成功 / 失败 / 取消三条收尾路径 | 3s |
| `check_dragdrop.py` | 拖拽接受与拒绝（含文件夹伪装、多文件、运行中拒收） | 3s |
| `check_api_probe.py` | 测试 API 连接：成功/401/非 JSON/连不上 + 按钮回调 | 5s |
| `check_queue.py` | 批量队列状态、队列卡片、拖入多部、完成通知文案 | 4s |
| `check_single_instance.py` | 锁的获取、占用、释放 | 2s |
| `check_resume.py` | 续传检测（识别/翻译）、弹窗三选、从头重来清缓存 | 3s |
| `check_export.py` | 外挂字幕导出（三种格式/文件名/现合双语）、设置页 OUTPUT 分段器落盘 | 3s |
| `check_editor.py` | 04 字幕校对：成品读取/改字/重封装/同步外挂/界面读写与拖入 | 6s |
| `e2e_oneshot.py` | **手动跑**，真跑一次完整流水线（约 13 分钟） | 13min |

## 两个设计约束

**不读动画值。** 进度条 `Bar` 有 420ms 补间，读 `progress` 会拿到中间态，机器快慢不同结果就飘。所有断言只看同步写入的东西：`progress_value.text()`、按钮是否可用、阶段行文字。

**不构造真实的 Qt 拖拽事件。** 事件循环没跑起来时构造 `QDragEnterEvent` 会让进程段错误（实测退出码 139）。页面代码只用到 `mimeData` / `acceptProposedAction` / `ignore`，用 `check_dragdrop.py` 里的假事件足够。

## 真跑一次

```bash
python tools/checks/e2e_oneshot.py "D:\video\sample.mkv"
```

会调用真实的 `main.py --full`，打印进度、两页百分比、设置页锁定状态，
结束时核对产物和字幕轨数量。**需要 runtime 和模型就位**，跑之前确认：

```bash
ls "%LOCALAPPDATA%\Programs\Onkoku\runtime"
ls "%LOCALAPPDATA%\Programs\Onkoku\models"
```

## 加新检查

在 `_harness.py` 里 `check(name, condition, detail)` / `equal(name, actual, expected)`，
脚本末尾 `raise SystemExit(run(main))`，然后把文件名加进 `run_all.py` 的 `CHECKS`。
