from pathlib import Path
import os
import socket
import subprocess
import sys
import shutil
import json

import paths
import models_setup
import subs_export

ROOT = paths.RESOURCE_DIR

APP_DATA = paths.APP_DATA
TEMP_DIR = paths.TEMP_DIR

FFMPEG = paths.FFMPEG_EXE
LLAMA_SERVER = paths.LLAMA_EXE

CONFIG_FILE = paths.CONFIG_FILE


def load_config():

    if not CONFIG_FILE.exists():
        raise FileNotFoundError(
            f"找不到配置文件：{CONFIG_FILE}"
        )

    with CONFIG_FILE.open(
        "r",
        encoding="utf-8"
    ) as f:
        return json.load(f)



def get_translation_model():

    config = load_config()

    model_name = (
        config["translation"]["model"]
    )

    model_path = (
        paths.USER_MODEL_DIR
        / model_name
    )

    if model_path.exists():
        return model_path

    # 配置里记的模型文件没了（换了推荐档位、或者用户手工删了）：
    # 退到目录里体积最大的那个，而不是直接报错——大模型的质量一般更好，
    # 而且用户能感知到的行为是「接着能跑」，不是「打不开」
    fallback = sorted(
        (
            path for path in paths.USER_MODEL_DIR.glob("*.gguf")
            if path.is_file()
        ),
        key=lambda path: path.stat().st_size,
        reverse=True,
    )

    if fallback:
        print(
            f"配置里的模型不存在：{model_name}，改用 {fallback[0].name}"
        )
        return fallback[0]

    raise FileNotFoundError(
        f"找不到翻译模型：{model_path}"
    )


# ============================================================
# Basic
# ============================================================

def find_free_port():
    """让系统分配一个空闲端口。

    写死 8080 有个坑：用户机器上开着代理、Docker 或残留的 llama-server 时，
    健康检查会连上别人的服务并显示「引擎已就绪」，随后每个翻译请求都发错地方。
    whisper-server 那边早就改成动态端口了，llama 这段一直漏着。
    """

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


LLAMA_LOG = paths.TEMP_ROOT / "llama-server.log"

# 翻译用的上下文长度。显存紧张时会自动降到 2048
LLAMA_CTX = 4096

# 权重之外的开销：KV cache 512 + 计算缓冲 120 + host 36，实测约 670 MiB
CTX_OVERHEAD_4096 = 670
CTX_OVERHEAD_2048 = 670 - 256

# Popen 的 stdout 句柄要一直开着，否则子进程写到一半会失败
_LLAMA_LOG_HANDLE = None


def plan_context(free_mib, model_mib):
    """决定这次用多大的上下文，并返回需要提醒用户的话。

    显存不够时 llama.cpp 不会失败，只会少卸载几层跑 CPU——速度掉到 CPU 水平
    而且只在日志里留一行。所以启动前先算一遍：不够就先缩上下文，再不够就明说。
    """

    notes = []

    if free_mib is None:
        return LLAMA_CTX, notes

    need = model_mib + CTX_OVERHEAD_4096

    if free_mib >= need:
        return 4096, notes

    need_2k = model_mib + CTX_OVERHEAD_2048

    notes.append(
        f"可用显存 {free_mib} MiB，4096 上下文需要约 {need:.0f} MiB"
    )

    if free_mib >= need_2k:
        notes.append("先把上下文降到 2048（省 256 MiB）再启动")
        return 2048, notes

    notes.append(
        f"降到 2048 也需要约 {need_2k:.0f} MiB，仍然不够"
    )
    notes.append("本次很可能有一部分层跑在 CPU 上，翻译会明显变慢")
    notes.append("建议关掉占显存的程序（浏览器硬件加速、其他本地模型）后重试")

    return 2048, notes


