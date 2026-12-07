#!/bin/bash
# TW Cake supervisor — keyword 軸 chunked (v1.8.9)
#
# 用法: run_tw_cake.sh [range]
#   range: 1h | 24h | 3d | 7d | 14d | 21d | 30d (default 7d)
#
# ── 為什麼是 keyword 軸 ────────────────────────────────────────────────────
# Cake 的 crawl_list 沒有 start_page 參數 → 引擎端沒辦法只爬第 N..M 頁。
# (SG/TW 的「區間式切塊」靠 --start-page, Cake 用不了)
# → 只能走 keyword 軸: CAKE_KEYWORDS env 覆寫成單一 keyword (跟 104 / JobStreet
#   同設計), 每個 process 只爬一個 keyword 的前 N 頁。
#
# ── 頁數預算 ────────────────────────────────────────────────────────────────
# CAKE_MAX_PAGES[range] 是引擎裡的 single source of truth (Cake 對高 page 429
# 敏感, 2026-08-30 實測), 這裡不另外硬寫一份。
# 預算掃完還有新的職缺 → coverage=TRUNCATED → 那是預算的上限, 不是缺口:
# 記進 log 讓驗收看得到, 但不當成沒做完的塊。
#
# ── 目標分頁 ────────────────────────────────────────────────────────────────
# Cake 是 Taiwan-intake → 一律寫 TW-Raw (跟 104 同一張 gid)。
# 引擎端 --source cake 會自動把 args.gid 設成 CAKE_TW_RAW_GID, 這裡把
# --to-sheet 的 URL 也指到同一個分頁, 讓 pre-dedup 讀的跟寫入的是同一頁。
#
# ── state ───────────────────────────────────────────────────────────────────
# state key 是 keyword (不是頁面區間) → 計畫固定 → 不清會整輪命中「已完成」
# → 池子裡新長出來的職缺一個都撿不到 (靜默漏抓)。
# 清 state 的動作在 ops/reset_state.sh (它管所有 range 的 state)。
#
# 每塊跑完立刻寫 Sheet → 進度落地, 被殺也不會整段白跑。
# 下一塊的 pre-dedup 會讀 TW-Raw 擋掉已寫入的職缺 → 不會重抓 JD。

set -uo pipefail

cd "${JOBS_SCRAPER_DIR:-${HOME}/.minimax/plugins/jobs-scraper}" || exit 1

# 這台機: Google Sheets API 直連會 timeout, Cake API 直連也不穩 → 一律走本地 proxy。
# launchctl submit 的 job 不一定繼承 submitting shell 的 env → 這裡顯式補上。
export JOBS_SCRAPER_PROXY="${JOBS_SCRAPER_PROXY:-http://127.0.0.1:12000}"
export HTTPS_PROXY="${HTTPS_PROXY:-http://127.0.0.1:12000}"
export HTTP_PROXY="${HTTP_PROXY:-http://127.0.0.1:12000}"
unset CONTROL_PLANE_HTTP_PROXY

RANGE="${1:-7d}"
RUNS="${JOBS_SCRAPER_RUNTIME_DIR:-${HOME}/.minimax-agent/projects/.runs}"
mkdir -p "$RUNS"
RANGE_TAG="${RANGE%d}"
PREFIX="tw${RANGE_TAG}cake"
LOG="$RUNS/$PREFIX.log"
STATE="$RUNS/${PREFIX}_chunk_state.txt"
TMPLOG="$RUNS/${PREFIX}_chunk_attempt.log"
JOB="com.mavis.${PREFIX}"

# keyword 清單 + 頁數預算都從引擎讀 (single source of truth), 不要在這裡另外硬寫一份。
KW_LIST=$(.venv/bin/python -c "import sg_product_jobs as M; print('\n'.join(M.CAKE_KEYWORDS))")
MAXP=$(.venv/bin/python -c "import sg_product_jobs as M; print(M.CAKE_MAX_PAGES['$RANGE'])" 2>/dev/null)
if [ -z "$KW_LIST" ]; then
    echo "讀不到 CAKE_KEYWORDS" >&2
    exit 2
fi
if [ -z "$MAXP" ]; then
    echo "讀不到 CAKE_MAX_PAGES[$RANGE]" >&2
    exit 2
fi

# TW-Raw 的 sheet 目標 (同一張試算表, 不同 tab)
URL=$(.venv/bin/python -c "import sg_product_jobs as M; print(f'https://docs.google.com/spreadsheets/d/{M.SG_RAW_SHEET_ID}/edit?gid={M.CAKE_TW_RAW_GID}')")

log() { echo "[$(date '+%H:%M:%S')] $*" >> "$LOG" 2>&1; }

# 記憶體壓力觀察: 這台機 8GB RAM, swap 常年 5-10GB, jetsam 會殺行程
mem_free_mb() { vm_stat 2>/dev/null | awk '/^Pages free/{gsub(/[.]/,"",$3); print int($3*16384/1048576)}'; }
swap_used_mb() { sysctl -n vm.swapusage 2>/dev/null | sed 's/.*used = \([0-9]*\).*/\1/'; }

log "塊設定: range=$RANGE job=$JOB keyword軸 max_pages=$MAXP"
log "TARGET: $URL"
log "keywords: $(echo "$KW_LIST" | tr '\n' ',')"
log "記憶體基準: free=$(mem_free_mb)MB swap_used=$(swap_used_mb)MB"

