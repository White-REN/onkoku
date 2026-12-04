"""字幕质量回归评测。

跑完整流程（识别 + 翻译，不封装）并输出一组客观指标，用来判断一次改动
是不是把质量改坏了。三个层次的指标：

  工程完整性——条数对不对、字有没有丢
  语义退化  ——日文残留、数字丢失、长度异常、重复
  盲评      ——本地模型抽样打分（--judge，可选）

用法：
    python tools/eval.py                       # 默认三个测试片段
    python tools/eval.py --clips a.mp4 b.mp4   # 指定样片
    python tools/eval.py --skip-transcribe     # 复用缓存的识别结果，调翻译时秒出
    python tools/eval.py --judge               # 加一轮本地模型盲评
"""

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bilingual  # noqa: E402

CACHE = ROOT / "eval_cache"
PYTHON = sys.executable
MAIN = ROOT / "main.py"
TRANSLATE = ROOT / "translate.py"

DEFAULT_CLIPS = [
    r"C:\Users\r6952\Desktop\测试视频\安保3文書の与党協議 防衛費70兆円台から80兆円台求める意見.mp4",
    r"C:\Users\r6952\Desktop\测试视频\北朝鮮 キム・ジョンウン総書記が中国訪問へ 中国国営メディア.mp4",
]

KANA = re.compile(r"[\u3040-\u309F\u30A0-\u30FF]")
HAN = re.compile(r"[\u4E00-\u9FFF]")
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
SENTENCE_END = "。！？!?…」』）"


def strip_symbols(text):
    return "".join(ch for ch in text if ch not in "、。，．・「」『』()（） 　\n")


def load_srt(path):
    return bilingual.parse_srt(path)


def purge_temp():
    """清空整个临时目录树。

    评测要的是干净可复现的结果：上一个样片留下的 translate/translate-<pid>
    目录会被下一个样片当成本次输出，量到的就是 0 条。
    """

    temp_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Onkoku" / "temp"

    if not temp_root.exists():
        return

    for child in list(temp_root.iterdir()):
        try:
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink()
        except OSError:
            pass


def purge_temp():
    """清空整个临时目录树。

    评测要的是干净可复现的结果：上一个样片留下的 translate/translate-<pid>
    目录会被下一个样片当成本次输出，量到的就是 0 条。
    """

    temp_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Onkoku" / "temp"

    if not temp_root.exists():
        return

    for child in list(temp_root.iterdir()):
        try:
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink()
        except OSError:
            pass


def reset_temp(stem):
    """清掉这个样片在临时目录里的旧产物。

    正式流程靠断点续传接着翻，评测必须每次从零开始，否则量到的是上一次的结果。
    """

    temp_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Onkoku" / "temp"

    if not temp_root.exists():
        return

    for path in temp_root.rglob(f"{stem}*"):
        if path.is_file():
            try:
                path.unlink()
            except OSError:
                pass


