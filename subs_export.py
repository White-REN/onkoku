"""外挂字幕导出：出片后在视频同目录写一份 .srt。

设置页「OUTPUT / 外挂字幕」四选：关闭 / 双语 / 纯中文 / 纯日文。
- 双语：`<片名>.ja.zh.srt`（中文在上、日文在下，和 mkv 里的双语轨同内容）
- 纯中文：`<片名>.zh.srt`
- 纯日文：`<片名>.ja.srt`

2.9 之前字幕只内嵌在 mkv 里；现在是额外多写一个文本文件，不碰 mkv。
导出失败只是打一行提示，不影响已经封好的成片。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import paths

MODES = ("off", "bilingual", "zh", "ja")
DEFAULT_MODE = "bilingual"


def current_mode() -> str:
    """读配置里的外挂字幕选项；读不到 / 非法值一律按默认（双语）。"""
    try:
        data = json.loads(paths.CONFIG_FILE.read_text(encoding="utf-8"))
        mode = (data.get("output") or {}).get("subtitle", DEFAULT_MODE)
    except Exception:
        return DEFAULT_MODE

    return mode if mode in MODES else DEFAULT_MODE


def export_external(
    base_dir,
    base_stem: str,
    mode: str,
    *,
    ja=None,
    zh=None,
    merged=None,
    make_merged=None,
) -> list[Path]:
    """按 mode 把字幕写到 base_dir，返回写出的文件列表。

    ja / zh / merged 是临时目录里的源文件；make_merged 是「双语文件还没合成」
    时的兜底回调（返回路径）。选中的格式这一趟流程产不出来就跳过，不报错。
    """
    if mode not in ("ja", "zh", "bilingual"):
        return []

    base_dir = Path(base_dir)
    source: Path | None = None
    target: Path | None = None

    if mode == "ja":
        if ja is not None and Path(ja).exists():
            source = Path(ja)
            target = base_dir / f"{base_stem}.ja.srt"

    elif mode == "zh":
        if zh is not None and Path(zh).exists():
            source = Path(zh)
            target = base_dir / f"{base_stem}.zh.srt"

    else:  # bilingual
        if merged is not None and Path(merged).exists():
            source = Path(merged)
        elif ja is not None and zh is not None and Path(ja).exists() and Path(zh).exists():
            if make_merged is not None:
                try:
                    built = make_merged()
                except Exception as exc:
                    print(f"外挂字幕：双语文件合成失败（{exc}）")
                    built = None

                if built is not None and Path(built).exists():
                    source = Path(built)

        if source is not None:
            target = base_dir / f"{base_stem}.ja.zh.srt"

    if source is None or target is None:
        return []

    try:
        if source.resolve() != target.resolve():
            shutil.copy2(source, target)
    except Exception as exc:
        print(f"外挂字幕导出失败：{target}（{exc}）")
        return []

    print(f"外挂字幕：{target}")
    return [target]
