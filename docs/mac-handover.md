# mac 侧接手说明

**同步方式：直接从 GitHub 拉，不用等交接包。**

```bash
git clone https://github.com/White-REN/onkoku.git
cd onkoku
git checkout v2.8.0        # 或 main 跟最新
git pull                   # 之后每次更新
```

仓库是公开的，匿名可克隆。发行说明在 `docs/release-notes-*.md`，
决策与踩过的坑在 `docs/decisions.md`。

代码里**没有做跨平台适配**，下面分三层说清楚。

---

## 一、能直接用的

- `main.py` 及流水线脚本（transcribe / srt_builder / bilingual / mux / translate）
- `qtui/` 全部界面代码（PySide6，跨平台）
- `tools/checks/` 界面检查（7 个，`python tools/checks/run_all.py`）
- 字幕逻辑、译名表、双语轨合成

## 二、必须改的地方

### 1. 外部二进制路径（`paths.py`）

现在写死 Windows 的三个 exe：

```python
FFMPEG_EXE  = FFMPEG_DIR / "ffmpeg.exe"
LLAMA_EXE   = LLAMA_DIR / "llama-server.exe"
WHISPER_EXE = WHISPER_DIR / "whisper-cli.exe"
```

mac 上文件名没有 `.exe`，llama.cpp / whisper.cpp 的 mac 构建产物名也不同
（`llama-server`、`whisper-cli`，有的版本叫 `main`）。建议按 `sys.platform`
分支取名，或扫描目录找可执行文件。

`ONKOKU_RUNTIME_DIR` 仍是入口，指向 mac 自己编译的 runtime 目录。

### 2. 进程管理（`main.py` 约 150 行、`paths.kill_tree`）

现在用 Windows 命令：

```python
subprocess.run(["tasklist", "/FI", "IMAGENAME eq llama-server.exe", "/NH"])
subprocess.run(["taskkill", "/F", "/IM", "llama-server.exe"])
```

mac 上换 `pgrep -f` / `pkill -f`，或者改成「记录子进程 pid，退出时按进程组
kill」（`os.killpg`）——后者更干净，也就不需要 `tasklist` 这一套。

`paths.quiet_flags()` 已经做了平台判断（非 Windows 返回 0），不用动。

### 3. 字体（`qtui/theme.py` 第 20-21 行）

```python
FONT_UI   = "Microsoft YaHei UI"
FONT_MONO = "Consolas"
```

mac 上这两个字体都没有，Qt 会回退默认字体——界面不崩，但观感会变。
换成 `PingFang SC` / `Menlo`，或用 `QFontDatabase` 判断。

> **已实测修正（2026-12-13）**：这台机器上**没有 "SF Mono"**——`QFontDatabase`
> 里只有 PingFang SC / Menlo / Monaco。写 `SF Mono` 会二次回退到系统比例字体，
> 等宽标签（`JAPANESE / 02`、`PIPELINE`）失去等宽字形，`QFontInfo.exactMatch()`
> 还是 False。用 `Menlo` 才命中。

### 4. 打包（`build.py` / `onkoku.spec`）

`build.py` 只做 Windows（找 Inno Setup、打 `Setup.exe`、`/DRuntimeSrc` 传参）。
mac 侧建议单独写 `build-mac.sh`：`pyinstaller onkoku.spec` 打 `.app`，
再 `hdiutil` 做 dmg。

`onkoku.spec` 里 `datas` 那段别丢——流水线脚本是按数据文件分发的，
`app.py --internal-run` 用 `runpy` 执行，`spec` 里用 `ast` 扫描它们的 import
自动生成 `hiddenimports`。

### 5. 路径与用户目录（`paths.py`）

`%LOCALAPPDATA%` 那套逻辑在 mac 上会落到空路径，改成：

```python
Path.home() / "Library" / "Application Support" / "Onkoku"
```

## 三、需要自备的（不在仓库里）

| 项 | 说明 |
|---|---|
| `runtime/` | ffmpeg、whisper.cpp、llama.cpp 的 **macOS 构建**。Windows 的产物不能混用 |
| 语音模型 | `ggml-ja-1.5b-q4_0.bin`（约 0.89GB）+ `ggml-silero-v6.2.0.bin`（约 0.9MB） |
| 翻译模型 | 运行时会引导下载（Hy-MT3-7B 三档：3.87 / 5.15 / 8.73 GB），也能手动放 `.gguf` |

三个 runtime 二进制各自 GitHub Releases 找 macOS 版（arm64 用 arm64 包）。
模型是数据、跨平台通用：从 [whisper-ja-1.5B](https://huggingface.co/efwkjn/whisper-ja-1.5B)
和 [ggml-org/whisper-vad](https://huggingface.co/ggml-org/whisper-vad) 取，
或从 Windows 机器上那份直接拷。

## 四、怎么验证改对了

```bash
pip install -r requirements.txt
python tools/checks/run_all.py             # 界面状态机，20 秒内应全绿
python tools/checks/e2e_oneshot.py <视频>   # 真跑一次，核对产物与字幕轨数量
```

`run_all.py` 全绿说明界面层没被改坏；`e2e_oneshot.py` 通过说明流水线
（含三个外部二进制）接对了。

## 五、和 2.8.0 有关的几点

- `gui.py`（Tk 旧界面）已删除，`app.py` 里两条回退也删了。mac 侧不用考虑 Tk 依赖
- `version.py` 是版本号唯一来源，mac 打包脚本从它读，别另写一份
- `ONKOKU_KEEP_TEMP=1` 可保留临时中间文件，排查长片用
- 单实例锁用 `QLockFile`，语义一致，但没实测多用户切换

## 六、已知未验证

- 两小时以上的片没实测过（Windows 侧最长 36 分钟 4K）
- API 模式只用本地假服务验证，没连过真实接口
- macOS 上完全没跑过