# ── 所有塊都完成了嗎 ────────────────────────────────────────────────────────
all_done() {
    while IFS= read -r kw; do
        [ -z "$kw" ] && continue
        [ -f "$STATE" ] && grep -qx "cake:$kw" "$STATE" || return 1
    done <<< "$KW_LIST"
}

if all_done; then
    log "所有 chunk 已完成 → 卸載 launchd job"
    launchctl remove "$JOB" 2>/dev/null
    exit 0
fi

log ""
log "=== SUPERVISOR START (pid $$) range=$RANGE job=$JOB ==="

FAILED=""
TRUNCATED=""
TOTAL_WRITTEN=0

while IFS= read -r kw; do
    [ -z "$kw" ] && continue
    KEY="cake:$kw"
    if [ -f "$STATE" ] && grep -qx "$KEY" "$STATE"; then
        log "--- $KEY 已完成, 跳過 ---"
        continue
    fi

    attempt=0
    while true; do
        attempt=$((attempt + 1))
        log "--- CHUNK $KEY (pages 1..$MAXP) attempt=$attempt 開始 ---"

        # background 跑 + 採樣峰值 RSS: 被殺時才知道是記憶體被 jetsam 挑走還是真的 hang
        CAKE_KEYWORDS="$kw" .venv/bin/python -u sg_product_jobs.py "$RANGE" \
            --source cake --with-jd \
            --max-pages "$MAXP" --to-sheet "$URL" > "$TMPLOG" 2>&1 &
        CHILD=$!
        PEAK_KB=0
        while kill -0 "$CHILD" 2>/dev/null; do
            R=$(ps -o rss= -p "$CHILD" 2>/dev/null | tr -d ' ')
            if [ -n "$R" ] && [ "$R" -gt "$PEAK_KB" ]; then PEAK_KB=$R; fi
            sleep 5
        done
        wait "$CHILD"; rc=$?
        PEAK_MB=$((PEAK_KB / 1024))

        wrote=$(grep -c "結果: {" "$TMPLOG")
        nodata=$(grep -c "無資料，結束" "$TMPLOG")
        listfail=$(grep -cE "\[cake .*\] (ERROR|RETRY)" "$TMPLOG")
        fetched=$(grep -oE "fetch [0-9]+" "$TMPLOG" | tail -1)
        written=$(grep -oE "'written': [0-9]+" "$TMPLOG" | tail -1)
        rows=$(grep -oE "'end_row': [0-9]+" "$TMPLOG" | tail -1)
        state=$(grep -oE "state=[A-Z_]+" "$TMPLOG" | tail -1)

        log "CHUNK $KEY attempt=$attempt EXIT=$rc wrote=$wrote nodata=$nodata listFAIL=$listfail $state $fetched $written $rows peak_rss=${PEAK_MB}MB mem_free=$(mem_free_mb)MB swap_used=$(swap_used_mb)MB"

        # 「無資料」= 這個 keyword 在這個範圍內真的沒有職缺 → 算完成, 不是缺口。
        if [ "$nodata" -ge 1 ] && [ "$rc" -eq 0 ]; then
            log "--- $KEY pool 到底 (無資料) → 標記完成 ---"
            echo "$KEY" >> "$STATE"
            break
        fi

        if [ "$rc" -eq 0 ] && [ "$wrote" -ge 1 ]; then
            if [ "$listfail" -ge 1 ] && [ "$attempt" -lt 3 ]; then
                log "--- $KEY list 有 FAIL (coverage 可能不完整), 重試 ---"
                sleep 20
                continue
            fi
            echo "$KEY" >> "$STATE"
            w=$(echo "$written" | grep -oE "[0-9]+")
            [ -n "$w" ] && TOTAL_WRITTEN=$((TOTAL_WRITTEN + w))
            # state=TRUNCATED = 掃到 max_pages 還沒碰到 7 天邊界 (池子比預算深)
            # → 預算的上限, 不是缺口, 但要記下來給驗收看。
            echo "$state" | grep -q "TRUNCATED" && TRUNCATED="$TRUNCATED $KEY"
            break
        fi

        if [ "$attempt" -ge 3 ]; then
            log "--- $KEY 連敗 3 次 (EXIT=$rc), 標記為未完成 (不寫 state) ---"
            FAILED="$FAILED $KEY"
            break
        fi
        log "--- $KEY 失敗 (EXIT=$rc), 20s 後重試 ---"
        sleep 20
    done
done <<< "$KW_LIST"

log "=== SUPERVISOR DONE (range=$RANGE) ==="
log "本輪寫入合計: $TOTAL_WRITTEN 列"
log "SEEN: $(wc -l < seen_jds.jsonl) 筆 (after)"
log "記憶體結束狀態: free=$(mem_free_mb)MB swap_used=$(swap_used_mb)MB"

if [ -n "$FAILED" ]; then
    log "⚠️⚠️ 有未完成的塊:$FAILED"
    log "⚠️⚠️ 這些塊沒有寫進 state → 下次 run 會從頭重跑, 不要把這輪當成完整 coverage"
else
    log "所有塊都完成 (state 已記錄)"
fi
[ -n "$TRUNCATED" ] && log "以下塊 coverage=TRUNCATED (掃到 max_pages=$MAXP 還沒到底, 是預算上限不是缺口):$TRUNCATED"

launchctl remove "$JOB" 2>/dev/null
log "已卸載 launchd job"

# 有未完成塊 → exit 3, 讓呼叫端分辨「跑完了但有缺口」跟「完整跑完」
[ -n "$FAILED" ] && exit 3
exit 0
