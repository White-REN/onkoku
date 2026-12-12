"""测试 API 连接。

用一个本地假服务覆盖四条路径：成功、401、返回非 JSON、连不上。
不发真实网络请求，跑起来不到 1 秒。
"""

from _harness import bootstrap, check, equal, run

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _Handler(BaseHTTPRequestHandler):
    mode = "ok"

    def do_POST(self):  # noqa: N802 - http.server 的约定命名
        if self.mode == "401":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b'{"error":{"message":"invalid api key"}}')
            return

        if self.mode == "html":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html>not json</html>")
            return

        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""

        if b"messages" not in body:
            self.send_response(400)
            self.end_headers()
            return

        payload = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": "h"}}]
        }).encode()

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):  # 别刷屏
        pass


def _pump(app, predicate, timeout_ms: int = 6000) -> bool:
    """转事件循环直到条件成立或超时。探测跑在线程里，必须让循环转起来。"""
    from PySide6.QtCore import QElapsedTimer, QEventLoop, QTimer

    loop = QEventLoop()
    elapsed = QElapsedTimer()
    elapsed.start()

    timer = QTimer()
    timer.setInterval(50)

    def tick() -> None:
        if predicate():
            loop.quit()
        elif elapsed.elapsed() > timeout_ms:
            loop.quit()

    timer.timeout.connect(tick)
    timer.start()
    loop.exec()
    timer.stop()
    return predicate()


def main() -> None:
    from qtui.api_probe import probe_once

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}/v1/chat/completions"

    try:
        ok, message = probe_once(base, "sk-test", "any-model")
        check("成功路径", ok, message)
        check("成功文案带耗时", "连接成功" in message, message)

        _Handler.mode = "401"
        ok, message = probe_once(base, "sk-bad", "any-model")
        check("401 判为失败", not ok, message)
        check("401 文案含状态码", "401" in message, message)

        _Handler.mode = "html"
        ok, message = probe_once(base, "", "any-model")
        check("非 JSON 判为失败", not ok, message)
        check("非 JSON 提示地址", "JSON" in message or "地址" in message, message)

        _Handler.mode = "ok"

        # 地址层面的三个快速否定
        ok, message = probe_once("", "", "")
        check("空地址被拒", not ok and "空" in message, message)

        ok, message = probe_once("127.0.0.1:1234", "", "")
        check("缺协议被拒", not ok and "http" in message, message)

        ok, message = probe_once(base, "", "")
        check("模型名为空被拒", not ok and "模型名" in message, message)

        ok, message = probe_once("http://127.0.0.1:9/v1/chat/completions", "", "", timeout=2)
        check("连不上判为失败", not ok, message)

        # ---- UI 级：点按钮 → 线程回调 → 标签更新 ----
        app, win = bootstrap()
        card = win.pages["settings"].model
        card.set_engine("api")

        card.url_edit.setText(base)
        card.key_edit.setText("sk-test")
        card.model_edit.setText("any-model")

        card.api_probe_btn.click()
        check("点下去按钮立刻变成「测试中…」",
              card.api_probe_btn.text() == "测试中…", card.api_probe_btn.text())
        check("点下去按钮立刻禁用", not card.api_probe_btn.isEnabled())

        done = _pump(app, lambda: card.api_probe_btn.text() == "测试连接")
        check("线程回调后按钮恢复", done, card.api_probe_btn.text())
        check("结果显示在按钮右边", "连接成功" in card.api_probe_label.text(),
              card.api_probe_label.text())

        # 改输入框要清掉上一次的结论，别让红字误导
        card.url_edit.setText(base + "x")
        check("改动输入后旧结果清空", card.api_probe_label.text() == "",
              card.api_probe_label.text())

        # 失败也要能恢复，不能卡在「测试中…」
        card.url_edit.setText("http://127.0.0.1:9/v1/chat/completions")
        card.api_probe_btn.click()
        done = _pump(app, lambda: card.api_probe_btn.text() == "测试连接")
        check("失败后按钮同样恢复", done, card.api_probe_btn.text())
        check("失败文案给出原因", "连不上" in card.api_probe_label.text()
              or "失败" in card.api_probe_label.text(), card.api_probe_label.text())
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    raise SystemExit(run(main))
