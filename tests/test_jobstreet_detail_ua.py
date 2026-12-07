"""JobStreet 的 detail 請求不能帶自己手寫的 User-Agent（2026-12-07）。

背景
----
``DETAIL_HEADERS`` 原本硬寫了 ``"User-Agent": "Mozilla/5.0"`` —— 只有 UA token、
沒有瀏覽器版本。它會蓋掉 ``curl_cffi`` ``impersonate="chrome"`` 帶的那組完整
Chrome UA，而一個不完整的 UA 正是 Cloudflare 判成 bot 的典型特徵。

症狀非常安靜: ``sg.jobstreet.com`` 的 **list** 照常回 200（所以爬蟲看起來在跑），
只有 **detail** 被 Cloudflare 的 managed challenge 擋下 → HTTP 403
「Just a moment...」。detail 一失敗，那筆職缺就沒有 JD → Sheet writer 直接跳過
→ 整輪 JobStreet 寫入 0 列。

實測（2026-12-07，本機 proxy）::

    POST + 手寫 "Mozilla/5.0"            → HTTP 403 (Cloudflare challenge)
    POST + 完整 Chrome UA                 → HTTP 200 (拿到完整 JD)
    POST + 完全不帶 User-Agent            → HTTP 200 (impersonation profile 帶)

所以修法是: 不要自己帶 User-Agent，讓 impersonation profile 說話。

這支測試把「不帶手寫 UA」釘死, 免得有人日後又把它加回來。
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from jobs_scraper.sources import jobstreet as JS  # noqa: E402


def test_the_detail_headers_carry_no_hand_written_user_agent():
    """手寫的 UA 會蓋掉 curl_cffi 的 impersonation UA → Cloudflare 403。"""
    assert "User-Agent" not in JS.DETAIL_HEADERS


def test_the_detail_headers_still_ask_for_json():
    assert JS.DETAIL_HEADERS["Accept"] == "application/json"
    assert JS.DETAIL_HEADERS["Content-Type"] == "application/json"


def test_no_user_agent_is_added_at_the_call_site_either():
    """fetch_jd 傳的 headers 就是 DETAIL_HEADERS 本身, 沒有多加 UA。"""
    import inspect

    src = inspect.getsource(JS.fetch_jd)
    assert "User-Agent" not in src
