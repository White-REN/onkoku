# 平台耦合点审计

> 生成方式：对 `app.py` / `qtui/` / `paths.py` / `main.py` / `transcribe.py` / `translate.py` / `mux.py` / `models_setup.py` / `srt_builder.py` / `bilingual.py` 全量搜索
> `os.startfile` `explorer` `taskkill` `tasklist` `.exe` `creationflags` `CREATE_NO_WINDOW` `Microsoft YaHei` `Consolas`
> 行号对应交接包内的源码。`gui.py`（旧 Tk 界面）已废弃，命中忽略。

---

## 一、必改项（不改跑不起来）

### 1. `paths.py` — 二进制定位

```
paths.py:255  FFMPEG_EXE       = FFMPEG_DIR / "ffmpeg.exe"
paths.py:256  LLAMA_EXE        = LLAMA_DIR / "llama-server.exe"
paths.py:257  WHISPER_EXE      = WHISPER_DIR / "whisper-cli.exe"
paths.py:258  WHISPER_VAD_EXE  = WHISPER_DIR / "whisper-vad-speech-segments.exe"
```

**改法**：

```python
_SUFFIX = "" if sys.platform == "darwin" else ".exe"
FFMPEG_EXE = FFMPEG_DIR / f"ffmpeg{_SUFFIX}"
LLAMA_EXE = LLAMA_DIR / f"llama-server{_SUFFIX}"
...
```

更稳的做法是**按平台分目录**：`runtime/mac-arm64/`、`runtime/win-x64/`，避免 universal 包里互相覆盖。

### 2. `paths.py:380` — `kill_tree()` 在非 Windows 上直接 return

```python
def kill_tree(pid):
    if not pid or os.name != "nt":
        return          # ← mac 上等于什么也不做
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], ...)
```

**后果**：`llama-server` 是 `main.py` 的孙进程。只 terminate 父进程，它会变成孤儿，一直占着内存和端口（8000 附近）。下次启动要么端口冲突，要么内存不够。

**改法**：

```python
def kill_tree(pid):
    if not pid:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], ...)
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
```

配套：**拉起子进程时必须 `start_new_session=True`**，否则 `os.getpgid(pid)` 拿到的是 GUI 自己的进程组，`killpg` 会把自己也杀了。检查 `qtui/controller.py` 的 `Popen(...)` 和 `main.py` 里的 `run_command`。

### 3. `paths.py:41` — 用户数据目录

```
paths.py:41  APP_DATA = Path.home() / "AppData" / "Local" / "Onkoku"
paths.py:44  LEGACY_APP_DATA = Path.home() / "AppData" / "Local" / "SubtitleTool"
```

**改法**：

```python
if sys.platform == "darwin":
    APP_DATA = Path.home() / "Library" / "Application Support" / "Onkoku"
    LEGACY_APP_DATA = Path.home() / "Library" / "Application Support" / "SubtitleTool"
```

`TEMP_DIR` 建议同步改成 `~/Library/Caches/Onkoku`（系统清理缓存时不会误删用户数据）。

### 4. `main.py:150-165` — 查杀 llama-server

```
main.py:152  ["tasklist", "/FI", "IMAGENAME eq llama-server.exe", "/NH"]
main.py:157  if "llama-server.exe" not in (...)
main.py:163  ["taskkill", "/F", "/IM", "llama-server.exe"]
```

**改法**：不要用 `tasklist`。mac 上可以 `pgrep -f llama-server` / `pkill -f llama-server`，或者更干净的做法——**记下自己起的 PID，复用 `paths.kill_tree()`**。按镜像名全局杀会误杀别的进程。

### 5. `transcribe.py:53` — whisper-server

```
transcribe.py:53  WHISPER_SERVER = WHISPER_EXE.with_name("whisper-server.exe")
```

**改法**：`WHISPER_EXE.with_name("whisper-server" + suffix)`。

如果 mac 版不编 `whisper-server`，`transcribe.py:583` 有降级判断（"能不能用常驻服务"），会自动退回逐窗口起 `whisper-cli`，慢但能跑。

### 6. `models_setup.py:174, 222` — 打开目录

```
models_setup.py:174  os.startfile(str(directory))
models_setup.py:222  os.startfile(str(directory))
```

**改法**：`subprocess.Popen(["open", str(directory)])`（mac），或抽一个 `open_path()` 工具函数统一处理。

### 7. `qtui/pages.py:230-244` — 打开输出目录

已经做过平台分支：

```python
if sys.platform.startswith("win"):   os.startfile(...)
elif sys.platform == "darwin":       subprocess.Popen(["open", ...])
else:                                subprocess.Popen(["xdg-open", ...])
```

**确认**：`sys.platform` 在 mac 上是 `"darwin"`，分支能走到。这条不用改，验证即可。

---

## 二、需要验证项（能跑，但表现可能不对）

### 8. 字体 —— `qtui/theme.py:20-21`

```
theme.py:20  FONT_UI = "Microsoft YaHei UI"
theme.py:21  FONT_MONO = "Consolas"
```

