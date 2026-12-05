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

        self.ready.emit(data)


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
        # 先按真实文件刷一次，再接下载（下载完同样刷新）
        refresh_models(card)
        wire_download(card, on_done=lambda: refresh_models(card))

    _wire_api(page)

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
# 翻译引擎分段器
# ------------------------------------------------------------

ENGINES = ("本地模型", "API")


def _wire_engine(page) -> None:
    card = getattr(page, "model", None)

    if card is None or not hasattr(card, "segmented"):
        return

    engine = config.read().get("translation", {}).get("engine", "local")
    index = 1 if engine == "api" else 0
    card.segmented.set_index(index)

    def on_changed(value: int) -> None:
        config.update("translation", engine="api" if value == 1 else "local")
        _refresh_note(card)
        refresh_api_visibility(page)

    card.segmented.changed.connect(on_changed)
    _refresh_note(card)


def _refresh_note(card) -> None:
    engine = config.read().get("translation", {}).get("engine", "local")

    if engine == "api":
        note = "API · 远程调用"
    else:
        note = "本地 GGUF · 离线"

    if hasattr(card, "engine_note"):
        card.engine_note.setText(note)


# ------------------------------------------------------------
# 模型列表：按真实文件填，缺的显示下载
# ------------------------------------------------------------

def _wire_models(page) -> None:
    card = getattr(page, "model", None)

    if card is None or not hasattr(card, "model_rows"):
        return

    refresh_models(card)


def refresh_models(card) -> None:
    """按目录里的实际文件刷新模型行。

    行是固定的两行，没有绑定具体文件名，所以按「已装列表 / 可下载列表」
    的顺位填。装了更少就显示未下载 + 下载按钮。
    """
    installed = models_setup.installed_models()

    sizes = {}
    try:
        for path in Path(models_setup.target_dir()).glob("*.gguf"):
            sizes[path.name] = path.stat().st_size
    except Exception:
        pass

    pending = models_setup.downloadable()

    for index, row in enumerate(card.model_rows):
        if index < len(installed):
            name = installed[index]
            row["detail"].setText("%s · %s" % (name, human_size(sizes.get(name, 0))))
            row["status"].setText("就绪")
            row["status"].setVisible(True)
            row["button"].setVisible(False)
            row["target"] = None
        else:
            item = pending[index - len(installed)] if index - len(installed) < len(pending) else None
            row["detail"].setText(item.get("name", "未下载") if item else "未下载")
            row["status"].setVisible(False)
            row["button"].setVisible(item is not None)
            row["target"] = item

    if hasattr(card, "total_label"):
        card.total_label.setText("模型总占用   %s" % human_size(sum(sizes.values())))


def wire_download(card, on_done=None) -> None:
    """把每行的「下载」按钮接到 models_setup.download。

    下载过程写进该行的状态文字（百分比），完成后回调 on_done 刷新列表。
    """
    for row in card.model_rows:
        button = row["button"]
        row.setdefault("target", None)

        def handler(_checked=False, row=row, button=button) -> None:
            item = row.get("target")

            if not item or not item.get("url"):
                return

            button.set_state("busy")
            row["status"].setVisible(True)

            def progress(percent, done, total) -> None:
                row["status"].setText("%d%%" % round(percent * 100))

            def work() -> None:
                ok = False

                try:
                    models_setup.download(item, on_progress=progress)
                    ok = True
                except Exception as error:
                    row["status"].setText("失败")

                if ok:
                    row["status"].setText("就绪")

                button.set_state("normal")

                if on_done is not None:
                    on_done()

            threading.Thread(target=work, daemon=True).start()

        button.clicked.connect(handler)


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

        for chip, ok in zip(card.runtime_chips, ("FFMPEG", "WHISPER", "LLAMA")):
            chip.set_text("OK" if ok else "MISSING")

        count, size = data.get("models", (0, 0))
        card.model_summary.setText("模型 %d 个 · 共 %s" % (count, human_size(size)))

        page.hardware_probe = probe

    probe.ready.connect(fill)
    probe.start()


# ------------------------------------------------------------
# API 引擎的三个输入框：只在 engine == "api" 时出现
# ------------------------------------------------------------

def _wire_api(page) -> None:
    card = getattr(page, "model", None)

    if card is None:
        return

    try:
        from qtui.settings import build_api_card

        host = card.parentWidget()
        api = build_api_card(host)
    except Exception as error:
        print("[settings] API 卡未接入:", error)
        return

    layout = host.layout()

    if layout is not None:
        layout.insertWidget(layout.indexOf(card) + 1, api)

    page.api_card = api

    values = config.read().get("translation", {})
    api.url_edit.setText(values.get("api_url", ""))
    api.key_edit.setText(values.get("api_key", ""))
    api.model_edit.setText(values.get("api_model", ""))

    timer = QTimer(page)
    timer.setSingleShot(True)
    timer.setInterval(500)

    def flush() -> None:
        config.update(
            "translation",
            api_url=api.url_edit.text().strip(),
            api_key=api.key_edit.text().strip(),
            api_model=api.model_edit.text().strip(),
        )

    timer.timeout.connect(flush)

    for edit in (api.url_edit, api.key_edit, api.model_edit):
        edit.textChanged.connect(lambda _text: timer.start())

    api.setVisible(config.read().get("translation", {}).get("engine") == "api")


def refresh_api_visibility(page) -> None:
    api = getattr(page, "api_card", None)

    if api is None:
        return

    engine = config.read().get("translation", {}).get("engine", "local")
    api.setVisible(engine == "api")
