"""设置页的数据接线：探测硬件、读写配置、下载模型。

界面在 `settings.py`，这里只负责「填真数据」和「响应操作」。

探测硬件会起 llama-server 枚举设备，最坏要十几秒，所以跑在后台线程里
（Gemini 审查时特别提到：放主线程会让点开设置卡半秒到几秒）。
"""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

import models_setup
import paths
from qtui import config
from qtui.theme import ACCENT, DANGER, TEXT, TEXT_2, TEXT_3


class HardwareProbe(QObject):
    """后台探测：显卡、运行库、模型占用。"""

    ready = Signal(dict)

    def start(self) -> None:
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self) -> None:
        data = {
            "device": None,
            "runtime": {},
            "models": (0, 0),
        }

        try:
            data["device"] = models_setup.detect_device()
        except Exception:
            pass

        for key, exe in (("FFMPEG", paths.FFMPEG_EXE),
                         ("WHISPER", paths.WHISPER_EXE),
                         ("LLAMA", paths.LLAMA_EXE)):
            try:
                data["runtime"][key] = exe.exists()
            except Exception:
                data["runtime"][key] = False

        try:
            files = list(models_setup.target_dir().glob("*.gguf"))
            data["models"] = (len(files), sum(p.stat().st_size for p in files))
        except Exception:
            pass

        data["cpu"] = detect_cpu_name()
        data["ram"] = detect_ram()

        self.ready.emit(data)


def detect_cpu_name() -> str:
    """处理器名。注册表里的 ProcessorNameString 比 platform.processor() 完整。"""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        ) as key:
            return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    except Exception:
        import platform

        return platform.processor() or "未知处理器"


def detect_ram() -> tuple[float, float]:
    """(总内存 GB, 可用 GB)。psutil 缺失时用 GlobalMemoryStatusEx 兜底。"""
    try:
        import psutil

        memory = psutil.virtual_memory()
        return memory.total / 1024 ** 3, memory.available / 1024 ** 3
    except Exception:
        pass

    import sys

    if sys.platform != "win32":
        return 0.0, 0.0

    try:
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(MemoryStatus)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))

        return (
            status.ullTotalPhys / 1024 ** 3,
            status.ullAvailPhys / 1024 ** 3,
        )
    except Exception:
        return 0.0, 0.0


