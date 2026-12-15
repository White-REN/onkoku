"""设置页的数据接线：探测硬件、读写配置、下载模型。

界面在 `settings.py`，这里只负责「填真数据」和「响应操作」。

探测硬件会起 llama-server 枚举设备，最坏要十几秒，所以跑在后台线程里
（Gemini 审查时特别提到：放主线程会让点开设置卡半秒到几秒）。
"""

from __future__ import annotations

import threading
import time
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
    """处理器名。

    Windows 读注册表里的 ProcessorNameString，比 platform.processor() 完整；
    mac 上 platform.processor() 只返回 "arm" / "i386"，得问 sysctl。
    """
    import sys

    if sys.platform == "darwin":
        try:
            import subprocess

            name = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True, text=True, timeout=5,
            ).stdout.strip()
            if name:
                return name
        except Exception:
            pass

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


def _darwin_ram() -> tuple[float, float]:
    """(总内存 GB, 可用 GB)。

    mac 上没有 psutil 也要能给出真数：总内存问 sysctl，可用内存从 vm_stat 里
    把 free + inactive + speculative 加起来——这三类页是可以立刻被复用的，
    和活动监视器里「已使用/可用」的口径接近。
    """
    import re
    import subprocess

    def _sysctl(key: str) -> int:
        out = subprocess.run(
            ["sysctl", "-n", key], capture_output=True, text=True, timeout=5,
        ).stdout.strip()
        return int(out or 0)

    total = _sysctl("hw.memsize")
    page = _sysctl("hw.pagesize") or 4096

    vm = subprocess.run(
        ["vm_stat"], capture_output=True, text=True, timeout=5,
    ).stdout

    counts = {}

    for line in vm.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        match = re.search(r"(\d+)", value)
        if match:
            counts[key.strip()] = int(match.group(1))

    free = (
        counts.get("Pages free", 0)
        + counts.get("Pages inactive", 0)
        + counts.get("Pages speculative", 0)
    )

    return total / 1024 ** 3, (free * page) / 1024 ** 3


def detect_ram() -> tuple[float, float]:
    """(总内存 GB, 可用 GB)。psutil 缺失时用 GlobalMemoryStatusEx 兜底。"""
    try:
        import psutil

        memory = psutil.virtual_memory()
        return memory.total / 1024 ** 3, memory.available / 1024 ** 3
    except Exception:
        pass

    import sys

    if sys.platform == "darwin":
        try:
            return _darwin_ram()
        except Exception:
            return 0.0, 0.0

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

def backend_label(device_id: str) -> str:
    """设备 ID 的界面显示名。

    llama.cpp 的 ID 本身就是 --device 要传的值（MTL0 / CUDA0 / Vulkan0），
    这里只改显示、不改数据：Metal 后端显示成「Metal (MTL0)」，其余原样。
    """
    if device_id.startswith("MTL"):
        return "Metal (%s)" % device_id

    return device_id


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
            card.backend_value.setText(backend_label(device.get("id", "-")))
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
    """把当前模型、总占用与切换入口接到界面上。"""
    name_label = getattr(card, "model_name_label", None)

    if name_label is None:
        return

    installed = models_setup.installed_models()
    active = config.read().get("translation", {}).get("model", "")

    # 配置里记的模型可能已被删掉，按「仍在目录里」判断
    entry = models_setup.by_filename(active) if hasattr(models_setup, "by_filename") else None
    size_text = ""

    if entry:
        size_text = human_size(entry["size"])
    elif active in installed:
        try:
            size_text = human_size(Path(models_setup.target_dir(), active).stat().st_size)
        except OSError:
            size_text = ""

    previous = getattr(card, "_shown_model", None)
    name_label.setText(active or "未选择模型")
    card.model_size_label.setText(size_text)

    if previous is not None and previous != active:
        _fade_model_value(card)

    card._shown_model = active

    total = 0

    try:
        for path in Path(models_setup.target_dir()).glob("*.gguf"):
            if path.is_file():
                total += path.stat().st_size
    except OSError:
        pass

    card.total_label.setText("模型总占用   %s" % human_size(total))

    if not getattr(card, "_models_wired", False):
        card._models_wired = True
        card.switch_button.clicked.connect(lambda: _open_picker(card))
        card.open_dir_btn.clicked.connect(models_setup.open_folder)