def _kill_stray_servers():
    """清掉上一轮没退干净的引擎。

    残留的 llama-server 会占着显存，新实例装不下就只能少卸载几层到 GPU，
    速度掉到 CPU 水平（实测差 5 倍），而且**不会报错**，看起来像是「今天慢」。
    """

    try:
        listing = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq llama-server.exe", "/NH"],
            capture_output=True, text=True, errors="replace",
            creationflags=paths.quiet_flags(),
        )

        if "llama-server.exe" not in (listing.stdout or ""):
            return False

        print("发现残留的翻译引擎，先清掉（它会占着显存）")

        subprocess.run(
            ["taskkill", "/F", "/IM", "llama-server.exe"],
            capture_output=True, creationflags=paths.quiet_flags(),
        )

        import time

        time.sleep(1)
        return True

    except Exception:
        return False


def _report_offload():
    """把 GPU 卸载层数报出来。

    llama.cpp 在显存不够时不会报错，只是少卸载几层、剩下的跑 CPU。
    这一行是判断「慢」到底是模型问题还是环境问题的唯一线索。
    """

    import re

    try:
        text = LLAMA_LOG.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return

    match = re.search(r"offloaded (\d+)/(\d+) layers to GPU", text)

    free = re.search(r"(\d+)\s*MiB free", text)

    if match is None:
        print()
        print("⚠ 没读到 GPU 卸载信息——这台机器很可能整机跑在 CPU 上。")
        print("  CPU 翻译 7B 模型会比显卡慢 5~10 倍（一部电影几小时）。")
        print("  如果本机有显卡，检查驱动（NVIDIA 需要 CUDA 版运行库，")
        print("  Intel/AMD 需要 Vulkan 支持）。")
        print()
        return

    done, total = int(match.group(1)), int(match.group(2))

    detail = f"，启动时可用显存 {free.group(1)} MiB" if free else ""

    print(f"GPU 卸载：{done}/{total} 层{detail}")

    if done < total:
        print()
        print("⚠ 显存不足，只卸载了一部分层到 GPU，翻译会明显变慢。")
        print("  关掉占显存的程序（浏览器硬件加速、其他本地模型）后重试。")


def _spawn_llama_server(translation_model, device_id, port):

    command = [
        str(LLAMA_SERVER),

        "-m",
        str(translation_model),

        "--host", "127.0.0.1",

        "--port", str(port),

        "--jinja",

        "--reasoning", "off",

        "-fa",
        "on",

        "-c",
        str(LLAMA_CTX),

        "-np",
        "1",

        # 默认日志级别不会打出「offloaded N/M layers」这行，
        # 而没有这行就看不出显存不够导致的少卸载。这个级别只会多几百行文本。
        "-lv",
        "4",
    ]

    # 只有真检测到设备才传 --device / -ngl。写死 Vulkan0 的话，没有 Vulkan
    # 的机器（纯 CPU，或者只有 CUDA 的机器）会直接起不来。
    if device_id:
        command += [
            "--device", device_id,
            "-ngl", "all",
        ]

    _kill_stray_servers()

    global _LLAMA_LOG_HANDLE

    try:
        LLAMA_LOG.parent.mkdir(parents=True, exist_ok=True)
        _LLAMA_LOG_HANDLE = open(LLAMA_LOG, "w", encoding="utf-8", errors="replace")
        output = _LLAMA_LOG_HANDLE
    except OSError:
        output = subprocess.DEVNULL

    return subprocess.Popen(
        command,
        cwd=str(LLAMA_SERVER.parent),
        creationflags=paths.quiet_flags(),
        stdout=output,
        stderr=subprocess.STDOUT,
    )


