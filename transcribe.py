from pathlib import Path
import os
import socket
import time
import urllib.error
import urllib.request
import wave
import subprocess
import re
import json
import sys


import paths
import platform_ops

ROOT = paths.RESOURCE_DIR

APP_DATA = paths.APP_DATA

TEMP = paths.TEMP_DIR

AUDIO = TEMP / "audio.wav"

WHISPER_DIR = TEMP / "whisper"

MANIFEST_FILE = WHISPER_DIR / "manifest.json"

FFMPEG = paths.FFMPEG_EXE

WHISPER_RUNTIME = paths.WHISPER_DIR

WHISPER_EXE = paths.WHISPER_EXE

VAD_EXE = paths.WHISPER_VAD_EXE

MODELS = paths.BUNDLED_MODEL_DIR

VAD_MODEL = paths.VAD_MODEL

# 音频前处理的滤镜。loudnorm 效果好但慢——两小时片子要多花 20 分钟；
# speechnorm 快 20 倍但实测更差（漏检 15 vs 9），所以还是用它。
# 置空字符串可以关掉，方便对照。
# 提取音频时是否做响度补偿（先测整体响度，再按差值给整体增益）
NORMALIZE_AUDIO = True

# 单个窗口的上限。窗口越长，whisper-cli 的启动次数越少（每次启动要重传模型），
# 但把相邻的对白糊成一条的风险也越高。12 秒是准确率与启动开销的折中。
WINDOW_MAX_MS = int(os.environ.get("ONKOKU_WINDOW_MS", "12000"))

# whisper-server：模型加载一次、常驻显存，每个窗口只做编码解码。
# 用 whisper-cli 的话每个窗口都要重传 1.6GB 模型（实测 1.9 秒 × 1135 窗口
# ≈ 36 分钟，占全片一半时间）。
WHISPER_SERVER = WHISPER_EXE.with_name("whisper-server" + platform_ops.exe_suffix())
SERVER_PORT = int(os.environ.get("ONKOKU_SERVER_PORT", "0"))

# 固定端口有个坑：上一次的 server 没退干净时，新进程绑不上端口，而
# 「端口能连上」的检查会通过——结果是静默复用旧进程，用的是旧模型。
# 实测踩过一次：换了 q5 模型却跑出和 turbo 一模一样的结果。
# 所以默认让系统分配空闲端口，只在这个端口上说话。
SERVER_URL = ""

_server_process = None

WHISPER_MODEL = paths.transcribe_model()


# =========================
# 0. 从视频提取完整音频
# =========================

TARGET_LUFS = -16.0
TARGET_TP = -1.5


def measure_gain(input_video):
    """扫一遍素材，算出到目标响度需要多少 dB 的整体增益。

    ebur128 只做统计不做处理，12 分钟音频 15 秒（loudnorm 分析模式要 98 秒）。
    增益上限按真峰值留 -1.5 dBFS 余量，避免削波。
    """

    cmd = [
        str(FFMPEG),
        "-hide_banner",
        "-nostats",
        "-i", str(input_video),
        "-vn",
        "-af", "ebur128=peak=true",
        "-f", "null",
        "-",
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=paths.quiet_flags(),
    )

    if result.returncode != 0:
        print("响度测量失败，按不补偿处理")
        return 0.0

    report = result.stderr

    loudness = re.findall(r"I:\s*(-?\d+(?:\.\d+)?) LUFS", report)
    peaks = re.findall(r"Peak:\s*(-?\d+(?:\.\d+)?) dBFS", report)

    if not loudness:
        return 0.0

    try:
        current = float(loudness[-1])
    except ValueError:
        return 0.0

    gain = TARGET_LUFS - current

    if peaks:
        try:
            peak = float(peaks[-1])
        except ValueError:
            peak = 0.0

        gain = min(gain, TARGET_TP - peak)

    # 补偿超过 20dB 基本是空轨或异常素材，不做处理更安全
    return max(-20.0, min(20.0, gain))


