"""外送 proxy 的單一解析點 — 給 ops/ 的 Python probe 用 (規則同 ops/_proxy.sh).

2026-12-27: 之前 8 個 probe 直接寫死
    os.environ["JOBS_SCRAPER_PROXY"] = "http://127.0.0.1:12000"
它同時犯了兩個錯:
  1. 預設值猜的是一台機器的埠, VPN client 換埠後就爛 (跟 ops/*.sh 同一個病)。
  2. 無條件覆寫 os.environ —— 連 operator 已經設好的 JOBS_SCRAPER_PROXY 也被蓋掉。

解析順序 (跟 ops/_proxy.sh 一致):
  1. 環境變數 JOBS_SCRAPER_PROXY — 呼叫端明確指定
  2. <plugin 根>/.env 的 JOBS_SCRAPER_PROXY
  3. 都沒有 → 不設定, 讓 resolve_proxies() 退回標準 env 或直連
"""

from __future__ import annotations

import os
from pathlib import Path

ENV_KEY = "JOBS_SCRAPER_PROXY"
DEFAULT_PLUGIN = Path.home() / ".minimax" / "plugins" / "jobs-scraper"


def plugin_dir(plugin: str | Path | None = None) -> Path:
    if plugin is not None:
        return Path(plugin)
    return Path(os.environ.get("JOBS_SCRAPER_DIR") or DEFAULT_PLUGIN)


def resolve_proxy(plugin: str | Path | None = None) -> str | None:
    """從環境變數或 plugin 的 .env 解析 JOBS_SCRAPER_PROXY; 都沒有回 None。"""
    current = os.environ.get(ENV_KEY, "").strip()
    if current:
        return current

    env_file = plugin_dir(plugin) / ".env"
    try:
        text = env_file.read_text(encoding="utf-8")
    except OSError:
        return None

    value = None
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith(ENV_KEY + "="):
            continue
        value = line.split("=", 1)[1].strip().strip('"').strip("'")
    return value or None


def apply_proxy_env(plugin: str | Path | None = None) -> str | None:
    """把解析到的 proxy 寫進 os.environ (沒解析到就什麼都不動)。"""
    value = resolve_proxy(plugin)
    if value:
        os.environ[ENV_KEY] = value
    return value
