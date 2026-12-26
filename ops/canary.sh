#!/bin/bash
# ops/canary.sh — 來源健康檢查閘門 (source health gate)
#
# 用法: bash ops/canary.sh <source> [source...]
#   source: 104 | onezerofour | cake | linkedin | jobstreet
#
# exit code:
#   0  → 可跑 (OK 或 DEGRADED)   呼叫端繼續這個 phase
#   9  → 被擋 (BLOCKED)           呼叫端跳過這個來源, 並記成缺口 (不是「完成」)
#   4  → 連不上 (DOWN)            呼叫端應中止整輪 (網路層問題, 不是來源問題)
#
# 為什麼這支是 repo 的一部分 (2026-12-16):
#   散在 .runs/ 的臨時 canary 有兩個 bug, 每一個都會讓 104 整段被跳過:
#     1. 它手寫簡化的 headers (缺 sec-fetch-* / x-requested-with / Origin) —
#        104 對這種請求一律回 403 (首頁卻是 200), 所以「被擋」是假的。
#     2. 它只打一次請求。104 前面的 Cloudflare 第一次請求會回 403 要你拿
#        challenge cookie: 同一 session 連打 15 次 → [403, 200×14]; 每次開新
#        session → 200/403 交替。所以「第一次 403」= 需要重試, 不是需要跳過。
#   新的檢查在 jobs_scraper/health.py, 用各 adapter 自己的 request shape,
#   同一個 session 重試, 並且分得清「challenge」與「block」。
#
# code source: 上游 repo 優先 (upstream 是唯一真實來源, RULES §17), runtime 為備援。
# 閘門在 repo checkout 跑時測的就是 repo 的碼; sync 之後在 runtime 跑, 測的是
# runtime 的碼 — 兩邊都不會測到一份不存在的碼。
#
# 檢查邏輯與量測依據見 jobs_scraper/health.py 的 module docstring, 契約見 RULES.md §19。

set -uo pipefail

# 外送 proxy 的解析集中在 ops/_proxy.sh (環境變數 → plugin 的 .env, 2026-12-27).
. "$(dirname -- "${BASH_SOURCE[0]}")/_proxy.sh"

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SELF_DIR/.." && pwd)"
RUNTIME_DIR="${JOBS_SCRAPER_DIR:-$HOME/.minimax/plugins/jobs-scraper}"

CODE_DIR="$REPO_DIR"
if [ ! -f "$CODE_DIR/jobs_scraper/health.py" ] && [ -f "$RUNTIME_DIR/jobs_scraper/health.py" ]; then
    CODE_DIR="$RUNTIME_DIR"
fi

PY="$CODE_DIR/.venv/bin/python"
[ -x "$PY" ] || PY="$RUNTIME_DIR/.venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"

cd "$CODE_DIR" || {
    echo "DOWN cannot enter $CODE_DIR" >&2
    exit 4
}
export PYTHONPATH="$CODE_DIR${PYTHONPATH:+:$PYTHONPATH}"

# 呼叫端通常已經 export 了 proxy; 沒有就從 .env 讀 (runtime 才有)。
if [ -z "${JOBS_SCRAPER_PROXY:-}" ]; then
    for envf in "$RUNTIME_DIR/.env" "$CODE_DIR/.env"; do
        [ -f "$envf" ] || continue
        _p="$(sed -n 's/^JOBS_SCRAPER_PROXY=//p' "$envf" | tail -1)"
        if [ -n "$_p" ]; then
            export JOBS_SCRAPER_PROXY="$_p"
            export HTTPS_PROXY="$_p"
            export HTTP_PROXY="$_p"
            break
        fi
    done
fi

"$PY" -m jobs_scraper.health "$@"
exit $?