def has_center_channel(input_video):
    """判断音轨是否有独立的中置声道（5.1 / 7.1 / 3.0）。

    电影混音里对白基本都在中置声道。直接下混成单声道，会把环绕声的音乐和
    音效一起叠进来，信噪比掉一大截——实测同一段 2 分钟音频，下混版把
    「お嬢ちゃん」听成「処女」、句子还断成碎片，只取中置则整句都对。
    """

    result = subprocess.run(
        [str(FFMPEG), "-hide_banner", "-i", str(input_video)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=paths.quiet_flags(),
    )

    for line in (result.stderr or "").splitlines():
        if "Audio:" in line and "Stream #" in line:
            return any(
                token in line
                for token in ("7.1", "5.1", "3.0")
            )

    return False


def mean_volume_db(path):
    """读整体平均音量，用来判断中置声道是不是空的。"""

    result = subprocess.run(
        [
            str(FFMPEG),
            "-hide_banner",
            "-i", str(path),
            "-af", "volumedetect",
            "-f", "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=paths.quiet_flags(),
    )

    match = re.search(r"mean_volume://s*(-?[//d.]+) dB", result.stderr or "")

    return float(match.group(1)) if match else 0.0


def extract_full_audio(input_video):
    print("\n=== 提取音频 ===")
    print(f"输入：{input_video}")
    print(f"输出：{AUDIO}")

    # 先扫一遍测响度，再用整体增益补偿。
    # 原来的做法是直接挂 loudnorm：它逐样本做动态压缩，12 分钟音频要 2 分 8 秒，
    # 两小时片子光提取就 21 分钟。改成「ebur128 扫描 + volume 增益」后
    # 同样内容只要 19 秒（扫描 15 秒 + 增益 4 秒），而且两者对 whisper 的效果接近
    # ——它要的是把轻声对白抬起来，不是精细的动态压缩。
    gain = measure_gain(input_video) if NORMALIZE_AUDIO else 0.0

    center_only = has_center_channel(input_video)

    if center_only:
        print("检测到中置声道，只取对白声道")

    if abs(gain) >= 0.5:
        print(f"响度补偿：{gain:+.1f} dB")

    def run(use_center):
        filters = []

        if use_center:
            filters.append("pan=mono|c0=FC")

        if abs(gain) >= 0.5:
            filters.append(f"volume={gain:.1f}dB")

        cmd = [
            str(FFMPEG),
            "-y",
            "-i", str(input_video),
            "-vn",
            "-map", "0:a:0",
            *(["-af", ",".join(filters)] if filters else []),
            "-ar", "16000",
            "-ac", "1",
            "-c:a", "pcm_s16le",
            str(AUDIO),
        ]

        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=paths.quiet_flags(),
        )

    result = run(center_only)

    # 有些片的对白放在左右声道，中置是空的；抽出来一片静音就别硬用
    if result.returncode == 0 and center_only:

        if mean_volume_db(AUDIO) < -45:

            print("中置声道几乎是静音，退回整体下混")

            result = run(False)

    if result.returncode != 0:
        print(result.stderr)
        raise RuntimeError("FFmpeg 提取音频失败")

    if not AUDIO.exists():
        raise RuntimeError(
            f"音频文件没有生成：{AUDIO}"
        )

    print("音频提取完成")


# =========================
# 1. Silero VAD
# =========================

def run_vad():
    print("\n=== Silero VAD ===")

    cmd = [
        str(VAD_EXE),
        "-vm", str(VAD_MODEL),
        "-f", str(AUDIO),
        # 0.50 → 0.35：背景音乐下的轻声对白原来被当成静音
        "-vt", "0.35",
        # 250 → 150ms：补回「Thanks.」「Pardon me.」这类半秒插话。
        # 注意：这个 build 不认短参数 -vspd，只能用长参数名。
        "--vad-min-speech-duration-ms", "150",
        # 30 → 120ms：给短句多一点上下文，whisper 判断更准
        "-vp", "120",

    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=paths.quiet_flags(),
    )

    if result.returncode != 0:
        print(result.stderr[-800:])
        raise RuntimeError("Silero VAD 执行失败")

    segments = []

    output = result.stdout + "\n" + result.stderr

    for line in output.splitlines():
        m = re.search(
            r"VAD segment\s+\d+:\s+start\s*=\s*([\d.]+),\s*end\s*=\s*([\d.]+)",
            line,
        )

        if m:
            start = int(float(m.group(1)) * 1000)
            end = int(float(m.group(2)) * 1000)
            segments.append((start, end))

    print(f"检测到 {len(segments)} 个语音区域")

    for i, (start, end) in enumerate(segments):
        print(
            f"{i:02d}: "
            f"{start / 1000:.3f}s -> "
            f"{end / 1000:.3f}s"
        )

    return segments


# =========================
# 2. 合并相邻 VAD 区域
# =========================

def merge_segments(segments, max_gap_ms=1000):
    if not segments:
        return []

    merged = [segments[0]]

    for start, end in segments[1:]:
        last_start, last_end = merged[-1]

        gap = start - last_end

        if gap <= max_gap_ms:
            merged[-1] = (
                last_start,
                max(last_end, end),
            )
        else:
            merged.append((start, end))

    return merged


def fill_gaps(segments, min_gap_ms=8000, chunk_ms=20000):
    """把过长的「非语音」空洞也补成待识别区段。

    Silero VAD 在有背景音乐的对白上会失效。实测 46 分钟的正片，VAD 只
    标出 61% 的音频，剩下 39% 里最长一段有 2 分钟——而那 2 分钟里是
    完整的对话，whisper 直接识别就能出句子。

    更麻烦的是它的结果还跟切片起点有关：同一段音频，从 2000 秒开始切
    就整段漏掉，从 2100 秒开始切就正常检出。所以不能只靠 VAD 决定
    「哪里有人说话」。

    做法：空洞超过 min_gap_ms 就当成可疑区域，切成 chunk_ms 的块交给
    whisper。纯音乐/静音的部分 whisper 会返回空，后面自然会被过滤掉。
    """

    if not segments:
        return segments

    filled = list(segments)

    for index in range(len(segments) - 1):

        end = segments[index][1]
        next_start = segments[index + 1][0]

        if next_start - end < min_gap_ms:
            continue

        cursor = end

        while cursor < next_start:

            chunk_end = min(
                cursor + chunk_ms,
                next_start,
            )

            filled.append((cursor, chunk_end))
            cursor = chunk_end

    filled.sort()

    return filled


# =========================
# 3. 生成 Whisper 上下文窗口
# =========================

def build_windows(
    segments,
    context_pad_ms=2000,
    max_window_ms=WINDOW_MAX_MS,
):
    windows = []

    for speech_start, speech_end in segments:

        start = max(
            0,
            speech_start - context_pad_ms
        )

        end = speech_end + context_pad_ms

        if end - start <= max_window_ms:
            windows.append(
                (start, end)
            )
            continue

        current_start = start

        while current_start < end:

            current_end = min(
                current_start + max_window_ms,
                end
            )

            windows.append(
                (current_start, current_end)
            )

            current_start = current_end

    return windows


# =========================
# 4. 提取音频窗口
# =========================

_AUDIO_READER = None
_AUDIO_FAILED = False


def _open_audio():
    """打开整片音频（16k / 单声道 / 16bit WAV），按帧切片用。

    以前每个窗口起一次 ffmpeg，一部两小时的片子要起几百上千个进程，
    光进程开销就一两分钟。音频本身很小（两小时约 230MB），直接按帧读。
    """

    global _AUDIO_READER, _AUDIO_FAILED

    if _AUDIO_READER is not None:
        return _AUDIO_READER

    if _AUDIO_FAILED:
        return None

    try:
        reader = wave.open(str(AUDIO), "rb")

        if reader.getnchannels() != 1 or reader.getframerate() != 16000:
            reader.close()
            _AUDIO_FAILED = True
            return None

    except (OSError, wave.Error):
        _AUDIO_FAILED = True
        return None

    _AUDIO_READER = reader
    return reader


def extract_audio(start_ms, end_ms, output_file):
    duration_ms = end_ms - start_ms

    reader = _open_audio()

    if reader is not None:
        frames_per_ms = 16  # 16000 帧 / 1000 毫秒

        start_frame = max(0, int(start_ms * frames_per_ms))
        count = int(duration_ms * frames_per_ms)

        total = reader.getnframes()
        if start_frame >= total:
            start_frame = max(0, total - 1)
        count = min(count, total - start_frame)

        reader.setpos(start_frame)
        data = reader.readframes(count)

        with wave.open(str(output_file), "wb") as window:
            window.setnchannels(1)
            window.setsampwidth(2)
            window.setframerate(16000)
            window.writeframes(data)

        return

    # 音频形态不对（比如上游换过参数）时退回 ffmpeg，保证还能跑
    start_seconds = start_ms / 1000
    duration_seconds = duration_ms / 1000

    cmd = [
        str(FFMPEG),
        "-y",
        "-ss", str(start_seconds),
        "-i", str(AUDIO),
        "-t", str(duration_seconds),
    ]

    cmd += [
        "-ar", "16000",
        "-ac", "1",
        "-c:a", "pcm_s16le",
        str(output_file),
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=paths.quiet_flags(),
    )

    if result.returncode != 0:
        print(result.stderr)
        raise RuntimeError("FFmpeg 提取音频失败")


# =========================
# 5. Whisper
# =========================

_server_broken = False


def read_whisper_prompt():
    """读用户填的专名词表，整理成 whisper 能吃的单行提示。

    whisper 的 initial_prompt 只能占上下文窗口的一半（固定 224 token），
    日文大约 120~180 字就顶满，超出部分会被静默截断。所以这里先截断并
    明确告知，而不是让它悄悄吃掉后面的词。

    作用：whisper 对提示里的词有很强的词频偏置，把角色名、专有名词喂进去，
    能直接压掉同音误识别（实测「お嬢ちゃん」会被听成「処女」这类）。
    """

    raw = os.environ.get("ONKOKU_WHISPER_PROMPT", "").strip()

    if not raw:
        return ""

    # 支持「日文=中文」的写法：whisper 只吃左边的日文原词，
    # 右边是给翻译用的译名，这里用不上
    words = []

    for line in raw.replace("，", "\n").replace(",", "\n").splitlines():

        line = line.strip()

        if not line:
            continue

        words.append(line.split("=", 1)[0].strip())

    prompt = "、".join(words)

    if len(prompt) > 180:
        print(
            f"专名词表过长（{len(prompt)} 字），"
            "超出 whisper 提示上限，只保留前 180 字"
        )

        prompt = prompt[:180]

    return prompt


def server_available():
    """能不能用常驻服务。没有 whisper-server.exe 就退回逐窗口起进程。"""

    # 默认开启。换到 1GB 的量化模型后，显存压力不再是问题
    # （之前 1.6GB 会被挤到共享内存，单窗口 0.95 秒掉到 8 秒）。
    # 需要退回逐窗口 CLI 时设 ONKOKU_NO_SERVER=1。
    if _server_broken:
        return False

    if os.environ.get("ONKOKU_NO_SERVER"):
        return False

    return WHISPER_SERVER.exists()


def pick_free_port():
    """让系统分配一个空闲端口，避免撞上残留的 whisper-server。"""

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def start_whisper_server():
    """拉起 whisper-server 并等到端口可连。失败返回 False，调用方退回 CLI。"""

    global _server_process, SERVER_URL

    if _server_process and _server_process.poll() is None:
        return True

    port = SERVER_PORT or pick_free_port()

    whisper_prompt = read_whisper_prompt()

    command = [
        str(WHISPER_SERVER),
        "-m", str(WHISPER_MODEL),
        "-l", "ja",
        "-t", "8",
        "--port", str(port),
        *(["--prompt", whisper_prompt] if whisper_prompt else []),
    ]

    if whisper_prompt:
        print(f"专名提示：{whisper_prompt}")

    SERVER_URL = f"http://127.0.0.1:{port}/inference"

    print("启动常驻识别服务（模型只加载一次）…")

    _server_process = subprocess.Popen(
        command,
        cwd=str(WHISPER_SERVER.parent),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=paths.quiet_flags(),
    )

    deadline = time.time() + 180

    while time.time() < deadline:

        if _server_process.poll() is not None:
            print("常驻服务启动失败，退回逐窗口模式")
            return False

        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                print("常驻识别服务就绪")
                return True

        except OSError:
            time.sleep(0.5)

    print("常驻服务等待超时，退回逐窗口模式")
    return False


def stop_whisper_server():

    global _server_process

    if _server_process and _server_process.poll() is None:
        _server_process.terminate()

        try:
            _server_process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _server_process.kill()

    _server_process = None


def run_whisper_server(audio_file, output_prefix):
    """把窗口音频发给常驻服务，把结果写成和 whisper-cli 一样的 JSON。"""

    boundary = "----onkokuformboundary"

    payload = b""

    def field(name, value):
        return (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n"
        ).encode("utf-8")

    payload += (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="window.wav"\r\n'
        f"Content-Type: audio/wav\r\n\r\n"
    ).encode("utf-8")
    payload += Path(audio_file).read_bytes() + b"\r\n"
    payload += field("response_format", "verbose_json")
    payload += field("language", "ja")
    payload += field("temperature", "0")
    # 和 whisper-cli 的默认值对齐：cli 默认 beam_size=5 / best_of=5，
    # 服务端默认是 greedy + best_of=2，不对齐会导致断句和命中率都不一样。
    # 不传 beam_size / no_context，用服务默认（greedy、不带上文）。
    # 实测对齐 whisper-cli 的 beam=5 + 上下文后每窗口 4.4~6.7 秒，
    # 比逐窗口起进程（3.0 秒）还慢，常驻的意义就没了。
    # 默认配置下 0.95 秒/窗口，文本与 CLI 相似度 0.81（差异主要在断句粒度）。
    payload += f"--{boundary}--\r\n".encode("utf-8")

    request = urllib.request.Request(
        SERVER_URL,
        data=payload,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )

    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, ConnectionResetError, OSError) as exc:
        # 服务偶尔会被系统掐掉连接（实测有 WinError 10054），一次断连不该
        # 让整个任务失败。这一窗口退回命令行，并把服务停掉，后面的窗口
        # 也不再尝试——避免每个窗口都白等一次超时。
        global _server_broken
        _server_broken = True

        print(f"常驻服务异常（{exc}），本窗口改用命令行")

        stop_whisper_server()

        return run_whisper_cli(audio_file, output_prefix)

    segments = []

    for segment in result.get("segments", []):

        text = (segment.get("text") or "").strip()

        if not text:
            continue

        start_ms = int(round(segment.get("start", 0) * 1000))
        end_ms = int(round(segment.get("end", 0) * 1000))

        # srt_builder 依赖 token 级时间戳做断句，这里用服务返回的 words
        # 还原成 whisper-cli 的 tokens 结构。服务自带的 tokens 只有 ID，不带文本。
        tokens = []

        # 优先用服务直出的 token 明细（与 whisper-cli 的 token 流一致）；
        # 老版本 server 没有这个字段时退回 words（会改变断句，仅作兜底）。
        detail = segment.get("tokens_detail")

        if detail:
            tokens = [
                {
                    "text": item.get("text", ""),
                    "offsets": {"from": item.get("from", 0), "to": item.get("to", 0)},
                    "p": item.get("p", 0.0),
                }
                for item in detail
                if item.get("text")
            ]
            segments.append({
                "timestamps": {
                    "from": ms_to_stamp(start_ms),
                    "to": ms_to_stamp(end_ms),
                },
                "offsets": {"from": start_ms, "to": end_ms},
                "text": text,
                "tokens": tokens,
            })
            continue

        for word in segment.get("words", []):

            piece = word.get("word", "")

            if not piece:
                continue

            tokens.append({
                "text": piece,
                "offsets": {
                    "from": int(round(word.get("start", 0) * 1000)),
                    "to": int(round(word.get("end", 0) * 1000)),
                },
                "p": word.get("probability", 0.0),
            })

        segments.append({
            "timestamps": {
                "from": ms_to_stamp(start_ms),
                "to": ms_to_stamp(end_ms),
            },
            "offsets": {"from": start_ms, "to": end_ms},
            "text": text,
            "tokens": tokens,
        })

    json_file = Path(str(output_prefix) + ".json")
    json_file.write_text(
        json.dumps({"transcription": segments}, ensure_ascii=False),
        encoding="utf-8",
    )

    return json_file


