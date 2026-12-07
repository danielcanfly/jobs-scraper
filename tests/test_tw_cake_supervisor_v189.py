"""v1.8.9: Cake 進到台灣的標準抓取流程。

背景
----
2026-12-07 Daniel 問「之後不會再漏掉 Cake 全部了?」—— v1.8.8 修掉了「Cake 回來的
結果被 parser 丟掉」(45.6% 的 external postings), 但 repo 的標準流程裡 **完全沒有
Cake**:

  - ``ops/run_tw_chunked.sh`` 只跑 ``--source onezerofour`` (104)
  - ``ops/run_chain.sh`` 的 tw-7d / tw-14d / tw-30d 都只是呼叫上面那一支
  - ``ops/`` 裡沒有任何一支腳本會跑 Cake

所以那時 TW-Raw 的 Cake 列是 0, 不是因為 Cake 壞了, 而是因為沒有 supervisor 跑它。
這次把 Cake 接進來。

為什麼是 keyword 軸
-------------------
Cake 的 ``crawl_list`` 沒有 ``start_page`` 參數 → 引擎沒辦法只爬第 N..M 頁
(SG/TW 的「區間式切塊」靠 ``--start-page``, Cake 用不了) → 只能走 keyword 軸:
``CAKE_KEYWORDS`` env 覆寫成單一 keyword, 每個 process 只爬一個 keyword 的前 N 頁。

這支測試把接進去的形狀釘死: keyword 軸、頁數預算跟關鍵字清單都從引擎讀
(single source of truth)、目標是 TW-Raw、state key 是 keyword、鏈的三個 TW range
都會叫它、每輪前清得到它的 state。
"""

from __future__ import annotations

import re
from pathlib import Path

import sg_product_jobs as M

REPO_ROOT = Path(__file__).resolve().parent.parent
OPS = REPO_ROOT / "ops"


def _read(name: str) -> str:
    return (OPS / name).read_text(encoding="utf-8")


# ── supervisor 本身 ──────────────────────────────────────────────────────────
def test_the_cake_supervisor_exists():
    assert (OPS / "run_tw_cake.sh").is_file()


def test_the_cake_supervisor_crawls_the_keyword_axis():
    """Cake 沒有 start_page → 每塊一個 keyword (CAKE_KEYWORDS env 覆寫)。"""
    src = _read("run_tw_cake.sh")
    assert 'CAKE_KEYWORDS="$kw"' in src
    assert "--source cake" in src
    # 沒有 --start-page: Cake 的引擎層根本不支援, 寫上去也沒用
    # (只看指令行, 註解裡可以說明為什麼不用它)
    commands = [ln for ln in src.splitlines() if not ln.lstrip().startswith("#")]
    assert not any("--start-page" in ln for ln in commands)


def test_the_cake_supervisor_reads_its_keywords_and_budget_from_the_engine():
    """關鍵字清單跟頁數預算都是引擎的 single source of truth, 不在腳本裡硬寫。"""
    src = _read("run_tw_cake.sh")
    assert "M.CAKE_KEYWORDS" in src
    assert "M.CAKE_MAX_PAGES" in src


def test_the_cake_supervisor_writes_to_tw_raw():
    """Cake 是 Taiwan-intake → 跟 104 同一張分頁。"""
    src = _read("run_tw_cake.sh")
    assert "M.CAKE_TW_RAW_GID" in src
    assert M.CAKE_TW_RAW_GID == M.ONEZEROFOUR_TW_RAW_GID


def test_the_cake_supervisor_keys_its_state_by_keyword():
    """state key 是 keyword → 計畫固定 → 每輪前一定要清。"""
    src = _read("run_tw_cake.sh")
    assert '"cake:$kw"' in src


def test_the_cake_supervisor_fetches_the_jd():
    """沒有 JD 的職缺會被 Sheet writer 跳過 → 一定要 --with-jd。"""
    src = _read("run_tw_cake.sh")
    assert "--with-jd" in src


def test_the_cake_supervisor_treats_a_truncated_crawl_as_the_budget_not_a_gap():
    """掃到 max_pages 還沒到底 = 預算上限, 不是缺口 → 要記下來但不當成沒做完。"""
    src = _read("run_tw_cake.sh")
    assert "TRUNCATED" in src
    assert "max_pages" in src


# ── 鏈 ───────────────────────────────────────────────────────────────────────
def test_the_chain_runs_cake_after_104_for_every_tw_range():
    src = _read("run_chain.sh")
    for rng in ("7d", "14d", "30d"):
        assert re.search(rf'run_phase "tw-{rng}" .*run_tw_chunked\.sh.*\b{rng}\b', src), rng
        assert re.search(rf'run_phase "tw-{rng}-cake" .*run_tw_cake\.sh.*\b{rng}\b', src), rng


def test_the_chain_runs_cake_after_104_and_not_before():
    """兩個都寫 TW-Raw → 順序要固定 (104 先, Cake 後)。"""
    src = _read("run_chain.sh")
    for rng in ("7d", "14d", "30d"):
        assert src.index(f'run_phase "tw-{rng}"') < src.index(f'run_phase "tw-{rng}-cake"')


# ── 每輪清 state ─────────────────────────────────────────────────────────────
def test_reset_state_clears_the_cake_state():
    """Cake 的 state key 是 keyword, 一樣是「跑過就命中」→ 不清會整輪跳過。"""
    src = _read("reset_state.sh")
    assert "tw${TAG}cake_chunk_state.txt" in src


# ── 凍結基準 ─────────────────────────────────────────────────────────────────
def test_the_cake_supervisor_is_a_frozen_supervisor():
    """supervisor 的行為是契約的一部分 → 要能被 runtime 收到。"""
    src = (REPO_ROOT / "tests" / "test_plugin_sync_manifest_v183.py").read_text(encoding="utf-8")
    assert '"ops/run_tw_cake.sh"' in src


def test_the_ops_directory_travels_to_the_runtime():
    """ops/ 整個目錄在 sync 清單裡 → 新 supervisor 會跟著走。"""
    src = (REPO_ROOT / "scripts" / "sync-from-repo.sh").read_text(encoding="utf-8")
    sync_dirs = re.search(r"SYNC_DIRS=\(\n(.*?)^\)", src, re.S | re.M)
    assert sync_dirs is not None
    assert "ops" in sync_dirs.group(1).split()


# ── 引擎層 ───────────────────────────────────────────────────────────────────
def test_cake_and_104_share_the_tw_raw_tab():
    """兩個 TW 來源寫同一張分頁 → 同一個 gid。"""
    assert M.CAKE_TW_RAW_GID == M.ONEZEROFOUR_TW_RAW_GID


def test_cake_has_a_page_budget_for_every_range_the_chain_uses():
    for rng in ("7d", "14d", "30d"):
        assert M.CAKE_MAX_PAGES[rng] > 0
