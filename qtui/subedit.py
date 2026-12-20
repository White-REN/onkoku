"""成品 MKV 的字幕校对：读取内嵌字幕、按条改文本、重新封装。

不依赖 Qt，方便单独测试。流程：

1. `load_doc(mkv)` 用 ffmpeg 探测字幕流并提取 srt：
   - 双语成品（日文 + 中文）：行 = 一条中文；日文原文按双语轨同样的
     时间重叠规则聚合在每行上方作只读参考
   - 只有日文字幕（02 页产物）：行 = 一条日文
2. 改文本只改内存里的 `Entry.text`
3. `save_edits(doc)` 重写 srt → 用 mux 重新封装（拿成品 mkv 自己当输入，
   音视频 copy，只换字幕轨）→ 原子替换 → 同步同目录已存在的外挂 srt

为什么重封装拿成品当输入而不是找源视频：产物里已经有视频和音频，mux 只映射
video/audio 流，旧字幕会被丢掉重塞；不依赖源视频还在原位，也不用再传一遍大文件。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import bilingual
import mux
import paths

TIMELINE_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*"
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)

# ffmpeg -i 的输出：Stream #0:2(jpn): Subtitle: subrip (srt)
STREAM_RE = re.compile(r"Stream #0:(\d+)(?:\(([^)]*)\))?: Subtitle:")

JPN_LANGS = {"jpn", "ja", "jp"}


@dataclass(eq=False)
class Cue:
    start: float
    end: float
    text: str


@dataclass(eq=False)
class Entry:
    number: int          # 原始序号（1 起）
    start: float
    end: float
    ja: str = ""         # 双语模式下聚合后的日文原文（只读参考）
    original: str = ""   # 原始可编辑文本
    text: str = ""       # 当前编辑文本

    @property
    def modified(self) -> bool:
        return self.text.strip() != self.original.strip()

    def effective(self) -> str:
        """写回文件时用的文本；被清空就退回原文，避免写出空字幕块。"""
        return self.text.strip() or self.original.strip()


class SubtitleDoc:
    """一份正在校对中的成品字幕。"""

    def __init__(self, mkv_path, kind: str, entries: list[Entry],
                 ja_cues: list[Cue] | None = None,
                 zh_cues: list[Cue] | None = None):
        self.mkv_path = Path(mkv_path)
        self.kind = kind                    # "bilingual" / "ja_only"
        self.entries = entries
        self._ja_cues = list(ja_cues or [])
        self._zh_cues = list(zh_cues or [])

    @property
    def editable_label(self) -> str:
        return "中文译文" if self.kind == "bilingual" else "日文字幕"

    @property
    def modified_count(self) -> int:
        return sum(1 for entry in self.entries if entry.modified)

    def revert_all(self) -> None:
        for entry in self.entries:
            entry.text = entry.original

    def mark_saved(self) -> None:
        """保存成功后：以实际写出的文本作为新的原文。"""
        for entry in self.entries:
            entry.text = entry.effective()
            entry.original = entry.text


# ------------------------------------------------------------
# SRT 读写
# ------------------------------------------------------------

def _seconds(groups) -> tuple[float, float]:
    def one(h, m, s, ms):
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000.0

    return one(*groups[:4]), one(*groups[4:8])


def parse_srt_text(raw: str) -> list[Cue]:
    """解析 srt；正文保留内部换行（中文长句可能折成两行）。"""
    raw = (raw or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    cues: list[Cue] = []

    for block in re.split(r"\n\s*\n", raw.strip()):
        lines = block.split("\n")
        at, match = -1, None

        for i, line in enumerate(lines):
            found = TIMELINE_RE.search(line)
            if found:
                at, match = i, found
                break

        if match is None:
            continue

        body = "\n".join(lines[at + 1:]).strip()
        start, end = _seconds(match.groups())
        cues.append(Cue(start, end, body))

    return cues


def parse_srt(path) -> list[Cue]:
    try:
        text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    return parse_srt_text(text)


def write_srt(cues: list[Cue], path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    parts = []

    for index, cue in enumerate(cues, 1):
        timeline = (
            f"{bilingual.format_timestamp(cue.start)} --> "
            f"{bilingual.format_timestamp(cue.end)}"
        )
        parts.append(f"{index}\n{timeline}\n{cue.text}\n")

    path.write_text("\n".join(parts), encoding="utf-8")
    return path


# ------------------------------------------------------------
# 从成品 MKV 读取
# ------------------------------------------------------------

def _run_ffmpeg(args: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(paths.FFMPEG_EXE), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=paths.quiet_flags(),
        timeout=timeout,
    )


def probe_subtitles(mkv) -> list[tuple[int, str]]:
    """返回 [(ffmpeg 流序号, 语言标签)]，按流顺序。没有字幕轨返回空列表。"""
    result = _run_ffmpeg(["-hide_banner", "-i", str(mkv)], timeout=60)
    text = (result.stderr or "") + "\n" + (result.stdout or "")
    streams: list[tuple[int, str]] = []

    for line in text.splitlines():
        match = STREAM_RE.search(line)
        if match:
            streams.append((int(match.group(1)), (match.group(2) or "").lower()))

    return streams


def extract_subtitle(mkv, stream_index: int, out_path: Path) -> Path:
    result = _run_ffmpeg([
        "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(mkv),
        "-map", f"0:{stream_index}",
        "-c:s", "srt",
        str(out_path),
    ])

    if result.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
        detail = next(
            (line.strip() for line in reversed((result.stderr or "").splitlines())
             if line.strip()),
            "",
        )
        raise RuntimeError(f"提取字幕失败：{detail or '未知错误'}")

    return out_path


def load_doc(mkv_path) -> SubtitleDoc:
    """读一个成品 MKV，返回可编辑的文档。"""
    mkv = Path(mkv_path)

    if not mkv.exists():
        raise FileNotFoundError(f"找不到文件：{mkv}")

    streams = probe_subtitles(mkv)

    if not streams:
        raise RuntimeError("这个文件里没有字幕轨，无法校对")

    # 日文轨：优先认语言标签，都没有就退回第一条字幕轨
    ja_pos = next(
        (i for i, (_, lang) in enumerate(streams) if lang in JPN_LANGS),
        0,
    )
    ja_stream = streams[ja_pos][0]

    # 中文轨：日文之后的第一个非日文字幕轨（成品里是 s:1「中文」，
    # s:2「中日双语」是合成的，不拿它来编辑）
    zh_pos = next(
        (
            i for i, (_, lang) in enumerate(streams)
            if i != ja_pos and lang not in JPN_LANGS
        ),
        None,
    )
    zh_stream = streams[zh_pos][0] if zh_pos is not None else None

    work = Path(tempfile.mkdtemp(prefix="onkoku_subedit_"))

    try:
        ja_srt = extract_subtitle(mkv, ja_stream, work / "ja.srt")
        ja_cues = parse_srt(ja_srt)

        if not ja_cues:
            raise RuntimeError("字幕轨是空的，没有可编辑的内容")

        if zh_stream is None:
            entries = [
                Entry(i + 1, cue.start, cue.end, "", cue.text, cue.text)
                for i, cue in enumerate(ja_cues)
            ]
            return SubtitleDoc(mkv, "ja_only", entries, ja_cues=ja_cues)

        zh_srt = extract_subtitle(mkv, zh_stream, work / "zh.srt")
        zh_cues = parse_srt(zh_srt)

        if not zh_cues:
            raise RuntimeError("中文字幕轨是空的，无法校对")

        # bucket_ja 沿用 bilingual 的 tuple 形式 (start, end, text)
        buckets = bilingual.bucket_ja(
            [(c.start, c.end, c.text) for c in ja_cues],
            [(c.start, c.end, c.text) for c in zh_cues],
        )
        entries = []

        for i, cue in enumerate(zh_cues):
            ja_text = "".join(buckets[i]).strip()
            entries.append(
                Entry(i + 1, cue.start, cue.end, ja_text, cue.text, cue.text)
            )

        return SubtitleDoc(mkv, "bilingual", entries, ja_cues=ja_cues, zh_cues=zh_cues)

    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------
# 保存：重新封装 + 同步外挂
# ------------------------------------------------------------

def _replace_file(source: Path, target: Path) -> None:
    """原子替换；单独抽出来是为了测试能注入 PermissionError（文件被占用）。"""
    os.replace(source, target)


def base_stem(mkv) -> str:
    """成品文件名去掉 `.ja.zh.mkv` / `.ja.mkv` 后缀，和外挂 srt 的命名对齐。"""
    name = Path(mkv).name

    for suffix in (".ja.zh.mkv", ".ja.mkv"):
        if name.endswith(suffix):
            return name[: -len(suffix)]

    return Path(mkv).stem


def _sync_external(doc: SubtitleDoc, ja_srt: Path, zh_srt: Path | None,
                   merged_srt: Path | None) -> tuple[list[str], list[str]]:
    """同步同目录里已经存在的外挂 srt；不存在的不新建（说明用户没开导出）。"""
    folder = doc.mkv_path.parent
    stem = base_stem(doc.mkv_path)

    pairs: list[tuple[Path, Path]] = []

    if doc.kind == "bilingual":
        if zh_srt is not None:
            pairs.append((folder / f"{stem}.zh.srt", zh_srt))
        if merged_srt is not None:
            pairs.append((folder / f"{stem}.ja.zh.srt", merged_srt))
    else:
        pairs.append((folder / f"{stem}.ja.srt", ja_srt))

    synced: list[str] = []
    failed: list[str] = []

    for target, source in pairs:
        if not target.exists():
            continue

        tmp = target.with_name(target.name + ".tmp")

        try:
            tmp.write_bytes(source.read_bytes())
            _replace_file(tmp, target)
            synced.append(target.name)
        except OSError as exc:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            print(f"[subedit] 同步外挂字幕失败：{target}（{exc}）")
            failed.append(target.name)

    return synced, failed


def save_edits(doc: SubtitleDoc) -> dict:
    """写回成品 MKV 并同步外挂 srt。返回 {"synced": [...], "sync_failed": [...]}。"""
    mkv = doc.mkv_path

    if not mkv.exists():
        raise RuntimeError("成品文件不在原位置了，无法重新封装")

    blank = next((entry for entry in doc.entries if not entry.text.strip()), None)

    if blank is not None:
        raise ValueError(f"第 {blank.number} 条文本为空，填上内容或还原后再保存")

    work = Path(tempfile.mkdtemp(prefix="onkoku_subedit_"))
    tmp_out = mkv.with_name(mkv.name + ".tmp")

    try:
        ja_srt = work / "ja.srt"
        zh_srt: Path | None = None
        merged_srt: Path | None = None

        if doc.kind == "bilingual":
            write_srt(doc._ja_cues, ja_srt)

            zh_cues = [
                Cue(entry.start, entry.end, entry.effective())
                for entry in doc.entries
            ]
            zh_srt = write_srt(zh_cues, work / "zh.srt")

            merged_srt = work / "bilingual.srt"
            bilingual.build(ja_srt, zh_srt, merged_srt)

            mux.mux_bilingual(mkv, ja_srt, zh_srt, tmp_out, merged_srt)

        else:
            ja_cues = [
                Cue(entry.start, entry.end, entry.effective())
                for entry in doc.entries
            ]
            ja_srt = write_srt(ja_cues, work / "ja.srt")
            mux.mux_to_mkv(mkv, ja_srt, tmp_out)

        if not tmp_out.exists():
            raise RuntimeError("重新封装没有产出文件")

        try:
            _replace_file(tmp_out, mkv)
        except PermissionError:
            raise RuntimeError("成品文件正被其他程序占用，关掉播放器后再试") from None
        except OSError as exc:
            raise RuntimeError(f"替换成品文件失败：{exc}") from None

        synced, failed = _sync_external(doc, ja_srt, zh_srt, merged_srt)

        return {"mkv": str(mkv), "synced": synced, "sync_failed": failed}

    finally:
        try:
            if tmp_out.exists():
                tmp_out.unlink()
        except OSError:
            pass
        shutil.rmtree(work, ignore_errors=True)
