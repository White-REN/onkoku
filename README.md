# Onkoku（音刻）

把声音刻成字。给视频生成日语字幕，再翻译成中文——也可以一步跑完。全程本地跑，不联网。

![License](https://img.shields.io/badge/License-GPL--3.0-blue.svg)

![主界面](docs/screenshot-home.png)

## 功能

**一键出片** — 首页顶部选一个视频，识别、断句、翻译、封装一次跑完，输出同名的 `.ja.zh.mkv`。默认字幕轨是「中文在上、日文在下」的双语轨，另外附带纯日文、纯中文两条。中间不落临时 MKV，整片只复制一次。

**日语字幕** — 选一个视频，输出同名的 `.ja.mkv`（内嵌日语字幕轨）。中间会做语音识别、VAD 分段、日语分词断句、时间轴优化，最后封装成 MKV。

**字幕翻译** — 选一个 `.ja.mkv`，输出 `.ja.zh.mkv`。翻译用本地 llama.cpp 跑 Hunyuan-MT3 模型，一次翻三条，也可以用 API。

**译名表** — 设置页可以填「日文=中文」，一行一条。左边喂给语音识别纠音（压同音误识别），右边作为固定译名交给翻译。

**批量队列** — 多选或拖入多部视频按顺序跑；工作台队列卡片 + 02 / 03 页双栏看板，跑完发系统通知。

**断点续传** — 上次没跑完的片再次选中时会先提示进度，可继续上次或从头重来；中断缓存保留 7 天。

**外挂字幕** — 可选在视频同目录另写一份 `.srt`（双语 / 纯中文 / 纯日文）。

**字幕校对** — 对成品 MKV 逐条核对并修改文字，改完重新封装回原文件并同步外挂 srt。

本地引擎模式下全流程离线：除了下载翻译模型，不产生任何网络请求。切到 API 翻译时，请求只发往你自己填的地址。

## 系统要求

- Windows 10 / 11，64 位
- 内存 8GB 以上（16GB 更稳）
- 磁盘：安装约 1.6GB，加翻译模型再占 3.9~8.8GB
- 显卡可选。有独显会快很多，没有也能跑（CPU）

## 安装

从 [Releases](../../releases) 下载 `Onkoku-x.y.z-Setup.exe`，双击安装。安装包约 0.9GB，里面已经带了语音识别模型，装完就能做日语字幕。

首次打开如果没装翻译模型，不会自动下载。要做翻译时去设置页的翻译引擎卡片点「切换模型」，弹窗里按显存标了「推荐」，点对应那档的「下载」即可。

## 使用

**一键出片**：首页点「选择视频并开始」，跑完在视频旁边得到 `原文件名.ja.zh.mkv`。横幅上有一条总进度，下面两张卡分别显示识别和翻译各自的进度。

**批量队列**：文件对话框支持多选，也可以把多部视频直接拖进工作台。它们按顺序一部部跑：工作台有队列卡片；02 / 03 两页的 OUTPUT 区在批量时换成双栏看板——左边「等待队列」（正在跑的那部排最上面，带进度条和百分比，后面是排队的），右边「已完成」（成功绿色、失败整行红字并带原因）。某部失败不影响后面的，跑完会弹系统通知汇总结果。中途点「取消队列」会停掉当前和剩下的。

**续传提示**：上次没跑完的片（取消 / 失败 / 断电），再次选择或拖进来时会先弹窗列出每部做到哪了（如「识别 700 / 1066 个片段」「翻译 340 / 1105 条」），可以选「继续上次」「从头重来」或取消。继续就接着断点跑，重来会清掉那部片留下的临时缓存。没跑完的缓存保留 **7 天**（按目录内最新文件算）：超过后下次打开界面或开始任务时自动清掉；正在跑的不会动，进程已退出的冲突临时目录立即清。

**外挂字幕**：设置页 OUTPUT 里「外挂字幕」四选：关闭 / 双语 / 纯中文 / 纯日文（默认双语）。出片时在视频同目录额外写一份 `.srt`：双语 = `片名.ja.zh.srt`、纯中文 = `片名.zh.srt`、纯日文 = `片名.ja.srt`。02 页只产日语字幕，选非关闭时写 `片名.ja.srt`。

**字幕校对**：左侧「字幕校对」页，选或拖入成品 MKV。双语成品逐条列出「日文原文 + 中文译文」，02 页的日语成品只列日文；选中一条在下方改文字，支持搜索、只看已修改、还原本条 / 全部。点「保存并重新封装」把改后的字幕重新封回原 MKV（音视频不重编码，只换字幕轨），并同步同目录已存在的外挂 srt。只改文字，不改时间轴、不增删条目。

只想做其中一步的话：

1. 左侧选「日语字幕」，点选择视频
2. 点「开始处理」，等进度条走完
3. 结果在视频旁边，文件名是 `原文件名.ja.mkv`

翻译同理：选一个 `.ja.mkv`，输出 `.ja.zh.mkv`。已经出好的片想改字幕文字，就选左侧「字幕校对」。

支持输入格式：mp4 / mkv / avi / mov / webm / flv。

## 翻译模型

程序按显存推荐一档，但**只是建议**——三档都能选，也可以自己准备模型。

| 硬件 | 模型 | 大小 |
|---|---|---|
| 显存 < 8GB | Hy-MT3-7B · IQ2 | 3.87 GB |
| 显存 8GB | Hy-MT3-7B · Q4_K_M | 5.15 GB |
| 显存 12GB+ | Hy-MT3-7B · Q8_0 | 8.73 GB |

模型来自 HuggingFace 官方仓库 [tencent/Hy-MT3-7B-GGUF](https://huggingface.co/tencent/Hy-MT3-7B-GGUF)，下载后会自动校验 sha256。国内直连不通时会自动切到 `hf-mirror.com`。

1.8B 没有被放进推荐表：它扛不住带上下文的提示词，会复述提示词并且错行。

**想自己准备模型**：任何 `.gguf` 文件丢进下面这个目录，程序会自动识别。

```
%LOCALAPPDATA%\Onkoku\models
```

设置页的翻译引擎卡片显示当前模型，右侧「切换模型」打开弹窗：三档按显存推荐，未下载的点「下载」（下到一半中断过会显示「继续」），装好的选好点「确定」生效；「打开目录」直接打开模型文件夹。

**用 API 翻译**：设置页把引擎切到 API，填地址 / 密钥 / 模型名三样，改完自动保存，不需要点按钮。

地址填到 `/v1/chat/completions` 为止，走 OpenAI 兼容协议。旁边的「测试连接」会发一条最小请求试一下：通了显示耗时，没通直接告诉你原因（HTTP 状态码、连不上、返回的不是 JSON、模型名没填）。改任何一个输入框，上一次的测试结果会自动清掉。

API 模式下地址或模型名没填时，会在进入翻译步骤时报错提示；识别结果有缓存，补填后再跑不会重新识别。

## 构建

需要 Python 3.13 和 [Inno Setup 6](https://jrsoftware.org/isinfo.php)。

```bash
pip install -r requirements.txt
python build.py                # 程序 + 安装包
python build.py --app-only     # 只打程序（快，20 秒）
python build.py --console      # 带控制台的调试版
```

构建前需要准备好两样东西，都不在仓库里：

### `runtime/`

放在项目根目录，包含三个外部运行时：

```
runtime/
├── ffmpeg/ffmpeg.exe
├── llama/            llama.cpp 的 Windows x64 构建（含 llama-server.exe 和 DLL）
└── whisper/          whisper.cpp 的 Windows x64 构建（whisper-cli.exe、whisper-vad-speech-segments.exe、DLL）
```

推荐来源：

- ffmpeg：[gyan.dev](https://www.gyan.dev/ffmpeg/builds/) 的 `full_build` 版本（见下方「许可证」说明）
- llama.cpp / whisper.cpp：各自 GitHub Releases 的 Windows x64 预编译包

`build.py` 找不到 `runtime/` 时会退回 `%LOCALAPPDATA%\Onkoku\runtime`（已安装程序的运行时），也可以用 `--runtime <路径>` 指定。

### `models/`

```
models/
├── ggml-ja-1.5b-q4_0.bin       whisper 日语特化模型（q4_0），约 0.89GB
└── ggml-silero-v6.2.0.bin      Silero VAD，约 0.9MB
```

前者是把 whisper large-v3 蒸馏到日语上的 1.5B 版本（q4_0 量化，实测比 large-v3-turbo 更适合日语对白），后者来自 [ggml-org/whisper-vad](https://huggingface.co/ggml-org/whisper-vad)。

这两个文件会打进安装包，所以体积下不来。

## 目录结构

```
app.py            统一入口，正常启动界面，--internal-run 时执行流水线脚本
version.py        版本号唯一来源，界面和安装包都从它读
paths.py          路径解析（打包前后、自带资产、用户目录）
models_setup.py   翻译模型的检测、下载、硬件推荐

main.py           流水线调度
transcribe.py     ffmpeg 提音频 → Silero VAD 分段 → whisper 识别
srt_builder.py    SudachiPy 分词 → 断句 → 去重 → 生成 SRT
bilingual.py      把日中两条字幕合成为一条双语轨
mux.py            ffmpeg 封装 MKV
translate.py      调本地 llama-server 或 API 翻译
subs_export.py    外挂字幕导出（出片时在视频旁写 srt）

qtui/             Qt 界面（window / pages / editor + subedit / pipeline / queue / resume / settings 等）
tools/checks/     界面与字幕读写的回归检查
docs/mac-handover.md  mac 侧适配说明（跨平台要改的几处）
build.py          一键打包
installer/        Inno Setup 脚本
run-dev.bat       源码启动（设好运行库路径再跑 app.py，不用装）
```

打包后的流水线脚本是以数据文件形式随包分发的，由 `app.py --internal-run <脚本>` 用 `runpy` 执行。这意味着 PyInstaller 不会分析它们的依赖，`onkoku.spec` 里用 `ast` 扫描脚本的 import 自动生成 `hiddenimports`。

## 检查

界面与字幕读写的回归检查，不依赖 pytest，每个脚本自己跑自己判，失败返回非零。

```bash
python tools/checks/run_all.py            # 11 个检查，约 20 秒
python tools/checks/run_all.py states     # 只跑名字里带 states 的
```

覆盖：五个页面能开能切、按钮启用与运行中锁定、一键出片的进度怎么拆给两页、成功 / 失败 / 取消三条收尾、拖拽接受与拒绝、API 探测、单实例锁、续传检测与缓存清理、外挂字幕导出、字幕校对（读取 / 改字 / 重新封装 / 同步外挂）。

```bash
python tools/checks/e2e_oneshot.py <视频>  # 真跑一次完整流水线
```

会核对产物是否存在、字幕轨数量对不对。**要 runtime 和模型就位**，跑长片比较慢（36 分钟的片子约 8 分钟）。

想保留临时中间文件排查长片问题，先设环境变量 `ONKOKU_KEEP_TEMP=1` 再启动（界面或命令行都行）：跑完会留下 `audio.wav`、逐窗口识别结果、字幕 srt；正常跑会自动清理。

## 第三方组件

| 组件 | 用途 | 许可 |
|---|---|---|
| [whisper.cpp](https://github.com/ggerganov/whisper.cpp) | 语音识别 | MIT |
| [whisper-ja-1.5B](https://huggingface.co/efwkjn/whisper-ja-1.5B) | 识别模型（日语特化蒸馏版，本项目用 q4_0 量化） | 基于 Whisper，见仓库 |
| [Silero VAD](https://github.com/snakers4/silero-vad) | 语音活动检测 | MIT |
| [llama.cpp](https://github.com/ggerganov/llama.cpp) | 本地推理 | MIT |
| [SudachiPy](https://github.com/WorksApplications/SudachiPy) | 日语分词 | Apache-2.0 |
| [Hunyuan-MT3](https://huggingface.co/tencent/Hy-MT3-7B-GGUF) | 翻译模型 | Apache-2.0（由用户按需下载，不随本仓库分发） |
| [ffmpeg](https://ffmpeg.org/) | 音视频处理 | GPL-3.0 |

**关于 ffmpeg**：安装包里带的是 `gyan.dev full_build`，属于 GPL-3.0 构建（`--enable-gpl --enable-version3`）。本项目自身也是 GPL-3.0，两者兼容，不需要换成 LGPL 版本。

## 许可证

本项目采用 [GNU General Public License v3.0](LICENSE)。

可以自由使用、修改、分发，包括商业用途。分发修改后的版本时，需要以同样的许可证公开源代码。

### 第三方组件的源码

GPL 要求分发二进制时能获取到对应组件的源码，各组件出处如下：

| 组件 | 源码 / 获取方式 |
|---|---|
| ffmpeg 9.0.1 full_build | [ffmpeg.org](https://ffmpeg.org/download.html)，本包用的是 [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) 的构建 |
| llama.cpp | <https://github.com/ggerganov/llama.cpp> |
| whisper.cpp | <https://github.com/ggerganov/whisper.cpp> |
| SudachiPy / sudachidict_core | <https://github.com/WorksApplications/SudachiPy>（Apache-2.0，与 GPL-3.0 兼容） |

模型文件（whisper、Hy-MT3）是数据而非代码，不受 GPL 约束，各自的许可证见上面的组件表。

## 常见问题

**装完打开提示「字幕模型未安装」** — 安装过程可能被中断，重新运行安装包修复。

**处理到一半报「没有检测到语音区域」** — 视频没有可识别的人声，可能是纯音乐、静音，或者音轨本身就是空的。

**杀软报毒** — PyInstaller 打包的程序常被误报，加信任即可。

**翻译很慢** — 先看设置页的硬件信息里后端是不是 Vulkan。显示 CPU 说明没吃到显卡；是 Vulkan 但仍然慢，多半是显存被别的程序占了（模型要 5GB 左右），关掉浏览器，或者换推荐表里最低的 IQ2 档（约 3.9GB）。

**升级后桌面图标还是旧的** — Windows 图标缓存没失效。覆盖安装时 exe 路径没变，shell 会继续用缓存里的旧图标。命令行跑一次 `ie4uinit.exe -show` 即可；1.1.0 之后的安装包在装完时会自动通知 shell 刷新，不会再有这个问题。

**跑完了没听到通知** — 系统通知走的是托盘气泡，如果 Windows 把通知关了（设置 → 系统 → 通知），就只剩下提示音和任务栏闪烁。双击托盘里的 Onkoku 图标可以把窗口拉回前台。

**打开第二个窗口提示「已经在运行」** — 这是故意的。两个实例会抢同一个临时目录和 llama-server 的固定端口，第二个会直接退出。切回已经打开的那个窗口即可。

**字幕校对保存时提示「被占用」** — 成品 MKV 正被播放器或别的程序打开。关掉播放器后再点「保存并重新封装」，修改还在窗口里，不会丢。

**字幕校对改完了，旁边外挂 srt 没变** — 保存只同步同目录里已经存在的 `.zh.srt` / `.ja.zh.srt` / `.ja.srt`，不会新建。如果设置里的外挂字幕是「关闭」，或者那些 srt 不在视频旁边，就只更新 MKV 内嵌字幕。

**没跑完的临时文件占盘** — 中断任务留下的缓存保留 7 天，打开界面或开始任务时会自动清掉过期的，正在跑的不会被清。想立刻腾空间，可以关掉应用后删 `%LOCALAPPDATA%\Onkoku\temp` 里对应的目录。
