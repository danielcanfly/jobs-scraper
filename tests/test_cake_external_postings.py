"""Cake 的 external postings 不能被整批丟掉（2026-12-07）。

背景
----
Cake 的 search API 回兩種列:

  - **native**   (``job_source="cake"``): 有公司頁面 → ``path`` + ``page.path``
  - **external** (``job_source="external"``): 從別的招募站聚合來的 → 有
    ``id`` (uuid)、``job_page_path`` (``/job-listings/{slug}-{uuid}``)、
    ``external_company.name``，但 **沒有** ``path`` 也沒有 ``page``

舊的 parser 只保留同時有 ``path`` 跟 ``page.path`` 的列 → external 全部被
``continue`` 丟掉。而 search payload 明確要求 ``job_source: ["cake","external"]``,
所以 Cake 明明回來了, 我們卻不要。

實測（2026-12-07，9 個 keyword × 3 頁 = 270 raw 列）::

    native  (cake)    147 (54.4%)   ← 全部保留
    external          123 (45.6%)   ← 全部被丟掉

症狀非常安靜: 「director of product」整頁 10 列全是 external → 該塊 0 筆;
「產品總監」也是同樣原因 0 筆。coverage 看起來是 COMPLETE (邊界有被證明),
但池子裡近一半的職缺從來沒有進過 Sheet。

修法: 兩種列都留下。external 的三個差別是固定的 —— 身分是 uuid、URL 是
``https://www.cake.me{job_page_path}``、公司名在 ``external_company.name``。

這支測試把三件事釘死: external 列會被保留、它的身分與 URL 形狀、以及它寫進
Sheet 之後還能被解析回同一組 dedup key。
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import sg_product_jobs as M  # noqa: E402
from jobs_scraper.sources import cake as C  # noqa: E402

EXTERNAL_UUID = "483b431c-a568-46c2-a9fb-56c20b41af8a"
EXTERNAL_PATH = f"/job-listings/product-director-data-infrastructure-jpmorgan-chase-co-{EXTERNAL_UUID}"
EXTERNAL_URL = f"https://www.cake.me{EXTERNAL_PATH}"

NATIVE_UUID = "2e7d39a3-bee5-4d17-8473-bf42206b38f0"
NATIVE_PATH = f"{NATIVE_UUID}-hbm-product-management-director-2f3e3a901b5a5ac82b94f1febd1f2b"


def _external_row() -> dict:
    return {
        "id": EXTERNAL_UUID,
        "job_page_path": EXTERNAL_PATH,
        "job_source": "external",
        "external_company": {
            "id": "18b2e6b6-7836-4e06-8ad9-a9e5c171ce42",
            "name": "JPMorgan Chase & Co.",
        },
        "title": "Product Director - Data Infrastructure",
        "locations": ["Jersey City, Hudson, New Jersey, United States"],
        "job_type": "full_time",
        "seniority_level": "executive",
        "content_updated_at": "2026-12-03T23:15:14Z",
        "description": "Ignite your passion for product innovation. " * 20,
    }


def _native_row() -> dict:
    return {
        "path": NATIVE_PATH,
        "page": {"path": "micron-technology", "name": "Micron Technology"},
        "job_source": "cake",
        "title": "HBM Product Management Director",
        "locations": ["新加坡"],
        "content_updated_at": "2026-12-06T09:00:00Z",
        "description": "Own the HBM product roadmap. " * 20,
    }


def _parse(payload: dict) -> list[dict]:
    return C.parse_search_page(payload, "product director", extract_work_mode=M.extract_work_mode)


def test_both_posting_shapes_survive_the_parser():
    """native 跟 external 都要留下 —— 這是整個修正的重點。"""
    jobs = _parse({"data": [_native_row(), _external_row()]})
    assert len(jobs) == 2


def test_the_external_posting_keeps_its_own_identity():
    """external 的身分是 uuid, 不是 companies/{page}/jobs/{path} 的 path。"""
    ext = _parse({"data": [_external_row()]})[0]
    assert ext["job_id"] == EXTERNAL_UUID
    assert ext["source"] == "cake"


def test_the_external_posting_keeps_its_cake_detail_url():
    """URL 是 cake 自己的 /job-listings/... 路徑, E 欄要指向它。"""
    ext = _parse({"data": [_external_row()]})[0]
    assert ext["url"] == EXTERNAL_URL
    assert ext["detail_url"] == EXTERNAL_URL


def test_the_external_posting_takes_its_company_from_external_company():
    ext = _parse({"data": [_external_row()]})[0]
    assert ext["company"] == "JPMorgan Chase & Co."


def test_the_external_posting_takes_its_location_from_the_list():
    ext = _parse({"data": [_external_row()]})[0]
    assert ext["location"] == "Jersey City, Hudson, New Jersey, United States"


def test_the_native_posting_is_untouched():
    """native 的形狀不變 —— 這次只加東西, 不改既有行為。"""
    nat = _parse({"data": [_native_row()]})[0]
    assert nat["job_id"] == NATIVE_PATH
    assert nat["url"] == f"https://www.cake.me/companies/micron-technology/jobs/{NATIVE_PATH}"
    assert nat["company"] == "Micron Technology"
    assert nat["location"] == "新加坡"
    assert nat["detail_url"] == ""


def test_a_row_with_neither_shape_is_still_dropped():
    """沒有 uuid 也沒有 job_page_path 的列照樣丟掉, 不能造出沒有身分的職缺。"""
    assert _parse({"data": [{"title": "no identity at all"}]}) == []


def test_the_external_url_round_trips_to_the_same_dedup_key():
    """寫進 Sheet 之後還要解析回同一組 (source, job_id), 否則 pre-dedup 失效。"""
    ext = _parse({"data": [_external_row()]})[0]
    row = [
        "New",
        "",
        "2026-12-07",
        "Cake / Minimax",
        ext["url"],
        ext["company"],
        ext["title"],
        "jd",
        ext["location"],
        "",
        "",
    ]
    assert M.parse_sheet_row_to_key(row) == ("cake", EXTERNAL_UUID)


def test_the_external_url_goes_into_the_sheet_hyperlink_unchanged():
    """E 欄的 HYPERLINK 必須指向那個 job-listings URL。"""
    ext = _parse({"data": [_external_row()]})[0]
    formula = M.build_e_formula("cake", ext["job_id"], ext["url"])
    assert EXTERNAL_URL in formula


def test_a_uuid_is_inferred_as_cake_when_the_record_has_no_source_field():
    """舊的 seen 記錄可能沒有 source 欄位 → 靠 job_id 形狀推回來。"""
    assert M._infer_source_from_job_id(EXTERNAL_UUID) == "cake"


def test_the_external_id_is_read_from_either_the_id_or_the_path():
    """兩種來源給的是同一個 uuid, 任何一個壞掉另一個還能撐住。"""
    row = _external_row()
    row.pop("id")
    assert C.external_job_id(row) == EXTERNAL_UUID
    row2 = _external_row()
    row2.pop("job_page_path")
    assert C.external_job_id(row2) == EXTERNAL_UUID


def test_the_external_id_is_lowercased_so_it_dedups_case_insensitively():
    row = _external_row()
    row["id"] = EXTERNAL_UUID.upper()
    assert C.external_job_id(row) == EXTERNAL_UUID
