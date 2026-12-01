from pathlib import Path
import json
import os
import time
from collections import deque
import re
import sys
import urllib.request

import paths

ROOT = paths.RESOURCE_DIR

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

# 识别不可靠的行不送翻译：模型会把「クリプトスティングチュース」这种乱码
# 编成一句通顺的中文，用户根本看不出是假的。留个标记，最后统一剔除。
UNRELIABLE_MARK = "__skip__"

UNRELIABLE_FRAGMENTS = (
    "ご視", "ご聴", "視聴ありがとう", "チャンネル登録",
)


def is_unreliable(text, seconds):
    """判断这条日语能不能交给翻译。

    只认「肯定不是人话」的三种情况。刻意不按复读判：真实对白里
    「待って待って」「そうそうそうそう」「いやいやいや」满地都是，
    按复读判会把正常台词一起删掉（实测 39 条里误杀 34 条）。
    """

    core = re.sub(r"[\s、。，．!?！？「」『』…♪〜~・]", "", text)

    if not core:
        return True

    # 1) whisper 的固定幻听
    if any(fragment in core for fragment in UNRELIABLE_FRAGMENTS):
        return True

    # 2) 整条都是长片假名：正常对白不会这么写
    #    全片 1348 条只命中 2 条，都是 ASR 乱码
    if len(core) >= 10 and re.fullmatch(r"[ァ-ヴー・]+", core):
        return True

    # 3) 完全不含日文字符（假名/汉字），比如 whisper 吐出的「memememe」
    if len(core) >= 3 and not re.search(r"[ぁ-んァ-ヴ一-龥]", core):
        return True

    return False


def timeline_seconds(timeline):
    """'00:01:02,500 --> 00:01:05,000' → (62.5, 65.0)"""

    match = re.match(
        r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)",
        timeline,
    )

    if not match:
        return None

    h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(g) for g in match.groups())

    return (
        h1 * 3600 + m1 * 60 + s1 + ms1 / 1000,
        h2 * 3600 + m2 * 60 + s2 + ms2 / 1000,
    )


