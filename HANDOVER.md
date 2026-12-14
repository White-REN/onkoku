# Onkoku · macOS 移植交接说明

> 版本基线：**2.7.0**（Windows 版已构建 20 次、可正常出片）
> 代码基线：`main` 分支最新提交
> 目标：产出一个能在 macOS（Apple Silicon 优先）上运行、能完整出片的版本

---

## 1. 这是什么产品

一个**离线**日语视频字幕工具。输入一个日语视频，输出带中日双语字幕的 MKV。

```
视频 → 语音识别（whisper.cpp）→ 断句 → 日语 SRT
     → 翻译（llama.cpp 跑本地 GGUF 模型）→ 中文 SRT
     → 合成双语轨 → 封装进 MKV（ffmpeg）
```

三个关键点：

- **全离线**：语音识别和翻译都在本机跑，不联网（翻译也支持走 API，可选）
- **单机单用户**：没有账号、没有服务端、没有数据库
- **长任务**：一部 21 分钟的片子，识别 + 翻译大约 10–20 分钟（取决于显卡/内存）

### 界面

四个页面，左侧导航：

| 页 | 作用 |
|---|---|
| 01 工作台 | 「一键出片」横幅（跑完整条流水线）+ 两张流水线状态卡 |
| 02 日语字幕 | 单跑识别段，产出 `.ja.mkv` |
| 03 字幕翻译 | 单跑翻译段，输入 `.ja.mkv`，产出 `.ja.zh.mkv` |
| 04 设置 | 模型选择/下载、本地-API 引擎切换、专有名词表 |

---

## 2. 技术栈与运行方式

| 项 | 值 |
|---|---|
| Python | 3.13 |
| GUI | PySide6 6.12（Qt6，全部自绘控件，没有用 .ui 文件） |
| 第三方依赖 | `sudachipy` + `sudachidict_core`（日语分词） |
| 外部二进制 | ffmpeg / whisper-cli（whisper.cpp）/ llama-server（llama.cpp） |
| 打包 | Windows 用 PyInstaller + Inno Setup；**mac 需要换方案** |

### 进程模型（很重要）

GUI 不直接做重活，全部**拉子进程**：

```
Onkoku.exe (GUI, PySide6)
  └─ 子进程: app.py --internal-run main.py --full <video>
       ├─ transcribe.py  → whisper-cli
       ├─ srt_builder.py
       ├─ translate.py   → llama-server（常驻，用完要杀）
       └─ mux.py         → ffmpeg
```

- 打包后 `sys.executable` 指向 exe 自己，所以用 `--internal-run <script>` 分派，避免"再开一个 GUI"
- 子进程的 stdout 被 GUI 逐行解析成进度（`qtui/pages.py` 里的 `parse_*` 函数）
- 子进程崩溃不会带崩界面

### 进度是怎么来的

脚本 `print` 固定格式的标记行，GUI 正则解析：

```python
# main.py 打印
print("=== 第 1 步：语音识别 ===")
print(f"[WHISPER_PROGRESS] {current}/{total}")

# qtui/pages.py 解析
if "=== 第 1 步：语音识别" in line:
    yield ("progress", 2.0, "语音识别…")
```

**改进度逻辑时两边都要改。**

---

## 3. 代码地图

| 文件 | 行数 | 职责 | 移植难度 |
|---|---|---|---|
| `app.py` | 90 | 统一入口：GUI 或 `--internal-run` 分派 | 低 |
| `paths.py` | 430 | **所有路径与二进制定位**、进程树清理、命令行构造 | **高（必改）** |
| `main.py` | 800 | 一键出片 / 单独翻译的主流程 | 中（有 tasklist/taskkill） |
| `transcribe.py` | 850 | whisper.cpp 调用、窗口切分、VAD | 中 |
| `translate.py` | 1500 | llama-server 生命周期、逐句翻译、术语表 | 中 |
| `mux.py` | 250 | ffmpeg 封装 | 低 |
| `srt_builder.py` | 1600 | 断句、时间轴、Sudachi 分词 | 低（纯 Python） |
| `bilingual.py` | 300 | 中日双语轨合成 | 低 |
| `models_setup.py` | 300 | 翻译模型清单、下载、断点续传 | 中（`os.startfile`） |
| `qtui/` | ~6000 | 全部界面 | 中（字体、圆角窗口） |
| `gui.py` | 4200 | **旧版 Tkinter 界面，已废弃**，别管它 | 忽略 |
| `build.py` / `installer/` | — | Windows 打包（PyInstaller + Inno Setup） | 参考用 |