mac 上没有这两个字体，Qt 会静默回退到系统默认。后果：**行高和字宽全变**，写死 px 的布局容易把中文标签裁掉。

**改法**：

```python
if sys.platform == "darwin":
    FONT_UI = "PingFang SC"
    FONT_MONO = "SF Mono"
```

> **实测修正（2026-12-09）**：这台机器的 `QFontDatabase.families()` 里**没有 "SF Mono"**
> （有 `PingFang SC` / `Menlo` / `Monaco`）。照上面写会二次回退到比例字体，
> 等宽文字（`LOCAL PIPELINE`、`v2.7.0 · OFFLINE`、`CTRL + ENTER`）宽度全变。
> `FONT_MONO` 用 `Menlo` 或 `.SF NS Mono`，改完要打印 `QFontInfo(f).exactMatch()` 验证。

改完重点看：侧边栏导航文字、设置页标签、阶段行右侧状态、模型弹窗的副标题——这些地方宽度是算出来的。

### 9. 快捷键 —— `qtui/pipeline.py:236`

```
pipeline.py:236  for sequence in ("Ctrl+Return", "Ctrl+Enter"):
```

mac 惯例是 `Cmd+Enter`。Qt 里 `Ctrl` 在 mac 上映射到 Control 键，不是 Command。改成按平台取 `QKeySequence.StandardKey` 或直接用 `"Meta+Return"`（Meta = Command）。

### 10. 圆角弹窗 —— `qtui/model_picker.py`

弹窗是 `FramelessWindowHint` + `WA_TranslucentBackground` + 自绘圆角，还带一层宿主窗口遮罩。

mac 上窗口阴影由系统合成器画，行为跟 Windows 不同，可能出现：边缘有 1px 硬边、或阴影缺失。跑起来看一眼，必要时改用 `QGraphicsDropShadowEffect`。

### 11. 子进程控制台 —— `paths.py:373` `quiet_flags()`

```python
def quiet_flags():
    if os.name != "nt":
        return 0
    return CREATE_NO_WINDOW
```

mac 上没有"黑窗口"问题，这个函数直接返回 0 是对的，**不用改**。保留即可。

### 12. 高 DPI

`qtui/` 里大量写死 px：`height=32`、`setFixedWidth(260)`、`RADIUS = 10`。Qt6 在 mac 上按设备像素比缩放，逻辑像素一致，但 Retina 屏上视觉会显得**偏细**（1px 描边变成 0.5pt）。如果要精细调整，建议等跑通后再统一过一遍，别一开始就改。

---

## 三、打包相关（Windows 专用，mac 要换掉）

| 文件 | 内容 | mac 处理 |
|---|---|---|
| `build.py` | 调 PyInstaller + 拷 runtime/models + 调 Inno Setup | 保留前三步思路，最后一步换 dmg |
| `onkoku.spec` | PyInstaller 配置，`console=False`，`icon` 是 `.ico` | 加 `BUNDLE(...)` 段，图标换 `.icns` |
| `installer/onkoku.iss` | Inno Setup 脚本，生成 Setup.exe | mac 不需要，参考里面的目录结构和卸载逻辑即可 |
| `run-dev.bat` | 开发期启动脚本（设环境变量后 `python app.py`） | 换成 `.command` 或直接写 README |

### PyInstaller 在 mac 上的注意点

- 必须 `--windowed`，否则生成的是命令行可执行文件，没有 `.app` 结构
- `sys._MEIPASS` 在 mac 上指向 `Contents/Frameworks`，`paths.py:26` 的 `RESOURCE_DIR` 逻辑要确认
- 运行时二进制（ffmpeg/whisper/llama）要显式 `--add-binary`，且**打包后要保留可执行位**
- 模型文件别打进 `.app`（4.8GB 会让包体爆炸），首次启动引导下载或让用户手动放

---

## 四、参考：完整改动清单（按文件汇总）

| 文件 | 命中数 | 说明 |
|---|---|---|
| `paths.py` | 11 | 二进制定位、APP_DATA、kill_tree、quiet_flags、script_command |
| `transcribe.py` | 10 | whisper-cli / whisper-server 路径、ffmpeg 调用 |
| `main.py` | 7 | tasklist/taskkill、ffmpeg |
| `mux.py` | 3 | ffmpeg |
| `models_setup.py` | 3 | os.startfile |
| `qtui/pages.py` | 2 | 打开目录（已兼容） |
| `qtui/theme.py` | 2 | 字体族名 |
| `qtui/pipeline.py` | 1 | 快捷键序列 |
| `app.py` | 0 | 无需改（`--internal-run` 分派是跨平台的） |

**改完自检**：

```bash
grep -rn "\.exe\|taskkill\|tasklist\|startfile\|explorer" \
     --include="*.py" app.py paths.py main.py transcribe.py translate.py \
     mux.py srt_builder.py bilingual.py models_setup.py qtui/
```

除了注释和字符串里的说明文字，不应该再有命中。