def reference_text(video, env):
    """whisper 全片原文，作为「有没有丢字」的基准。首次生成后缓存。"""

    ref_file = CACHE / f"{video.stem}.ref.txt"

    if ref_file.exists():
        return ref_file.read_text(encoding="utf-8")

    ffmpeg = Path(env["ONKOKU_RUNTIME_DIR"]) / "ffmpeg" / "ffmpeg.exe"
    whisper = Path(env["ONKOKU_RUNTIME_DIR"]) / "whisper" / "whisper-cli.exe"
    model_dir = Path(env["ONKOKU_MODEL_DIR"])

    model = next(model_dir.glob("ggml-ja-*.bin"), None)

    if model is None:
        raise RuntimeError("找不到日语识别模型")

    CACHE.mkdir(parents=True, exist_ok=True)

    # whisper-cli 在 Windows 上处理不了日文/带空格的文件名（按 ANSI 取参数），
    # 统一换成 ASCII 临时名
    wav = CACHE / "ref_audio.wav"

    subprocess.run(
        [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-i", str(video),
         "-ac", "1", "-ar", "16000", str(wav)],
        check=True,
    )

    prefix = CACHE / "ref_out"

    subprocess.run(
        [str(whisper), "-m", str(model), "-f", str(wav), "-l", "ja",
         "-oj", "-of", str(prefix)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        check=True,
    )

    data = json.loads(Path(f"{prefix}.json").read_text(encoding="utf-8"))
    text = "".join(seg.get("text", "") for seg in data.get("transcription", []))

    ref_file.write_text(text, encoding="utf-8")

    for leftover in (wav, Path(f"{prefix}.json")):
        if leftover.exists():
            leftover.unlink()

    return text


def transcribe(video, cache_ja):
    """识别一次，结果缓存在 cache_ja。"""

    if cache_ja.exists():
        return cache_ja

    env = dict(os.environ)
    env.setdefault("ONKOKU_RUNTIME_DIR", str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Onkoku" / "runtime"))
    env.setdefault("ONKOKU_MODEL_DIR", str(ROOT / "models"))
    proc = subprocess.run(
        [PYTHON, "-u", str(MAIN), str(video)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )

    if proc.returncode not in (0, 1):
        raise RuntimeError(f"识别失败：{proc.stderr[-400:]}")

    # 单独跑识别会顺手封装成 .ja.mkv 并清掉临时 SRT，所以从成片里取字幕轨
    match = re.search(r"日语字幕文件：\s*\n?(.+\.ja\.mkv)", proc.stdout)

    if match is None:
        raise RuntimeError(f"没找到识别产物，日志尾部：{proc.stdout[-400:]}")

    mkv = Path(match.group(1).strip())

    if not mkv.exists():
        raise RuntimeError(f"识别产物不存在：{mkv}")

    ffmpeg = Path(env["ONKOKU_RUNTIME_DIR"]) / "ffmpeg" / "ffmpeg.exe"

    CACHE.mkdir(parents=True, exist_ok=True)

    # 识别结果被封装成 .ja.mkv 并清掉了临时 SRT，从成片里取回日文字幕
    subprocess.run(
        [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
         "-i", str(mkv), "-map", "0:s:0", "-c:s", "srt", str(cache_ja)],
        check=True,
    )

    if not cache_ja.exists():
        raise RuntimeError("没能从识别结果里取出日文字幕")

    return cache_ja


SERVER = {"process": None, "port": None}

# 用 --model 指定具体权重（文件名或绝对路径），默认按体积挑最大的
MODEL_OVERRIDE = ""


def ensure_server(env):
    """起一个本地翻译引擎供整个评测复用，返回端口。"""

    if SERVER["process"] is not None and SERVER["process"].poll() is None:
        # 复用已有引擎时也要把端口写回环境，否则下一个样片的 translate.py
        # 会退回配置里的默认地址，连到一个不存在的服务上
        env["ONKOKU_LLAMA_PORT"] = str(SERVER["port"])
        os.environ["ONKOKU_LLAMA_PORT"] = str(SERVER["port"])
        return SERVER["port"]

    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    # 评测必须和生产走同一条推理路径，否则量出来的耗时没意义
    os.environ.setdefault("ONKOKU_RUNTIME_DIR", env["ONKOKU_RUNTIME_DIR"])
    os.environ.setdefault("ONKOKU_MODEL_DIR", env["ONKOKU_MODEL_DIR"])

    try:
        import models_setup

        _, device = models_setup.recommend()
        device_id = device.get("id") if device else None
    except Exception:
        device_id = None

    llama = Path(env["ONKOKU_RUNTIME_DIR"]) / "llama" / "llama-server.exe"
    model_dir = Path(os.environ.get("LOCALAPPDATA", "")) / "Onkoku" / "models"
    pattern = MODEL_OVERRIDE or "Hy-MT3-*.gguf"

    if Path(pattern).is_absolute():
        model = Path(pattern)
    else:
        model = next(iter(sorted(model_dir.glob(pattern), key=lambda x: x.stat().st_size)), None)

    if model is None:
        raise RuntimeError("找不到翻译模型")

    # 残留的引擎会占着显存，新实例加载不动模型就直接退出
    subprocess.run(
        ["taskkill", "/F", "/IM", "llama-server.exe"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    process = subprocess.Popen(
        [str(llama), "-m", str(model), "--host", "127.0.0.1",
         "--jinja", "--reasoning", "off", "-fa", "on",
         "-c", "4096", "-np", "1", "--port", str(port)]
        + (["--device", device_id, "-ngl", "all"] if device_id else []),
        cwd=str(llama.parent), creationflags=0x08000000,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    import urllib.request

    for _ in range(120):
        time.sleep(1)
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as resp:
                if resp.status == 200:
                    SERVER["process"] = process
                    SERVER["port"] = port
                    env["ONKOKU_LLAMA_PORT"] = str(port)
                    os.environ["ONKOKU_LLAMA_PORT"] = str(port)
                    return port
        except Exception:
            if process.poll() is not None:
                raise RuntimeError("翻译引擎启动失败")

    raise RuntimeError("翻译引擎启动超时")


def translate(ja_srt, cache_zh, env):
    """直接跑 translate.py（引擎已常驻），返回中文字幕路径和耗时。"""

    if cache_zh.exists():
        cache_zh.unlink()

    started = time.time()

    proc = subprocess.run(
        [PYTHON, "-u", str(TRANSLATE), str(ja_srt)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )

    elapsed = time.time() - started

    if proc.returncode != 0:
        raise RuntimeError(
            f"翻译进程失败（{proc.returncode}）：{proc.stderr[-300:]}{proc.stdout[-300:]}"
        )

    # translate.py 把结果写到临时目录，不跟输入同目录
    if not cache_zh.exists():

        temp_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Onkoku" / "temp"
        found = sorted(
            temp_root.rglob(f"{ja_srt.stem.replace('.ja', '')}.zh.srt"),
            key=lambda item: item.stat().st_size,
            reverse=True,
        )

        if not found or found[0].stat().st_size == 0:
            raise RuntimeError(
                f"翻译没有产出（{proc.returncode}）：{proc.stdout[-400:]}"
            )

        shutil.copy2(found[0], cache_zh)

    return cache_zh, elapsed


CN_DIGITS = "零一二三四五六七八九"


def chinese_forms(value):
    """把 1~999 的阿拉伯数字转成中文写法，用于容忍「2 回目 → 第二次」。"""

    if not value.isdigit():
        return []

    number = int(value)

    if number < 0 or number > 999:
        return []

    if number < 10:
        return [CN_DIGITS[number], "两" if number == 2 else CN_DIGITS[number]]

    if number < 20:
        tail = "" if number % 10 == 0 else CN_DIGITS[number % 10]
        return ["十" + tail]

    if number < 100:
        tail = "" if number % 10 == 0 else CN_DIGITS[number % 10]
        return [CN_DIGITS[number // 10] + "十" + tail]

    return []


def pair_by_group(ja_cues, zh_cues):
    """把日文碎片合成句子组，再和中文配对。

    中文现在是整句级（一句话一条），条数和日文碎片对不上，
    直接按 index 配对会错位——量出来的指标全是假的。
    """

    import translate as tr

    blocks = [
        (index + 1, tr.format_timeline(start, end), text)
        for index, (start, end, text) in enumerate(ja_cues)
    ]

    groups = []
    cursor = 0

    while cursor < len(blocks):
        group = tr.collect_sentence(blocks, cursor, len(blocks))
        if not group:
            cursor += 1
            continue
        groups.append((
            tr.timeline_seconds(group[0][1])[0],
            tr.timeline_seconds(group[-1][1])[1],
            "".join(item[2] for item in group),
        ))
        cursor += len(group)

    # 一句日文可能被切成好几条中文，必须把它们并起来再比，
    # 否则量到的是「整句 vs 半句」，会误判成漏译
    buckets = [[] for _ in groups]

    for zs, ze, zt in zh_cues:

        best, best_overlap = None, 0.0

        for index, (start, end, _) in enumerate(groups):
            overlap = min(end, ze) - max(start, zs)
            if overlap > best_overlap:
                best, best_overlap = index, overlap

        if best is None:
            best = 0
            for index, (start, _, _) in enumerate(groups):
                if start <= zs:
                    best = index
                else:
                    break

        buckets[best].append(zt)

    return [
        (ja_text, "".join(bucket))
        for (_, _, ja_text), bucket in zip(groups, buckets)
    ]


def measure(ja_cues, zh_cues, reference=""):
    """算出一组指标。"""

    ja_text = strip_symbols("".join(t for _, _, t in ja_cues))
    zh_text = strip_symbols("".join(t for _, _, t in zh_cues))

    result = {}

    # 中文是整句级、日文是碎片，必须按句子组配对，按 index 配会错位
    pairs = pair_by_group(ja_cues, zh_cues)

    # ---- 字数是否丢失：和 whisper 全片原文比，不是和中文比 ----
    if reference:
        ref = strip_symbols(reference)
        matcher = difflib.SequenceMatcher(None, ref, ja_text)
        matched = sum(block.size for block in matcher.get_matching_blocks())
        result["识别字符保留率"] = round(matched / max(1, len(ref)), 3)
    else:
        result["识别字符保留率"] = None

    # ---- 日文残留 ----
    kana = len(KANA.findall("".join(t for _, _, t in zh_cues)))
    total = max(1, len(HAN.findall("".join(t for _, _, t in zh_cues))) + kana)
    result["日文残留率"] = round(kana / total, 4)

    # ---- 数字保留 ----
    # 日文「2回目」译成「第二次」是正确译法，不能算漏译，
    # 所以阿拉伯数字和中文数字都接受
    # 日文写「3,000円」、中文写「3000日元」，千位分隔符要先去干净再比
    wanted = set(NUMBER.findall("".join(j for j, _ in pairs).replace(",", "")))
    zh_all = "".join(t for _, _, t in zh_cues).replace(",", "")

    def number_kept(value):
        if value in zh_all:
            return True
        return any(form in zh_all for form in chinese_forms(value))

    kept = [value for value in wanted if number_kept(value)]
    result["数字保留率"] = round(len(kept) / len(wanted), 3) if wanted else 1.0

    # ---- 长度比异常 ----
    ratios = []
    for j, z in pairs:
        if len(strip_symbols(j)) >= 4:
            ratios.append(len(strip_symbols(z)) / max(1, len(strip_symbols(j))))

    # 日译中的字数比基线在 0.5 附近（中文更紧凑），实测 5% 分位 0.11、
    # 95% 分位 0.93。所以低于 0.3 视为漏译、高于 1.3 视为加戏。
    outliers = [r for r in ratios if r < 0.3 or r > 1.3]
    result["长度比异常率"] = round(len(outliers) / max(1, len(ratios)), 3)
    result["平均长度比"] = round(sum(ratios) / max(1, len(ratios)), 2)

    # ---- 读速 ----
    # 6.5 字/秒以内算舒适区，超过 8.5 是母语者的扫读极限、必然漏看。
    # 单看平均值或最大值会被「0.3 秒的叹词」带偏，所以用分位 + 超载率。
    speeds = sorted(
        len(text.replace("\n", "")) / (end - start)
        for start, end, text in zh_cues
        if end - start > 0.3 and text.strip()
    )

    if speeds:
        p90 = speeds[min(len(speeds) - 1, int(len(speeds) * 0.9))]
        result["读速P90"] = round(p90, 1)
        result["舒适区占比"] = round(sum(1 for x in speeds if x <= 6.5) / len(speeds), 3)
        result["超载率"] = round(sum(1 for x in speeds if x > 8.5) / len(speeds), 3)
    else:
        result["读速P90"] = None
        result["舒适区占比"] = None
        result["超载率"] = None

    # ---- 重复 ----
    texts = [z for _, z in pairs]
    adjacent = sum(1 for i in range(1, len(texts)) if texts[i] == texts[i - 1] and len(texts[i]) > 1)
    near = 0
    for i in range(len(texts)):
        for j in range(i + 1, min(i + 5, len(texts))):
            if len(texts[i]) > 4 and difflib.SequenceMatcher(None, texts[i], texts[j]).ratio() > 0.9:
                near += 1

    result["相邻重复"] = adjacent
    result["近距离重复"] = near

    # ---- 断句碎度 ----
    unfinished = sum(1 for _, _, t in ja_cues if t and t.rstrip()[-1] not in SENTENCE_END)
    result["日文碎片率"] = round(unfinished / max(1, len(ja_cues)), 3)

    # ---- 条数 ----
    result["日文条数"] = len(ja_cues)
    result["中文条数"] = len(zh_cues)
    result["条数差"] = len(zh_cues) - len(ja_cues)

    return result


def judge(ja_cues, zh_cues, sample=20):
    """让本地模型抽样打分。返回 (均分, 明细)。"""

    if len(ja_cues) < sample:
        sample = len(ja_cues)

    pairs = pair_by_group(ja_cues, zh_cues)

    step = max(1, len(pairs) // sample)
    picks = [i for i in range(0, len(pairs), step)][:sample]

    scores = []
    detail = []

    for index in picks:

        ja, zh = pairs[index]

        if not ja or not zh:
            continue

        prompt = (
            "下面是日文字幕和它的中文译文。请只打 1 到 5 分，"
            "5 分表示意思准确、中文通顺，1 分表示漏译或意思错了。"
            "只输出一个数字，不要解释。\n\n"
            f"日文：{ja}\n中文：{zh}"
        )

        try:
            import translate as tr

            answer = tr.complete(prompt, max_tokens=8)
            score = int(re.search(r"[1-5]", answer).group())
        except Exception:
            continue

        scores.append(score)
        detail.append({"ja": ja, "zh": zh, "score": score})

    if not scores:
        return None, []

    return round(sum(scores) / len(scores), 2), detail


def run_one(video, skip_transcribe, do_judge):
    video = Path(video)
    CACHE.mkdir(parents=True, exist_ok=True)
    cache_ja = CACHE / f"{video.stem}.ja.srt"

    started = time.time()

    env = dict(os.environ)
    env.setdefault("ONKOKU_RUNTIME_DIR", str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Onkoku" / "runtime"))
    env.setdefault("ONKOKU_MODEL_DIR", str(ROOT / "models"))

    cache_zh = CACHE / f"{video.stem}.zh.srt"

    if skip_transcribe and cache_ja.exists():
        transcribe_time = 0.0
    else:
        purge_temp()
        transcribe(video, cache_ja)
        transcribe_time = time.time() - started

    ensure_server(env)
    purge_temp()
    zh_path, translate_time = translate(cache_ja, cache_zh, env)

    ja_cues = load_srt(cache_ja)
    zh_cues = load_srt(zh_path)

    if ja_cues and not zh_cues:
        raise RuntimeError(
            f"中文字幕是空的（{zh_path.name}，{zh_path.stat().st_size} 字节）"
        )

    metrics = measure(ja_cues, zh_cues, reference_text(video, env))
    metrics["识别耗时"] = round(transcribe_time, 1)
    metrics["翻译耗时"] = round(translate_time, 1)

    if do_judge:
        average, detail = judge(ja_cues, zh_cues)
        metrics["盲评均分"] = average
    else:
        detail = []

    return metrics, detail


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--clips", nargs="*", default=None)
    parser.add_argument("--skip-transcribe", action="store_true")
    parser.add_argument("--judge", action="store_true")
    parser.add_argument("--json", default=None)
    parser.add_argument("--model", default=None, help="指定权重文件名或绝对路径")
    args = parser.parse_args()

    global MODEL_OVERRIDE
    MODEL_OVERRIDE = args.model or ""

    clips = args.clips or DEFAULT_CLIPS

    rows = []

    for clip in clips:

        path = Path(clip)

        if not path.exists():
            print(f"跳过（不存在）：{clip}")
            continue

        print(f"\n=== {path.name} ===", flush=True)

        try:
            metrics, detail = run_one(path, args.skip_transcribe, args.judge)
        except Exception as exc:
            print(f"失败：{exc}")
            continue

        metrics["样片"] = path.name
        rows.append(metrics)

        if args.judge and detail:
            worst = sorted(detail, key=lambda item: item["score"])[:2]
            for item in worst:
                print(f"  [{item['score']}分] {item['ja']} → {item['zh']}")

    if not rows:
        print("\n没有可用结果")
        return 1

    keys = [
        "识别字符保留率", "日文残留率", "数字保留率", "长度比异常率", "平均长度比",
        "读速P90", "舒适区占比", "超载率",
        "相邻重复", "近距离重复", "日文碎片率",
        "日文条数", "中文条数", "条数差", "识别耗时", "翻译耗时",
    ]

    if args.judge:
        keys.append("盲评均分")

    print("\n" + "=" * 78)
    print("指标".ljust(14) + "".join(f"{(r['样片'][:12]):>14}" for r in rows))
    print("-" * 78)

    for key in keys:
        line = key.ljust(14)
        for row in rows:
            value = row.get(key, "-")
            line += f"{str(value):>14}"
        print(line)
    print("=" * 78)

    if args.json:
        Path(args.json).write_text(
            json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\n明细已写入 {args.json}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
