# 给接手 Agent 的第一句话

> 把下面整段（从 `---` 之间）复制给对方，作为对话的第一条消息。
> 它已经包含了定位、约束、顺序和交付要求，不需要再补充上下文。

---

你要接手一个把 Windows 桌面应用移植到 macOS 的任务。这个文件夹里是完整的交接包，先按顺序读三份文档再动手：

1. `START-HERE.md` —— 入口，讲清楚包里有什么、没什么
2. `HANDOVER.md` —— 项目全貌：产品是什么、进程模型、代码地图、移植清单、已知坑、验收标准
3. `PLATFORM-AUDIT.md` —— 逐文件的 Windows 耦合清单，带行号和改法

这个项目是一个**离线日语字幕工具**（PySide6 界面 + whisper.cpp 语音识别 + llama.cpp 本地翻译 + ffmpeg 封装），Windows 版已迭代到 2.7.0、构建过 20 次、能正常出片。现在的目标是产出一个能在 macOS（优先 Apple Silicon）上跑通全流程的版本。

## 硬约束

- **不要一上来就打包。** 先让 `python app.py` 能开窗口，再让流水线能跑，最后才做 `.app` / `.dmg`。源码跑不通时打包只会让问题更难定位。
- **`gui.py` 是废弃的 Tkinter 旧界面，不要移植。** 真正的界面在 `qtui/`。
- **模型文件跨平台可复用**（gguf / bin），不用重下；但 `runtime/` 里的 ffmpeg / whisper-cli / llama-server 是 Windows 构建，必须换成 mac 版。
- **改界面逻辑时注意线程**：任何从后台线程更新 QWidget 的地方都必须走信号，否则进程会直接闪退，且崩在别处、极难排查。`HANDOVER.md` 第 6 节有详细说明。

## 建议顺序

1. `pip install PySide6 sudachipy sudachidict_core`，跑 `python app.py`，确认四个页面能开、能切
2. 按 `PLATFORM-AUDIT.md` 的「必改项」改 `paths.py`（二进制定位、`kill_tree`、`APP_DATA`）、`main.py`（tasklist/taskkill）、`transcribe.py`、`models_setup.py`
3. 准备 mac 版二进制（ffmpeg / whisper.cpp / llama.cpp，arm64 + Metal），放进 `runtime/`
4. 准备模型：whisper 的 `ggml-ja-1.5b-q4_0.bin` + VAD，翻译模型至少一档 gguf
5. 跑通一条完整链路：视频 → 识别 → 翻译 → 双语 MKV
6. 处理字体（`qtui/theme.py` 的 `Microsoft YaHei UI` / `Consolas` → `PingFang SC` / `SF Mono`）和快捷键（`Ctrl+Enter` → `Cmd+Enter`）
7. 最后做打包：PyInstaller `--windowed` → `.app` → `hdiutil` 打 dmg，再考虑签名公证

## 交付要求

- 每完成一步，用**实际运行结果**说话，不要只说"应该可以了"
- 改完一处就往 `docs/decisions.md` 里追加一条：现象 → 根因 → 改法 → 实测结果，格式照抄现有条目
- 遇到设计疑问先搜 `docs/decisions.md`（1688 行，20 次迭代的决策记录），大概率已经讨论过
- 卡住时说明卡在哪、试过什么、报错原文是什么，不要反复重试同一个做法

## 先做这一步

读完三份文档后，先只做一件事：**用源码把界面跑起来，然后告诉我 ①能不能开窗 ②四个页面是否都正常 ③有没有明显的布局错乱或字体问题**。

不要在这一步改代码，先看清楚现状再动手。