def start_llama_server():
    """拉起 llama-server 并等到 /health 就绪，返回进程。

    优先用检测到的 GPU；GPU 起不来（驱动、显存、后端缺失）就自动退到 CPU。
    返回值一定是已经能接受请求的进程，调用方不用再等。
    """

    print()
    print("=== 启动本地翻译引擎 ===")

    if not LLAMA_SERVER.exists():
        raise FileNotFoundError(
            f"找不到 llama-server：{LLAMA_SERVER}"
        )

    translation_model = (
        get_translation_model()
    )

    print(
        f"翻译模型：{translation_model.name}"
    )

    device = models_setup.detect_device()

    attempts = []

    if device:
        print(
            f"推理设备：{device['name']}"
            f"（{device['total_gb']}GB 显存，{device['id']}）"
        )

        model_mib = translation_model.stat().st_size / (1024 * 1024)

        global LLAMA_CTX

        LLAMA_CTX, notes = plan_context(device.get("free_mib"), model_mib)

        for note in notes:
            print(note)

        attempts.append((device["id"], device["name"]))
    else:
        print("没有检测到可用的 GPU，使用 CPU 推理")

    # CPU 永远兜底：显存不够、驱动太老、后端没编进去，都能退回来继续跑
    attempts.append((None, "CPU"))

    last_error = None

    llama_port = find_free_port()

    # 子进程（translate.py）通过这个环境变量找到端口，不用改 CLI 签名
    os.environ["ONKOKU_LLAMA_PORT"] = str(llama_port)

    for index, (device_id, label) in enumerate(attempts):

        process = _spawn_llama_server(
            translation_model,
            device_id,
            llama_port,
        )

        print(
            f"llama-server PID：{process.pid}（{label}）"
        )

        try:
            wait_for_llama_server(process, llama_port)
            print(f"本地翻译引擎已就绪（{label}）")
            _report_offload()
            return process

        except RuntimeError as exc:

            last_error = exc

            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()

            if index + 1 < len(attempts):
                print(
                    f"{label} 启动失败：{exc} → 改用 CPU 重试"
                )

    raise last_error or RuntimeError(
        "llama-server 启动失败。"
    )

def wait_for_llama_server(process, port):
    import time
    import urllib.request

    print(f"等待本地翻译引擎启动（127.0.0.1:{port}）...")

    url = f"http://127.0.0.1:{port}/health"

    for _ in range(60):
        if process.poll() is not None:
            raise RuntimeError(
                "llama-server 启动失败。"
            )

        try:
            with urllib.request.urlopen(
                url,
                timeout=1
            ):
                print("本地翻译引擎已就绪")
                return
        except Exception:
            time.sleep(1)

    process.terminate()

    raise RuntimeError(
        "等待 llama-server 启动超时。"
    )


def run_command(command):
    print()
    print(">>>", " ".join(map(str, command)))

    # 必须显式传 stdout/stderr：打包成 windowed exe 后，标准句柄不是「可继承」的，
    # 不传的话子进程（transcribe / srt_builder / mux）的输出会被静默丢弃，
    # 界面日志一片空白，whisper 的进度也就永远不动。
    result = subprocess.run(
        command,
        cwd=str(ROOT),
        creationflags=paths.quiet_flags(),
        stdout=sys.stdout,
        stderr=sys.stderr,
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"命令执行失败，退出代码：{result.returncode}"
        )


# ============================================================
# Japanese subtitle
# ============================================================