`qtui/` 内部：

```
qtui/
├─ app.py        创建 QApplication、应用主题
├─ window.py     主窗口、侧边栏、页面切换、任务状态聚合、一键出片接线
├─ home.py       工作台（横幅 + 两张状态卡）
├─ pages.py      02/03 页（PipelinePage 子类）+ 进度解析器
├─ pipeline.py   02/03 共用的页面骨架（来源卡、阶段行、进度条、日志）
├─ settings.py   设置页 + 模型卡（切换模型、下载）
├─ settings_data.py  设置页的数据层（模型列表、下载线程、任务桥）
├─ model_picker.py   模型选择弹窗（自绘、动画、下载进度/取消）
├─ widgets.py    自绘控件（Btn / Card / Bar / StageRow / Segmented / StatusDot…）
├─ theme.py      颜色、字体、圆角常量
└─ anim.py       动画小工具
```

---

## 4. 数据与模型

### 目录（Windows 现状，mac 要改）

| 用途 | Windows | mac 建议 |
|---|---|---|
| 用户数据 | `%LOCALAPPDATA%\Onkoku` | `~/Library/Application Support/Onkoku` |
| 运行时二进制 | `%LOCALAPPDATA%\Programs\Onkoku\runtime` | 打进 `.app` 的 `Contents/Resources/runtime` |
| 语音模型 | `...\Programs\Onkoku\models` | `Contents/Resources/models`（或用户数据目录） |
| 翻译模型 | `%LOCALAPPDATA%\Onkoku\models` | `~/Library/Application Support/Onkoku/models` |
| 临时目录 | `%LOCALAPPDATA%\Onkoku\temp` | `~/Library/Caches/Onkoku` |

**注意**：`paths.py` 里 `APP_DATA` 是硬编码 `Path.home()/AppData/Local/Onkoku`，必须改。

### 模型清单

| 模型 | 文件 | 大小 | 用途 |
|---|---|---|---|
| 日语语音识别 | `ggml-ja-1.5b-q4_0.bin` | 849 MB | whisper.cpp，**必须** |
| VAD | `ggml-silero-v6.2.0.bin` | 0.9 MB | 语音段检测，**必须** |
| 翻译 IQ2 | `Hy-MT3-7B-IQ2.gguf` | 3.6 GB | 可选（体积最小） |
| 翻译 Q4_K_M | `Hy-MT3-7B-Q4_K_M.gguf` | 4.8 GB | **默认**，质量/速度平衡 |
| 翻译 Q8_0 | `Hy-MT3-7B-Q8_0.gguf` | 8.1 GB | 可选（精度最高） |

模型下载地址在 `models_setup.py` 的 `REQUIRED` 里（HuggingFace + hf-mirror 镜像，带 sha256 校验、Range 断点续传）。

**模型文件本身跨平台**，Windows 那边已有的可以直接拷过来，不用重下。

### 配置

`config.json`（用户数据目录下）：翻译引擎（local/api）、模型名、API 地址/密钥、专有名词表、识别档位。

---

## 5. macOS 移植清单

### 5.1 必须改（不改就跑不起来）

| # | 位置 | 现状 | 改法 |
|---|---|---|---|
| 1 | `paths.py:255-258` | `ffmpeg.exe` / `llama-server.exe` / `whisper-cli.exe` / `whisper-vad-speech-segments.exe` | 按平台取名字；mac 上没有 `.exe` |
| 2 | `paths.py:381-397` `kill_tree()` | 只有 Windows 走 `taskkill /F /T`，非 Windows **直接 return** | mac 用进程组：子进程 `start_new_session=True`，杀的时候 `os.killpg(os.getpgid(pid), SIGKILL)`。不改的话 llama-server 会变孤儿，一直占内存和端口 |
| 3 | `paths.py:41` `APP_DATA` | 硬编码 `AppData/Local/Onkoku` | 改 `~/Library/Application Support/Onkoku` |
| 4 | `main.py:150-165` | `tasklist` / `taskkill` 查杀 `llama-server.exe` | 换成 `pgrep`/`pkill` 或直接复用 `kill_tree` |
| 5 | `transcribe.py:53` | `whisper-server.exe` | 同名去掉 `.exe` |
| 6 | `models_setup.py:174,222` | `os.startfile(dir)` | `subprocess.Popen(["open", dir])` |
| 7 | `qtui/pages.py:230-244` | 打开输出目录（已有平台分支，`xdg-open` 兜底） | 已经兼容，确认 `sys.platform == "darwin"` 分支走到 `open` |
| 8 | 运行时二进制 | 全是 Windows 构建 | 重新准备（见 5.2） |

