from pathlib import Path
import json
import os
import time
from collections import Counter, deque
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

# 整句并成一条字幕时，组内其余各条写这个占位符：条数保持 1:1，断点续传
# 的进度判断就不用改；收尾时再统一过滤掉。
MERGED_MARK = "__merged__"

# 整句字幕的门槛：超过任一条就拆成两条
MERGE_MAX_CHARS = 30
MERGE_MAX_SECONDS = 7.0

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


def load_glossary():
    """从「日文=中文」里取出译名对照，拼进 system 提示。

    同一个输入框同时喂两边：左边给 whisper 纠音（见 transcribe.py），
    这里的完整对照给翻译模型定译名。两份都来自 ONKOKU_WHISPER_PROMPT，
    整片不变，所以 system 段仍然能命中 KV 缓存。
    """

    raw = os.environ.get("ONKOKU_WHISPER_PROMPT", "").strip()

    if not raw:
        return ""

    pairs = []

    for line in raw.replace("，", "\n").splitlines():

        if "=" not in line:
            continue

        japanese, chinese = line.split("=", 1)
        japanese = japanese.strip()
        chinese = chinese.strip()

        if japanese and chinese:
            pairs.append(f"{japanese} → {chinese}")

    if not pairs:
        return ""

    return "译名对照（原文出现时按右列译，不要意译或音译成别的）：\n" + "\n".join(pairs)


BASE_SYSTEM_PROMPT = (
    "你是日语到简体中文的影视字幕翻译。"
    "译文要口语化、像人在说话，不逐词直译；短句就译短句，"
    "不要为了通顺补充原文没有的主语、连词或感叹词。"
    "字幕来自连续对白，参考前后文保持人称、称谓和术语一致；"
    "但原文没说主语时，不要擅自断定是谁在说。"
    "原文是机器自动转写的，可能有同音字、人名或术语识别错误，"
    "说不通的地方按上下文判断它实际说的是什么再翻，不要照搬错字。"
    "人名、地名、乐队名、游戏名这类专有名词用音译或保留原文，"
    "不要按字面译成普通名词。"
    "只输出中文译文，不要解释，不要加引号，不要输出日文，不要标注说话人。"
)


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

    # 固定指令在 SYSTEM_PROMPT 里（走 system 消息，能复用 KV 缓存），
    # 这里只放这次请求独有的内容
    lines = []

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


MARK_LINE = re.compile(r"^\s*\[(\d+)\]\s*(.*)$", re.M)


def build_marked_prompt(fragments, history=None, ahead=None):
    """让模型按段输出，自己决定怎么切。

    一句话被切成 N 段日文，机械切回中文必然错位（中文语序和日文不同）。
    改由模型边翻边分派：给 N 段日文，要求输出 N 行带 [k] 标记的中文。
    模型懂语义，切点自然落在该落的地方。
    """

    lines = []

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

    lines.append(
        f"【待翻译，共 {len(fragments)} 段】"
        "下面是同一句话被时间轴切开的片段，按顺序逐段翻译。"
    )

    for index, fragment in enumerate(fragments, 1):
        lines.append(f"[{index}] {fragment}")

    lines.append("")
    lines.append(
        "输出要求：每行以 [序号] 开头，段数与原文相同，顺序不变。"
        "不要合并相邻段，也不要一段拆成两行；某段只是半句就译成半句。"
        "只输出这些行，不要多写任何解释。"
    )
    lines.append("译文：")

    return "\n".join(lines)


def parse_marked(raw, count):
    """从模型输出里取出 N 段译文，对不上就返回 None。"""

    for text in (raw, clean_translation(raw)):

        found = {}

        for match in MARK_LINE.finditer(text or ""):
            index = int(match.group(1))
            if 1 <= index <= count and index not in found:
                found[index] = match.group(2).strip()

        if len(found) == count and all(found.get(k) for k in range(1, count + 1)):
            return [found[k] for k in range(1, count + 1)]

    return None


def translate_marked(fragments, history, ahead, attempts=2):
    """按段翻译，失败返回 None 交给调用方回退。"""

    for attempt in range(attempts):

        prompt = build_marked_prompt(fragments, history, ahead)

        try:
            raw = complete(prompt)
        except Exception:
            continue

        pieces = parse_marked(raw, len(fragments))

        if pieces:
            return pieces

        if attempt + 1 < attempts:
            print("    分段标记对不上，重试一次")

    return None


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
    llama_port = os.environ.get("ONKOKU_LLAMA_PORT", "8080")
    local_url = f"http://127.0.0.1:{llama_port}/v1/chat/completions"

    api_key = translation_config.get("api_key", "")

    # 本地模式永远用动态端口拼出来的地址。配置里那个 api_url 是给 API 模式
    # 用的历史字段，照抄它会把请求发到写死的 8080——而 llama-server 现在跑在
    # 系统分配的端口上，症状就是「引擎已就绪」但每个请求都连接被拒
    if engine == "local":
        api_url = local_url
    else:
        api_url = translation_config.get("api_url") or local_url

    # 是否 llama.cpp 后端，由引擎决定，不能靠 URL 前缀猜：
    # 用户可能在 API 模式下连 127.0.0.1 上的 Ollama / vLLM / LM Studio，
    # 它们收到 grammar、cache_prompt 这些 llama.cpp 专有字段会直接 400
    is_local = engine == "local"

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

    return api_url, api_key, request_model, is_local


