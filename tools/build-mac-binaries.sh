#!/bin/bash
#
# 编译 macOS（Apple Silicon）版运行时二进制，产物放进 runtime/。
#
# 为什么要有这个脚本：ffmpeg / whisper.cpp / llama.cpp 三个二进制是**平台相关**
# 的，每次要重新准备时，参数（Metal、目标名、产物路径）容易记错或记漏。
# 写成脚本之后，"准备运行时"就是一条命令，也顺便当成文档。
#
# 用法：
#   tools/build-mac-binaries.sh [--clean]
#
# 前置：
#   - cmake（brew install cmake，或 pip install cmake）
#   - Xcode Command Line Tools（xcode-select --install）
#   - 源码目录默认 /tmp/onkoku-build/{whisper.cpp,llama.cpp}，可用环境变量覆盖：
#       WHISPER_SRC=... LLAMA_SRC=... tools/build-mac-binaries.sh
#
# 产物：
#   runtime/whisper/whisper-cli
#   runtime/whisper/whisper-server
#   runtime/whisper/whisper-vad-speech-segments
#   runtime/llama/llama-server
#
# ffmpeg 不在这里编（静态构建依赖太多），用现成的 arm64 静态版放进
# runtime/ffmpeg/ffmpeg 即可，要求带 libass（烧字幕）和 libx264。

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WHISPER_SRC="${WHISPER_SRC:-/tmp/onkoku-build/whisper.cpp}"
LLAMA_SRC="${LLAMA_SRC:-/tmp/onkoku-build/llama.cpp}"
JOBS="${JOBS:-4}"          # 8GB 机器用 4 个并发，全开会把内存吃满触发 jetsam

log() { printf "\n\033[1;32m==> %s\033[0m\n" "$*"; }
die() { printf "\n\033[1;31m!! %s\033[0m\n" "$*" >&2; exit 1; }

command -v cmake >/dev/null || die "找不到 cmake。装一个：brew install cmake 或 pip install cmake"
[ -d "$WHISPER_SRC" ] || die "找不到 whisper.cpp 源码：$WHISPER_SRC"
[ -d "$LLAMA_SRC" ]   || die "找不到 llama.cpp 源码：$LLAMA_SRC"

if [ "${1:-}" = "--clean" ]; then
    log "清理旧构建目录"
    rm -rf "$WHISPER_SRC/build" "$LLAMA_SRC/build"
fi

# ------------------------------------------------------------
# whisper.cpp
# ------------------------------------------------------------
log "配置 whisper.cpp（Metal）"
cmake -S "$WHISPER_SRC" -B "$WHISPER_SRC/build" \
    -DCMAKE_BUILD_TYPE=Release \
    -DGGML_METAL=ON \
    -DGGML_METAL_EMBED_LIBRARY=ON \
    -DWHISPER_BUILD_TESTS=OFF \
    -DWHISPER_BUILD_EXAMPLES=ON

log "编译 whisper-cli / whisper-server / whisper-vad-speech-segments"
cmake --build "$WHISPER_SRC/build" --config Release -j "$JOBS" \
    --target whisper-cli whisper-server whisper-vad-speech-segments

# ------------------------------------------------------------
# llama.cpp
# ------------------------------------------------------------
log "配置 llama.cpp（Metal）"
cmake -S "$LLAMA_SRC" -B "$LLAMA_SRC/build" \
    -DCMAKE_BUILD_TYPE=Release \
    -DGGML_METAL=ON \
    -DGGML_METAL_EMBED_LIBRARY=ON \
    -DLLAMA_CURL=OFF \
    -DLLAMA_BUILD_TESTS=OFF \
    -DLLAMA_BUILD_EXAMPLES=OFF \
    -DLLAMA_BUILD_SERVER=ON

log "编译 llama-server"
cmake --build "$LLAMA_SRC/build" --config Release -j "$JOBS" --target llama-server

# ------------------------------------------------------------
# 收产物
# ------------------------------------------------------------
log "复制到 runtime/"
mkdir -p "$ROOT/runtime/whisper" "$ROOT/runtime/llama"

find_and_copy() {
    local name="$1" dest="$2"
    local found
    found="$(find "$3" -type f -name "$name" -perm -111 2>/dev/null | head -1)"
    [ -n "$found" ] || die "没找到产物：$name"
    cp "$found" "$dest/"
    chmod +x "$dest/$name"
    echo "  $name <- $found"
}

find_and_copy whisper-cli                    "$ROOT/runtime/whisper" "$WHISPER_SRC/build"
find_and_copy whisper-server                 "$ROOT/runtime/whisper" "$WHISPER_SRC/build"
find_and_copy whisper-vad-speech-segments    "$ROOT/runtime/whisper" "$WHISPER_SRC/build"
find_and_copy llama-server                   "$ROOT/runtime/llama"   "$LLAMA_SRC/build"

log "完成。自检："
"$ROOT/runtime/whisper/whisper-cli" --help 2>&1 | head -2
"$ROOT/runtime/llama/llama-server" --version 2>&1 | head -2 || true

log "版本记录（写进 decisions.md 用）"
for d in "$WHISPER_SRC" "$LLAMA_SRC"; do
    printf "  %-14s %s\n" "$(basename "$d")" "$(git -C "$d" log -1 --format='%h %ad' --date=short 2>/dev/null || echo '?')"
done
