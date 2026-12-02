"""JobStreet list 走 GraphQL `jobSearchV7` (2026-12-01 上游改版)。

背景
----
舊的 REST list API (`https://sg.jobstreet.com/api/jobsearch/v5/search`) 在
2026-12-01 全站 403。診斷: 連真實瀏覽器 (不是 curl_cffi 的 impersonate) 也 403,
連官網頁面自己都不再呼叫它 → 上游改版, 不是本機被 ban。官網現在改走 GraphQL
(`POST`/`GET https://sg.jobstreet.com/graphql`, operation `jobSearchV7`)。

這支測試把新的 list 路徑釘死:

* GraphQL GET 的 URL 形狀 (query + variables + `keywords`/`page` echo 參數)
* variables 裡的篩選條件 (`listedAt` 必須是 "7d" 不是 "7"; `workTypeId` 陣列)
* list 回應解析 (GraphQL 形狀), 以及舊 REST 形狀仍然要能解析 (向後相容)
* GraphQL 層的錯誤 (HTTP 200 但 body 帶 `errors`) 必須算失敗 → 走 retry ladder
* keyword 抓不到時要能跟「池子到底」分開 → 引擎不能 exit 0 (假成功)

沒有任何測試碰網路: 所有 HTTP 都是假的。
"""

from __future__ import annotations

import json
import sys
import urllib.parse
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import sg_product_jobs as M  # noqa: E402
from jobs_scraper.sources import jobstreet as JS  # noqa: E402

# ── 假的 GraphQL 回應 ────────────────────────────────────────────────────────


