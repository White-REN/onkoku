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


def merge_cues(ja_cues, zh_cues):
    """按时间轴把中文挂到日文块上。

    中文条目比日文多（长句被切开）时，第一块带日文，其余只显示中文；
    中文条目比日文少（识别不可靠被剔除）时，对应日文块只有日文。
    """

    merged = []
    zh_index = 0
    total = len(zh_cues)

    for position, (start, end, ja_text) in enumerate(ja_cues):

        next_start = ja_cues[position + 1][0] if position + 1 < len(ja_cues) else float("inf")
        pieces = []

        # 收集落在这一块时间范围内的中文（含起点相同、或落在块内）
        while zh_index < total:

            zh_start, zh_end, zh_text = zh_cues[zh_index]

            if zh_start < start - 0.05:
                zh_index += 1
                continue

            if zh_start >= next_start - 0.05:
                break

            pieces.append((zh_start, zh_end, zh_text))
            zh_index += 1

        if not pieces:
            merged.append((start, end, ja_text))
            continue

        for offset, (zh_start, zh_end, zh_text) in enumerate(pieces):

            # 每条都用自己的时间轴。切开的几条如果都套日文块的整段时间，
            # 会互相重叠，播放器里就是几行来回闪
            if offset == 0:
                merged.append((zh_start, zh_end, f"{zh_text}\n{ja_text}"))
            else:
                merged.append((zh_start, zh_end, zh_text))

    # 日文轨里剩下的条目（理论上不会有，兜底）
    while zh_index < total:
        zh_start, zh_end, zh_text = zh_cues[zh_index]
        merged.append((zh_start, zh_end, zh_text))
        zh_index += 1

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