def ms_to_stamp(ms):
    hours, rest = divmod(ms, 3600000)
    minutes, rest = divmod(rest, 60000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def run_whisper(audio_file, output_prefix):

    if server_available() and start_whisper_server():
        return run_whisper_server(audio_file, output_prefix)

    return run_whisper_cli(audio_file, output_prefix)


def run_whisper_cli(audio_file, output_prefix):
    """逐窗口起进程跑一次 whisper-cli。"""

    whisper_prompt = read_whisper_prompt()

    cmd = [
        str(WHISPER_EXE),

        "-m", str(WHISPER_MODEL),
        "-f", str(audio_file),

        "-l", "ja",

        *(["--prompt", whisper_prompt] if whisper_prompt else []),

        # JSON
        "-ojf",

        # 输出文件
        "-of", str(output_prefix),
    ]

    print("运行 Whisper...")

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=paths.quiet_flags(),
    )

    print(result.stdout)

    if result.returncode != 0:
        print(result.stderr)
        raise RuntimeError("Whisper 执行失败")

    json_file = Path(str(output_prefix) + ".json")

    if not json_file.exists():
        raise RuntimeError(
            f"没有找到 Whisper JSON：{json_file}"
        )

    return json_file


# =========================
# 6. 断点续传
# =========================

JOB_FILE = WHISPER_DIR / "job.json"