def _picker_items(card=None) -> tuple[list[dict], list[dict]]:
    """返回 (弹窗条目, 与条目一一对应的模型定义)。"""
    installed = set(models_setup.installed_models())
    active = config.read().get("translation", {}).get("model", "")
    total_mib = getattr(card, "_vram_mib", None) if card is not None else None
    recommended = _recommend_key(total_mib)

    entries: list[dict] = []
    items: list[dict] = []

    for entry in models_setup.REQUIRED:
        filename = entry["filename"]
        is_installed = filename in installed
        using = filename == active

        if is_installed:
            # 「使用中」交给弹窗右侧的状态位表达，徽章只标安装情况
            badge, badge_color = "已安装", TEXT_2
        elif entry["key"] == recommended:
            badge, badge_color = "推荐", ACCENT
        else:
            badge, badge_color = "", TEXT_2

        entries.append(dict(entry, installed=is_installed))
        items.append(
            {
                "label": entry["label"],
                # 体积已经单独显示，这里不再重复 tier 的门槛值，避免「3.6 GB · < 8GB」这种读法
                "note": entry["note"],
                "size": human_size(entry["size"]),
                "badge": badge,
                "badge_color": badge_color,
                "using": using,
                "installed": is_installed,
                "partial": _partial_bytes(filename),
            }
        )

    # 目录里用户自己放的其它 gguf 也列出来（Tk 版同样会列）
    known = {entry["filename"] for entry in models_setup.REQUIRED}

    for name in sorted(installed - known):
        try:
            size = Path(models_setup.target_dir(), name).stat().st_size
        except OSError:
            size = 0

        using = name == active
        entries.append({"filename": name, "label": name, "size": size, "url": None})
        items.append(
            {
                "label": name,
                "note": "本地文件 · 自定义",
                "size": human_size(size),
                "badge": "使用中" if using else "已安装",
                "badge_color": ACCENT if using else TEXT_2,
                "using": using,
                "installed": True,
                "partial": 0,
            }
        )

    return items, entries


def _open_picker(card) -> None:
    from qtui.model_picker import ModelPickerDialog

    existing = getattr(card, "_picker", None)

    # 注意 is_closing：退场动画那 140ms 里 isVisible() 还是 True，
    # 但对象马上销毁，这时候只 raise 不新建，用户会点了没反应
    if (
        existing is not None
        and _alive(existing)
        and existing.isVisible()
        and not existing.is_closing
    ):
        existing.raise_()
        existing.activateWindow()
        return

    items, entries = _picker_items(card)

    dialog = ModelPickerDialog(card.window())
    dialog.set_items(items)
    card._picker = dialog
    card._picker_entries = entries

    def on_picked(index: int) -> None:
        entry = entries[index]
        config.update("translation", model=entry["filename"])
        fill_models(card)

    def on_download(index: int) -> None:
        _download(card, dialog, entries[index], index)

    # 进度回调只认「当前活着的那个弹窗」，不要绑死在首次打开的实例上。
    # 顺序很重要：先把当前弹窗记下来，再恢复状态，否则恢复的状态没人接力。
    card._downloading_dialog = dialog

    # 重开弹窗时：只要还在下，那一行必须是「取消」状态。
    # 原来只在 percent 非零时才恢复，刚开始下（0%）就会显示成「下载/继续」，
    # 用户以为断了又点一次，而 _download 又会因为重复而直接 return。
    downloading = getattr(card, "_downloading", None)

    if downloading:
        index = next(
            (i for i, e in enumerate(entries) if e["filename"] == downloading), -1
        )

        if 0 <= index < len(dialog.rows):
            row = dialog.rows[index]

            if getattr(card, "_download_cancelling", False):
                row.set_cancelling()
            elif card._download_percent:
                row.set_progress(card._download_percent, card._download_detail)
            else:
                row.set_connecting()

    dialog.picked.connect(on_picked)
    dialog.download_requested.connect(on_download)
    dialog.cancel_requested.connect(lambda _index: _cancel_download(card))
    dialog.open_folder_clicked.connect(models_setup.open_folder)

    dialog.center_on(card)