def human_size(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return "%.1f %s" % (size, unit) if unit != "B" else "%d B" % int(size)
        size /= 1024.0

    return ""


def wire_settings_page(page) -> None:
    """把设置页接到真实数据上。"""
    _wire_glossary(page)
    _wire_engine(page)

    card = getattr(page, "model", None)

    if card is not None and hasattr(card, "model_rows"):
        refresh_models(card)
        wire_download(card)
        _wire_open_folder(card)

    _probe_hardware(page)


# ------------------------------------------------------------
# 译名表：启动时读配置，改动后防抖 500ms 落盘
# ------------------------------------------------------------

def _wire_glossary(page) -> None:
    card = getattr(page, "glossary", None)

    if card is None or not hasattr(card, "editor"):
        return

    editor = card.editor
    saved = config.read().get("appearance", {}).get("glossary", "")

    if saved:
        editor.setPlainText(saved)

    timer = QTimer(page)
    timer.setSingleShot(True)
    timer.setInterval(500)

    def flush() -> None:
        config.update("appearance", glossary=editor.toPlainText())

    timer.timeout.connect(flush)
    editor.textChanged.connect(lambda: timer.start())


# ------------------------------------------------------------
# 翻译引擎：分段器切换整块主体（模型列表 ⇄ API 配置）
# ------------------------------------------------------------

def _wire_engine(page) -> None:
    card = getattr(page, "model", None)

    if card is None or not hasattr(card, "segmented"):
        return

    engine = config.read().get("translation", {}).get("engine", "local")
    index = 1 if engine == "api" else 0

    # 恢复选中状态时不要触发 changed，否则会把配置再写一遍
    card.segmented.set_index(index)
    card.set_engine(engine)
    _wire_api_fields(card)

    def on_changed(value: int) -> None:
        target = "api" if value == 1 else "local"
        config.update("translation", engine=target)
        card.set_engine(target)

    card.segmented.changed.connect(on_changed)


def _wire_api_fields(card) -> None:
    """API 三行的回填与防抖落盘。"""
    if not hasattr(card, "url_edit"):
        return

    values = config.read().get("translation", {})
    card.url_edit.setText(values.get("api_url", ""))
    card.key_edit.setText(values.get("api_key", ""))
    card.model_edit.setText(values.get("api_model", ""))

    timer = QTimer(card)
    timer.setSingleShot(True)
    timer.setInterval(500)

    def flush() -> None:
        config.update(
            "translation",
            api_url=card.url_edit.text().strip(),
            api_key=card.key_edit.text().strip(),
            api_model=card.model_edit.text().strip(),
        )

    timer.timeout.connect(flush)

    for edit in (card.url_edit, card.key_edit, card.model_edit):
        edit.textChanged.connect(lambda _text: timer.start())


# ------------------------------------------------------------
# 模型列表：按真实文件填，缺的显示下载；点整行即选中
# ------------------------------------------------------------

def refresh_models(card) -> None:
    """按目录里的实际文件刷新模型行，并标出当前选中的那个。"""
    installed = models_setup.installed_models()

    sizes = {}
    try:
        for path in Path(models_setup.target_dir()).glob("*.gguf"):
            sizes[path.name] = path.stat().st_size
    except Exception:
        pass

    active = config.read().get("translation", {}).get("model", "")
    pending = models_setup.downloadable()
    files = []

    for index, row in enumerate(card.model_rows):
        if index < len(installed):
            name = installed[index]
            files.append(name)
            row["detail"].setText("%s · %s" % (name, human_size(sizes.get(name, 0))))
            row["status"].setText("就绪")
            row["status"].setVisible(True)
            row["button"].setVisible(False)
            row["target"] = None
            row["file"] = name
        else:
            item = pending[index - len(installed)] if index - len(installed) < len(pending) else None
            files.append("")
            row["detail"].setText(item.get("name", "未下载") if item else "未下载")
            row["status"].setVisible(False)
            row["button"].setVisible(item is not None)
            row["target"] = item
            row["file"] = ""

    # 配置里没记模型名，或记的那个已经不在目录里，就默认选第一个已装的
    if (not active or active not in files) and files and files[0]:
        active = files[0]
        config.update("translation", model=active)

    for row in card.model_rows:
        selected = bool(row.get("file")) and row["file"] == active
        mark = row.get("mark")

        if mark is not None:
            mark.setText("●" if selected else "○")
            mark.setStyleSheet(
                "color: %s; background: transparent;" % (ACCENT if selected else TEXT_3)
            )

        row["name"].setStyleSheet(
            "color: %s; background: transparent;" % (TEXT if selected else TEXT_2)
        )

    if hasattr(card, "total_label"):
        card.total_label.setText("模型总占用   %s" % human_size(sum(sizes.values())))


def wire_download(card) -> None:
    """接下载按钮与整行选中。"""
    for row in card.model_rows:
        button = row["button"]
        row.setdefault("target", None)

        def handler(_checked=False, row=row, button=button) -> None:
            item = row.get("target")

            if not item or not item.get("url"):
                return

            button.set_state("busy")
            row["status"].setVisible(True)
            row["status"].setText("0%")

            def progress(percent, done, total) -> None:
                row["status"].setText("%d%%" % round(percent * 100))

            def work() -> None:
                try:
                    models_setup.download(item, on_progress=progress)
                except Exception:
                    row["status"].setText("失败")
                    button.set_state("normal")
                    return

                button.set_state("normal")
                refresh_models(card)

            threading.Thread(target=work, daemon=True).start()

        button.clicked.connect(handler)

    def on_selected(index: int) -> None:
        rows = card.model_rows

        if not (0 <= index < len(rows)):
            return

        name = rows[index].get("file")

        if not name:
            return

        config.update("translation", model=name)
        refresh_models(card)

    if hasattr(card, "model_selected"):
        card.model_selected.connect(on_selected)


# ------------------------------------------------------------
# 硬件卡：后台探测完再回填
# ------------------------------------------------------------

def _probe_hardware(page) -> None:
    card = getattr(page, "hardware", None)

    if card is None:
        return

    probe = HardwareProbe(page)

    def fill(data: dict) -> None:
        device = data.get("device")

        if device:
            card.device_value.setText(device.get("name", "未知"))
            free_gb = round(device.get("free_mib", 0) / 1024, 1)
            card.vram_value.setText(
                "%s GB  ·  当前可用 %s GB" % (device.get("total_gb", "?"), free_gb)
            )
            card.backend_value.setText(device.get("id", "-"))
        else:
            card.device_value.setText("未检测到可用的 GPU 后端")
            card.vram_value.setText("纯 CPU 模式，速度会慢很多")
            card.backend_value.setText("-")

        cpu = data.get("cpu", "")
        total_ram, free_ram = data.get("ram", (0.0, 0.0))

        if hasattr(card, "cpu_value") and cpu:
            card.cpu_value.setText(cpu)

        if hasattr(card, "ram_value") and total_ram:
            card.ram_value.setText(
                "%.0f GB  ·  当前可用 %.1f GB" % (total_ram, free_ram)
            )

        # 之前这里 zip 的是字符串元组，非空字符串恒为真 → 永远显示 OK
        runtime = data.get("runtime", {})

        for chip, key in zip(card.runtime_chips, ("FFMPEG", "WHISPER", "LLAMA")):
            ok = bool(runtime.get(key, False))
            chip.set_text("OK" if ok else "MISSING")
            chip.set_color(ACCENT if ok else DANGER)

        count, size = data.get("models", (0, 0))
        card.model_summary.setText("模型 %d 个 · 共 %s" % (count, human_size(size)))

        page.hardware_probe = probe

    probe.ready.connect(fill)
    probe.start()


def _wire_open_folder(card) -> None:
    """「打开目录」按钮：之前只建了控件没连信号，点了没反应。"""
    button = getattr(card, "open_dir_btn", None)

    if button is None or getattr(button, "_open_dir_wired", False):
        return

    button._open_dir_wired = True
    button.clicked.connect(models_setup.open_folder)
