"""统一的路径解析与子进程启动。

同一套代码要同时满足两种运行方式：

1. 源码运行：``python gui.py`` / ``python app.py``，脚本是磁盘上的 .py 文件。
2. 打包运行：PyInstaller 产出的 exe，脚本以数据文件形式随包分发。

两者的区别只有「只读资源在哪」和「怎么拉起子进程」，其余路径一律指向
``%LOCALAPPDATA%\\Onkoku``，保证装到 Program Files 之后仍然可写。
"""

import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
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

TEMP_ROOT = APP_DATA / "temp"

# transcribe.py / translate.py 是独立进程，认领到的目录靠环境变量传下去，
# 否则它们会照旧写默认的 temp/shared，和主进程对不上。
TEMP_DIR = Path(os.environ.get("ONKOKU_TEMP_DIR") or (TEMP_ROOT / "shared"))
CONFIG_FILE = APP_DATA / "config.json"


def _pid_alive(pid):
    """判断进程还在不在。用于立刻接管崩溃进程留下的锁。"""

    if pid <= 0:
        return False

    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    kernel32 = ctypes.windll.kernel32
    query = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
    handle = kernel32.OpenProcess(query, False, pid)

    if not handle:
        return False

    try:
        code = ctypes.c_ulong()
        STILL_ACTIVE = 259
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return bool(ok) and code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _acquire_lock(lock, stale_hours=6):
    """占住一把锁文件。已被占用且不超时，返回 False。"""

    for _ in range(2):
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            # 先看锁的持有者还在不在——崩溃退出的进程要能被立刻接管，
            # 否则得等 6 小时，那期间所有任务都只能退到带 pid 的目录。
            try:
                owner = int(lock.read_text(encoding="utf-8").strip() or 0)
            except (OSError, ValueError):
                owner = 0

            if owner and not _pid_alive(owner):
                try:
                    lock.unlink()
                except OSError:
                    return False
                continue

            try:
                age = time.time() - lock.stat().st_mtime
            except OSError:
                return False

            if age > stale_hours * 3600:
                try:
                    lock.unlink()
                except OSError:
                    return False
                continue

            return False
        else:
            with os.fdopen(handle, "w", encoding="utf-8") as fh:
                fh.write(str(os.getpid()))
            return True

    return False


def claim_temp_dir(kind):
    """给这次运行认领一个临时目录。

    同一个任务类型默认共用 temp/<kind>，这样翻译失败后重跑能接着上次的
    中间结果；如果那个目录已经被另一个进程占了，就退到 temp/<kind>-<pid>，
    避免两条流水线互相删对方文件（转录删目录时把翻译正在写的字幕轨一起删掉，
    实测就是这样炸的）。
    """

    TEMP_ROOT.mkdir(parents=True, exist_ok=True)

    lock = TEMP_ROOT / f"{kind}.lock"
    base = TEMP_ROOT / kind

    folder = base if _acquire_lock(lock) else TEMP_ROOT / f"{kind}-{os.getpid()}"
    folder.mkdir(parents=True, exist_ok=True)

    global TEMP_DIR
    TEMP_DIR = folder
    os.environ["ONKOKU_TEMP_DIR"] = str(folder)
    _refresh_temp_globals()

    return folder


def _refresh_temp_globals():
    """把已导入模块里缓存的临时路径指到新目录。

    transcribe / srt_builder 在 import 时就把 TEMP、AUDIO 这些常量算好了，
    而认领目录发生在流程开始时（import 之后），不刷新的话它们还在往旧目录写。
    """

    module = sys.modules.get("transcribe")

    if module is not None and hasattr(module, "TEMP"):
        module.TEMP = TEMP_DIR
        module.AUDIO = TEMP_DIR / "audio.wav"
        module.WHISPER_DIR = TEMP_DIR / "whisper"

    module = sys.modules.get("srt_builder")

    if module is not None and hasattr(module, "WHISPER_DIR"):
        module.WHISPER_DIR = TEMP_DIR / "whisper"


