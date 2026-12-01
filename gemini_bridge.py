#!/usr/bin/env python3
"""gemini_bridge.py - 用浏览器驱动 Gemini 网页版，给任意 agent 提供命令行接口。

设计目标：不改 Gemini 服务端、不花 API 费，复用已登录的浏览器会话。
核心能力：发消息 -> 等生成结束 -> 抽取纯文本回复。

用法见 AGENTS.md，或 `python gemini_bridge.py --help`。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path

# Windows 控制台默认 GBK，中文输出会炸
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HOME = Path.home()
PROFILE_DIR = Path(os.environ.get("GEMINI_BRIDGE_PROFILE", HOME / ".gemini-bridge" / "profile"))
SYSTEM_PROFILE = Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "User Data"
STATE_DIR = PROFILE_DIR.parent
LOG_DIR = STATE_DIR / "logs"
TARGET_URL = "https://gemini.google.com/app"

# 回复容器的候选选择器，按可靠性排序。Gemini 改版时只需要在这里加一条。
RESPONSE_SELECTORS = [
    "model-response",
    "message-content",
    '[data-test-id="model-response"]',
    "model-response .markdown",
    "div.response-content",
]

INPUT_SELECTORS = [
    'div[contenteditable="true"]',
    "rich-textarea div[contenteditable]",
    "textarea",
]


def _log(msg: str) -> None:
    print(f"[bridge] {msg}", file=sys.stderr, flush=True)


def _launch(pw, headless: bool, profile_mode: str = "isolated", chrome_profile: str = ""):
    """启动持久化浏览器上下文。

    isolated=独立 profile（需登录一次）；
    system=直接使用本机 Chrome 的 User Data（需先完全退出 Chrome），
           配合 chrome_profile 可指定 Default / Profile 1 / Profile 2 等多账号配置。
    注意：复制 profile 目录不可行，Chrome 的 App-Bound Encryption 会把 cookie 绑定到原路径。
    """
    args = [
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if profile_mode == "system":
        if not SYSTEM_PROFILE.exists():
            raise RuntimeError(f"找不到 Chrome profile: {SYSTEM_PROFILE}")
        user_dir = SYSTEM_PROFILE
        if chrome_profile and chrome_profile.lower() != "default":
            args.append(f"--profile-directory={chrome_profile}")
    else:
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        user_dir = PROFILE_DIR
    try:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(user_dir),
            channel="chrome",
            headless=headless,
            args=args,
            viewport={"width": 1440, "height": 900},
            locale="zh-CN",
        )
    except Exception as e:
        if profile_mode == "system":
            raise RuntimeError(
                "复用系统 profile 失败，通常是 Chrome 还在运行占着目录。"
                "请先完全退出 Chrome（含后台进程）再试，或改用默认的 isolated 模式。"
            ) from e
        raise
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.set_default_timeout(30_000)
    return ctx, page


def _goto(page, url: str = TARGET_URL) -> None:
    if url not in page.url:
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(2_000)


def _is_logged_in(page) -> bool:
    """未登录也能对话，所以不能只看输入框。优先排除登录页和"登录"按钮。"""
    try:
        if "accounts.google.com" in page.url:
            return False
    except Exception:
        pass
    # 页面上出现登录入口 = 未登录
    for sel in ('a[href*="ServiceLogin"]', 'button:has-text("登录")', 'a:has-text("登录")',
                'button:has-text("Sign in")', 'a:has-text("Sign in")'):
        try:
            if page.locator(sel).count() > 0 and page.locator(sel).first.is_visible():
                return False
        except Exception:
            continue
    for sel in INPUT_SELECTORS:
        try:
            loc = page.locator(sel)
            if loc.count() > 0 and loc.last.is_visible():
                return True
        except Exception:
            continue
    return False


def _main_text(page) -> str:
    for sel in ("main", '[role="main"]', "body"):
        try:
            loc = page.locator(sel).first
            if loc.count() > 0:
                return loc.inner_text(timeout=5_000)
        except Exception:
            continue
    return ""


def _focus_input(page):
    for sel in INPUT_SELECTORS:
        loc = page.locator(sel)
        try:
            if loc.count() > 0:
                box = loc.last
                box.click(timeout=10_000)
                page.wait_for_timeout(200)
                return box
        except Exception:
            continue
    raise RuntimeError("找不到输入框；可能未登录，先运行 `init` 手动登录一次。")


def _type_text(page, text: str) -> None:
    """逐行插入，用 Shift+Enter 保留换行。insert_text 比 fill 更贴近真实输入。"""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line:
            page.keyboard.insert_text(line)
        if i < len(lines) - 1:
            page.keyboard.press("Shift+Enter")
    page.wait_for_timeout(300)


def _last_response(page) -> str:
    for sel in RESPONSE_SELECTORS:
        try:
            loc = page.locator(sel)
            n = loc.count()
            if n > 0:
                txt = loc.nth(n - 1).inner_text(timeout=5_000).strip()
                if txt:
                    return txt
        except Exception:
            continue
    return ""


def _wait_reply(page, baseline_main: str, baseline_count: int, timeout: int = 240) -> str:
    """等生成结束：优先等新的 response 容器出现并稳定，兜底用正文增量。"""
    start = time.time()
    prev_txt = ""
    stable = 0

    while time.time() - start < timeout:
        page.wait_for_timeout(1_500)

        try:
            busy = page.locator('[aria-label*="停止"], [data-test-id="stop-button"]').count() > 0
        except Exception:
            busy = False

        txt = _last_response(page)
        try:
            count_now = page.locator("model-response").count()
        except Exception:
            count_now = 0

        new_arrived = count_now > baseline_count

        if txt and txt == prev_txt and not busy and new_arrived:
            stable += 1
            if stable >= 2:
                return txt
        elif txt != prev_txt:
            stable = 0
            prev_txt = txt

        # 兜底：正文显著变长且稳定
        if not new_arrived:
            cur_main = _main_text(page)
            if cur_main and cur_main == prev_txt and not busy and len(cur_main) > len(baseline_main) + 8:
                stable += 1
                if stable >= 3:
                    return _diff_tail(baseline_main, cur_main)
            elif cur_main != prev_txt:
                prev_txt = cur_main
                stable = 0

    return _last_response(page) or _diff_tail(baseline_main, _main_text(page))


def _diff_tail(before: str, after: str) -> str:
    """取最长公共前缀之后的部分。"""
    n = min(len(before), len(after))
    i = 0
    while i < n and before[i] == after[i]:
        i += 1
    return after[i:].strip()


def cmd_init(args) -> int:
    """打开浏览器并轮询登录态。不依赖 stdin，agent 也能安全调用。"""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        ctx, page = _launch(pw, headless=False, profile_mode=args.profile, chrome_profile=args.chrome_profile)
        _goto(page)
        if _is_logged_in(page):
            print("登录态有效，可以直接用 `ask`。", flush=True)
            ctx.close()
            return 0
        print("浏览器已打开。请在这个窗口完成 Google 登录，登录成功后我会自动继续。", flush=True)
        deadline = time.time() + args.wait
        ok = False
        while time.time() < deadline:
            page.wait_for_timeout(2_000)
            try:
                if _is_logged_in(page):
                    ok = True
                    break
            except Exception:
                continue
        if ok:
            print("已登录，登录态已保存，可以直接用 `ask`。", flush=True)
        else:
            print(f"等待 {args.wait}s 未检测到登录，请重跑 `init`。", flush=True)
        ctx.close()
    return 0 if ok else 1


def cmd_new(args) -> int:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        ctx, page = _launch(pw, headless=args.headless, profile_mode=args.profile, chrome_profile=args.chrome_profile)
        _goto(page, "https://gemini.google.com/app")
        try:
            page.locator('a[href="/app"], button[aria-label*="新对话"]').first.click(timeout=5_000)
            page.wait_for_timeout(2_000)
        except Exception:
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(2_000)
        print("新会话已就绪。", flush=True)
        if not args.keep_open:
            ctx.close()
    return 0


def cmd_doctor(args) -> int:
    """一键自检：解释器、依赖、Chrome、登录态、端到端。其他 agent 调用前先跑这个。"""
    ok_all = True

    def line(idx: int, name: str, ok: bool, detail: str = "") -> None:
        nonlocal ok_all
        print(f"[{idx}/5] {name:<11s} {'OK  ' if ok else 'FAIL'} {detail}", flush=True)
        if not ok:
            ok_all = False

    v = sys.version_info
    line(1, "Python", v >= (3, 10), f"{v.major}.{v.minor}.{v.micro}")

    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
        line(2, "Playwright", True, "")
    except Exception as e:
        line(2, "Playwright", False, f"{type(e).__name__}；换解释器或 pip install playwright")
        print("\n结果: 依赖缺失", flush=True)
        return 1

    chrome = Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe"
    line(3, "Chrome", chrome.exists(), str(chrome) if chrome.exists() else "未找到 chrome.exe")

    if args.profile == "system":
        logged = (SYSTEM_PROFILE / "Local State").exists()
        detail = "复用系统 profile（需先完全退出 Chrome）"
    else:
        # 空 profile 也有文件，只有真登录过才有像样的 cookie 库
        ck = PROFILE_DIR / "Default" / "Cookies"
        try:
            size = ck.stat().st_size if ck.exists() else 0
        except Exception:
            size = 0
        logged = size > 10_000
        detail = f"{PROFILE_DIR}（cookie 库 {size} B）"
    line(4, "登录态", logged, detail)

    if not logged:
        print("        → 先运行 `gemini-bridge.cmd init` 完成一次登录", flush=True)
        print("\n结果: 环境就绪，等待登录", flush=True)
        return 3

    print("[5/5] 端到端       ... 正在真实发一条消息", flush=True)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            ctx, page = _launch(pw, headless=args.headless, profile_mode=args.profile,
                                chrome_profile=args.chrome_profile)
            try:
                _goto(page)
                if not _is_logged_in(page):
                    line(5, "端到端", False, "页面显示未登录")
                    return 3
                base = _main_text(page)
                try:
                    bc = page.locator("model-response").count()
                except Exception:
                    bc = 0
                _focus_input(page)
                _type_text(page, "回复两个字：在线")
                page.keyboard.press("Enter")
                reply = _wait_reply(page, base, bc, timeout=args.timeout)
            finally:
                ctx.close()
        line(5, "端到端", bool(reply.strip()), reply.strip()[:60].replace("\n", " ") or "无回复")
    except Exception as e:
        line(5, "端到端", False, f"{type(e).__name__}: {e}")

    print("\n结果: " + ("全部通过，可以调用" if ok_all else "有检查项未通过，见上方"), flush=True)
    return 0 if ok_all else 1


def cmd_ask(args) -> int:
    from playwright.sync_api import sync_playwright

    prompt = args.text or ""
    if args.file:
        for f in args.file:
            p = Path(f)
            if not p.exists():
                _log(f"文件不存在: {f}")
                return 2
            prompt = f"```{p.suffix.lstrip('.') or 'text'}\n{p.read_text(encoding='utf-8', errors='replace')}\n```\n\n{prompt}"
    if not prompt.strip():
        _log("prompt 为空")
        return 2

    if args.save:
        out = Path(args.save)
        out.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        ctx, page = _launch(pw, headless=args.headless, profile_mode=args.profile, chrome_profile=args.chrome_profile)
        _goto(page)

        if not _is_logged_in(page):
            _log("未登录。先跑一次 `init`。")
            ctx.close()
            return 3

        if args.new_chat:
            try:
                page.locator('button[aria-label*="新对话"], a[href="/app"]').first.click(timeout=5_000)
                page.wait_for_timeout(1_500)
            except Exception:
                pass

        baseline_main = _main_text(page)
        try:
            baseline_count = page.locator("model-response").count()
        except Exception:
            baseline_count = 0

        _focus_input(page)
        _type_text(page, prompt)
        page.keyboard.press("Enter")
        _log("已发送，等待生成……")

        reply = _wait_reply(page, baseline_main, baseline_count, timeout=args.timeout)

        LOG_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        (LOG_DIR / f"{stamp}.prompt.txt").write_text(prompt, encoding="utf-8")
        (LOG_DIR / f"{stamp}.reply.txt").write_text(reply, encoding="utf-8")

        if args.save:
            out.write_text(reply, encoding="utf-8")
            _log(f"已写入 {out}")

        print(reply)
        if not args.keep_open:
            ctx.close()
        else:
            print("\n[bridge] 浏览器保持打开，按 Ctrl+C 退出。", file=sys.stderr)
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                pass
            ctx.close()
    return 0 if reply.strip() else 4


def main() -> int:
    ap = argparse.ArgumentParser(prog="gemini_bridge", description="驱动 Gemini 网页版的 agent 接口")
    ap.add_argument("--headless", action="store_true", help="无头模式（更快但可能被检测）")
    ap.add_argument("--profile", choices=["isolated", "system"], default="isolated",
                    help="isolated=独立登录态（默认）；system=复用本机 Chrome，需先关闭 Chrome")
    ap.add_argument("--chrome-profile", default="",
                    help="配合 --profile system 指定 Chrome 配置，如 Default / Profile 1 / Profile 2")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="首次运行：打开浏览器完成 Google 登录")
    p_init.add_argument("--wait", type=int, default=300, help="等待登录的秒数")
    p_init.set_defaults(func=cmd_init)

    p_new = sub.add_parser("new", help="开一个新会话")
    p_new.add_argument("--keep-open", action="store_true")
    p_new.set_defaults(func=cmd_new)

    p_doc = sub.add_parser("doctor", help="一键自检：依赖、Chrome、登录态、端到端")
    p_doc.add_argument("--timeout", type=int, default=120, help="端到端等待上限，秒")
    p_doc.set_defaults(func=cmd_doctor)

    p_ask = sub.add_parser("ask", help="发一条消息并打印回复")
    p_ask.add_argument("text", nargs="?", default="", help="prompt 正文")
    p_ask.add_argument("-f", "--file", action="append", help="附带文件内容（可多次）")
    p_ask.add_argument("-o", "--save", help="把回复写入指定文件")
    p_ask.add_argument("--new-chat", action="store_true", help="发送前先开新会话")
    p_ask.add_argument("--timeout", type=int, default=240, help="等待上限，秒")
    p_ask.add_argument("--keep-open", action="store_true", help="结束后不关浏览器")
    p_ask.set_defaults(func=cmd_ask)

    args = ap.parse_args()
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130
    except Exception as e:
        _log(f"失败: {type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
