"""测试 OpenAI 兼容接口通不通。

只发一条最小请求（max_tokens=1），八秒超时。两道约束：

- **不能阻塞界面**：请求跑在 QThread 里，结果用信号回 GUI 线程。
- **不读配置、只读输入框**：用户改完地址还没失焦落盘时点测试，
  测的应该是眼前这串，而不是上一次存下来的值。
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, QThread, Signal

PROBE_PROMPT = "hi"


def probe_once(
    url: str,
    key: str,
    model: str,
    timeout: float = 8.0,
) -> tuple[bool, str]:
    """同步探测，返回 (是否成功, 说明)。失败信息要能直接给用户看。"""
    url = (url or "").strip()

    if not url:
        return False, "接口地址为空"

    if not url.startswith(("http://", "https://")):
        return False, "地址要以 http:// 或 https:// 开头"

    if not (model or "").strip():
        return False, "模型名为空，先填一个再测"

    payload = json.dumps({
        "model": (model or "").strip(),
        "messages": [{"role": "user", "content": PROBE_PROMPT}],
        # 1 个 token 会被新版推理模型（o 系列 / gpt-5）拒绝，
        # 它们要求 max_completion_tokens 且思考预算不能这么小。给 8 更宽容，
        # 耗时几乎没差别。
        "max_tokens": 8,
        "stream": False,
    }).encode("utf-8")

    headers = {"Content-Type": "application/json"}

    token = (key or "").strip()

    if token:
        headers["Authorization"] = "Bearer " + token

    request = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    started = time.time()

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        detail = ""

        try:
            detail = exc.read().decode("utf-8", "replace")[:160]
        except Exception:
            pass

        if exc.code == 400 and "max_tokens" in detail:
            return False, "接口已通，但这个模型不接受 max_tokens 参数"

        return False, f"HTTP {exc.code} {detail or exc.reason}"
    except urllib.error.URLError as exc:
        return False, f"连不上：{exc.reason}"
    except TimeoutError:
        return False, f"超时（{timeout:.0f} 秒）"
    except Exception as exc:  # noqa: BLE001 - 网络层什么都可能抛
        return False, f"{type(exc).__name__}: {exc}"

    elapsed = time.time() - started

    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        return False, "返回的不是 JSON，地址可能填错了"

    # OpenAI 协议下成功响应至少有 choices；有些服务用 error 字段报错
    if isinstance(data, dict) and data.get("error"):
        error = data["error"]
        message = error.get("message") if isinstance(error, dict) else str(error)
        return False, f"服务端报错：{str(message)[:120]}"

    if not isinstance(data, dict) or "choices" not in data:
        return False, "返回结构不对，确认地址填到 /v1/chat/completions"

    return True, f"连接成功 · {elapsed:.1f}s"


class _ProbeThread(QThread):
    """在线程里跑一次探测。信号跨线程投递，GUI 线程安全。"""

    done = Signal(bool, str)

    def __init__(self, url: str, key: str, model: str, parent: QObject | None = None):
        super().__init__(parent)
        self._url = url
        self._key = key
        self._model = model

    def run(self) -> None:
        try:
            ok, message = probe_once(self._url, self._key, self._model)
        except Exception as exc:  # noqa: BLE001
            ok, message = False, f"{type(exc).__name__}: {exc}"

        self.done.emit(ok, message)


class ApiProbe(QObject):
    """把 probe_once 放到线程里跑，结果发回 GUI 线程。"""

    finished = Signal(bool, str)

    def __init__(self, url: str, key: str, model: str, parent: QObject | None = None):
        super().__init__(parent)
        self._url = url
        self._key = key
        self._model = model
        self._thread: _ProbeThread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.isRunning():
            return

        thread = _ProbeThread(self._url, self._key, self._model, self)
        thread.done.connect(self._on_done)
        thread.finished.connect(thread.deleteLater)
        self._thread = thread
        thread.start()

    def _on_done(self, ok: bool, message: str) -> None:
        self._thread = None
        self.finished.emit(ok, message)