### 5.2 二进制准备（mac）

| 组件 | 来源 | 备注 |
|---|---|---|
| ffmpeg | `brew install ffmpeg` 或静态构建 | 需要 libass（烧字幕）、libx264 |
| whisper.cpp | 官方仓库自行编译 `whisper-cli` | 需要 Metal 加速；编译时 `-DGGML_METAL=ON` |
| whisper-server（可选） | 同上，编译 `whisper-server` | 没有的话 `transcribe.py:583` 会自动退回逐窗口起进程（慢但能跑） |
| llama.cpp | 官方仓库编译 `llama-server` | 需要 Metal；`-DGGML_METAL=ON` |

**架构**：优先 arm64（Apple Silicon）。如果要 universal，两个二进制都得是 fat binary 或分别打包。

### 5.3 需要验证（能跑但可能不对）

| 项 | 风险 | 怎么验 |
|---|---|---|
| 字体 | `theme.py:20-21` 写死 `Microsoft YaHei UI` / `Consolas`，mac 上会静默回退到系统字体，行高和字宽都会变 | 换成 `PingFang SC` / `SF Mono`，或做平台分支；重点看中文标签有没有被裁切 |
| 圆角窗口 | 弹窗用 `WA_TranslucentBackground` + 自绘圆角，mac 上窗口阴影行为不同 | 打开模型选择弹窗看边缘 |
| 高 DPI | Qt6 在 mac 上自动缩放，但自绘控件里写死的 px（如 `height=32`）会显得偏小 | 全页面过一遍 |
| 快捷键 | `Ctrl+Enter` 在 mac 上应该是 `Cmd+Enter` | `pipeline.py` 里 `QShortcut` 的序列 |
| 路径分隔符 | 代码里基本用 `pathlib`，问题不大 | 全局搜 `\\` |
| 大小写敏感 | mac 默认不敏感，但 APFS 可以开成敏感 | 别依赖文件名大小写 |
| 文件权限 | 子进程二进制要有可执行位，且不能被 Gatekeeper 拦 | `chmod +x`，必要时 `xattr -d com.apple.quarantine` |

### 5.4 打包与分发

Windows 是 PyInstaller（`onkoku.spec`）+ Inno Setup（`installer/onkoku.iss`）。mac 建议：

```
PyInstaller --windowed --name Onkoku --icon assets/icon.icns app.py
  → dist/Onkoku.app
  → hdiutil create -volname Onkoku -srcfolder dist/Onkoku.app Onkoku.dmg
```

要点：

- `--windowed`（等价 `BUNDLE`）才会生成 `.app`
- 运行时二进制和模型要放进 `Contents/Resources/`，代码里用 `sys._MEIPASS` / `Contents/Resources` 定位
- 未签名 + 未公证的 `.app`，用户第一次打开会被 Gatekeeper 拦（"无法验证开发者"）。要么引导右键打开，要么做 Apple Developer ID 签名 + `notarytool` 公证
- 图标：`.icns`，用 `iconutil` 从 iconset 生成

### 5.5 不建议动的东西

- **`gui.py`**：旧的 Tkinter 界面，已被 `qtui/` 取代，`app.py` 里有 fallback 但正常不走。别花时间移植它。
- **`gemini_bridge.py`**：Windows 上驱动 Chrome 调 Gemini 的辅助脚本，跟产品无关。
- **`tools/`**：开发期小工具，非必需。

---

## 6. 已知的坑（血泪，别重踩）

这些是 20 次迭代里真实踩出来的，`docs/decisions.md` 有详细现场。

### 6.1 跨线程操作 QWidget → 直接闪退

下载进度回调跑在工作线程里，早期代码直接 `row.set_progress(...)`。Qt 不报错，**进程直接消失**，崩在别处。