def format_timeline(start, end):
    def one(value):
        hours = int(value // 3600)
        minutes = int(value % 3600 // 60)
        seconds = int(value % 60)
        millis = int(round((value - int(value)) * 1000))

        if millis == 1000:
            seconds += 1
            millis = 0

        return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"

    return f"{one(start)} --> {one(end)}"


# 上下文窗口：往前带几条（含译文）、往后带几条（只有日语）
CONTEXT_BEFORE = 2
CONTEXT_AFTER = 2


def build_prompt(text, history=None, ahead=None):
    """带上前后文做锚点，输出仍然只有当前这一条。

    之前只带「上一条」。断句是按长度切的，一句日语常被拆成两条甚至三条，
    只带前一条时，被拆开的后半句仍然不知道主语和称谓，翻出来人称会飘。
    现在往前带两条（日语 + 已出的译文），往后带两条日语——后面的只作为
    语境，明确告诉模型「不要翻译」，避免它多输出。

    注意：这是「给更多输入语境」，仍然一条一请求。曾经试过「多条一批 +
    编号输出」，格式能对齐但更慢（18.5s vs 16.7s），还会丢句、加说话人
    前缀、把专有名词原样留在中文里，所以没采用。
    """

    lines = [
        "将下面的日语字幕翻译成简体中文，用于影视字幕。",
        "要求：口语化，像人在说话，不要书面语腔，不要逐词直译；"
        "短句就译短句，不要为了通顺硬加主语或连词。",
        "字幕来自连续对白，请参考前后文，保持人称、称谓和术语一致。",
        "原文是机器自动转写的，可能有同音字、人名或术语识别错误。"
        "遇到明显说不通的地方，按上下文判断它实际说的是什么再翻译，"
        "不要把错字照搬进译文。",
        "人名、地名、乐队名、游戏名这类专有名词，用音译或保留原文，"
        "不要按字面译成普通名词（片假名的乐队名不要翻成日用品）。",
        "只输出这一条的中文译文，不要解释，不要加引号，不要输出日文。",
        "",
    ]

    if history:
        lines.append("【上文】")

        for ja, zh in history:
            lines.append(f"日语：{ja}")
            lines.append(f"译文：{zh or '（未译）'}")

        lines.append("")

    if ahead:
        lines.append("【下文，仅供理解，不要翻译】")

        for ja in ahead:
            lines.append(f"日语：{ja}")

        lines.append("")

    # 目标必须放在最后、并以「译文：」收尾：否则模型会顺着上面的
    # 「日语：/译文：」列表继续写，实测 227 条里有 14 条把提示词本身
    # 当成了译文输出
    lines.append(f"【待翻译】日语：{text}")
    lines.append("译文：")

    return "\n".join(lines)


def clean_translation(raw):
    """把模型的多余输出切掉。

    带了前后文之后，模型偶尔会顺着提示词继续写「日语：…」「【下文】」这类
    结构。这里只保留第一行有效译文，遇到标记就截断。
    """

    if not raw:
        return ""

    text = raw.strip()

    for marker in ("【上文】", "【下文", "【待翻译】", "日语：", "译文：", "【"):
        position = text.find(marker)

        if position > 0:
            text = text[:position]

    # 只留第一行，去掉模型自己加的行首标记和引号
    text = text.splitlines()[0].strip() if text.splitlines() else ""
    text = text.lstrip("译文：: ").strip()
    text = text.strip("「」\"'“”")

    return text


def resolve_endpoint():
    """解析当前翻译配置，返回 (url, key, model)。"""

    config = load_config()
    translation_config = config["translation"]

    engine = translation_config.get("engine", "local")
    api_url = translation_config.get(
        "api_url", "http://127.0.0.1:8080/v1/chat/completions"
    )
    api_key = translation_config.get("api_key", "")

    # 多套配置：API 模式下以选中的那套为准。本地模式仍然用 api_url
    # 指向本地服务，不能被这里覆盖。
    if engine == "api":
        configs = translation_config.get("apis") or []

        try:
            index = int(translation_config.get("api_active", 0))
        except (TypeError, ValueError):
            index = 0

        if 0 <= index < len(configs):
            active = configs[index]
            api_url = active.get("url") or api_url
            api_key = active.get("key") or api_key

    api_model = translation_config.get("api_model", "")
    model = translation_config.get("model", "Hy-MT3-7B-Q4_K_M.gguf")

    if engine == "local":
        request_model = model

    elif engine == "api":

        if not api_model:
            raise RuntimeError("API 模式没有设置 api_model。")

        request_model = api_model

    else:
        raise RuntimeError(f"未知的翻译引擎：{engine}")

    return api_url, api_key, request_model


def complete(prompt, max_tokens=256, clean=True):
    """发一次请求，返回模型输出的文本。"""

    api_url, api_key, request_model = resolve_endpoint()

    body = {
        "model": request_model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.1,
        "top_p": 0.6,
        "max_tokens": max_tokens,
        "stream": False,
    }

    data = json.dumps(body, ensure_ascii=False).encode("utf-8")

    headers = {"Content-Type": "application/json"}

    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    request = urllib.request.Request(
        api_url, data=data, headers=headers, method="POST"
    )

    started = time.time()

    try:

        with urllib.request.urlopen(request, timeout=120) as response:
            result = json.loads(response.read().decode("utf-8"))

    except Exception as e:
        raise RuntimeError(f"翻译 API 请求失败：{e}")

    if os.environ.get("ONKOKU_DEBUG_TIME"):
        print(f"[TIME] {time.time() - started:.2f}s", flush=True)

    try:
        content = result["choices"][0]["message"]["content"]

    except (KeyError, IndexError, TypeError):
        raise RuntimeError(f"翻译 API 返回格式异常：\n{result}")

    return clean_translation(content) if clean else (content or "").strip()


BATCH_SIZE = 3


def build_batch_prompt(texts, history=None, ahead=None):
    """一次翻多条，按编号输出。

    实测同一模型：单条 0.72 秒/句，3 条一批 0.59 秒/句，请求数减到三分之一；
    到 5 条一批速度只再快 0.02 秒，但模型开始为整段通顺牺牲单句完整性，
    出现漏字（「时钟的指针」在 8 条一批时变成「钟指正指向」），所以定在 3 条。
    """

    lines = [
        "把下面编号的日语字幕翻译成简体中文，用于影视字幕。",
        "要求：口语化、像人说话，不逐词直译；参考上下文保持人称和术语一致。",
        "原文是机器转写，可能有同音字或人名识别错误，说不通的地方按上下文判断。",
        "人名、地名、乐队名、游戏名用音译或保留原文，不要按字面译成普通名词。",
        f"严格输出 {len(texts)} 行，每行以对应编号开头（格式「1. 译文」），"
        "不要解释，不要输出日文，不要合并或省略任何一条。",
        "",
    ]

    if history:
        lines.append("【上文】")

        for ja, zh in history:
            lines.append(f"日语：{ja}")
            lines.append(f"译文：{zh or '（未译）'}")

        lines.append("")

    if ahead:
        lines.append("【下文，仅供理解，不要翻译】")

        for ja in ahead:
            lines.append(f"日语：{ja}")

        lines.append("")

    lines.append("【待翻译】")

    for position, text in enumerate(texts, 1):
        lines.append(f"{position}. {text}")

    lines.append("")

    return "\n".join(lines)


def translate_batch(texts, history=None, ahead=None):
    """返回译文列表；格式不对返回 None，由调用方退回逐条翻译。"""

    prompt = build_batch_prompt(texts, history, ahead)

    answer = complete(prompt, max_tokens=120 + 60 * len(texts), clean=False)

    found = {}

    for line in answer.splitlines():
        match = re.match(r"^\s*(\d{1,2})[.、．:：]\s*(.+)$", line)

        if match:
            found[int(match.group(1))] = match.group(2).strip()

    if sorted(found) != list(range(1, len(texts) + 1)):
        return None

    translated = [
        clean_translation(found[position])
        for position in range(1, len(texts) + 1)
    ]

    if any(not item for item in translated):
        return None

    return translated


def translate_text(text, history=None, ahead=None):

    prompt = build_prompt(text, history, ahead)
    translated = complete(prompt)

    if not translated:
        raise RuntimeError("翻译 API 返回了空译文")

    return translated


def get_output_file(input_file):

    input_file = Path(input_file)

    if input_file.name.endswith(".ja.srt"):
        filename = (
            input_file.name[:-7]
            + ".zh.srt"
        )
    else:
        filename = (
            input_file.stem
            + ".zh.srt"
        )

    return (
        paths.TEMP_DIR
        / filename
    )


def parse_blocks(text):
    """把 SRT 切成 [序号, 时间轴, 文本]，保持原顺序。"""
    blocks = []

    for block in re.split(
        r"\r?\n\s*\r?\n",
        text.strip(),
    ):
        lines = block.splitlines()

        if len(lines) < 2:
            continue

        blocks.append([
            lines[0].strip(),
            lines[1].strip(),
            "\n".join(lines[2:]).strip(),
        ])

    return blocks


def resume_prefix(blocks, output_file):
    """上次翻到哪儿了，返回已确认可复用的输出块。

    只按「序号 + 时间轴」对齐，不比对正文（正文已经是中文了）。对不上就
    说明这份字幕不是同一段视频的，直接当没有进度，别把别的片子接着翻。
    """
    try:
        done = parse_blocks(output_file.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError):
        return []

    if not done:
        return []

    for index, (number, timeline, body) in enumerate(done):

        if index >= len(blocks):
            return []

        if number != blocks[index][0] or timeline != blocks[index][1]:
            print("已有的中文 SRT 与这次输入对不上，重新开始翻译")
            return []

        # 最后一条只写了一半（进程被杀），丢掉它重新翻
        if not body and blocks[index][2]:
            return done[:index]

    return done


SPLIT_LIMIT = 24
SPLIT_PUNCT = "，。、？！…—；："


def split_text(text, limit=SPLIT_LIMIT):
    """把一段过长的中文切成若干不超过 limit 的片段。

    切点优先落在标点之后，并尽量靠近中点；两半都不能太短，否则会出现
    「。」单独成一行这种没法读的效果。
    """

    pieces = [text]
    result = []

    while pieces:
        current = pieces.pop(0)

        if len(current) <= limit:
            result.append(current)
            continue

        candidates = [
            index for index in range(4, len(current) - 3)
            if current[index - 1] in SPLIT_PUNCT
        ]

        cut = min(candidates, key=lambda i: abs(i - len(current) / 2)) if candidates else len(current) // 2

        left, right = current[:cut].strip(), current[cut:].strip()

        if not left or not right:
            result.append(current)
            continue

        pieces = [left, right] + pieces

    return result


def finalize_srt(output_file, limit=SPLIT_LIMIT):
    """翻译收尾：去掉跳过的行，把过长的中文切成两条或多条。

    时间按字数比例分配，保证每条的阅读速度一致。
    """

    try:
        blocks = parse_blocks(
            output_file.read_text(encoding="utf-8-sig")
        )
    except (OSError, UnicodeDecodeError):
        return 0, 0

    kept = []
    dropped = 0

    for number, timeline, body in blocks:
        if body.strip() == UNRELIABLE_MARK:
            dropped += 1
            continue
        kept.append([number, timeline, body])

    result = []
    split_count = 0

    for number, timeline, body in kept:

        text = body.strip()

        if len(text) <= limit or not text:
            result.append([number, timeline, body])
            continue

        span = timeline_seconds(timeline)

        if not span:
            result.append([number, timeline, body])
            continue

        pieces = split_text(text, limit)

        if len(pieces) < 2:
            result.append([number, timeline, body])
            continue

        start, end = span
        total_chars = sum(len(piece) for piece in pieces)
        cursor = start

        for index, piece in enumerate(pieces):
            share = (end - start) * (len(piece) / total_chars)

            if index == len(pieces) - 1:
                piece_end = end
            else:
                piece_end = cursor + share

            result.append([
                number,
                format_timeline(cursor, piece_end),
                piece,
            ])
            cursor = piece_end

        split_count += 1

    with output_file.open("w", encoding="utf-8") as handle:
        for index, (number, timeline, body) in enumerate(result, 1):
            handle.write(f"{index}\n{timeline}\n{body}\n\n")

    return dropped, split_count


def translate_srt(input_file):

    input_file = Path(input_file)

    if not input_file.exists():
        raise FileNotFoundError(
            f"找不到字幕文件：{input_file}"
        )

    output_file = get_output_file(input_file)

    print("=" * 50)
    print("Subtitle Translator")
    print("=" * 50)
    print(f"输入：{input_file}")
    print(f"输出：{output_file}")
    print()

    text = input_file.read_text(
        encoding="utf-8-sig"
    )

    blocks = parse_blocks(text)

    total = len(blocks)

    # 断点续传：翻一条写一条，进程被杀 / 断电之后重跑能接着往下走
    existing = resume_prefix(blocks, output_file)

    done = len(existing)

    # 续传时把已经翻过的最后几条补进上下文，否则续上的第一条仍然「没有上文」
    history = deque(maxlen=CONTEXT_BEFORE)

    for position in range(max(0, done - CONTEXT_BEFORE), done):
        if position < len(blocks):
            history.append((
                blocks[position][2],
                existing[position][2] if position < len(existing) else "",
            ))

    if done:
        print(
            f"发现上次的进度：{done}/{total} 条已完成，接着翻"
        )
        print()

    if done >= total:
        print("中文字幕已经完整，不需要重翻")
        finalize_srt(output_file)
        return output_file

    output_file.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    # 先按已确认的前缀重写一遍，顺便丢掉可能写坏的尾条
    with output_file.open("w", encoding="utf-8") as handle:

        for number, timeline, body in existing:
            handle.write(
                f"{number}\n{timeline}\n{body}\n\n"
            )

        index = done

        while index < total:

            number, timeline, subtitle_text = blocks[index]

            if not subtitle_text:
                handle.write(f"{number}\n{timeline}\n\n")
                handle.flush()
                index += 1
                continue

            span = timeline_seconds(timeline)
            duration = (span[1] - span[0]) if span else 3.0

            if is_unreliable(subtitle_text, duration):
                print(
                    f"[{index + 1}/{total}] "
                    f"{subtitle_text}  → 识别不可靠，跳过"
                )

                handle.write(
                    f"{number}\n{timeline}\n{UNRELIABLE_MARK}\n\n"
                )
                handle.flush()

                print(
                    f"[TRANSLATE_PROGRESS] {index + 1}/{total}",
                    flush=True
                )

                index += 1
                continue

            # 攒一批：往后取连续、非空、识别可靠的条目。遇到空行或不可靠的
            # 条目就断开，保证写出顺序和进度跟逐条处理时完全一致
            batch = []
            cursor = index

            while cursor < total and len(batch) < BATCH_SIZE:

                candidate_number, candidate_timeline, candidate_text = blocks[cursor]

                if not candidate_text:
                    break

                candidate_span = timeline_seconds(candidate_timeline)
                candidate_duration = (
                    (candidate_span[1] - candidate_span[0])
                    if candidate_span else 3.0
                )

                if is_unreliable(candidate_text, candidate_duration):
                    break

                batch.append((
                    candidate_number,
                    candidate_timeline,
                    candidate_text,
                ))
                cursor += 1

            upcoming = []

            for step in range(cursor, min(total, cursor + CONTEXT_AFTER)):
                if blocks[step][2]:
                    upcoming.append(blocks[step][2])

            if len(batch) == 1:
                print(f"[{index + 1}/{total}] {batch[0][2]}")

                translated_list = [
                    translate_text(batch[0][2], list(history), upcoming)
                ]

            else:
                print(
                    f"[{index + 1}/{total}] "
                    f"本批 {len(batch)} 条，首条：{batch[0][2]}"
                )

                translated_list = translate_batch(
                    [item[2] for item in batch],
                    list(history),
                    upcoming,
                )

                if translated_list is None:
                    print("    批量输出格式不对，这一批退回逐条重翻")

                    translated_list = [
                        translate_text(item[2], list(history), upcoming)
                        for item in batch
                    ]

            for offset, (item_number, item_timeline, item_text) in enumerate(batch):

                translated = translated_list[offset]

                print(f"    → {translated}")

                print(
                    f"[TRANSLATE_PROGRESS] {index + offset + 1}/{total}",
                    flush=True
                )

                handle.write(
                    f"{item_number}\n{item_timeline}\n{translated}\n\n"
                )
                handle.flush()

                history.append((item_text, translated))

            index = cursor

    dropped, split_count = finalize_srt(output_file)

    if dropped:
        print(f"剔除 {dropped} 条识别不可靠的译文")

    if split_count:
        print(f"切开 {split_count} 条过长的字幕")

    print()
    print("=" * 50)
    print("翻译完成")
    print("=" * 50)
    print(f"中文 SRT：{output_file}")

    return output_file


if __name__ == "__main__":

    if len(sys.argv) < 2:
        print("用法：")
        print(
            'python translate.py "日语字幕.ja.srt"'
        )
        sys.exit(1)

    translate_srt(
        sys.argv[1]
    )