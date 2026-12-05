"""从多个 Gemini 回复文件里重新组装 widgets.py。

比「逐段追加」可靠：用 ast 解析每段，只取类/函数定义的原文本，
再把所有 import 归并成一份干净的头部。这样不会出现残行、重复 import。
"""

import ast
import pathlib
import sys

HEADER = '''"""Onkoku 的 PySide6 基础控件。

每个控件用 paintEvent 自绘，保持和 Tk 版一致的圆角与配色。
本文件只放可复用的视觉件，不放业务逻辑。
"""
'''

REPLIES = [
    r"C:\Users\r6952\AppData\Local\Temp\reply_card.md",
    r"C:\Users\r6952\AppData\Local\Temp\reply_btn.md",
    r"C:\Users\r6952\AppData\Local\Temp\reply_bar.md",
    r"C:\Users\r6952\AppData\Local\Temp\reply_nav.md",
]

TARGET = pathlib.Path(r"C:\Users\r6952\Desktop\Project\subtitle-tool\qtui\widgets.py")


def clean(raw: str) -> str:
    lines = [
        line for line in raw.splitlines()
        if not line.strip().startswith("```")
        and line.strip() not in ("Python", "python", "py")
    ]
    return "\n".join(lines).strip() + "\n"


def collect():
    from_imports = {}
    plain_imports = set()
    blocks = []

    for path in REPLIES:
        chunk = clean(pathlib.Path(path).read_text(encoding="utf-8"))

        try:
            tree = ast.parse(chunk)
        except SyntaxError as error:
            print("解析失败 %s: 第 %s 行 %s" % (pathlib.Path(path).name, error.lineno, error.msg))
            continue

        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.module:
                names = from_imports.setdefault(node.module, set())
                for alias in node.names:
                    names.add(alias.name if alias.asname is None else "%s as %s" % (alias.name, alias.asname))
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    plain_imports.add(alias.name)
            elif isinstance(node, (ast.ClassDef, ast.FunctionDef)):
                text = ast.get_source_segment(chunk, node)
                if text:
                    blocks.append(text.strip())

    return from_imports, plain_imports, blocks


def main() -> int:
    from_imports, plain_imports, blocks = collect()

    lines = [HEADER]

    for module in sorted(from_imports):
        names = sorted(from_imports[module])
        one_line = "from %s import %s" % (module, ", ".join(names))

        if len(one_line) <= 88:
            lines.append(one_line)
        else:
            inner = "".join("    %s,\n" % name for name in names)
            lines.append("from %s import (\n%s)" % (module, inner))

    for module in sorted(plain_imports):
        lines.append("import %s" % module)

    body = "\n\n\n".join(blocks)
    output = "\n".join(lines).rstrip() + "\n\n\n" + body + "\n"

    try:
        ast.parse(output)
    except SyntaxError as error:
        print("组装结果语法错误：第 %s 行 %s" % (error.lineno, error.msg), file=sys.stderr)
        for index, line in enumerate(output.splitlines(), 1):
            if abs(index - (error.lineno or 0)) <= 2:
                print("  %4d| %s" % (index, line), file=sys.stderr)
        return 2

    TARGET.write_text(output, encoding="utf-8")

    names = [n.name for n in ast.parse(output).body
             if isinstance(n, (ast.ClassDef, ast.FunctionDef))]
    print("组装完成：%s" % ", ".join(names))
    print("%d 行 → %s" % (len(output.splitlines()), TARGET))
    return 0


if __name__ == "__main__":
    sys.exit(main())
