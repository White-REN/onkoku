"""统一的路径解析与子进程启动。

同一套代码要同时满足两种运行方式：

1. 源码运行：``python gui.py`` / ``python app.py``，脚本是磁盘上的 .py 文件。
2. 打包运行：PyInstaller 产出的 exe，脚本以数据文件形式随包分发。

两者的区别只有「只读资源在哪」和「怎么拉起子进程」，其余路径一律指向
``%LOCALAPPDATA%\\Onkoku``，保证装到 Program Files 之后仍然可写。
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


FROZEN = getattr(sys, "frozen", False)

if FROZEN:
    # onefile 模式解压到临时目录，onedir 模式是 exe 同级目录下的 _internal
    RESOURCE_DIR = Path(
        getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent)
    )
    # exe 所在目录。runtime/ 和 models/ 这类「程序自带的大块资产」放在这里，
    # 而不是 _internal 里面——安装包把她们铺在 {app}\runtime、{app}\models。
    APP_DIR = Path(sys.executable).resolve().parent
else:
    RESOURCE_DIR = Path(__file__).resolve().parent
    APP_DIR = RESOURCE_DIR


# ------------------------------------------------------------
# 可写数据目录
# ------------------------------------------------------------

APP_DATA = Path.home() / "AppData" / "Local" / "Onkoku"

# 1.2.0 之前叫 Subtitle Tool，用户数据（含 4.6GB 翻译模型）都在这个目录下
LEGACY_APP_DATA = Path.home() / "AppData" / "Local" / "SubtitleTool"

# 运行库（ffmpeg / llama / whisper）随安装包分发，优先用程序目录里的；
# 开发环境下程序目录没有 runtime/，自动回落到 %LOCALAPPDATA%。
_BUNDLED_RUNTIME = APP_DIR / "runtime"

# 源码运行时的覆盖开关：开发机上 runtime/ 往往在安装目录里
_RUNTIME_OVERRIDE = os.environ.get("ONKOKU_RUNTIME_DIR")

if _RUNTIME_OVERRIDE:
    RUNTIME_DIR = Path(_RUNTIME_OVERRIDE)
else:
    RUNTIME_DIR = (
        _BUNDLED_RUNTIME if _BUNDLED_RUNTIME.exists() else APP_DATA / "runtime"
    )

FFMPEG_DIR = RUNTIME_DIR / "ffmpeg"
LLAMA_DIR = RUNTIME_DIR / "llama"
WHISPER_DIR = RUNTIME_DIR / "whisper"

# 字幕模型（whisper + VAD）随安装包分发
_BUNDLED_MODELS = APP_DIR / "models"
_MODEL_OVERRIDE = os.environ.get("ONKOKU_MODEL_DIR")

if _MODEL_OVERRIDE:
    BUNDLED_MODEL_DIR = Path(_MODEL_OVERRIDE)
else:
    BUNDLED_MODEL_DIR = (
        _BUNDLED_MODELS if _BUNDLED_MODELS.exists() else APP_DATA / "models"
    )

# 翻译模型体积太大，不打进安装包，首次启动时下载到这里
USER_MODEL_DIR = APP_DATA / "models"

TEMP_DIR = APP_DATA / "temp"
CONFIG_FILE = APP_DATA / "config.json"


# ------------------------------------------------------------
# 只读资源
# ------------------------------------------------------------

ASSETS_DIR = RESOURCE_DIR / "assets"
LOGO_PATH = ASSETS_DIR / "logo.png"

FFMPEG_EXE = FFMPEG_DIR / "ffmpeg.exe"
LLAMA_EXE = LLAMA_DIR / "llama-server.exe"
WHISPER_EXE = WHISPER_DIR / "whisper-cli.exe"
WHISPER_VAD_EXE = WHISPER_DIR / "whisper-vad-speech-segments.exe"

VAD_MODEL = BUNDLED_MODEL_DIR / "ggml-silero-v6.2.0.bin"

# 识别模型分两档。两档都是 whisper-ja-1.5B 的量化版：
#   standard：q5_0，1.0GB，速度和原来的 turbo 持平（默认）
#   accurate：q8_0，1.5GB，质量接近未量化版，慢约 40%
# 同一部片子的实测（漏检条数 / 幻听次数）：q5_0 14/3，q8_0 12/3。
TRANSCRIBE_TIERS = {
    "standard": {
        "file": "ggml-ja-1.5b-q5_0.bin",
        "label": "标准",
        "note": "速度快，显存占用小",
    },
    "accurate": {
        "file": "ggml-ja-1.5b-q8_0.bin",
        "label": "高精度",
        "note": "漏检更少，慢约 40%",
    },
}

WHISPER_MODEL = BUNDLED_MODEL_DIR / TRANSCRIBE_TIERS["standard"]["file"]

DEFAULT_TRANSCRIBE_TIER = "standard"


def transcribe_tier():
    """读配置里的档位。缺失或配置里那个档位的模型没装，都退回默认档。"""

    tier = DEFAULT_TRANSCRIBE_TIER

    try:
        config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        chosen = str(config.get("transcription", {}).get("tier", tier))
        if chosen in TRANSCRIBE_TIERS:
            tier = chosen
    except (OSError, ValueError):
        pass

    if not transcribe_model(tier).exists():
        return DEFAULT_TRANSCRIBE_TIER

    return tier


def transcribe_model(tier=None):
    """档位对应的模型文件。不传就按配置走。"""

    if tier is None:
        tier = transcribe_tier()

    entry = TRANSCRIBE_TIERS.get(tier) or TRANSCRIBE_TIERS[DEFAULT_TRANSCRIBE_TIER]
    return BUNDLED_MODEL_DIR / entry["file"]


def transcribe_model_installed(tier):
    entry = TRANSCRIBE_TIERS.get(tier)
    return bool(entry) and (BUNDLED_MODEL_DIR / entry["file"]).exists()

PIPELINE_SCRIPTS = (
    "main.py",
    "transcribe.py",
    "srt_builder.py",
    "mux.py",
    "translate.py",
)


def migrate_data_dir():
    """把旧版（Subtitle Tool）的用户数据搬到 Onkoku 下。

    翻译模型 4.6GB，重下代价太大，所以优先整目录改名——同一个卷上是瞬时的。
    跨卷 / 被占用时退回逐项复制，已经存在的文件不覆盖。
    """
    if APP_DATA.exists() or not LEGACY_APP_DATA.exists():
        return

    try:
        LEGACY_APP_DATA.rename(APP_DATA)
        return
    except OSError:
        pass

    try:
        APP_DATA.mkdir(parents=True, exist_ok=True)

        for item in LEGACY_APP_DATA.iterdir():
            target = APP_DATA / item.name

            if target.exists():
                continue

            if item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True)
            else:
                shutil.copy2(item, target)
    except OSError:
        pass


def ensure_dirs():
    """启动时把可写目录补齐。"""
    migrate_data_dir()

    for path in (APP_DATA, TEMP_DIR, USER_MODEL_DIR):
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass


def script_path(script):
    return RESOURCE_DIR / script


# CREATE_NO_WINDOW：0x08000000。打包后的 GUI 本身没有控制台，任何控制台子进程
# （python 脚本、ffmpeg、whisper-cli、llama-server）被拉起时 Windows 都会新建
# 一个黑窗口。必须显式关掉，否则整条流水线会一路弹终端。
CREATE_NO_WINDOW = 0x08000000


def quiet_flags():
    """给 subprocess 用的 creationflags，Windows 上禁止弹控制台窗口。"""
    if os.name != "nt":
        return 0
    return getattr(subprocess, "CREATE_NO_WINDOW", CREATE_NO_WINDOW)


def kill_tree(pid):
    """连子进程一起杀掉。

    llama-server / whisper-cli / ffmpeg 都是 main.py 的孙进程。只 terminate
    父进程的话它们会变成孤儿：翻译引擎不退出，4.6GB 模型就一直占着显存，
    下次启动要么抢不到显存要么撞端口。taskkill /T 按进程树收，Windows 上
    这是最省事也最可靠的办法。
    """
    if not pid or os.name != "nt":
        return

    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True,
            creationflags=quiet_flags(),
        )
    except OSError:
        pass


def script_command(script, *args):
    """构造启动流水线脚本的命令行。

    打包后 ``sys.executable`` 是 exe 自己，直接拼脚本路径会变成「再开一个
    GUI」，所以走 ``--internal-run`` 分派；仍然起独立进程，某一步崩掉不会
    连带界面一起挂。
    """
    tail = [str(arg) for arg in args]

    if FROZEN:
        return [sys.executable, "--internal-run", script] + tail

    return [sys.executable, str(RESOURCE_DIR / script)] + tail


def migrate_config():
    """把旧版本放在程序目录里的 config.json 搬到 APP_DATA。"""
    if CONFIG_FILE.exists():
        return

    legacy = RESOURCE_DIR / "config.json"
    if not legacy.exists() or legacy == CONFIG_FILE:
        return

    try:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_bytes(legacy.read_bytes())
    except OSError:
        pass
