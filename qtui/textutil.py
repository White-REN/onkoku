"""界面文本处理的小工具。

失败原因可能是一整段 stderr / JSON，直接铺到标签上会把布局撑坏。
截断逻辑原本在 pages.py 和 window.py 各写了一遍，这里收成一处。
"""

from __future__ import annotations


def short_reason(reason: str, limit: int = 48) -> str:
    """把多行错误压成一行并截断，供界面显示。

    `" ".join(split())` 会同时压掉换行和多余空白——traceback 贴进来时
    界面上至少是一句能读的话，完整内容交给 tooltip 和日志。
    """
    text = " ".join((reason or "").split())

    if len(text) <= limit:
        return text

    return text[:limit].rstrip() + "…"