def _recommend_key(total_mib: int | None) -> str:
    """和 models_setup.recommend() 同一套阈值，但不重复起 llama-server。"""
    if not total_mib:
        return "iq2"
    if total_mib >= 12 * 1000:
        return "q8"
    if total_mib >= 8 * 1000:
        return "q4"
    return "iq2"


def _alive(widget) -> bool:
    """包装对象是否还指向活着的 C++ 对象（弹窗用了 WA_DeleteOnClose）。"""
    try:
        import shiboken6

        return widget is not None and shiboken6.isValid(widget)
    except Exception:
        return widget is not None


class _DownloadJob(QObject):
    """一次下载的桥。

    线程里只做网络和算术，所有碰界面的动作都通过信号排队回 GUI 线程执行。
    之前的写法在线程里直接调 `row.set_progress()`，属于跨线程操作 QWidget——
    Qt 不报错，直接崩，表现就是"下载一会儿就闪退"。
    """

    _progress = Signal(float, str)
    _finished = Signal(bool, str)

    def __init__(self, card, dialog, entry: dict, index: int):
        super().__init__(card)
        self.card = card
        self.dialog = dialog
        self.entry = entry
        self.index = index

        self._started = time.monotonic()
        self._last_at = self._started
        self._last_done = 0.0
        self._speed = 0.0
        self._last_emit = 0.0
        self._last_percent = 0.0

        # 信号两边都活在 GUI 线程，线程里 emit 时自动排队
        self._progress.connect(self._apply_progress)
        self._finished.connect(self._apply_finished)

    # ---- 以下两个在下载线程里执行，只允许 emit ----

    def report(self, done: int, total: int) -> None:
        now = time.monotonic()
        elapsed = now - self._last_at
        moved = done - self._last_done

        if elapsed >= 0.4:
            instant = moved / elapsed if elapsed > 0 else 0.0
            self._speed = (
                instant if not self._speed else self._speed * 0.7 + instant * 0.3
            )
            self._last_at = now
            self._last_done = float(done)

        percent = done / total if total else 0.0
        detail = ""

        if self._speed > 1024:
            detail = "%s/s" % human_size(self._speed)

            if total:
                left = max(0, total - done) / self._speed
                detail += " · 剩余 %s" % _format_seconds(left)

        # 每 256KB 回调一次，3.6GB 就是一万多次；界面别跟着重绘这么勤
        now2 = time.monotonic()

        if now2 - self._last_emit < 0.3 and abs(percent - self._last_percent) < 0.002:
            return

        self._last_emit = now2
        self._last_percent = percent
        self._progress.emit(percent, detail)

    def finish(self, ok: bool, message: str = "") -> None:
        self._finished.emit(ok, message)

    # ---- 以下在 GUI 线程执行 ----

    def _apply_progress(self, percent: float, detail: str) -> None:
        card = self.card
        card._download_percent = percent
        card._download_speed = self._speed
        card._download_detail = detail

        target = getattr(card, "_downloading_dialog", None) or self.dialog

        if not (_alive(target) and target.isVisible()):
            return

        if not (0 <= self.index < len(target.rows)):
            return

        target.rows[self.index].set_progress(percent, detail)

    def _apply_finished(self, ok: bool, message: str) -> None:
        card = self.card
        card._downloading = None
        card._download_cancelling = False
        card._download_percent = 0.0
        card._download_detail = ""

        # 下载期间用户可能关掉弹窗又重开：认「当前活着的弹窗」，
        # 否则新弹窗会一直停在「正在取消…」
        target = getattr(card, "_downloading_dialog", None)
        live = target if (_alive(target) and target.isVisible()) else None

        if ok:
            if live is not None and _alive(live):
                # 先给一句「下完了」，让用户看见结果，再刷新列表换成正式状态
                if 0 <= self.index < len(live.rows):
                    live.rows[self.index].set_done()

                QTimer.singleShot(1200, lambda idx=self.index: _refresh_picker(card, live, idx))
            else:
                config.update("translation", model=self.entry["filename"])
                fill_models(card)

            return

        if message == "cancelled":
            partial = _partial_bytes(self.entry["filename"])

            if live is not None and 0 <= self.index < len(live.rows):
                live.rows[self.index].set_cancelled(partial)

            fill_models(card)
            return

        print("[models] 下载失败:", message)

        if live is not None and 0 <= self.index < len(live.rows):
            live.rows[self.index].set_failed()

        fill_models(card)