KATAKANA_WORD = re.compile(r"[ァ-ヴ][ァ-ヴー]{3,}")


def auto_glossary(blocks, min_count=2, limit=15):
    """扫全片的片假名长词，让模型一次性给出译名。

    动画里大量自造词（サイバーサイコ、ネットランナー 这类），7B 会在前半集
    译成「网络行者」、后半集译成「黑客」——同一个词前后不一致，观众会以为
    是两个东西。全片扫一遍、集中定一次译名，再塞进 system 提示，就统一了。

    只取出现 ≥2 次的词：单集里反复出现的才算术语；出现一次的猜错了反而更糟。
    实测 24 分钟的一集，这个门槛能捞到 5 个词（アラサカ、ソウルキラー 这类）。
    """

    counts = Counter()

    for _, _, text in blocks:
        for word in KATAKANA_WORD.findall(text or ""):
            counts[word] += 1

    picked = [word for word, count in counts.most_common() if count >= min_count][:limit]

    # 用户手动填过的词不碰：他的译名一定比模型猜的准
    existing = os.environ.get("ONKOKU_WHISPER_PROMPT", "")
    manual = {
        line.split("=", 1)[0].strip()
        for line in existing.replace("，", "\n").splitlines()
        if "=" in line
    }

    picked = [word for word in picked if word not in manual]

    if len(picked) < 2:
        return ""

    # 逐个问。给一串词让它一次输出多行，7B 会把它们当成一句话合起来翻
    # （实测 5 个词只回 1 行），逐个问反而稳，每个约 1 秒。
    #
    # 带上首次出现的台词：光看「アラサカ」它只会音译成「阿拉萨卡」，
    # 带上一句台词、并要求「中文圈通用官方译名」，才可能想起「荒坂」。
    lines = []

    for word in picked:

        sample = next(
            (text for _, _, text in blocks if word in (text or "")),
            "",
        )

        prompt = (
            "请给出以下日语专有名词在对应语境下的中文官方译名。"
            "如果是动漫、游戏、影视的设定词，用中文圈通用的官方译名；"
            "没有特定译名就音译。只输出译名本身，不要解释。\n"
            f"台词例句：{sample[:60]}\n"
            f"目标词：{word}\n"
            "中文译名："
        )

        try:
            answer = (complete(prompt, max_tokens=32) or "").strip()
        except Exception:
            continue

        answer = answer.splitlines()[0].strip() if answer else ""

        if answer and len(answer) <= 12 and not re.search(r"[ぁ-んァ-ヴ]", answer):
            lines.append(f"{word}={answer}")

    return "，".join(lines)


def save_auto_glossary(pairs):
    """把自动生成的词表落到文件，让界面能读出来展示。

    词表是模型猜的（アラサカ → 阿拉萨卡），猜得对不对只有用户知道。
    不落到界面上，用户就只能一直用错的译名。
    """

    if not pairs:
        return False

    try:
        import paths

        paths.APP_DATA.mkdir(parents=True, exist_ok=True)
        (paths.APP_DATA / "auto_glossary.txt").write_text(
            pairs.replace("，", "\n"), encoding="utf-8"
        )
        return True
    except Exception:
        return False


def build_system_prompt():
    glossary = load_glossary()

    if glossary:
        return BASE_SYSTEM_PROMPT + "\n" + glossary

    return BASE_SYSTEM_PROMPT


_SPEED_SAMPLES = []
_SPEED_WARNED = False

# 本地 7B 正常能跑到 15~25 token/秒。跌破这个数基本只有一个原因：
# 显存不够，模型被换页到内存里跑。不提示的话，用户只会觉得「这软件怎么这么慢」。
SPEED_WARN_RATE = 5.0


def _note_speed(started, result):
    """记录生成速度，持续过慢时提示一次。"""

    global _SPEED_WARNED

    if _SPEED_WARNED:
        return

    usage = (result or {}).get("usage") or {}
    tokens = usage.get("completion_tokens")
    elapsed = time.time() - started

    if not tokens or elapsed <= 0:
        return

    _SPEED_SAMPLES.append(tokens / elapsed)

    if len(_SPEED_SAMPLES) < 20:
        return

    average = sum(_SPEED_SAMPLES) / len(_SPEED_SAMPLES)

    if average >= SPEED_WARN_RATE:
        return

    _SPEED_WARNED = True
    print()
    print(f"⚠ 生成速度只有 {average:.1f} token/秒（正常 15~25），翻译会很慢。")
    print("  多半是显存不够、模型在内存里跑。可以试试：")
    print("  · 关掉占显存的程序（浏览器硬件加速、其他本地模型）")
    print("  · 换成更小的模型（Q3 量化）")
    print()