现在用 `_DownloadJob(QObject)`：线程里只算数和 `emit`，槽函数在 GUI 线程执行。**任何从线程更新界面的地方，一律走信号。**

### 6.2 `Btn.setText` 在 busy 态会被吞掉

自绘按钮 `Btn` 的 `setText` 实现：

```python
def setText(self, text):
    self._base_text = text
    if self._state != "busy":     # ← busy 时只记不显示
        super().setText(text)
```

所以"运行中把按钮文案改成取消"必须用 `set_state("normal")`，不能用 `busy`。踩过一次：按钮永远显示「开始生成字幕」，还点不了。

### 6.3 取消不是失败

`JobController._finish(cancelled=True)` 只发 `status("cancelled")` + `finished(False, "已取消")`，**不发 done/error**。收尾时要把取消和失败分开处理，否则页面会被标成 error、按钮永久禁用。

### 6.4 三个任务控制器会互相踩

`oneshot` / `japanese` / `translate` 是三个独立 controller，但会往同一批控件写状态。现在有双向互斥检查（`_on_primary` 和 `oneshot.start()` 里）。

### 6.5 产物写在源文件旁边

`main.py` 里是 `input_video.parent / f"{stem}.ja.zh.mkv"`，**没有统一的输出目录**。所以「打开输出目录」要跟随源文件，不能指向应用数据目录。

### 6.6 弹窗动画

`QDialog` + `WA_DeleteOnClose` + 动画三者一起用时，动画结束才能 `super().done()`，否则对象先被销毁，动画引用野指针。进场用控件级 `QGraphicsOpacityEffect`，别用 `windowOpacity`（Windows 某些组合环境下首帧直接不透明）。

---

## 7. 验收标准

跑通以下每一条才算移植完成：

- [ ] `python app.py` 能打开窗口，四个页面都能切
- [ ] 设置页显示硬件信息（`qtui/settings_data.py` 的 `detect_device`）
- [ ] 设置页能列出本地模型，能切换模型（弹窗打开/选中/确定/取消都正常）
- [ ] 02 页：选一个日语视频 → 开始 → 阶段行逐个变绿 → 进度条到 100% → 产出 `.ja.mkv`
- [ ] 03 页：选上一步的 `.ja.mkv` → 开始 → 产出 `.ja.zh.mkv`，字幕双语正常
- [ ] 01 页：一键出片 → 横幅进度走完 → 产出 `.ja.zh.mkv`
- [ ] 一键出片运行中：02/03 主按钮禁用、设置页切模型禁用、API 输入框只读
- [ ] 点「取消出片」：进度归零、按钮恢复、02/03 回到未选择状态
- [ ] 「打开输出目录」打开的是视频所在目录
- [ ] 关窗时正在跑的任务连同子进程一起退出（`closeEvent` 里 cancel）
- [ ] 打包成 `.app` 后，上述流程仍然通过

### 测试素材

需要一段 5 分钟以上的日语视频（有清晰对白）。Windows 那边用的是 21 分钟动画和 12 分钟片段，没打进交接包。建议找一段带日语音轨的短剧/动画，5 分钟就够验证全流程。

---

## 8. 参考：Windows 侧怎么构建

`build.py` 做的事（顺序）：

1. 清 `dist/Onkoku`、`build/`
2. PyInstaller 按 `onkoku.spec` 打包 → `dist/Onkoku/`
3. 把 `runtime/`（ffmpeg/whisper/llama）和 `models/` 拷进产物
4. 调 Inno Setup 编译 `installer/onkoku.iss` → `installer/output/Onkoku-<版本>-Setup.exe`（约 0.9 GB，压缩 4–5 分钟）

版本号在两处，必须同步：`qtui/window.py` 侧边栏的 `v2.7.0`、`installer/onkoku.iss` 的 `AppVersion`。

mac 版不需要 Inno Setup，第 4 步换成 `.app` + `.dmg` 即可，前三步思路一致。

---

## 9. 遇到分歧时

这个项目的决策都记在 `docs/decisions.md`（1688 行，按时间倒序）。遇到"为什么不用 X"的疑问，先搜它。

改完记得往里加一条，格式照抄现有的：现象 → 根因 → 改法 → 实测结果。后续接手的人（包括未来的你）会感谢。
