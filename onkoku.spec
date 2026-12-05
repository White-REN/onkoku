# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置。

产物是 onedir（Onkoku/ 目录），不是 onefile：
启动快 1~2 秒，也不会被杀软反复扫描解压。

设置环境变量 ST_CONSOLE=1 可以打一个带控制台的调试版本。
"""

import ast
import os
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_submodules,
)


CONSOLE = os.environ.get("ST_CONSOLE", "0") == "1"

PIPELINE = [
    "main.py",
    "transcribe.py",
    "srt_builder.py",
    "mux.py",
    "translate.py",
]

# 流水线脚本要在打包后仍能被子进程用 runpy 执行，所以按数据文件随包分发。
# assets/logo.png 是窗口图标 + 左上角品牌图。
datas = [("assets/logo.png", "assets")] + [(name, ".") for name in PIPELINE]

# SudachiPy 的分词词典（system.dic，约 217MB）不会被自动收集，必须显式带上。
datas += collect_data_files("sudachidict_core")

# sudachipy 的 resources/（sudachi.json / char.def / rewrite.def / unk.def）是
# 运行时必需的配置，同样要显式收集。
datas += collect_data_files("sudachipy")


def scan_imports(paths):
    """静态扫描脚本的 import。

    上面 5 个脚本是以「数据文件」形式打包的，PyInstaller 不会分析它们，
    所以脚本里用到的模块必须手工声明。这里用 ast 扫一遍，以后脚本里新增
    依赖（包括函数内部的延迟 import，比如 difflib）也能自动带上。
    """
    found = set()
    for name in paths:
        tree = ast.parse(Path(name).read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found.add(alias.name)
                    found.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                if node.module:
                    found.add(node.module)
                    found.add(node.module.split(".")[0])
    return found


LOCAL_MODULES = {"paths", "models_setup"}

# sudachipy 的 __init__ 用 import_module 动态加载 dictionary / tokenizer 等子包，
# 静态分析抓不到，直接 collect_submodules 全收。
hiddenimports = sorted(scan_imports(PIPELINE) - LOCAL_MODULES)
hiddenimports += collect_submodules("sudachipy")
hiddenimports += ["sudachidict_core"]

# Qt 界面：qtui 是普通包，静态分析能跟上，但 PySide6 的插件目录
# （platforms / styles / imageformats）需要 hook 收集，这里显式兜一层。
hiddenimports += collect_submodules("qtui")

hiddenimports += [
    "tkinter",
    "tkinter.filedialog",
    "tkinter.messagebox",
    "tkinter.font",
]

# 本机装了一堆跟这个工具无关的包，显式排除，避免被误收集导致体积暴涨。
excludes = [
    # Qt 只用到 Widgets/Core/Gui，其余模块动辄几十 MB，显式排除
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.Qt3DCore",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets", "PySide6.QtBluetooth", "PySide6.QtSensors",
    "PySide6.QtSerialPort", "PySide6.QtPdf", "PySide6.QtSql", "PySide6.QtTest",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtDesigner",
    # 旧界面已经不再启动，tkinter 别跟着进包（app.py 里还有 fallback，先留着）
    "matplotlib", "scipy", "numpy", "PIL", "trimesh", "shapely",
    "rtree", "mapbox_earcut", "pymeshfix", "kiwisolver", "contourpy",
    "fonttools", "networkx", "pyparsing", "dateutil", "tzdata",
]


a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Onkoku",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=CONSOLE,
    # 子进程崩了不要再弹一个 PyInstaller 的 traceback 窗口——它会把堆栈写到
    # stderr，被父进程捕获后显示在界面日志区，用户只需要看一句人话。
    disable_windowed_traceback=True,
    # 直接用多尺寸 .ico，别让 PyInstaller 在打包时拿 PIL 现转 png——
    # 那样小尺寸是临时插值出来的，且 PIL 本来就在 excludes 里。
    icon="installer/app.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Onkoku",
)