def release_temp_dir(kind, folder, keep=False):
    """放掉认领的目录。keep=True 时保留中间文件（供重跑续上）。"""

    global TEMP_DIR

    lock = TEMP_ROOT / f"{kind}.lock"

    # ONKOKU_KEEP_TEMP=1 时保留中间文件：长片排查（哪一步出的问题、
    # 切窗口对不对）要用，正常跑不受影响
    if not keep and not os.environ.get("ONKOKU_KEEP_TEMP"):
        # 清理只是收尾，失败了也不该把已经成功的任务判成失败
        # （实测遇到过：删 181 个临时文件时被外部策略拦下，抛的不是 OSError，
        #  结果产物都出来了却报"失败"）
        try:
            shutil.rmtree(folder)
        except Exception as exc:
            # 不阻断任务，但要留痕：完全吞掉会让"临时目录越积越多"变成无头案
            print("[paths] 清理临时目录失败：%s (%s)" % (folder, type(exc).__name__),
                  file=sys.stderr)

    try:
        if lock.exists() and lock.read_text(encoding="utf-8").strip() == str(os.getpid()):
            lock.unlink()
    except Exception:
        pass

    # 别让后续子进程继承一个已经不存在的目录
    if os.environ.get("ONKOKU_TEMP_DIR") == str(folder):
        os.environ.pop("ONKOKU_TEMP_DIR", None)

    TEMP_DIR = Path(os.environ.get("ONKOKU_TEMP_DIR") or (TEMP_ROOT / "shared"))


# 中断任务留下的续传缓存保留多久：7 天没动就清掉。
# 超过这个时间，用户基本不会再回来续；而 audio.wav 一小时就 ~115MB，
# 一条两小时的片子残留能占 200MB 以上。
RESUME_KEEP_DAYS = 7


def _newest_mtime(folder):
    """目录里最新文件的 mtime。

    不能只看目录本身的 mtime：往 whisper/ 里写窗口文件改的是子目录的
    mtime，上层 transcribe/ 不动。
    """
    newest = 0.0

    try:
        newest = folder.stat().st_mtime
    except OSError:
        pass

    for path in folder.rglob("*"):
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:
            continue

    return newest


def _lock_owner_alive(lock):
    try:
        pid = int(lock.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return False

    return bool(pid) and _pid_alive(pid)


def _claimed_temp_names():
    """当前有活进程持有的临时目录名（不含带 pid 后缀的冲突目录）。"""
    claimed = set()

    for lock in TEMP_ROOT.glob("*.lock"):
        if _lock_owner_alive(lock):
            claimed.add(lock.stem)

    return claimed


def _is_active_temp_dir(name, claimed):
    if name in claimed:
        return True

    # 冲突退让目录：<kind>-<pid>，pid 还活着就说明在用
    kind, sep, pid_text = name.rpartition("-")

    if sep and pid_text.isdigit() and kind:
        return _pid_alive(int(pid_text))

    return False


def sweep_stale_temp(days=RESUME_KEEP_DAYS):
    """清掉超过 days 天没动过的中断任务缓存（续传用的临时目录）。

    - 按「目录内最新文件」的 mtime 判断，而不是目录本身的
    - 有活进程持锁的目录不碰（正在跑的任务）
    - 顺带删掉锁主已经不存在的僵尸 .lock 和过期的散落文件（如旧日志）
    """
    if not TEMP_ROOT.exists():
        return

    cutoff = time.time() - days * 86400
    claimed = _claimed_temp_names()

    for entry in list(TEMP_ROOT.iterdir()):
        try:
            if entry.is_dir():
                if _is_active_temp_dir(entry.name, claimed):
                    continue

                # 冲突退让目录 <kind>-<pid>：owner 进程已经不在了，
                # 续传永远用不到它（续传只认 temp/<kind>）→ 立即清，不等 TTL
                kind, sep, pid_text = entry.name.rpartition("-")

                if sep and pid_text.isdigit() and kind and not _pid_alive(int(pid_text)):
                    shutil.rmtree(entry, ignore_errors=True)
                    continue

                if _newest_mtime(entry) <= cutoff:
                    shutil.rmtree(entry, ignore_errors=True)
                continue

            if not entry.is_file():
                continue

            if entry.suffix == ".lock":
                if not _lock_owner_alive(entry):
                    entry.unlink()
                continue

            if entry.stat().st_mtime <= cutoff:
                entry.unlink()

        except OSError:
            continue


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

# 只保留一档。实测 q4_0 在两段独立素材上的漏检都比 q5_0 / q8_0 少，
# 体积最小（0.83GB）、CPU 编码也最快（11.9 秒 vs 20.8 / 13.1），
# 而三者的差距都在测量噪声量级——分档分不出口子，就不做假的阶梯。
TRANSCRIBE_TIERS = {
    "standard": {
        "file": "ggml-ja-1.5b-q4_0.bin",
        "label": "标准",
        "note": "1.5B 日语特化 · q4_0 量化",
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

    # -u：让子进程的 print 立刻落到管道里。不加的话阶段标记会卡在缓冲区，
    # 界面上的流程阶段一直不动（GUI 启动的子进程是管道，不是终端）。
    return [sys.executable, "-u", str(RESOURCE_DIR / script)] + tail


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
