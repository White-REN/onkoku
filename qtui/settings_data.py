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
        fill_models(card)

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

        device = data.get("device")

        if device and hasattr(page, "model"):
            page.model._vram_mib = device.get("total_mib", 0)
            fill_models(page.model)

        count, size = data.get("models", (0, 0))
        card.model_summary.setText("模型 %d 个 · 共 %s" % (count, human_size(size)))

        page.hardware_probe = probe

    probe.ready.connect(fill)
    probe.start()




# ------------------------------------------------------------
# 模型列表：三档量化 + 选中 + 下载
# ------------------------------------------------------------

def fill_models(card) -> None:
    """按 models_setup.REQUIRED 的三档生成列表，并按本机状态标注。"""
    model_list = getattr(card, "model_list", None)

    if model_list is None:
        return

    installed = set(models_setup.installed_models())
    active = config.read().get("translation", {}).get("model", "")
    total_mib = getattr(card, "_vram_mib", None)
    recommended = _recommend_key(total_mib)

    items = []

    for entry in models_setup.REQUIRED:
        filename = entry["filename"]
        is_installed = filename in installed
        using = filename == active
        is_recommended = entry["key"] == recommended

        if using:
            badge, badge_color = "使用中", ACCENT
        elif is_installed:
            badge, badge_color = "已安装", TEXT_2
        elif is_recommended:
            badge, badge_color = "推荐", ACCENT
        else:
            badge, badge_color = "", TEXT_2

        items.append(
            {
                "label": entry["label"],
                "note": "%s · %s" % (entry["tier"], entry["note"]),
                "size": human_size(entry["size"]),
                "badge": badge,
                "badge_color": badge_color,
                "selected": using,
                "mark": "●" if using else "○",
            }
        )

    model_list.set_items(items)

    # 选中位置与三档一一对应，索引即 REQUIRED 下标
    selected_index = next(
        (i for i, entry in enumerate(models_setup.REQUIRED)
         if entry["filename"] == active),
        0,
    )
    card._model_entries = models_setup.REQUIRED
    card._model_index = selected_index
    card._model_installed = installed

    total = sum(
        path.stat().st_size
        for path in Path(models_setup.target_dir()).glob("*.gguf")
        if path.is_file()
    ) if Path(models_setup.target_dir()).exists() else 0

    model_list.set_footer("模型总占用   %s" % human_size(total))
    _sync_action(card)

    if not getattr(card, "_models_wired", False):
        card._models_wired = True
        model_list.selected_changed.connect(lambda index: _on_select(card, index))
        model_list.action_clicked.connect(lambda: _on_action(card))
        model_list.open_folder_clicked.connect(models_setup.open_folder)


def _recommend_key(total_mib: int | None) -> str:
    """和 models_setup.recommend() 同一套阈值，但不重复起 llama-server。"""
    if not total_mib:
        return "iq2"
    if total_mib >= 12 * 1000:
        return "q8"
    if total_mib >= 8 * 1000:
        return "q4"
    return "iq2"


def _current_entry(card) -> dict:
    entries = getattr(card, "_model_entries", models_setup.REQUIRED)
    index = getattr(card, "_model_index", 0)
    return entries[max(0, min(index, len(entries) - 1))]


def _sync_action(card) -> None:
    """底部动作按钮：使用中 / 使用这个模型 / 下载 7B · QX。"""
    model_list = card.model_list
    entry = _current_entry(card)
    installed = getattr(card, "_model_installed", set())
    active = config.read().get("translation", {}).get("model", "")

    filename = entry["filename"]

    if filename in installed and filename == active:
        model_list.set_action("使用中", enabled=False)
    elif filename in installed:
        model_list.set_action("使用这个模型", enabled=True)
    elif entry.get("url"):
        model_list.set_action("下载 %s" % entry["label"], enabled=True)
    else:
        model_list.set_action("未配置下载地址", enabled=False)


def _on_select(card, index: int) -> None:
    card._model_index = index
    _sync_action(card)


def _on_action(card) -> None:
    entry = _current_entry(card)
    installed = getattr(card, "_model_installed", set())
    filename = entry["filename"]

    if filename in installed:
        # 已装：直接切换
        config.update("translation", model=filename)
        fill_models(card)
        return

    if not entry.get("url"):
        return

    _download(card, entry)


class _DownloadSignals(QObject):
    """下载线程回主线程用的信号。

    之前用 QTimer.singleShot(0, ...) 从工作线程往主线程丢，工作线程没有事件
    循环，那个定时器根本不会触发——按钮就一直停在「下载中 0%」。
    """

    progress = Signal(float)
    done = Signal(bool, str)


def _download(card, entry: dict) -> None:
    model_list = card.model_list
    model_list.set_action("下载中 0%", enabled=False)

    signals = _DownloadSignals(card)
    card._download_signals = signals

    signals.progress.connect(
        lambda percent: model_list.set_action(
            "下载中 %d%%" % round(percent * 100), enabled=False
        )
    )
    signals.done.connect(lambda ok, message: _after_download(card, ok, message))

    def work() -> None:
        message = ""

        try:
            models_setup.download(entry, on_progress=lambda p, done, total: signals.progress.emit(p))
        except Exception as error:
            message = str(error)[:80]
            signals.done.emit(False, message)
            return

        config.update("translation", model=entry["filename"])
        signals.done.emit(True, "")

    threading.Thread(target=work, daemon=True).start()


def _after_download(card, ok: bool, message: str) -> None:
    if ok:
        fill_models(card)
        return

    card.model_list.set_action("下载失败，重试", enabled=True)
    print("[models] 下载失败:", message)
