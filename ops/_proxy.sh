#!/bin/bash
# ops/_proxy.sh — 外送 proxy 的單一解析點 (給 ops/ 的 shell 腳本用)
#
# 用法: 在 ops/*.sh 的最上面
#   . "$(dirname -- "${BASH_SOURCE[0]}")/_proxy.sh"
#
# 2026-12-27: 在這之前, 每個 ops 腳本各自把預設寫死成 http://127.0.0.1:12000。
#   那個埠是 2026-11 那台機器的本機 proxy; 之後 VPN client 換過埠 (12001 → 12002)
#   又多了 failover, 16 個檔案裡的預設就一起爛掉 —— 沒帶 env 直接跑任何一個
#   supervisor, 每個請求都打在死埠上。預設值去猜某一台機器的埠, 本來就會這樣爛。
#
# 現在跟 plugin 讀同一個來源:
#   1. 環境變數 JOBS_SCRAPER_PROXY — 呼叫端明確指定 (優先)
#   2. <plugin 根>/.env 的 JOBS_SCRAPER_PROXY — operator 設定 proxy 的地方
#   3. 都沒設 → 不設定, 讓 resolve_proxies() 退回標準 env 或直連
#
# 這支只設定環境變數, 不做任何網路動作。

if [ -z "${JOBS_SCRAPER_PROXY:-}" ]; then
    _jobs_scraper_plugin_root="${JOBS_SCRAPER_DIR:-${HOME}/.minimax/plugins/jobs-scraper}"
    _jobs_scraper_env_file="${_jobs_scraper_plugin_root}/.env"
    if [ -f "$_jobs_scraper_env_file" ]; then
        _jobs_scraper_proxy="$(sed -n 's/^JOBS_SCRAPER_PROXY=//p' "$_jobs_scraper_env_file" | tail -1 | tr -d '\r')"
        _jobs_scraper_proxy="${_jobs_scraper_proxy#\"}"
        _jobs_scraper_proxy="${_jobs_scraper_proxy%\"}"
        _jobs_scraper_proxy="${_jobs_scraper_proxy#\'}"
        _jobs_scraper_proxy="${_jobs_scraper_proxy%\'}"
        if [ -n "$_jobs_scraper_proxy" ]; then
            export JOBS_SCRAPER_PROXY="$_jobs_scraper_proxy"
        fi
    fi
    unset _jobs_scraper_plugin_root _jobs_scraper_env_file _jobs_scraper_proxy
fi

if [ -n "${JOBS_SCRAPER_PROXY:-}" ]; then
    export HTTPS_PROXY="${HTTPS_PROXY:-$JOBS_SCRAPER_PROXY}"
    export HTTP_PROXY="${HTTP_PROXY:-$JOBS_SCRAPER_PROXY}"
fi