def valid_json(path):
    """窗口 JSON 是否可用（存在且能解析出 transcription）。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False

    return "transcription" in data


def prepare_job(input_video, windows):
    """判断能不能接着上次的转录结果跑。

    只有「同一个视频 + 同一批窗口」才算能续——窗口是 VAD 算出来的，换个
    视频或者算法变了，窗口序号对应的音频就不一样了。这种情况下宁可从零
    重来，也不能把上一个视频的结果拼到这个视频上。
    """
    # 模型也要进签名：换了模型却命中旧缓存，会静默沿用上一个模型的结果
    # （实测踩过一次，171 条的 1.5B 结果被当成 turbo 的跑完结果）。
    try:
        model_stat = WHISPER_MODEL.stat()
        model_id = [WHISPER_MODEL.name, model_stat.st_size]
    except OSError:
        model_id = [WHISPER_MODEL.name, 0]

    signature = {
        "input": str(Path(input_video).resolve()),
        "model": model_id,
        "windows": [list(window) for window in windows],
    }

    if JOB_FILE.exists():

        try:
            previous = json.loads(
                JOB_FILE.read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            previous = None

        if previous == signature:
            done = sum(
                1 for index in range(len(windows))
                if valid_json(WHISPER_DIR / f"window_{index:03d}.json")
            )

            if done:
                print(
                    f"发现上次的进度：{done}/{len(windows)} 个窗口已转录，接着跑"
                )

            return True

        # 换视频了（或者窗口划分变了）：旧的窗口产物全部作废
        for path in WHISPER_DIR.glob("window_*"):
            path.unlink(missing_ok=True)

    JOB_FILE.write_text(
        json.dumps(signature, ensure_ascii=False),
        encoding="utf-8",
    )

    return False


# =========================
# 7. 主程序
# =========================

if __name__ == "__main__":

    # ---------------------
    # 检查输入视频
    # ---------------------

    if len(sys.argv) < 2:
        print("用法：")
        print(
            'python transcribe.py ".\\input\\视频文件.mp4"'
        )
        sys.exit(1)

    input_video = Path(sys.argv[1])

    if not input_video.exists():
        raise FileNotFoundError(
            f"找不到视频文件：{input_video}"
        )

    if not input_video.is_file():
        raise RuntimeError(
            f"输入路径不是文件：{input_video}"
        )

    # ---------------------
    # 创建目录
    # ---------------------

    WHISPER_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    # ---------------------
    # 提取完整音频
    # ---------------------

    extract_full_audio(input_video)

    # ---------------------
    # VAD
    # ---------------------

    segments = run_vad()

    if not segments:
        raise RuntimeError(
            "没有检测到语音区域"
        )

    # ---------------------
    # 合并
    # ---------------------

    print("\n=== 合并语音区域 ===")

    merged = merge_segments(segments)

    print(
        f"合并后剩余 {len(merged)} 个区域"
    )

    # VAD 漏掉的对白：把长空洞也补进来，交给 whisper 判断
    filled = fill_gaps(merged)

    if len(filled) > len(merged):
        print(
            f"补充 {len(filled) - len(merged)} 个疑似区域"
            f"（VAD 在背景音乐下会漏检）"
        )

    merged = filled

    for i, (start, end) in enumerate(merged):
        print(
            f"{i:02d}: "
            f"{start / 1000:.3f}s -> "
            f"{end / 1000:.3f}s"
        )

    # ---------------------
    # 窗口
    # ---------------------

    print("\n=== Whisper 上下文窗口 ===")

    windows = build_windows(
        merged,
        context_pad_ms=2000,
        max_window_ms=WINDOW_MAX_MS,
    )

    print(
        f"总共生成 {len(windows)} 个窗口"
    )

    # ---------------------
    # Whisper
    # ---------------------

    print(
        f"\n=== Whisper："
        f"{len(windows)} 个窗口 ==="
    )

    resume = prepare_job(input_video, windows)

    skipped = 0

    for i, (start, end) in enumerate(windows):

        output_prefix = (
            WHISPER_DIR /
            f"window_{i:03d}"
        )

        # 断点续传：这个窗口上次已经转好了就直接跳过。46 分钟的正片要跑
        # 近半小时，中途被杀掉再从零开始太亏。
        if resume and valid_json(Path(str(output_prefix) + ".json")):
            skipped += 1
            print(
                f"[WHISPER_PROGRESS] "
                f"{i + 1}/{len(windows)}",
                flush=True
            )
            continue

        print()
        print(
            f"--- Window {i:03d} ---"
        )

        print(
            f"时间："
            f"{start / 1000:.3f}s -> "
            f"{end / 1000:.3f}s"
        )

        # 临时 WAV
        audio_file = (
            WHISPER_DIR /
            f"window_{i:03d}.wav"
        )

        # 提取音频
        print("提取音频...")

        extract_audio(
            start,
            end,
            audio_file,
        )

        # Whisper
        json_file = run_whisper(
            audio_file,
            output_prefix,
        )

        print(
            f"JSON：{json_file}"
        )

        print(
            f"[WHISPER_PROGRESS] "
            f"{i + 1}/{len(windows)}",
            flush=True
        )

    if skipped:
        print()
        print(
            f"跳过 {skipped} 个上次已转录的窗口"
            f"（共 {len(windows)} 个）"
        )

    # ---------------------
    # Manifest
    # ---------------------

    manifest = []

    for i, (window_start, window_end) in enumerate(windows):

        core_segments = []

        for speech_start, speech_end in merged:

            if (
                speech_end > window_start
                and speech_start < window_end
            ):
                core_segments.append({
                    "start": speech_start,
                    "end": speech_end,
                })

        manifest.append({
            "index": i,
            "window_start": window_start,
            "window_end": window_end,
            "json": f"window_{i:03d}.json",
            "core_segments": core_segments,
        })

    with open(
        MANIFEST_FILE,
        "w",
        encoding="utf-8",
    ) as f:
        json.dump(
            manifest,
            f,
            ensure_ascii=False,
            indent=2,
        )

    print()
    print(f"Manifest：{MANIFEST_FILE}")

    stop_whisper_server()

    print()
    print("=== 转录完成 ===")
    print(
        f"结果目录：{WHISPER_DIR}"
    )
