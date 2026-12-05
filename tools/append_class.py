"""把 Gemini 回复的单个类追加到目标文件，并做语法校验。

用法：
    python tools/append_class.py 回复.md -t qtui/widgets.py

做四件事：
1. 剥掉围栏行和开头的 "Python" 标签
2. 把文件里还没有的 import 补到插入点（去重）
3. 追加类体
4. ast.parse 校验；不通过就回滚，不动原文件
"""

import argparse
import ast
import pathlib
import re
import sys

IMPORT_RE = re.compile(r"^(from\s+\S+\s+import\s|import\s)")


def clean_reply(raw: str) -> list[str]:
    lines = [
        line for line in raw.splitlines()
        if not line.strip().startswith("```")
        and line.strip() not in ("Python", "python", "py")
    ]

    while lines and lines[0].strip() in ("Python", "py", "python", ""):
        lines.pop(0)

    while lines and not lines[-1].strip():
        lines.pop()

    return lines


def split_imports(lines: list[str]) -> tuple[list[str], list[str]]:
    """把开头的 import 语句和类体分开。

    要处理跨行 import：`from x import (` 之后每行一个名字，直到括号闭合。
    之前把续行当成类体，缩进一进文件就报 unexpected indent。
    """
    imports, body = [], []
    depth = 0

    for line in lines:
        if not body:
            stripped = line.strip()

            if depth > 0:
                imports.append(line)
                depth += stripped.count("(") - stripped.count(")")
                continue

            if IMPORT_RE.match(line):
                imports.append(line)
                depth = line.count("(") - line.count(")")
                continue

            if not stripped:
                continue

        body.append(line)

    while body and not body[0].strip():
        body.pop(0)

    return imports, body


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("reply")
    parser.add_argument("-t", "--target", required=True)
    parser.add_argument("--dry", action="store_true")
    args = parser.parse_args()

    reply = pathlib.Path(args.reply).read_text(encoding="utf-8")
    lines = clean_reply(reply)

    if not lines:
        print("回复是空的", file=sys.stderr)
        return 1

    imports, body = split_imports(lines)

    target = pathlib.Path(args.target)
    current = target.read_text(encoding="utf-8") if target.exists() else ""

    # 按「整条 import 语句」去重：之前按行比对，`)` 这种行在文件里早就存在，
    # 会被当成重复丢掉，留下一个没闭合的括号
    def statements(lines: list[str]) -> list[str]:
        result, buffer, depth = [], [], 0

        for line in lines:
            buffer.append(line)
            depth += line.count("(") - line.count(")")
            if depth <= 0:
                result.append("\n".join(buffer))
                buffer, depth = [], 0

        if buffer:
            result.append("\n".join(buffer))

        return result

    known_text = "\n".join(current.splitlines())
    fresh = [
        block for block in statements(imports)
        if " ".join(block.split()) not in " ".join(known_text.split())
    ]
    fresh_imports = [line for block in fresh for line in block.splitlines()]

    piece = ""
    if fresh_imports:
        piece += "\n".join(fresh_imports) + "\n\n"
    piece += "\n".join(body).strip() + "\n"

    updated = current.rstrip() + "\n\n\n" + piece if current.strip() else piece

    try:
        ast.parse(updated)
    except SyntaxError as error:
        print("语法错误，未写入：第 %s 行 %s" % (error.lineno, error.msg), file=sys.stderr)
        context = (updated.splitlines())
        start = max(0, (error.lineno or 1) - 3)
        for index in range(start, min(len(context), (error.lineno or 1) + 2)):
            print("  %4d| %s" % (index + 1, context[index]), file=sys.stderr)
        return 2

    names = [node.name for node in ast.parse(updated).body if isinstance(node, ast.ClassDef)]
    print("类：%s" % ", ".join(names))
    print("文件 %d 行%s" % (len(updated.splitlines()), "（仅预览）" if args.dry else ""))

    if not args.dry:
        target.write_text(updated, encoding="utf-8")

    return 0


if __name__ == "__main__":
    sys.exit(main())
