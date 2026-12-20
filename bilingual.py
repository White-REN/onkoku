"""把日文、中文两条字幕合成一条「中文在上、日文在下」的双语轨。

分两条独立轨的问题是：中文长句会被切成多条（每条的时长按字数比例重新分配），
用户在播放器里同时开两条轨时，日文一条对中文两条，上下行会错位闪烁。合成
一条轨之后，每个时间块自带中日两行，不存在跨轨对齐的问题。

中文被切开的那几句：第一块带日文原文，后续块只放中文——同一句日文重复显示
两遍反而更难读。
"""

import re
from pathlib import Path

TIMELINE_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*"
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)


def parse_srt(path):
    """返回 [(start_seconds, end_seconds, text)]，text 内部换行合并为空格。"""

    raw = Path(path).read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    cues = []

    for block in raw.strip().split("\n\n"):

        lines = [line for line in block.split("\n") if line.strip()]

        if len(lines) < 2:
            continue

        body_start = next(
            (index for index, line in enumerate(lines) if TIMELINE_RE.search(line)),
            -1,
        )

        if body_start < 0:
            continue

        match = TIMELINE_RE.search(lines[body_start])

        start = (
            int(match.group(1)) * 3600
            + int(match.group(2)) * 60
            + int(match.group(3))
            + int(match.group(4).ljust(3, "0")) / 1000
        )
        end = (
            int(match.group(5)) * 3600
            + int(match.group(6)) * 60
            + int(match.group(7))
            + int(match.group(8).ljust(3, "0")) / 1000
        )

        text = " ".join(lines[body_start + 1:]).strip()

        if text:
            cues.append((start, end, text))

    return cues


def format_timestamp(seconds):
    if seconds < 0:
        seconds = 0.0

    total_ms = int(round(seconds * 1000))
    hours, remainder = divmod(total_ms, 3600000)
    minutes, remainder = divmod(remainder, 60000)
    secs, millis = divmod(remainder, 1000)

    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _width(text):
    """按显示宽度算长度：全角算 1，半角算 0.5。"""

    total = 0.0

    for char in text:
        total += 0.5 if ord(char) < 0x2E80 else 1.0

    return total


def join_ja(pieces, limit=30):
    """把碎片日文拼成最多两行，优先在碎片边界折行。

    日文一句话被切成 5~9 段，并起来常超过 30 个全角字符，1080p 下会顶到
    屏幕边缘甚至被播放器自动折行。在碎片边界插换行，比让播放器乱折好看。
    """

    if not pieces:
        return ""

    lines = []
    current = ""

    for piece in pieces:

        if current and _width(current) + _width(piece) > limit and len(lines) < 1:
            lines.append(current)
            current = piece
        else:
            current += piece

    if current:
        lines.append(current)

    if len(lines) > 2:
        lines = [lines[0], "".join(lines[1:])]

    return "\n".join(lines)


def bucket_ja(ja_cues, zh_cues):
    """把日文碎片归到每条中文下面：返回和 zh_cues 等长的列表，每项是日文碎片列表。

    编辑页要按「一条中文 + 它对应的日文原文」逐条展示，和双语轨用的是同一套配对
    规则，不能各写一遍——否则编辑器里看到的日文和成品双语轨里的对不上。
    """
    if len(zh_cues) == len(ja_cues):
        return [[jt] for _, _, jt in ja_cues]

    buckets = [[] for _ in zh_cues]

    for start, end, text in ja_cues:

        best, best_overlap = None, 0.0

        for index, (zs, ze, _) in enumerate(zh_cues):
            overlap = min(end, ze) - max(start, zs)

            if overlap > best_overlap:
                best, best_overlap = index, overlap

        if best is None:
            # 和谁都不重叠（落在中文之间的空隙里）：归给前面最近的一条
            best = 0

            for index, (zs, _, _) in enumerate(zh_cues):
                if zs <= start:
                    best = index
                else:
                    break

        buckets[best].append(text)

    return buckets


def merge_cues(ja_cues, zh_cues):
    """以中文时间轴为准，把日文聚到每条中文上。

    中文现在是整句级（一句话一条），日文还是 ASR 碎片。所以反过来遍历：
    每个日文块归给「和它时间重叠最多」的那条中文，同一条中文的日文碎片
    合并成一句。合并后每条中文都能配上它的完整日文，双语轨不会闪。

    用最大重叠而不是「起点落在谁的范围里」：Whisper 的碎片时间戳和分组
    边界常差 0.05 秒，按起点硬匹配会把日文挂到错的中文上。
    """

    if not zh_cues:
        return [(start, end, text) for start, end, text in ja_cues]

    buckets = bucket_ja(ja_cues, zh_cues)

    merged = []

    for (zs, ze, ztext), pieces in zip(zh_cues, buckets):

        ja_text = "".join(pieces).strip()

        if ja_text:
            merged.append((zs, ze, f"{ztext}\n{join_ja(pieces)}"))
        else:
            merged.append((zs, ze, ztext))

    return merged


def build(ja_srt, zh_srt, output_file):
    """生成双语字幕文件，返回路径。"""

    ja_cues = parse_srt(ja_srt)
    zh_cues = parse_srt(zh_srt)

    if not ja_cues:
        raise RuntimeError(f"日文字幕是空的：{ja_srt}")

    merged = merge_cues(ja_cues, zh_cues)

    lines = []

    for index, (start, end, text) in enumerate(merged, 1):
        lines.append(str(index))
        lines.append(f"{format_timestamp(start)} --> {format_timestamp(end)}")
        lines.append(text)
        lines.append("")

    output_file = Path(output_file)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text("\n".join(lines), encoding="utf-8")

    return output_file
