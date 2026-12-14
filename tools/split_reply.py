"""把 Gemini 的整段回复按 <<<FILE: 路径>>> ... <<<END>>> 拆成源文件。

用法：
    python tools/split_reply.py 回复.md [-o 仓库根目录]

回复里还允许夹着说明文字，只有被标记包住的段落会被写成文件。
标记之外的 ```python 围栏会被自动剥掉。
"""

import argparse
import pathlib
import re
import sys

FILE_TAG = re.compile(r"^<<<FILE:\s*(.+?)\s*>>>$", re.MULTILINE)
END_TAG = "«««END»»»".replace("«", "<").replace("»", ">")


def strip_fence(text):
    """去掉围栏行。

    Gemini 经常把同一个文件拆成好几个代码块，块之间还夹着说明文字，
    所以不能只剥最外层——所有 ``` 行都要去掉，且要丢掉「纯说明」的小段。
    """
    lines = text.strip().splitlines()
    kept = []

    for line in lines:
        stripped = line.strip()

        if stripped.startswith("```"):
            continue

        kept.append(line)

    return "\n".join(kept).strip() + "\n"


def split(reply):
    "返回 [(路径, 内容), ...]。"
    parts = []
    matches = list(FILE_TAG.finditer(reply))

    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(reply)

        chunk = reply[start:end]
        cut = chunk.find("<<<END>>>")
        if cut != -1:
            chunk = chunk[:cut]

        parts.append((match.group(1).strip(), strip_fence(chunk)))

    return parts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("reply")
    parser.add_argument("-o", "--output", default=".")
    parser.add_argument("--dry", action="store_true", help="只列出会写哪些文件")
    args = parser.parse_args()

    reply = pathlib.Path(args.reply).read_text(encoding="utf-8")
    parts = split(reply)

    if not parts:
        print("回复里没有 <<<FILE: ...>>> 标记", file=sys.stderr)
        return 1

    root = pathlib.Path(args.output).resolve()

    for name, content in parts:
        target = (root / name).resolve()

        if not str(target).startswith(str(root)):
            print("跳过越界路径：%s" % name, file=sys.stderr)
            continue

        lines = len(content.splitlines())
        print("%-28s %5d 行%s" % (name, lines, "（仅预览）" if args.dry else ""))

        if not args.dry:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

    return 0


if __name__ == "__main__":
    sys.exit(main())
