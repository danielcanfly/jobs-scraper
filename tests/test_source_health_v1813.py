"""Source health check: a challenge is not a block.

2026-12-16. The canary that gated the crawl phases was wrong about 104 in
two independent ways, and each of them skipped a whole phase of a round:

1. It hand-wrote the request headers. 104 answers a request that lacks the
   ``sec-fetch-*`` / ``x-requested-with`` / ``Origin`` group with 403 while
   its homepage answers 200, so the canary saw a block that did not exist.
   The check now goes through the adapters, so it cannot drift from them.

2. It fired one request. 104's Cloudflare answers the first request of a
   session with 403 and expects the client to take the challenge cookie.
   Measured on one egress with the adapter's own headers: the same session
   answered [403, 200 x 14] over 15 requests at 0.8s apart, and a fresh
   session every request answered 200/403 alternating. The engine crawls 104
   with a persistent session, so it was never blocked; the canary was.

These tests pin the behaviour that fixes both: a 403 that carries a
challenge body is retried on the same session and only becomes BLOCKED when
every attempt was refused without a challenge.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobs_scraper import health  # noqa: E402
from jobs_scraper.health import (  # noqa: E402
    VERDICT_BLOCKED,
    VERDICT_DEGRADED,
    VERDICT_DOWN,
    VERDICT_OK,
    Health,
    is_challenge,
)

CHALLENGE_BODY = (
    '<!doctype html><html lang="zh-TW"><head><title>104人力銀行</title></head>'
    "<body><h1>為了保護您的帳號安全，這次的瀏覽先暫停囉</h1>"
    "<p>這個頁面看起來正透過自動化工具開啟。</p>"
    '<img src="https://static.104.com.tw/104main/jb/js/search/bot_icon.png">'
    "</body></html>"
)
BLOCK_BODY = "<html><head><title>Forbidden</title></head><body>nope</body></html>"


class FakeResponse:
    def __init__(self, status_code: int, text: str = "", json_value=None):
        self.status_code = status_code
        self.text = text
        self._json = json_value

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


class FakeSession:
    """A session that replays a scripted list of responses.

    It records every call so a test can assert that the retries happened on
    one session — a fresh session per attempt would meet the challenge again
    every time and could never resolve it.
    """

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def _next(self, url):
        self.calls.append(url)
        if len(self._responses) == 1:
            return self._responses[0]
        return self._responses.pop(0)

    def get(self, url, **kwargs):
        return self._next(url)

    def post(self, url, **kwargs):
        return self._next(url)


# ── the challenge / block distinction ────────────────────────────────


def test_104_block_page_is_a_challenge_not_a_block():
    # The real body 104 served on 2026-12-16: 104's own template, rendered
    # by Cloudflare's managed challenge.
    assert is_challenge(403, CHALLENGE_BODY) is True
    assert is_challenge(403, BLOCK_BODY) is False


def test_a_challenge_on_the_first_attempt_still_ends_ok():
    """The regression that cost two ranges: one 403, then the cookie works."""
    session = FakeSession(
        [
            FakeResponse(403, CHALLENGE_BODY),
            FakeResponse(200, "", {"data": [{"id": 1}] * 22}),
        ]
    )
    result = health.check("104", session=session, delay=0, sleep=lambda _s: None)
    assert result.verdict == VERDICT_OK
    assert result.attempts == 2
    assert "jobs=22" in result.detail


def test_a_fresh_session_per_attempt_would_never_resolve_the_challenge():
    """Why the session is created once and kept: the cookie belongs to it."""
    session = FakeSession(
        [
            FakeResponse(403, CHALLENGE_BODY),
            FakeResponse(200, "", {"data": [{"id": 1}] * 22}),
        ]
    )
    health.check("104", session=session, delay=0, sleep=lambda _s: None)
    # Both attempts went through the same session object.
    assert len(session.calls) == 2


def test_consecutive_refusals_without_a_challenge_are_a_block():
    session = FakeSession([FakeResponse(403, BLOCK_BODY)])
    result = health.check("104", session=session, delay=0, sleep=lambda _s: None)
    assert result.verdict == VERDICT_BLOCKED
    assert result.attempts == health.DEFAULT_ATTEMPTS


def test_a_challenge_that_never_resolves_still_stops_the_phase_and_says_why():
    """Every attempt was a challenge: the source is challenging, not refusing."""
    session = FakeSession([FakeResponse(403, CHALLENGE_BODY)])
    result = health.check("104", session=session, delay=0, sleep=lambda _s: None)
    # The caller may not crawl it, but the log must not call it a refusal.
    assert result.verdict == VERDICT_BLOCKED
    assert "challenge" in result.detail


def test_throttling_is_degraded_not_blocked():
    session = FakeSession([FakeResponse(429)])
    result = health.check("104", session=session, delay=0, sleep=lambda _s: None)
    assert result.verdict == VERDICT_DEGRADED
    assert result.runnable is True


def test_an_unreachable_source_is_down_not_blocked():
    class Boom:
        def get(self, url, **kwargs):
            raise OSError("connection reset")

    result = health.check("104", session=Boom(), delay=0, sleep=lambda _s: None)
    assert result.verdict == VERDICT_DOWN
    assert result.exit_code() == health.EXIT_DOWN


# ── the request shape ───────────────────────────────────────────────


def test_the_104_probe_uses_the_adapter_headers(monkeypatch):
    """A hand-written header set is what made the old canary lie."""
    from jobs_scraper.sources import onezerofour as oz

    seen = {}

    def fake_get(url, **kwargs):
        seen["headers"] = kwargs.get("headers")
        seen["url"] = url
        return FakeResponse(200, "", {"data": [{"id": 1}] * 22})

    monkeypatch.setattr(oz, "build_list_url", lambda *a, **k: "https://example.invalid/jobs")
    session = FakeSession([FakeResponse(200, "", {"data": []})])
    session.get = fake_get

    result = health.check("104", session=session, delay=0, sleep=lambda _s: None)
    assert result.verdict == VERDICT_OK
    headers = seen["headers"]
    assert headers == oz.headers()
    # The header group 104 refuses a request without.
    for required in (
        "sec-fetch-dest",
        "sec-fetch-mode",
        "sec-fetch-site",
        "x-requested-with",
        "origin",
    ):
        assert required in {k.lower() for k in headers}, required


def test_the_104_probe_url_comes_from_the_adapter(monkeypatch):
    from jobs_scraper.sources import onezerofour as oz

    captured = {}

    def fake_get(url, **kwargs):
        captured["url"] = url
        return FakeResponse(200, "", {"data": []})

    session = FakeSession([])
    session.get = fake_get
    health.check("104", session=session, delay=0, sleep=lambda _s: None)
    assert captured["url"].startswith(oz.LIST_API)


# ── the verdict contract ────────────────────────────────────────────


def test_exit_codes_map_to_the_gate():
    assert Health("104", VERDICT_OK, "", 1).exit_code() == 0
    assert Health("104", VERDICT_DEGRADED, "", 1).exit_code() == 0
    assert Health("104", VERDICT_BLOCKED, "", 1).exit_code() == 9
    assert Health("104", VERDICT_DOWN, "", 1).exit_code() == 4


def test_an_unknown_source_is_down():
    result = health.check("no-such-source")
    assert result.verdict == VERDICT_DOWN


def test_every_active_source_has_a_probe():
    for name in ("104", "onezerofour", "cake", "linkedin", "jobstreet"):
        assert name in health.PROBES


# ── the gate script ─────────────────────────────────────────────────


def test_the_gate_script_calls_the_module():
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script = os.path.join(repo, "ops", "canary.sh")
    assert os.path.exists(script), "the gate must live in the repository"
    with open(script, encoding="utf-8") as fh:
        body = fh.read()
    assert "jobs_scraper.health" in body
    assert "-m jobs_scraper.health" in body