class _FakeResponse:
    def __init__(self, status_code=200, payload=None, json_error=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self._json_error = json_error

    def json(self):
        if self._json_error is not None:
            raise self._json_error
        return self._payload


class _FakeSession:
    """回放腳本化的回應 (或例外), 並記錄每次請求的 URL。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[str] = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        if not self.responses:
            raise AssertionError(f"unexpected extra request: {url}")
        resp = self.responses.pop(0)
        if isinstance(resp, Exception):
            raise resp
        return resp


def _graphql_job(
    job_id="96228645",
    title="Product Manager",
    company="PATSNAP PTE. LTD.",
    location="Central Region",
    work_mode="On-site",
    abstract="Builds AI products.",
    listed_at="2026-12-01T02:33:59.000Z",
):
    return {
        "id": job_id,
        "title": title,
        "abstract": abstract,
        "advertiser": {"id": "1", "name": company},
        "organisation": None,
        "location": {
            "id": "2",
            "countryCode": "SG",
            "displayName": {"text": location},
            "seoHierarchy": [{"contextualName": {"text": "Singapore"}}],
        },
        "cjs": {"workTypes": {"sourceId": "242"}},
        "listedAt": {"dateTimeUtc": listed_at},
        "url": None,
        "workArrangements": [{"id": "1", "label": {"lang": "en", "text": work_mode}}],
    }


def _graphql_page(*jobs, result_count=None):
    return {
        "data": {
            "jobSearchV7": {
                "results": {
                    "jobs": list(jobs),
                    "pagination": {
                        "page": 1,
                        "pageSize": 20,
                        "resultCount": len(jobs) if result_count is None else result_count,
                    },
                }
            }
        }
    }


# ── URL 形狀 ─────────────────────────────────────────────────────────────────


def test_the_list_url_points_at_the_graphql_endpoint():
    url = JS.build_graphql_url("product manager", 1, "7")
    assert url.startswith("https://sg.jobstreet.com/graphql?")
    assert "jobsearch/v5/search" not in url


def test_the_url_carries_the_query_and_the_variables():
    url = JS.build_graphql_url("product manager", 3, "7")
    params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert "jobSearchV7" in params["query"][0]
    variables = json.loads(params["variables"][0])
    assert variables["params"]["searchIntent"]["text"] == "product manager"
    assert variables["params"]["responseConfig"]["page"] == 3
    assert variables["params"]["responseConfig"]["pageSize"] == JS.PAGE_SIZE


def test_the_url_echoes_the_keyword_and_the_page():
    """echo 參數: GraphQL 會忽略, 但 log 讀得懂, 測試的 fake session 靠它辨識頁碼。"""
    url = JS.build_graphql_url("product lead", 7, "7")
    params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert params["keywords"] == ["product lead"]
    assert params["page"] == ["7"]


@pytest.mark.parametrize(
    "daterange,expected",
    [
        ("1", "1d"),
        ("3", "3d"),
        ("7", "7d"),
        ("14", "14d"),
        ("21", "21d"),
        ("30", "30d"),
        ("1h", "1d"),
        ("7d", "7d"),
    ],
)
def test_the_listed_at_filter_needs_the_day_suffix(daterange, expected):
    """GraphQL 只接受 "7d"; "7" 會被 GraphQL 拒 (HTTP 400 scalar error)。"""
    assert JS._graphql_listed_at(daterange) == expected


def test_the_filter_carries_the_work_type():
    variables = JS.build_graphql_variables("product manager", 1, "7")
    filt = variables["params"]["searchIntent"]["filter"]
    assert filt["listedAt"] == "7d"
    assert filt["workTypeId"] == [JS.WORKTYPE_FT]


def test_the_time_filters_are_still_the_day_counts():
    """TPR 的值不變 (既有契約): range → 天數, 單位由 GraphQL builder 補。"""
    assert JS.TPR["7d"] == "7"
    assert JS.TPR["1h"] == "1"
    assert JS.TPR["30d"] == "30"


def test_the_legacy_rest_url_contract_is_still_there():
    """舊的 REST builder 留著不動 — v1.3.0 的 freeze 釘住那個 URL 契約。"""
    url = M.build_jobstreet_list_url("product manager", 1, "7d")
    base, _, query = url.partition("?")
    assert base == "https://sg.jobstreet.com/api/jobsearch/v5/search"
    assert urllib.parse.parse_qs(query)["keywords"] == ["product manager"]


# ── list 回應解析 ────────────────────────────────────────────────────────────


def test_the_graphql_page_is_parsed():
    jobs = JS.parse_list_page(_graphql_page(_graphql_job()), "product manager")

    assert len(jobs) == 1
    job = jobs[0]
    assert job["job_id"] == "96228645"
    assert job["title"] == "Product Manager"
    assert job["company"] == "PATSNAP PTE. LTD."
    assert job["location"] == "Central Region"
    assert job["work_mode"] == "Onsite"  # "On-site" → "Onsite" (統一格式)
    assert job["teaser"] == "Builds AI products."
    assert job["posted_at"] == "2026-12-01T02:33:59.000Z"
    assert job["keyword_used"] == "product manager"
    assert job["source"] == "jobstreet"


def test_the_legacy_rest_page_is_still_parsed():
    """舊形狀仍然要能解析 (向後相容: 老快取 / 測試 / 歷史回應)。"""
    legacy = {
        "data": [
            {
                "id": "96087101",
                "title": "Head of Product",
                "employer": {"name": "Acme"},
                "locations": [{"label": "Central Region, SG"}],
                "listingDate": "2026-11-30",
                "listingDateDisplay": "2d ago",
                "teaser": "legacy teaser",
                "workArrangements": {"data": [{"id": "1", "label": {"text": "On-site"}}]},
            }
        ],
        "totalCount": 1,
    }

    jobs = JS.parse_list_page(legacy, "head of product")

    assert jobs[0]["job_id"] == "96087101"
    assert jobs[0]["company"] == "Acme"
    assert jobs[0]["location"] == "Central Region, SG"
    assert jobs[0]["work_mode"] == "Onsite"
    assert jobs[0]["posted_at"] == "2026-11-30"
    assert jobs[0]["posted_ago"] == "2d ago"


def test_a_job_without_an_id_is_dropped():
    jobs = JS.parse_list_page(_graphql_page({"title": "no id"}), "product manager")
    assert jobs == []


def test_the_pool_size_is_read_from_either_shape():
    assert JS.extract_total_count(_graphql_page(_graphql_job(), result_count=434)) == 434
    assert JS.extract_total_count({"data": [], "totalCount": 7}) == 7
    assert JS.extract_total_count({}) == "?"


# ── retry ladder ─────────────────────────────────────────────────────────────


def test_a_graphql_error_body_is_retried_then_succeeds():
    """HTTP 200 但 body 帶 errors → 算失敗 (否則會被當成空頁 → 假成功)。"""
    session = _FakeSession(
        [
            _FakeResponse(200, {"errors": [{"message": "JobSearchV7ListedAtFilter scalar error"}]}),
            _FakeResponse(200, _graphql_page(_graphql_job())),
        ]
    )
    slept: list[float] = []

    data = JS.fetch_list_page("product manager", 1, "7", session=session, sleep_seconds=slept.append)

    assert "jobSearchV7" in data["data"]
    assert len(session.calls) == 2
    assert slept == [30]


def test_the_graphql_error_body_is_not_mistaken_for_an_empty_page():
    session = _FakeSession([_FakeResponse(200, {"errors": [{"message": "boom"}]})] * 4)
    slept: list[float] = []

    with pytest.raises(RuntimeError, match="after 4 attempts"):
        JS.fetch_list_page("product manager", 1, "7", session=session, sleep_seconds=slept.append)

    assert slept == [30, 60, 90]


# ── keyword 失敗 vs 池子到底 ─────────────────────────────────────────────────


def test_a_failed_keyword_is_reported_and_the_others_are_kept():
    session = _FakeSession(
        [
            _FakeResponse(200, _graphql_page(*[_graphql_job(str(i)) for i in range(20)])),
            _FakeResponse(500),
            _FakeResponse(500),
            _FakeResponse(500),
            _FakeResponse(500),
        ]
    )

    result = JS.crawl_list(
        "7",
        1,
        ["product manager", "product lead"],
        session=session,
        sleep=lambda label: None,
        sleep_seconds=lambda seconds: None,
    )

    assert len(result) == 20  # 第一個 keyword 的成果還在
    assert result.failed_keywords == ["product lead"]


def test_the_result_is_still_a_plain_list():
    session = _FakeSession([_FakeResponse(200, _graphql_page(_graphql_job()))])

    result = JS.crawl_list(
        "7", 1, ["product manager"], session=session, sleep=lambda label: None, sleep_seconds=lambda seconds: None
    )

    assert isinstance(result, list)
    assert [j["job_id"] for j in result] == ["96228645"]
    assert result.failed_keywords == []


# ── 引擎層 ───────────────────────────────────────────────────────────────────


def test_the_engine_crawls_through_the_graphql_endpoint(monkeypatch):
    session = _FakeSession([_FakeResponse(200, _graphql_page(_graphql_job()))])
    monkeypatch.setattr(M, "_cc_session", session)
    monkeypatch.setattr(M, "human_sleep", lambda label: None)
    monkeypatch.setattr(M.time, "sleep", lambda _s: None)

    jobs = M.crawl_jobstreet_list("7", 1, keywords=["product manager"])

    assert [j["job_id"] for j in jobs] == ["96228645"]
    assert session.calls[0].startswith("https://sg.jobstreet.com/graphql?")


def test_the_engine_raises_when_a_keyword_fails(monkeypatch):
    """抓不到 ≠ 沒資料 → 引擎要 raise, 不能 exit 0 (那會變成假成功)。"""
    session = _FakeSession([_FakeResponse(403)] * 4)
    monkeypatch.setattr(M, "_cc_session", session)
    monkeypatch.setattr(M.time, "sleep", lambda _s: None)

    with pytest.raises(JS.ListCrawlError) as excinfo:
        M.crawl_jobstreet_list("7", 1, keywords=["product manager"])

    assert excinfo.value.failed_keywords == ["product manager"]


def test_the_engine_error_carries_the_partial_results(monkeypatch):
    """一個 keyword 失敗時, 其他 keyword 抓到的東西不能丟掉。"""
    ok = _FakeResponse(200, _graphql_page(*[_graphql_job(str(i)) for i in range(20)]))
    session = _FakeSession([ok, _FakeResponse(500), _FakeResponse(500), _FakeResponse(500), _FakeResponse(500)])
    monkeypatch.setattr(M, "_cc_session", session)
    monkeypatch.setattr(M, "human_sleep", lambda label: None)
    monkeypatch.setattr(M.time, "sleep", lambda _s: None)

    with pytest.raises(JS.ListCrawlError) as excinfo:
        M.crawl_jobstreet_list("7", 1, keywords=["product manager", "product lead"])

    assert len(excinfo.value.jobs) == 20
    assert excinfo.value.failed_keywords == ["product lead"]