def complete(prompt, max_tokens=256, clean=True, grammar=None,
             system_prompt=None):
    """发一次请求，返回模型输出的文本。"""

    api_url, api_key, request_model, is_local = resolve_endpoint()

    # 固定指令放 system、只把这一条（这一批）的动态内容放 user：
    # llama-server 的前缀缓存从 token 0 开始比对，system 段不变就能一直命中，
    # 每条请求省掉两百多个 token 的 prefill
    messages = []

    system_prompt = system_prompt or build_system_prompt()

    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})

    messages.append({"role": "user", "content": prompt})

    body = {
        "model": request_model,
        "messages": messages,
        "temperature": 0.1,
        "top_p": 0.6,
        "max_tokens": max_tokens,
        "stream": False,
    }

    if is_local:
        body["cache_prompt"] = True

    # GBNF 语法约束和 cache_prompt 都是 llama.cpp 专有字段，
    # 第三方 API 收到未知字段会直接 400，只在本地地址上启用
    if grammar and not is_local:
        grammar = None

    if grammar:
        body["grammar"] = grammar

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

    _note_speed(started, result)

    if os.environ.get("ONKOKU_DEBUG_TIME"):
        print(f"[TIME] {time.time() - started:.2f}s", flush=True)

    try:
        content = result["choices"][0]["message"]["content"]

    except (KeyError, IndexError, TypeError):
        raise RuntimeError(f"翻译 API 返回格式异常：\n{result}")

    return clean_translation(content) if clean else (content or "").strip()


# 一篇一句。曾经做过「一次翻 3 条」，实测只快 10%（0.59 vs 0.63 秒/句），
# 但带来一个查不出来的毛病：模型被 GBNF 强制为很短的碎片输出 [L3] 时，
# 会把上一行补全的内容再抄一遍。实测第 98 条「涉嫌开具不当处方」被抄成
# 第 99 条「涉嫌正在开具处方」——原日文并没有重复。
# 10% 的速度不值得这种跨行污染，何况按句成组翻译之后请求数本来就会减少。
BATCH_SIZE = 1