def generate_japanese_subtitle(input_video, mux=True):
    """识别 + 断句，默认再封一个日语 MKV。

    一键流程里不留中间 MKV（两小时片子复制一遍要 4~5 分钟），
    所以 mux=False 时只返回 SRT 路径。
    """

    input_video = Path(input_video)

    print()
    print("========================================")
    print("       日语字幕生成")
    print("========================================")

    # 不在这里清空 temp：转录是逐窗口落盘的，上一次中断的进度就存在里面。
    # 清掉就等于把断点续传一起清了。换视频的情况由 transcribe.py 里的
    # job.json 签名兜住——签名对不上会自动作废重来。
    global TEMP_DIR
    TEMP_DIR = paths.claim_temp_dir("transcribe")

    srt_file = (
        TEMP_DIR
        / f"{input_video.stem}.ja.srt"
    )

    ja_mkv_file = (
        input_video.parent
        / f"{input_video.stem}.ja.mkv"
    )

    temp_ja_mkv = (
        TEMP_DIR
        / f"{input_video.stem}.ja.mkv"
    )

    # --------------------------------------------------------
    # Step 1
    # --------------------------------------------------------

    print()
    print("=== 第 1 步：语音识别 ===")

    run_command(
        paths.script_command("transcribe.py", input_video)
    )

    # --------------------------------------------------------
    # Step 2
    # --------------------------------------------------------

    print()
    print("=== 第 2 步：生成 SRT ===")

    run_command(
        paths.script_command("srt_builder.py", input_video)
    )

    if not srt_file.exists():
        raise RuntimeError(
            f"没有找到字幕文件：{srt_file}"
        )

    # --------------------------------------------------------
    # Step 3
    # --------------------------------------------------------

    if not mux:
        print()
        print("=== 跳过日语 MKV 封装（一键流程最后统一封）===")
        return srt_file

    print()
    print("=== 第 3 步：封装 MKV ===")

    run_command(
        paths.script_command(
            "mux.py", input_video, srt_file, temp_ja_mkv,
        )
    )

    if not temp_ja_mkv.exists():
        raise RuntimeError(
            f"没有找到 MKV 文件：{temp_ja_mkv}"
        )

    shutil.copy2(
        temp_ja_mkv,
        ja_mkv_file
    )

    print()
    print("=== 封装完成 ===")
    print()
    print(f"日语字幕文件：")
    print(ja_mkv_file)

    if mux:
        # 02 页独立跑的时候也带外挂字幕；选「关闭」就不写
        if subs_export.current_mode() != "off":
            subs_export.export_external(
                ja_mkv_file.parent, input_video.stem, "ja", ja=srt_file,
            )

    # --------------------------------------------------------
    # Cleanup
    # --------------------------------------------------------

    paths.release_temp_dir("transcribe", TEMP_DIR)

    print()
    print("临时文件已清理")
    print()
    print("=== 日语字幕流程完成 ===")


# ============================================================
# Translation
# ============================================================

def full_pipeline(input_video):
    """一键：识别 → 断句 → 翻译 → 双语封装。

    和「先跑日语字幕、再跑翻译」相比少两次整片复制：
    中间不落日语 MKV，最后一次性封两条字幕。两小时片子省 8~10 分钟。
    """

    input_video = Path(input_video).resolve()

    print()
    print("========================================")
    print("       一键出片（日语字幕 + 中文翻译）")
    print("========================================")

    transcribe_dir = None
    translate_dir = None
    ok = False

    try:
        ja_srt = generate_japanese_subtitle(input_video, mux=False)
        transcribe_dir = paths.TEMP_DIR

        zh_srt = translate_subtitle(input_video, srt_file=ja_srt, mux=False)
        translate_dir = paths.TEMP_DIR

        output_file = input_video.with_name(
            f"{input_video.stem}.ja.zh.mkv"
        )

        print()
        print("=== 最后一步：封装双语 MKV ===")

        # 合成「中文在上、日文在下」的单条双语轨：中文长句会被切成多条，
        # 双轨同时打开时上下行会错位，单轨不会
        merged_srt = Path(zh_srt).with_name(Path(zh_srt).stem + ".bilingual.srt")

        try:
            import bilingual

            bilingual.build(ja_srt, zh_srt, merged_srt)
            print(f"双语字幕：{merged_srt}")

        except Exception as exc:
            print(f"双语轨合成失败（{exc}），退回两条独立轨")
            merged_srt = None

        command = [
            "mux.py", "--bilingual",
            input_video, ja_srt, zh_srt, output_file,
        ]

        if merged_srt is not None:
            command += ["--merged", str(merged_srt)]

        run_command(paths.script_command(*command))

        if not output_file.exists():
            raise RuntimeError(f"没有找到输出文件：{output_file}")

        ok = True

        print()
        print("=== 一键出片完成 ===")
        print()
        print("双语文件：")
        print(output_file)

        subs_export.export_external(
            output_file.parent, input_video.stem, subs_export.current_mode(),
            ja=ja_srt, zh=zh_srt, merged=merged_srt,
        )

    finally:
        if translate_dir is not None:
            paths.release_temp_dir("translate", translate_dir, keep=not ok)

        if transcribe_dir is not None:
            paths.release_temp_dir("transcribe", transcribe_dir, keep=not ok)


