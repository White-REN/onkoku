"""断点续传的界面提示层。

后端的续跑能力早就有了（transcribe 的 job.json + window 缓存、翻译逐条追加的
zh.srt），但界面从来不说——重选同一部片时它静默接着跑。这里只读临时目录，
告诉界面「上次做到哪了」，并在用户选「从头重来」时把那部片的缓存清掉。

不改任何后端逻辑。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout

import paths
from qtui.theme import BG, TEXT, TEXT_2, TEXT_3, font_mono, font_ui
from qtui.widgets import Btn, Card


@dataclass
class ResumeInfo:
    path: str
    name: str
    stage: str      # "识别" / "翻译"
    text: str       # 给界面看的一行
    done: int = 0
    total: int = 0


def _count_srt(path: Path) -> int:
    """字幕条数：按时间轴行（-->）数，比解析整份 SRT 便宜也够用。"""
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return 0
    return text.count("-->")


def _valid_window(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return "transcription" in data


def _same_input(job_input: str, src: Path) -> bool:
    if not job_input:
        return False
    return os.path.normcase(str(Path(job_input))) == os.path.normcase(str(src))


def _inspect_one(src: Path, transcribe_dir: Path, translate_dir: Path) -> ResumeInfo | None:
    stem = src.stem

    # 1) 翻译中：zh.srt 是逐条追加写的，有内容就说明翻到一半了
    zh = translate_dir / f"{stem}.zh.srt"

    if zh.exists() and zh.stat().st_size > 0:
        done = _count_srt(zh)
        ja = transcribe_dir / f"{stem}.ja.srt"

        if not ja.exists():
            alt = translate_dir / f"{stem}.ja.srt"
            ja = alt if alt.exists() else ja

        total = _count_srt(ja) if ja.exists() else 0
        text = f"翻译 {done} / {total} 条" if total else f"翻译 {done} 条"
        return ResumeInfo(str(src), src.name, "翻译", text, done, total)

    # 2) 识别中：只有 job.json 签名对得上（同一视频 + 同一批窗口）才算能续
    job_file = transcribe_dir / "whisper" / "job.json"

    if job_file.exists():
        try:
            signature = json.loads(job_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            signature = None

        if isinstance(signature, dict) and _same_input(str(signature.get("input", "")), src):
            windows = signature.get("windows") or []
            if windows:
                done = sum(
                    1 for index in range(len(windows))
                    if _valid_window(job_file.parent / f"window_{index:03d}.json")
                )
                if done >= 0 and done < len(windows):
                    text = f"识别 {done} / {len(windows)} 个片段"
                    return ResumeInfo(str(src), src.name, "识别", text, done, len(windows))

    return None


def inspect_file(path: str) -> ResumeInfo | None:
    src = Path(path).resolve()
    root = paths.TEMP_ROOT
    return _inspect_one(src, root / "transcribe", root / "translate")


def inspect_files(files: list[str]) -> list[ResumeInfo]:
    infos = []

    for item in files:
        info = inspect_file(item)

        if info is not None:
            infos.append(info)

    return infos


def _unlink(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def discard_resume(path: str) -> None:
    """丢掉某部片留下的断点，让它从头开始（用户选「从头重来」时调）。"""
    src = Path(path).resolve()
    stem = src.stem
    root = paths.TEMP_ROOT

    translate_dir = root / "translate"
    for name in (
        f"{stem}.zh.srt",
        f"{stem}.zh.bilingual.srt",
        f"{stem}.ja.srt",
    ):
        _unlink(translate_dir / name)

    transcribe_dir = root / "transcribe"
    _unlink(transcribe_dir / f"{stem}.ja.srt")

    whisper_dir = transcribe_dir / "whisper"
    job_file = whisper_dir / "job.json"

    if job_file.exists():
        try:
            signature = json.loads(job_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            signature = None

        # 只清属于这部片的窗口缓存；job.json 指向别的视频就绝不动
        if isinstance(signature, dict) and _same_input(str(signature.get("input", "")), src):
            for item in list(whisper_dir.iterdir()):
                if item.is_file():
                    _unlink(item)

    _unlink(transcribe_dir / "audio.wav")


class ResumeDialog(QDialog):
    """开始前问一句：接着上次跑，还是从头来。"""

    def __init__(self, infos: list[ResumeInfo], parent=None):
        super().__init__(parent)
        self.choice = "cancel"

        self.setWindowTitle("检测到上次进度")
        self.setModal(True)
        self.setMinimumWidth(480)
        self.setStyleSheet(f"QDialog {{ background-color: {BG}; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(0)

        title = QLabel("检测到上次的进度", self)
        title.setFont(font_ui(13, bold=True))
        title.setStyleSheet(f"color: {TEXT}; background: transparent;")
        root.addWidget(title)

        root.addSpacing(6)

        desc = QLabel(
            "这些片上次没跑完。直接开始会接着上次的进度继续，不会从头来。",
            self,
        )
        desc.setFont(font_ui(9))
        desc.setWordWrap(True)
        desc.setStyleSheet(f"color: {TEXT_2}; background: transparent;")
        root.addWidget(desc)

        root.addSpacing(12)

        card = Card(self)
        card.setSizePolicy(card.sizePolicy().horizontalPolicy(), card.sizePolicy().verticalPolicy())
        card.body.setContentsMargins(12, 10, 12, 10)
        card.body.setSpacing(6)

        for info in infos:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(10)

            name = QLabel(info.name, card)
            name.setFont(font_ui(10))
            name.setStyleSheet(f"color: {TEXT}; background: transparent;")
            name.setToolTip(info.path)
            row.addWidget(name, 1, Qt.AlignmentFlag.AlignVCenter)

            state = QLabel(info.text, card)
            state.setFont(font_mono(8))
            state.setStyleSheet(f"color: {TEXT_3}; background: transparent;")
            row.addWidget(state, 0, Qt.AlignmentFlag.AlignVCenter)

            card.body.addLayout(row)

        root.addWidget(card)

        root.addSpacing(16)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(8)
        buttons.addStretch(1)

        self.cancel_btn = Btn("取消", style="standard", parent=self)
        self.cancel_btn.clicked.connect(lambda: self._pick("cancel"))
        buttons.addWidget(self.cancel_btn)

        self.restart_btn = Btn("从头重来", style="standard", parent=self)
        self.restart_btn.clicked.connect(lambda: self._pick("restart"))
        buttons.addWidget(self.restart_btn)

        self.resume_btn = Btn("继续上次", style="accent", parent=self)
        self.resume_btn.clicked.connect(lambda: self._pick("resume"))
        buttons.addWidget(self.resume_btn)

        root.addLayout(buttons)

    def _pick(self, choice: str) -> None:
        self.choice = choice
        self.accept()
