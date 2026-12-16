"""配置读写。

从 Tk 版 `gui.py` 的 `_read_config` / `_write_config` / `_default_config`
迁过来，行为保持一致：文件不存在时先落一份默认值，读坏了回退默认，
写失败静默（配置文件写不进去不该让程序起不来）。
"""

from __future__ import annotations

import json

import paths


def defaults() -> dict:
    return {
        "transcription": {
            "tier": paths.DEFAULT_TRANSCRIBE_TIER,
        },
        "translation": {
            "engine": "local",
            "model": "Hy-MT3-7B-Q4_K_M.gguf",
            "api_url": "http://127.0.0.1:8080/v1/chat/completions",
            "api_key": "",
            "api_model": "",
            "setup_dismissed": False,
        },
        "appearance": {
            "glossary": "",
        },
        "output": {
            # 出片后额外写的外挂字幕：off / bilingual / zh / ja
            "subtitle": "bilingual",
        },
    }


def read() -> dict:
    file = paths.CONFIG_FILE

    if not file.exists():
        config = defaults()
        write(config)
        return config

    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except Exception:
        return defaults()

    if not isinstance(data, dict):
        return defaults()

    # 老配置缺字段时补上默认值，避免页面里到处 .get 兜底
    merged = defaults()

    for key, value in data.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key].update(value)
        else:
            merged[key] = value

    return merged


def write(config: dict) -> None:
    try:
        paths.CONFIG_FILE.write_text(
            json.dumps(config, ensure_ascii=False, indent=4),
            encoding="utf-8",
        )
    except OSError:
        pass


def update(section: str, **values) -> dict:
    """改某一节里的几个键并落盘，返回改后的整份配置。"""
    config = read()
    config.setdefault(section, {}).update(values)
    write(config)
    return config