def translate_subtitle(input_mkv, srt_file=None, mux=True):
    """翻译日语字幕。

    srt_file 传进来就跳过「从 MKV 提取字幕」那一步（一键流程直接用
    刚生成的字幕）；mux=False 时不封双语 MKV，只返回中文字幕路径。
    """

    input_mkv = Path(input_mkv).resolve()

    print()
    print("========================================")
    print("       日中字幕翻译")
    print("========================================")

    # 这里不能清空 temp：中文字幕是逐条追加写的，上一次中断的进度就存在
    # temp 里，清掉就等于把断点续传一起清了。
    global TEMP_DIR
    TEMP_DIR = paths.claim_temp_dir("translate")

    partial = (
        TEMP_DIR
        / f"{input_mkv.stem}.zh.srt"
    )

    if partial.exists() and partial.stat().st_size:
        print()
        print("发现上次没翻完的中文字幕，会从中断处继续：")
        print(partial)
        print("（想从头翻，删掉这个文件即可）")

    llama_process = None
    ok = False

    try:

        config = load_config()

        translation_config = config.get(
            "translation",
            {}
        )

        engine = translation_config.get(
            "engine",
            "local"
        )

        if engine not in ("local", "api"):
            raise RuntimeError(
                f"未知的翻译引擎：{engine}"
            )

        reused_srt = srt_file is not None

        if reused_srt:
            srt_file = Path(srt_file)
            print()
            print("=== 第 1 步：复用已生成的日文字幕 ===")
            print(srt_file)
        else:
            print()
            print("=== 第 1 步：提取日文字幕 ===")

            srt_file = (
                TEMP_DIR
                / f"{input_mkv.stem}.ja.srt"
            )

        extract_command = [
            str(FFMPEG),
            "-y",
            "-i",
            str(input_mkv),
            "-map",
            "0:s:0",
            "-c:s",
            "srt",
            str(srt_file),
        ]

        if not reused_srt:
            run_command(extract_command)

        if not srt_file.exists():
            raise RuntimeError(
                "没有找到日文字幕轨道。"
            )

        if engine == "local":

            print()
            print("=== 第 2 步：启动本地翻译引擎 ===")

            llama_process = start_llama_server()

        else:

            print()
            print("=== 第 2 步：使用 API 翻译引擎 ===")

            api_url = translation_config.get(
                "api_url",
                ""
            )

            api_model = translation_config.get(
                "api_model",
                ""
            )

            if not api_url:
                raise RuntimeError(
                    "API 模式没有设置 API URL。"
                )

            if not api_model:
                raise RuntimeError(
                    "API 模式没有设置 MODEL。"
                )

            print(
                f"API：{api_url}"
            )

            print(
                f"模型：{api_model}"
            )

        print()
        print("=== 第 3 步：翻译中文字幕 ===")

        run_command(
            paths.script_command("translate.py", srt_file)
        )

        zh_srt_file = (
            TEMP_DIR
            / f"{input_mkv.stem}.zh.srt"
        )

        if not zh_srt_file.exists():
            raise RuntimeError(
                f"没有找到中文字幕：{zh_srt_file}"
            )

        if not mux:
            print()
            print("=== 跳过双语封装（由一键流程统一封）===")
            ok = True
            return zh_srt_file

        print()
        print("=== 第 4 步：加入中文字幕 ===")

        if input_mkv.name.endswith(".ja.mkv"):

            output_name = (
                input_mkv.name[:-7]
                + ".ja.zh.mkv"
            )

        else:

            output_name = (
                input_mkv.stem
                + ".ja.zh.mkv"
            )

        output_file = (
            input_mkv.parent
            / output_name
        )

        # 直接封装到目标目录的 .tmp，成功后 os.replace 改名。
        # 原来的做法是落到临时目录再 copy2 到目标盘——同一个盘上等于把 17GB
        # 读写两遍，实测两小时的片子多花 3.5 分钟；os.replace 是纯元数据操作。
        tmp_output_file = output_file.with_name(output_file.name + ".tmp")

        try:
            run_command(
                paths.script_command(
                    "mux.py", "--add-subtitle",
                    input_mkv, zh_srt_file, tmp_output_file,
                )
            )

            if not tmp_output_file.exists():
                raise RuntimeError(
                    f"没有找到封装临时文件：{tmp_output_file}"
                )

            os.replace(tmp_output_file, output_file)

        finally:
            # 改名失败（比如目标文件正被播放器占用）时留下的是 .tmp，
            # 删掉它，别在用户的视频目录里留一个 17GB 的垃圾
            if tmp_output_file.exists():
                try:
                    tmp_output_file.unlink()
                except OSError:
                    pass

        print()
        print("=== 翻译封装完成 ===")
        print()
        print("日中双语文件：")
        print(output_file)

        mode = subs_export.current_mode()

        if mode != "off":
            base_stem = output_file.name[:-len(".ja.zh.mkv")]

            def _make_merged(base_stem=base_stem):
                import bilingual
                merged = TEMP_DIR / f"{base_stem}.bilingual.srt"
                bilingual.build(Path(srt_file), Path(zh_srt_file), merged)
                return merged

            subs_export.export_external(
                output_file.parent, base_stem, mode,
                ja=srt_file, zh=zh_srt_file, make_merged=_make_merged,
            )

        ok = True

    finally:

        if llama_process is not None:

            print()
            print("=== 关闭本地翻译引擎 ===")

            if llama_process.poll() is None:

                llama_process.terminate()

                try:
                    llama_process.wait(
                        timeout=10
                    )

                except subprocess.TimeoutExpired:

                    print(
                        "llama-server 未能正常退出，强制关闭。"
                    )

                    llama_process.kill()

            print("本地翻译引擎已关闭")

        if ok and not mux:
            # 一键流程还要用这份中文字幕，只放锁不删文件，交给调用方收尾
            paths.release_temp_dir("translate", TEMP_DIR, keep=True)

        elif ok:
            paths.release_temp_dir("translate", TEMP_DIR)

            print()
            print("临时文件已清理")
        else:
            # 保留本次认领的目录，并让锁失效，下次运行能接着翻译
            paths.release_temp_dir("translate", TEMP_DIR, keep=True)

            print()
            print("已保留临时文件，重新运行会接着翻译")

        print()
        print("=== 字幕翻译流程完成 ===")

if __name__ == "__main__":

    # 顺手清掉超过保留期的中断任务缓存（默认 7 天；见 paths.RESUME_KEEP_DAYS）
    paths.sweep_stale_temp()

    if len(sys.argv) < 2:
        print("用法：")
        print("  python main.py <视频文件>")
        print("  python main.py --translate <日语字幕 MKV>")
        sys.exit(1)

    if sys.argv[1] == "--full":

        if len(sys.argv) < 3:
            print("错误：缺少视频文件。")
            sys.exit(1)

        full_pipeline(sys.argv[2])
        sys.exit(0)

    if sys.argv[1] == "--translate":

        if len(sys.argv) < 3:
            print(
                "错误：缺少日语字幕 MKV 文件。"
            )
            sys.exit(1)

        translate_subtitle(
            sys.argv[2]
        )

    else:

        generate_japanese_subtitle(
            sys.argv[1]
        )