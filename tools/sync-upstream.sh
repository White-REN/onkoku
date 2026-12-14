#!/bin/bash
# 从 GitHub 拉上游最新提交，合并进当前 mac 分支，然后跑验证。
#
# 仓库：https://github.com/White-REN/onkoku （公开，匿名可克隆）
# 分支：mac 承载本机适配；origin/main 是上游
#
# 为什么不再用交接包：包里是快照，看不出改了什么、也没法三方合并。
# 现在 mac 适配是一个真实提交（父提交就是当时的上游），所以上游更新时
# 走 git merge，冲突由 git 指出具体文件，而不是靠人肉比对。
#
# 用法：
#   tools/sync-upstream.sh            # 拉取 + 合并 + 验证
#   tools/sync-upstream.sh --dry-run  # 只看上游改了什么，不动工作区

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

echo "=== 1/4 拉取上游 ==="

git fetch --quiet origin || { echo "拉取失败（网络或权限）" >&2; exit 1; }

BEHIND=$(git rev-list --count HEAD..origin/main)

if [ "$BEHIND" = "0" ]; then
    echo "已是最新：origin/main 没有新提交"
    exit 0
fi

echo "上游领先 $BEHIND 个提交："
git log --oneline --no-decorate HEAD..origin/main | head -10

echo
echo "=== 2/4 上游改动的文件 ==="

git diff --stat HEAD...origin/main | tail -25

# 这些文件是本机适配的落点，上游一动就要人工看一眼
WATCH="paths.py main.py transcribe.py models_setup.py onkoku.spec qtui/controller.py qtui/pages.py qtui/pipeline.py qtui/settings_data.py qtui/theme.py"

echo
echo "其中碰到 mac 适配文件的："
TOUCHED=$(git diff --name-only HEAD...origin/main | grep -E "^($(echo "$WATCH" | tr ' ' '|'))$" || true)

if [ -n "$TOUCHED" ]; then
    echo "$TOUCHED" | sed 's/^/  ! /'
    echo "  （这些要人工确认改动没被覆盖）"
else
    echo "  无——上游没碰平台适配层，可以直接合"
fi

if [ "$DRY_RUN" = "1" ]; then
    echo
    echo "dry-run 结束，工作区未改动"
    exit 0
fi

echo
echo "=== 3/4 合并 ==="

if ! git merge --no-edit origin/main; then
    echo
    echo "有冲突，已停在合并中。处理完执行：" >&2
    echo "  git add <文件> && git commit" >&2
    echo "想放弃：" >&2
    echo "  git merge --abort" >&2
    exit 2
fi

echo
echo "=== 4/4 验证 ==="

python3 -m py_compile app.py paths.py platform_ops.py main.py transcribe.py \
    translate.py mux.py srt_builder.py bilingual.py models_setup.py version.py \
    qtui/*.py tools/*.py tools/checks/*.py 2>&1 | head -10 \
    && echo "编译 通过" || { echo "编译失败" >&2; exit 3; }

python3 tools/smoke.py 2>&1 | tail -3

echo
echo "上游自带的界面检查："
QT_QPA_PLATFORM=offscreen python3 tools/checks/run_all.py 2>&1 | tail -3

echo
echo "=== 完成 ==="
echo "如需重新打包：tools/build-mac-app.sh"
