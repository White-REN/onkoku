"""一键打包：PyInstaller 出 onedir，再用 Inno Setup 编译安装包。

用法：
    python build.py                  # 完整构建（程序 + 安装包）
    python build.py --app-only       # 只打程序，跳过安装包
    python build.py --console        # 打带控制台的调试版
    python build.py --skip-models    # 安装包里不含字幕模型（调试用，快很多）
    python build.py --iscc D:\\ISCC.exe

产物：
    dist/Onkoku/                           程序本体
    installer/output/Onkoku-x.y.z-Setup.exe
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from version import APP_VERSION

ROOT = Path(__file__).resolve().parent
SPEC = ROOT / "onkoku.spec"
DIST = ROOT / "dist" / "Onkoku"
ISS = ROOT / "installer" / "onkoku.iss"
RUNTIME = ROOT / "runtime"
MODELS = ROOT / "models"
OUTPUT_DIR = ROOT / "installer" / "output"

ISCC_CANDIDATES = [
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
]


def log(message):
    print(f"[build] {message}", flush=True)


def find_iscc(explicit=None):
    if explicit:
        path = Path(explicit)
        if path.is_file():
            return path
        raise SystemExit(f"指定的 ISCC 不存在：{path}")

    for path in ISCC_CANDIDATES:
        if path.is_file():
            return path

    raise SystemExit(
        "找不到 Inno Setup 的 ISCC.exe。\n"
        "装一个：winget install JRSoftware.InnoSetup\n"
        "或者用 --iscc 指定路径。"
    )


def resolve_runtime(explicit=None):
    r"""找到 runtime/（ffmpeg + llama + whisper）。

    优先项目根目录；开发机上它通常在 %LOCALAPPDATA%\Onkoku\runtime，
    那就退回那里，免得每次都要拷一份。
    """
    if explicit:
        path = Path(explicit)
        if not path.is_dir():
            raise SystemExit(f"指定的 runtime 目录不存在：{path}")
        return path

    if RUNTIME.is_dir():
        return RUNTIME

    # 开发机上运行库通常在用户目录；1.2.0 改名后新目录优先，旧目录兜底。
    # 都找不到时，用已安装程序里的那份（内容就是上次打进去的，完全一致）。
    local = Path(os.environ.get("LOCALAPPDATA", ""))

    for candidate in (
        local / "Onkoku" / "runtime",
        local / "SubtitleTool" / "runtime",
        local / "Programs" / "Onkoku" / "runtime",
    ):
        if candidate.is_dir():
            log(f"项目里没有 runtime/，改用 {candidate}")
            return candidate

    raise SystemExit(
        "找不到 runtime/（ffmpeg / llama / whisper）。\n"
        "把它放到项目根目录，或者用 --runtime 指定路径。\n"
        "获取方式见 README 的「构建」一节。"
    )


def check_models():
    """安装包里要带 whisper 模型，缺了就别往下走。"""
    needed = ["ggml-ja-1.5b-q4_0.bin", "ggml-silero-v6.2.0.bin"]
    missing = [name for name in needed if not (MODELS / name).exists()]
    if missing:
        raise SystemExit(
            f"models/ 里缺少：{'、'.join(missing)}\n"
            "这两个文件会打进安装包，见 README 的「构建」一节。"
        )


def clean_dist():
    """把上一次的产物挪开，而不是删掉。

    两个坑都是实测踩出来的：
    1. 直接 rmtree 会触发批量删除拦截，而且是被直接杀进程——连 except 都进不去
    2. 改名偶尔报 WinError 5：刚写完的目录正被 Defender / 索引器扫描，
       等一两秒就放开，所以要重试

    备份必须放在同一个卷上（Windows 跨盘符 rename 必定 WinError 17），
    所以放 dist/_bak，只留最近 1 份。
    """
    if not DIST.exists():
        return

    backup_root = DIST.parent / "_bak"
    backup_root.mkdir(parents=True, exist_ok=True)
    target = backup_root / f"Onkoku-{time.strftime('%m%d-%H%M%S')}"

    for attempt in range(4):
        try:
            DIST.rename(target)
            log(f"旧产物已移到 {target}")
            break
        except OSError as exc:
            if attempt < 3:
                time.sleep(2)
                continue

            # 还是不行就退到同目录改名，至少别挡构建
            stale = DIST.with_name(f"_stale_{time.strftime('%m%d-%H%M%S')}")

            try:
                DIST.rename(stale)
                log(f"改名到 {stale.name}（{exc.strerror}）")
            except OSError as inner:
                raise SystemExit(f"旧产物既移不走也改不了名：{DIST}\n{inner}")

    _prune_backups(backup_root, keep=1)
    _prune_backups(DIST.parent, keep=0, prefix="_stale_")


def _prune_backups(root, keep=2, prefix=""):
    """尽力清理旧备份。放在子进程里做：被拦只死子进程，不影响构建。"""
    try:
        # 按修改时间排，不能按名字：名字里有 MMdd-HHMMSS 和手动的 2131 两种格式，
        # 字典序会把刚生成的当成最旧的删掉
        folders = sorted(
            (p for p in root.iterdir() if p.is_dir() and p.name.startswith(prefix or "")),
            key=lambda p: p.stat().st_mtime,
        )
    except OSError:
        return

    for old in folders[:-keep] if keep else folders:
        try:
            subprocess.run(
                [sys.executable, "-c",
                 "import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)",
                 str(old)],
                capture_output=True,
                timeout=120,
            )
        except (OSError, subprocess.SubprocessError):
            pass


def build_app(console=False):
    env = os.environ.copy()
    env["ST_CONSOLE"] = "1" if console else "0"

    log(f"PyInstaller 打包中（{'调试版，带控制台' if console else '正式版'}）…")
    started = time.time()

    result = subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", str(SPEC)],
        cwd=str(ROOT),
        env=env,
    )

    if result.returncode != 0:
        raise SystemExit("PyInstaller 失败，见上面的日志。")

    size = sum(p.stat().st_size for p in DIST.rglob("*") if p.is_file())
    log(f"程序打包完成：{DIST}  ({size / 1024 / 1024:.0f} MB, {time.time() - started:.0f}s)")


def build_installer(iscc=None, runtime_src=None):
    """编译安装包。

    字幕模型（1.6GB）打在里面，所以这一步要几分钟——大部分时间花在压缩
    whisper 模型上。改代码时如果只想验证程序本身，用 --app-only。
    """
    iscc = find_iscc(iscc)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    for old in OUTPUT_DIR.glob("*.exe"):
        old.unlink(missing_ok=True)

    log(f"编译安装包（{ISS.name}）…")
    started = time.time()

    runtime = resolve_runtime(runtime_src)
    result = subprocess.run(
        # 不要在值里自带引号：subprocess 会把它转义成 \"，Inno 收到的就是坏路径
        [str(iscc), f"/DRuntimeSrc={runtime}", f"/DAppVersion={APP_VERSION}", str(ISS)],
        cwd=str(ROOT),
    )
    if result.returncode != 0:
        raise SystemExit("安装包编译失败，见上面的日志。")

    setups = sorted(OUTPUT_DIR.glob("*.exe"), key=lambda p: p.stat().st_mtime)
    if not setups:
        raise SystemExit(f"没找到安装包，检查 {OUTPUT_DIR}")

    setup = setups[-1]
    size = setup.stat().st_size / 1024 / 1024 / 1024
    log(f"安装包完成：{setup.name}  ({size:.2f} GB, {time.time() - started:.0f}s)")
    return setup


def main():
    parser = argparse.ArgumentParser(description="打包 Onkoku")
    parser.add_argument("--app-only", action="store_true", help="只打程序，不编译安装包")
    parser.add_argument("--console", action="store_true", help="打带控制台的调试版")
    parser.add_argument("--iscc", help="ISCC.exe 路径")
    parser.add_argument("--runtime", help="runtime 目录（ffmpeg / llama / whisper）")
    args = parser.parse_args()

    clean_dist()
    build_app(console=args.console)

    if args.app_only:
        log("跳过安装包（--app-only）")
        return

    check_models()
    build_installer(iscc=args.iscc, runtime_src=args.runtime)


if __name__ == "__main__":
    main()
