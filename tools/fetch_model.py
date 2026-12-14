"""分段并发下载，绕开单连接被限速。

为什么不用 curl -C -：
1. 目标端 302 到 CDN 后可能忽略 Range 返回 200，curl 会把文件重开（体积倒退）；
2. 单连接在这条链路上经常卡死在某个偏移，10 分钟零增长也不断开。

这里把文件切成 N 段，每段自己管 Range、自己重试，最后按顺序拼接并校验
精确字节数。段内卡住由 socket 超时兜底（超时即丢弃该段重连）。
"""

import os
import sys
import threading
import urllib.request


CHUNK = 1 << 20
TIMEOUT = 45
RETRIES = 40


def remote_size(url):
    request = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return int(response.headers.get("Content-Length") or 0)


def fetch_range(url, start, end, path, label, state):
    """下载 [start, end] 闭区间到 path。"""

    want = end - start + 1

    for attempt in range(RETRIES):
        have = os.path.getsize(path) if os.path.exists(path) else 0

        if have == want:
            state[label] = "完成"
            return True

        if have > want:
            os.remove(path)
            have = 0

        headers = {"Range": "bytes=%d-%d" % (start + have, end)}

        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=TIMEOUT
            ) as response:

                if response.status != 206:
                    # 不支持分段就别继续，交给上层换源
                    state[label] = "服务端不支持 Range"
                    return False

                with open(path, "ab") as handle:
                    while True:
                        block = response.read(CHUNK)

                        if not block:
                            break

                        handle.write(block)
                        state[label] = os.path.getsize(path)

        except Exception as error:
            state[label] = "重试 %d：%s" % (attempt + 1, str(error)[:60])

    return os.path.getsize(path) == want if os.path.exists(path) else False


def download(url, path, parts=4):
    total = remote_size(url)

    if not total:
        raise SystemExit("拿不到远端大小")

    print("远端 %d 字节，切 %d 段" % (total, parts), flush=True)

    step = total // parts
    spans = []

    for index in range(parts):
        start = index * step
        end = total - 1 if index == parts - 1 else (index + 1) * step - 1
        spans.append((start, end, "%s.part%d" % (path, index)))

    state = {label: 0 for _, _, label in spans}
    threads = []

    for start, end, part_path in spans:
        if os.path.exists(part_path) and os.path.getsize(part_path) > end - start + 1:
            os.remove(part_path)

        thread = threading.Thread(
            target=fetch_range,
            args=(url, start, end, part_path, part_path, state),
        )
        thread.start()
        threads.append((thread, start, end, part_path))

    for thread, _, _, _ in threads:
        thread.join()

    # 拼接
    with open(path, "wb") as merged:
        for _, start, end, part_path in threads:
            want = end - start + 1

            if not os.path.exists(part_path) or os.path.getsize(part_path) != want:
                raise SystemExit("分段不完整：%s" % part_path)

            with open(part_path, "rb") as handle:
                while True:
                    block = handle.read(CHUNK)

                    if not block:
                        break

                    merged.write(block)

            os.remove(part_path)

    size = os.path.getsize(path)
    print("拼接完成 %d 字节（远端 %d）" % (size, total), flush=True)
    return size == total


if __name__ == "__main__":
    url, path = sys.argv[1], sys.argv[2]
    parts = int(sys.argv[4]) if len(sys.argv) > 4 else 4

    ok = download(url, path, parts)
    size = os.path.getsize(path)

    if len(sys.argv) > 3 and str(size) != sys.argv[3]:
        print("字节数与预期 %s 不符" % sys.argv[3], flush=True)
        sys.exit(2)

    sys.exit(0 if ok else 1)
