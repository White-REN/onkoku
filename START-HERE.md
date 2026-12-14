# 从这里开始

这个文件夹是 **Onkoku（日语字幕工具）移植 macOS 版**的交接包。给接手的 agent 用。

## 如果你是被别人拉进来的

先看 `PROMPT.md`——那是完整的开工指令（约束、顺序、交付要求都在里面）。
下面三份是它引用的资料。

## 先读这三份，按顺序

| 文件 | 作用 | 大概要读多久 |
|---|---|---|
| `START-HERE.md` | 你正在读的这份，只讲"先做什么" | 2 分钟 |
| `HANDOVER.md` | 项目全貌、架构、移植清单、验收标准 | 15 分钟 |
| `PLATFORM-AUDIT.md` | 每一处 Windows 耦合的 file:line 和处理方式 | 对照改代码时用 |

`docs/decisions.md` 是 1600 多行的决策日志（20 次迭代），**遇到"为什么这么写"的疑问先查它**，里面记了大量踩坑现场。

## 三条硬约束

1. **这个项目原本只跑 Windows，没有 mac 分支。** 所有 `.exe`、`taskkill`、`os.startfile`、`explorer` 都要改，清单在 `PLATFORM-AUDIT.md`。
2. **运行时二进制要换。** ffmpeg / whisper-cli / llama-server 现在都是 Windows 构建，mac 版必须重新编译或下载对应架构的二进制。模型文件（gguf/bin）是跨平台的，可以直接复用。
3. **界面层（`qtui/`）是 PySide6，跨平台可用，但字体、圆角窗口、打包方式要调。** 逻辑层（`main.py` / `transcribe.py` / `translate.py` / `mux.py`）是纯 Python + 子进程，改起来不难。

## 建议的动手顺序

1. 用源码跑起来：`python app.py`（先不管打包，能开窗口就算过第一关）
2. 修 `paths.py` 里的可执行文件路径和 `kill_tree`，让流水线能跑
3. 准备 mac 版二进制（ffmpeg / whisper.cpp / llama.cpp），放 `runtime/` 下
4. 跑通一条完整链路：视频 → 识别 → 翻译 → 双语 MKV
5. 再做打包（PyInstaller .app + dmg）
6. 最后处理签名/公证和图标

**不要一开始就折腾打包。** 源码跑不通的时候打包只会让问题更难定位。

## 这个包里有 / 没有

有：全部 Python 源码、`qtui/` 界面层、`docs/`（含决策日志和截图）、`installer/`（Windows 的 Inno Setup 脚本，作为参考）、`build.py`、`onkoku.spec`、`.git` 完整历史。

没有（体积原因，需要另外给）：
- `models/`：whisper 语音模型 849MB + VAD 0.9MB
- 翻译模型 gguf（3.6 / 4.8 / 8.1 GB 三档）
- `runtime/`：ffmpeg / whisper / llama 的 Windows 二进制
- `dist/`、`build/`、`installer/output/`：构建产物

这些都在 Windows 机器的 `%LOCALAPPDATA%\Programs\Onkoku\` 和 `%LOCALAPPDATA%\Onkoku\models\` 下，模型清单和下载地址见 `HANDOVER.md` 第 4 节。

## 有疑问时

`AGENTS.md` 里写了本机原有的协作方式（Gemini 规划 + 本机 agent 执行），跟移植关系不大，但能了解这个项目是怎么被迭代出来的。

## 附：完整提交历史

`onkoku-history.bundle` 是 git bundle（1.2 MB），包含 `main` 分支的全部提交：

```bash
git clone onkoku-history.bundle onkoku
cd onkoku
git log --oneline | head -30
```

想看某个功能是怎么一步步长出来的，直接翻历史比读代码快。