def _refresh_picker(card, dialog, selected: int | None = None) -> None:
    """下载完成后把列表刷成正式状态；弹窗可能已经被用户关掉了。"""
    if not (_alive(dialog) and dialog.isVisible()):
        fill_models(card)
        return

    items, _entries = _picker_items(card)
    dialog.set_items(items, selected=selected)


def _download(card, dialog, entry: dict, index: int) -> None:
    if not entry.get("url"):
        return

    # 同一个文件已经在下载：不重复起线程，但要把「正在下」的事实画出来
    if getattr(card, "_downloading", None) == entry["filename"]:
        current = getattr(card, "_downloading_dialog", None) or dialog

        if _alive(current) and current.isVisible() and 0 <= index < len(current.rows):
            row = current.rows[index]

            if getattr(card, "_download_cancelling", False):
                row.set_cancelling()
            elif card._download_percent:
                row.set_progress(card._download_percent, card._download_detail)
            else:
                row.set_connecting()

        return

    card._downloading = entry["filename"]
    card._download_percent = 0.0
    card._cancel_event = threading.Event()

    if _alive(dialog) and dialog.isVisible() and 0 <= index < len(dialog.rows):
        dialog.rows[index].set_connecting()

    job = _DownloadJob(card, dialog, entry, index)
    card._download_job = job

    def work() -> None:
        try:
            models_setup.download(
                entry,
                on_progress=job.report,
                cancelled=lambda: card._cancel_event.is_set(),
            )
        except InterruptedError:
            job.finish(False, "cancelled")
            return
        except Exception as error:
            job.finish(False, str(error)[:80])
            return

        job.finish(True)

    threading.Thread(target=work, daemon=True).start()


def _format_seconds(seconds: float) -> str:
    """把秒数变成「2 分 10 秒」这种，超过一小时才显示小时。"""
    seconds = int(max(0, seconds))

    if seconds >= 3600:
        return "%d 小时 %d 分" % (seconds // 3600, (seconds % 3600) // 60)

    if seconds >= 60:
        return "%d 分 %d 秒" % (seconds // 60, seconds % 60)

    return "%d 秒" % seconds


def _partial_bytes(filename: str) -> int:
    """`.part` 已下多少字节，用来决定按钮显示「下载」还是「继续」。"""
    try:
        part = Path(models_setup.target_dir(), filename + ".part")

        return part.stat().st_size if part.exists() else 0
    except OSError:
        return 0


def _cancel_download(card) -> None:
    event = getattr(card, "_cancel_event", None)

    if event is None:
        return

    # 记在卡片上：网络真正断开可能还要几百毫秒，这期间用户可能关窗重开
    card._download_cancelling = True
    event.set()


def _fade_model_value(card) -> None:
    """切换模型后让卡片上的模型名淡入一次，代替硬切。"""
    from PySide6.QtCore import QEasingCurve, QPropertyAnimation
    from PySide6.QtWidgets import QGraphicsOpacityEffect

    animations = []

    for label in (card.model_name_label, card.model_size_label):
        effect = QGraphicsOpacityEffect(label)
        effect.setOpacity(0.0)
        label.setGraphicsEffect(effect)

        animation = QPropertyAnimation(effect, b"opacity", label)
        animation.setDuration(200)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda lbl=label: lbl.setGraphicsEffect(None))
        animation.start()

        animations.append(animation)

    # 必须留住引用，否则动画对象被回收，效果直接跳到终态
    card._model_fade = animations