def build_batch_prompt(texts, history=None, ahead=None):
    """一次翻多条，按编号输出。

    实测同一模型：单条 0.72 秒/句，3 条一批 0.59 秒/句，请求数减到三分之一；
    到 5 条一批速度只再快 0.02 秒，但模型开始为整段通顺牺牲单句完整性，
    出现漏字（「时钟的指针」在 8 条一批时变成「钟指正指向」），所以定在 3 条。
    """

    # 翻译规范在 SYSTEM_PROMPT 里，这里只留这一批的格式要求
    lines = [
        f"下面有 {len(texts)} 条待翻译，逐条对应输出，"
        f"每条以「[L序号] 译文」开头（[L1] 到 [L{len(texts)}]），"
        "不要合并、不要省略、不要解释，不要输出日文，译文里不要带方括号。",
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
        lines.append(f"[L{position}] {text}")

    lines.append("")

    return "\n".join(lines)


def build_batch_grammar(count):
    """生成 GBNF：强制输出 count 行，每行以 [Li] 开头，正文不许换行和方括号。

    这样模型在采样阶段就被锁死格式——Gemini 在评审里指出，纯靠提示词要求
    编号，模型仍可能把两条短句合并写进 1.、再把第三条拆成两半凑行数，
    编号齐全但内容整体错位，事后校验查不出来。
    """

    rules = [
        "root ::= " + ' "\\n" '.join(f"line{i}" for i in range(1, count + 1)),
        r"text ::= [^\r\n\[\]]+",
    ]

    for index in range(1, count + 1):
        rules.append(f'line{index} ::= "[L{index}] " text')

    return "\n".join(rules)


def parse_tagged(text, count):
    """按 [Li] 切段。允许一条译文内部有换行，遇到下一个标签才切。"""

    found = {}
    current = None

    for line in text.splitlines():

        match = re.match(r"^\s*\[L(\d+)\]\s*(.*)$", line)

        if match:
            index = int(match.group(1))

            if index not in range(1, count + 1) or index in found:
                return None

            current = index
            found[current] = [match.group(2).strip()]
            continue

        if current is not None and line.strip():
            found[current].append(line.strip())

    if len(found) != count:
        return None

    return [" ".join(found[i]).strip() for i in range(1, count + 1)]


def looks_aligned(sources, translations):
    """字数比例熔断：日译中的字数比通常在 0.4~1.8。

    合并两条会得到一个明显偏长的译文、另一条明显偏短。这一步专门拦
    「编号齐全但内容错位」——那种情况光看编号是查不出来的。
    """

    for source, translation in zip(sources, translations):

        if len(source) < 4:
            continue

        ratio = len(translation) / len(source)

        if ratio < 0.25 or ratio > 2.5:
            return False

    return True


def translate_batch(texts, history=None, ahead=None):
    """返回译文列表；格式或对齐存疑就返回 None，由调用方退回逐条翻译。"""

    prompt = build_batch_prompt(texts, history, ahead)

    answer = complete(
        prompt,
        max_tokens=120 + 60 * len(texts),
        clean=False,
        grammar=build_batch_grammar(len(texts)),
    )

    parsed = parse_tagged(answer, len(texts))

    if parsed is None:
        return None

    translated = [clean_translation(item) for item in parsed]

    if any(not item for item in translated):
        return None

    if not looks_aligned(texts, translated):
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

    # 断电时最后一条可能连时间轴都没写完（比如截在「00:12:03,100 --> 00:12:」），
    # 这种残条解析出来虽然能对上序号，但内容不可信。正常的写入每条都以
    # 空行结尾，文件末尾不是换行就说明最后一条被截断，只丢这一条重翻，
    # 不要因为半行残渣把整片作废
    try:
        raw_text = output_file.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return done

    if raw_text and not raw_text.endswith("\n"):
        print("最后一条像是写了一半，丢掉它重新翻")
        return done[:-1]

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


def fold_text(text, limit=20):
    """把过长的中文在标点处折成两行显示。

    不再拆成两条字幕：条数和时间轴要 100% 保持一致，否则双语轨和评测都会错位。
    折行只影响显示，不影响任何对齐。
    """

    if len(text) <= limit or "\n" in text:
        return text

    middle = len(text) // 2
    best, best_score = None, None

    for index, char in enumerate(text[:-1]):
        if char not in SPLIT_PUNCT:
            continue
        score = abs(index + 1 - middle)
        if best_score is None or score < best_score:
            best, best_score = index + 1, score

    if best is None or best_score is None or best_score > len(text) // 3:
        return text

    return text[:best] + "\n" + text[best:]


MAX_CHARS_PER_SECOND = 6.0

# 一组日文短于这个时长、字数却不少（说明是"高密度半句"），就把下一条吸进来。
# 0.8 秒翻出 11 个中文字，屏幕上根本读不完——根源是切句时它自己独占了
# 极短的碎片时间轴，不是排版问题。
SHORT_GROUP_SECONDS = 1.2
SHORT_GROUP_MIN_CHARS = 6

# 换人说话通常有明显气口；间隔超过这个值就不合并，避免把两个角色的对白
# 并成一句
MERGE_GAP_SECONDS = 0.45


def pace_cues(rows, min_gap=0.04):
    """读不过来的条目稍微延长结束时间。

    中文比日语占字少，但一个 0.8 秒的日文碎片可能翻出 11 个字，
    按 6 字/秒要 1.8 秒才读得完。动画里这种短促台词特别多，
    实测 298 条里有 28 条读速超过 6 字/秒，最快 13 字/秒。

    只往后延，不越过下一条的开始时间。
    """

    for index, row in enumerate(rows):

        span = timeline_seconds(row[1])

        if not span:
            continue

        start, end = span
        need = len(row[2].replace("\n", "")) / MAX_CHARS_PER_SECOND

        if end - start >= need:
            continue

        limit = start + need

        if index + 1 < len(rows):
            following = timeline_seconds(rows[index + 1][1])
            if following:
                limit = min(limit, following[0] - min_gap)

        if limit > end:
            row[1] = format_timeline(start, limit)

    return rows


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
        if body.strip() in (UNRELIABLE_MARK, MERGED_MARK):
            dropped += 1
            continue
        kept.append([number, timeline, body])

    result = []
    split_count = 0

    for number, timeline, body in kept:

        text = body.strip()

        if not text:
            result.append([number, timeline, body])
            continue

        folded = fold_text(text)

        if folded != text:
            split_count += 1

        result.append([number, timeline, folded])

    result = pace_cues(result)

    # 先写同目录的 .tmp 再 os.replace：这个函数是全量覆盖整份字幕，
    # 如果正好在上面的切分阶段断电，直接覆写会把已经翻好的一整片清空
    tmp_file = output_file.with_name(output_file.name + ".tmp")

    try:
        with tmp_file.open("w", encoding="utf-8") as handle:
            for index, (number, timeline, body) in enumerate(result, 1):
                handle.write(f"{index}\n{timeline}\n{body}\n\n")

            handle.flush()
            os.fsync(handle.fileno())

        os.replace(tmp_file, output_file)

    finally:
        if tmp_file.exists():
            try:
                tmp_file.unlink()
            except OSError:
                pass

    return dropped, split_count


SENTENCE_END = "。！？!?…」』）"

# 切回去时的落点偏好：先找标点，再找虚词
SPLIT_PUNCT = "，、；：。！？…"

# 这些字开头通常是新分句的起点，切在它前面不破坏语义
# 只放"通常开启新分句"的字。的 / 了 / 在 是黏在前面的助词，
# 切在它们之前会切出「…工作 / 的环境」这种残句
SPLIT_LEAD = "是和与但而并将被从对就都也还又很太最更所以如果虽然需要应该"

# 切成两半会读不通的双字词。落在这些词中间时左右挪一个字
CUT_BLOCK = {
    "必须", "已经", "因为", "所以", "但是", "如果", "虽然", "还是", "就是",
    "什么", "这个", "那个", "我们", "他们", "可以", "应该", "需要", "没有",
    "一个", "不是", "这样", "那样", "时候", "现在", "并且", "而且", "或者",
    "不过", "只是", "才能", "能够", "进行", "开始", "实现", "认为", "觉得",
    "问题", "情况", "时候", "地方", "东西", "事情", "时间", "环境",
    "要是", "的话", "一下", "然后", "因为", "怎么", "这样", "那样",
}


def _avoid_bigram(text, cut):
    """切点落在常用双字词中间时，往左或往右挪一个字。"""

    if cut <= 0 or cut >= len(text):
        return cut

    if text[cut - 1:cut + 1] not in CUT_BLOCK:
        return cut

    if cut - 1 > 0:
        return cut - 1

    if cut + 1 < len(text):
        return cut + 1

    return cut


# 动画和综艺里满是「えっ？」「マジで？」这种一到四字的应答，连续几条
# 间隔又很短。按长度规则会被并成一句去翻，对话节奏就没了，还可能把不同
# 角色的台词混成一个人的。
INTERJECTIONS = (
    "えっ", "ええ", "はい", "うん", "いや", "あの", "えーと", "えっと",
    "まじ", "うそ", "なるほど", "そう", "ちょっと", "すみません", "ごめん",
    "おい", "ねえ", "へえ", "ほんと", "たしかに",
)


def _to_hiragana(text):
    """片假名转平假名，这样「マジ」和「まじ」用同一张表就能匹配。"""

    return "".join(
        chr(ord(char) - 0x60) if "ァ" <= char <= "ヶ" else char
        for char in text
    )


def is_interjection(text):
    """一到四字的应答/感叹，单独成句。"""

    stripped = _to_hiragana((text or "").strip().rstrip("。！？!?…、，"))

    if not stripped or len(stripped) > 4:
        return False

    return any(word in stripped for word in INTERJECTIONS)


def collect_sentence(blocks, index, total):
    """从 index 开始，把连续的碎片攒成一个完整句子。

    规则来自实测：一句话平均被切 5~9 段，72% 的碎片没有句末标点。
    - 相邻两条间隔 >= 0.65 秒 → 断（停顿就是句子边界）
    - 上一条以句末标点结尾 → 断
    - 5 条 / 60 字作为软上限，7 条 / 85 字硬上限

    空行、识别不可靠的条目不参与合并，遇到就断，保持和逐条处理一样的顺序。
    """

    group = []
    length = 0
    cursor = index
    previous_end = None

    while cursor < total and len(group) < 7:

        number, timeline, text = blocks[cursor]

        if not text:
            break

        span = timeline_seconds(timeline)
        start, end = span if span else (0.0, 0.0)

        if previous_end is not None and start - previous_end >= 0.65:
            break

        duration = (end - start) if span else 3.0

        if is_unreliable(text, duration):
            break

        # 应答词独立成句：不和前后合并，保住对话节奏
        if is_interjection(text):
            if group:
                break
            group.append((number, timeline, text))
            break

        # 软上限：已经够 5 条或 60 字，且上一条不是半截话，就断
        if group and len(group) >= 5 and length >= 60:
            break

        group.append((number, timeline, text))
        length += len(text)
        previous_end = end

        if text.rstrip()[-1:] in SENTENCE_END:
            break

        if length >= 85:
            break

        cursor += 1

    return _extend_short_group(blocks, index, group, total)


def _extend_short_group(blocks, index, group, total):
    """组太短但字数不少时，把下一条吸进来。

    封口条件（句号、停顿）本身是对的，但按字数切出来的碎片可能只有 0.8 秒，
    却翻出十来个字。这种"高密度半句"要并上后一条才读得完。

    三条硬截断：下一条是应答词（换了个人说话）、间隔 ≥0.45 秒（有气口）、
    或者已经到 7 条上限，都不吸。
    """

    if not group or len(group) >= 7:
        return group

    span = timeline_seconds(group[0][1])
    tail = timeline_seconds(group[-1][1])

    if not span or not tail:
        return group

    span = tail[1] - span[0]
    chars = sum(len(item[2]) for item in group)

    if span >= SHORT_GROUP_SECONDS or chars < SHORT_GROUP_MIN_CHARS:
        return group

    cursor = index + len(group)

    if cursor >= total:
        return group

    number, timeline, text = blocks[cursor]

    if not text or is_interjection(text):
        return group

    following = timeline_seconds(timeline)

    if not following:
        return group

    if following[0] - tail[1] >= MERGE_GAP_SECONDS:
        return group

    if is_unreliable(text, following[1] - following[0]):
        return group

    # 吸进来的那条如果又长又没结束，就一起再往后看，但不超过上限
    group.append((number, timeline, text))

    return _extend_short_group(blocks, index, group, total)


def _snap_cut(text, position, taken):
    """在 position 附近找一个不破坏词义的切点。

    优先切在标点之后（标点留给上一句），其次切在虚词之前，
    都没有就退回原位置。窗口 ±4 字。
    """

    length = len(text)
    position = max(1, min(position, length - 1))

    # 第一轮只找标点，窗口放宽到 ±8：标点是天然的句读边界，
    # 为了够到一个逗号多走几个字，比切在词中间划算
    for offset in range(0, 9):

        for candidate in (position + offset, position - offset):

            if 0 < candidate < length and candidate not in taken:
                if text[candidate - 1] in SPLIT_PUNCT:
                    return candidate

    # 第二轮退到虚词，窗口收窄到 ±4
    for offset in range(0, 5):

        for candidate in (position + offset, position - offset):

            if 0 < candidate < length and candidate not in taken:
                if text[candidate] in SPLIT_LEAD:
                    return candidate

    return position


SENTENCE_END_JA = "。！？!?…」』）"
SENTENCE_END_ZH = "。！？!?…"


def normalize_punctuation(zh_text, ja_text):
    """按日文原文修饰中文标点。

    日文一句话被切成好几条字幕，如果每条中文都收句号，读起来就是一句一句
    断开的（实测 527 条里有 90 条是「日文半句、中文收句号」）。所以：
    - 日文这条没说完 → 去掉中文的句号，留着逗号顿号
    - 日文说完了 → 保留句号
    顺手把日式标点换成中文的。
    """

    text = (zh_text or "").strip()

    if not text:
        return text

    # 日式符号
    text = text.replace("「", "“").replace("」", "”")
    text = text.replace("・", "·").replace("〜", "～")

    # 重复标点收成一个
    for doubled in ("。。", "，，", "、。", "，。", "。，", "！！", "？？"):
        while doubled in text:
            text = text.replace(doubled, doubled[0] if doubled[0] in "。，！？" else "。")

    ja_line = (ja_text or "").strip()

    # 日文没说完，中文也不该收句号
    if ja_line and ja_line[-1] not in SENTENCE_END_JA:

        while text and text[-1] in "。！？":
            text = text[:-1].rstrip()

        # 收尾如果是逗号顿号，也去掉——半句不该以停顿符结尾
        while text and text[-1] in "，、；：":
            text = text[:-1].rstrip()

    return text


def split_clauses(text):
    """按中文标点切成小句，标点跟着前一句。"""

    clauses = []
    buffer = ""

    for char in text:

        buffer += char

        if char in "，、；：。！？…":

            clauses.append(buffer.strip())
            buffer = ""

    if buffer.strip():
        clauses.append(buffer.strip())

    return [c for c in clauses if c]


def _candidate_cuts(text):
    """中文里所有"切了不难受"的位置：标点之后 + 双字词之外。"""

    cuts = set()

    for index in range(1, len(text)):
        if text[index - 1] in SPLIT_PUNCT:
            cuts.add(index)

    return sorted(cuts)


def split_at_punct(text, count):
    """按标点把一段中文切成 count 段，尽量每段字数接近。

    切口只落在标点上；实在找不到标点就退到双字词之外的位置。
    """

    text = (text or "").strip()

    if count <= 1 or len(text) <= count:
        return [text]

    ideal = [len(text) * (index + 1) / count for index in range(count - 1)]

    cuts = []

    for position in ideal:

        best, best_score = None, None

        for index, char in enumerate(text[:-1]):
            if char not in SPLIT_PUNCT:
                continue
            candidate = index + 1
            if cuts and candidate <= cuts[-1] + 1:
                continue
            score = abs(candidate - position)
            if best_score is None or score < best_score:
                best, best_score = candidate, score

        if best is None or best_score is None or best_score > len(text) // (count + 2):
            best = _avoid_bigram(text, _snap_cut(text, int(position), set(cuts)))

        if best <= (cuts[-1] if cuts else 0) + 1 or best >= len(text):
            continue

        cuts.append(best)

    pieces = []
    previous = 0

    for cut in cuts + [len(text)]:
        piece = text[previous:cut].strip()
        if piece:
            pieces.append(piece)
        previous = cut

    return pieces if len(pieces) == count else _rebalance(pieces)


def merge_group_rows(batch, translated_list, sentence):
    """把一组的译文并成尽量少的字幕，其余条用占位符占位。

    切回原时间轴必然错位——日文是 SOV，中文是 SVO，语序倒置。所以整句挂在
    本组的时间跨度上，观众听到哪就看到哪。

    什么时候要切：一句话说完要超过 7 秒，屏幕上挂太久。这时按目标时长决定
    切几条（14 秒就切 3 条，不是硬切两半），每条的字数按比例分配时间。
    """

    if len(batch) < 2:
        return None

    merged = normalize_punctuation("".join(translated_list), sentence)

    if not merged:
        return None

    start = timeline_seconds(batch[0][1])[0]
    end = timeline_seconds(batch[-1][1])[1]
    span = max(0.2, end - start)

    # 按 7 秒一段估需要的条数，再受组内条数限制
    wanted = 1 if span <= MERGE_MAX_SECONDS else int(span // MERGE_MAX_SECONDS) + 1
    count = max(1, min(len(batch), wanted))

    if len(merged) > MERGE_MAX_CHARS:
        count = max(count, min(len(batch), (len(merged) + MERGE_MAX_CHARS - 1) // MERGE_MAX_CHARS))

    pieces = split_at_punct(merged, count) if count > 1 else [merged]

    if not pieces or len(pieces) != count:
        pieces = [merged]
        count = 1

    rows = []
    total_chars = sum(len(piece) for piece in pieces) or 1
    cursor = start

    for index, piece in enumerate(pieces):

        if index == len(pieces) - 1:
            piece_end = end
        else:
            piece_end = cursor + span * len(piece) / total_chars

        rows.append((batch[index][0], format_timeline(cursor, piece_end), piece))
        cursor = piece_end

    rows += [(number, timeline, MERGED_MARK) for number, timeline, _ in batch[len(pieces):]]

    return rows


def _pick_two_way_cut(text):
    """超长句切成两段时，挑一个离中间最近、又不把词切开的标点位置。"""

    middle = len(text) // 2
    best, best_score = middle, None

    for index in range(1, len(text)):
        if text[index - 1] not in SPLIT_PUNCT:
            continue

        score = abs(index - middle)

        if best_score is None or score < best_score:
            best, best_score = index, score

    if best_score is None or best_score > len(text) // 4:
        return _avoid_bigram(text, _snap_cut(text, middle, set()))

    return best


def split_translation(text, durations):
    """把整句译文切回各条原字幕的时间轴。

    关键是**按时间**切，不是按分句数切。原先优先「分句 1:1」，但中文分句
    边界和日文碎片边界并不重合，实测会出现整条错位：
        日「よく見られるというこの光景。」← 中「很多人往同一个方向走」
    听的和看的差一条。

    现在按各条的时长比例算出理想切点，再在附近挑一个标点位置落脚，
    用动态规划选整体偏差最小的组合。
    """

    text = (text or "").strip()

    if not text or not durations:
        return None

    if len(durations) == 1:
        return [text]

    target_count = len(durations)
    total_duration = sum(durations) or target_count

    # 每条的理想切点（按字数比例）
    ideal = []
    accumulated = 0.0

    for duration in durations[:-1]:
        accumulated += duration
        ideal.append(len(text) * accumulated / total_duration)

    candidates = _candidate_cuts(text)

    # 候选不够就按理想位置补几个（不贴边）
    if len(candidates) < target_count - 1:

        for position in ideal:
            cut = _snap_cut(text, int(round(position)), set(candidates))
            if 1 <= cut <= len(text) - 1:
                candidates.append(cut)

        candidates = sorted(set(candidates))

    if len(candidates) < target_count - 1:
        return _split_by_duration(text, durations)

    # 动态规划：从候选里挑 target_count-1 个，让总偏差最小
    count = target_count - 1
    size = len(candidates)
    infinity = float("inf")

    cost = [[infinity] * size for _ in range(count)]
    back = [[-1] * size for _ in range(count)]

    for j in range(size):
        cost[0][j] = (candidates[j] - ideal[0]) ** 2

    for i in range(1, count):
        for j in range(size):
            best, best_k = infinity, -1
            for k in range(j):
                if cost[i - 1][k] == infinity:
                    continue
                # 两条之间至少留两个字
                if candidates[j] - candidates[k] < 2:
                    continue
                value = cost[i - 1][k] + (candidates[j] - ideal[i]) ** 2
                if value < best:
                    best, best_k = value, k
            cost[i][j] = best
            back[i][j] = best_k

    last = min(range(size), key=lambda j: cost[count - 1][j])

    if cost[count - 1][last] == infinity:
        return _split_by_duration(text, durations)

    chosen = [last]

    for i in range(count - 1, 0, -1):
        chosen.append(back[i][chosen[-1]])

    cut_points = [candidates[j] for j in reversed(chosen)]

    pieces = []
    previous = 0

    for cut in cut_points + [len(text)]:
        pieces.append(text[previous:cut].strip())
        previous = cut

    if any(not piece for piece in pieces):
        return _split_by_duration(text, durations)

    return _rebalance(pieces)


def _split_by_duration(text, durations):
    """把整句译文按各条原字幕的时长比例切回去。

    中文比日文短的时候（字数少于条数），切不动就返回 None，
    让调用方退回逐条翻译——硬切只会切出一堆空条。
    """

    text = (text or "").strip()

    if not text or not durations:
        return None

    if len(durations) == 1:
        return [text]

    if len(text) < len(durations) * 2:
        return None

    total = sum(durations) or len(durations)
    cuts = []
    taken = set()
    accumulated = 0.0

    for duration in durations[:-1]:

        accumulated += duration
        ideal = len(text) * accumulated / total
        cut = _avoid_bigram(text, _snap_cut(text, int(round(ideal)), taken))

        # 保证单调、且每条至少留一个字
        floor = (cuts[-1] if cuts else 0) + 1
        ceiling = len(text) - (len(durations) - len(cuts) - 1) - 1
        cut = max(floor, min(cut, ceiling))

        cuts.append(cut)
        taken.add(cut)

    pieces = []
    start = 0

    for cut in cuts + [len(text)]:
        pieces.append(text[start:cut].strip())
        start = cut

    if any(not piece for piece in pieces):
        return None

    return _rebalance(pieces)


def _rebalance(pieces, min_length=4):
    """把过短的碎片匀给邻居。

    按时间比例切出来的中文常常一条特别短（「所以」单独一条很难看），
    从相邻的长条挪两个字过来，总字数不变、条数不变。
    """

    if len(pieces) < 2:
        return pieces

    for index in range(len(pieces)):

        if len(pieces[index]) >= min_length:
            continue

        # 以标点收尾的已经是完整分句了（「然后，」），别为了凑字数把它拆开
        if pieces[index] and pieces[index][-1] in "，、；：。！？…":
            continue

        # 优先往后一条借（后一条通常更长）
        if index + 1 < len(pieces) and len(pieces[index + 1]) > min_length:

            need = min_length - len(pieces[index])
            move = min(need, len(pieces[index + 1]) - 1)

            pieces[index] += pieces[index + 1][:move]
            pieces[index + 1] = pieces[index + 1][move:]

            continue

        # 否则从前一条借
        if index > 0 and len(pieces[index - 1]) > min_length:

            need = min_length - len(pieces[index])
            move = min(need, len(pieces[index - 1]) - 1)

            pieces[index] = pieces[index - 1][-move:] + pieces[index]
            pieces[index - 1] = pieces[index - 1][:-move]

    return pieces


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

    # 全片专有名词先定一次译名，避免前半集「网络行者」后半集「黑客」
    auto = auto_glossary(blocks)

    if auto:
        existing = os.environ.get("ONKOKU_WHISPER_PROMPT", "").strip()
        os.environ["ONKOKU_WHISPER_PROMPT"] = f"{existing}，{auto}" if existing else auto
        print(f"自动词表：{auto}")

        save_auto_glossary(auto)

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

            # 按句成组：连续碎片先合成一个完整句子再翻。
            # 碎片级翻译缺上下文，模型会把半句的含义挪到相邻条去，
            # 实测第 97 条的「患者的医疗」被译到了第 98 条。
            batch = collect_sentence(blocks, index, total)
            cursor = index + len(batch)

            upcoming = []

            for step in range(cursor, min(total, cursor + CONTEXT_AFTER)):
                if blocks[step][2]:
                    upcoming.append(blocks[step][2])

            sentence = "".join(item[2] for item in batch)

            if len(batch) == 1:
                print(f"[{index + 1}/{total}] {batch[0][2]}")

                translated_list = [
                    translate_text(batch[0][2], list(history), upcoming)
                ]

            else:

                print(
                    f"[{index + 1}/{total}] "
                    f"整句 {len(batch)} 段：{sentence}"
                )

                # 试过让模型按段输出（[1][2] 标记、或换行对应），实测 7B 不守
                # 行数约束：5 段只给 4 行、3 段只给 2 行，只能回退到整句翻译
                # 再切回，反而慢 3 倍。这条路走不通，保留原因备查。
                whole = translate_text(sentence, list(history), upcoming)

                durations = []

                for item in batch:
                    span = timeline_seconds(item[1])
                    durations.append((span[1] - span[0]) if span else 3.0)

                translated_list = split_translation(whole, durations)

                if translated_list is None:
                    print("    切不回去，这一句退回逐条翻")

                    translated_list = [
                        translate_text(item[2], list(history), upcoming)
                        for item in batch
                    ]

            rows = merge_group_rows(batch, translated_list, sentence)

            if rows is None:
                rows = [
                    (number, timeline, normalize_punctuation(translated_list[offset], text))
                    for offset, (number, timeline, text) in enumerate(batch)
                ]

            for offset, (number, timeline, text) in enumerate(rows):

                if text != MERGED_MARK:
                    print(f"    → {text}")

                print(
                    f"[TRANSLATE_PROGRESS] {index + offset + 1}/{total}",
                    flush=True
                )

                handle.write(f"{number}\n{timeline}\n{text}\n\n")
                handle.flush()

            # 下一句的「上文」用整句原文 + 并起来的中文
            history.append(
                (sentence, " ".join(text for _, _, text in rows if text != MERGED_MARK))
            )

            index = cursor

    dropped, split_count = finalize_srt(output_file)

    if dropped:
        print(f"剔除 {dropped} 条识别不可靠的译文")

    if split_count:
        print(f"{split_count} 条过长字幕折成两行显示")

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