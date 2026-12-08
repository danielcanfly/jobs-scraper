"""The LinkedIn list fetch waits longer than three attempts (v1.8.11).

The Guest API sits behind a shared egress IP, so a list page can stay
rate-limited for minutes. The 30/60/90s ladder gives a page three minutes and
four attempts; when that runs out the fetch raises, the engine prints
`FAIL:` for the page, and the chunk's coverage is incomplete — and a chunk
whose coverage is incomplete is not marked done, so the whole city is re-run
in the next round. Measured 2026-12-08 on the 30d China round: one page per
chunk exhausted the ladder, and five of the six Shanghai/Shenzhen chunks were
left marked unfinished.

So the list ladder is longer: 30/60/90/120/150 — six attempts, seven and a
half minutes of patience for a single page — and it can be overridden per run
with `JOBS_SCRAPER_LINKEDIN_LIST_BACKOFF`. The other sources keep the
30/60/90 ladder: this is a property of the Guest API's shared IP, not of
every source.

The JD fetch keeps its own ladder. A JD failure is fail-closed and loses one
row; it is not a coverage gap, so it does not need the patience.

No test touches the network: the list pages are faked.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from jobs_scraper.sources import linkedin as LI  # noqa: E402


class _FakeResponse:
    def __init__(self, status_code=200, text=""):
        self.status_code = status_code
        self.text = text


class _FakeSession:
    """Replays a scripted list of responses / exceptions."""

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


def _fetch(responses):
    """Run one list fetch and return (html, sleeps, call count)."""
    session = _FakeSession(responses)
    slept: list[float] = []
    try:
        html = LI.fetch_list_page("r2592000", 0, "Shanghai", "107388191", session=session, sleep=slept.append)
    except RuntimeError as exc:
        return str(exc), slept, len(session.calls)
    return html, slept, len(session.calls)


def test_the_list_ladder_is_longer_than_the_shared_one() -> None:
    assert LI.LIST_BACKOFF == [30, 60, 90, 120, 150]
    assert len(LI.LIST_BACKOFF) > len(LI.BACKOFF), "the list ladder must outlast the shared one"


def test_a_list_page_gets_six_attempts() -> None:
    _msg, slept, calls = _fetch([_FakeResponse(429)] * 6)
    assert calls == 6
    assert slept == [30, 60, 90, 120, 150]


def test_a_page_that_recovers_on_the_sixth_attempt_is_not_a_failure() -> None:
    html, slept, calls = _fetch([_FakeResponse(429)] * 5 + [_FakeResponse(200, "<html>jobs</html>")])
    assert html == "<html>jobs</html>"
    assert calls == 6
    assert slept == [30, 60, 90, 120, 150]


def test_the_failure_names_the_attempt_count() -> None:
    msg, _slept, _calls = _fetch([_FakeResponse(429)] * 6)
    assert "after 6 attempts" in msg
    assert "http 429" in msg


def test_a_non_429_4xx_still_raises_immediately() -> None:
    """The pagination ceiling is an end, not something to wait out."""
    session = _FakeSession([_FakeResponse(400)])
    slept: list[float] = []
    try:
        LI.fetch_list_page("r2592000", 0, "Shanghai", "107388191", session=session, sleep=slept.append)
    except LI.FatalListPageError:
        pass
    else:
        raise AssertionError("expected FatalListPageError")
    assert slept == []


def test_the_ladder_can_be_overridden_per_run(monkeypatch) -> None:
    monkeypatch.setenv(LI.LIST_BACKOFF_ENV, "10,20")
    assert LI.list_backoff() == [10, 20]
    _html, slept, calls = _fetch([_FakeResponse(429)] * 3)
    assert calls == 3
    assert slept == [10, 20]


def test_a_malformed_override_falls_back_to_the_default(monkeypatch) -> None:
    for broken in ("", "   ", "abc", "30,,x", "0", "-5", "30,0"):
        monkeypatch.setenv(LI.LIST_BACKOFF_ENV, broken)
        assert LI.list_backoff() == LI.LIST_BACKOFF, broken


def test_the_jd_ladder_is_unchanged() -> None:
    """A JD failure loses one row; it is not a coverage gap."""
    assert LI.BACKOFF == [30, 60, 90]


if __name__ == "__main__":
    tests = [(n, fn) for n, fn in globals().items() if n.startswith("test_") and callable(fn)]
    for name, fn in tests:
        fn()
        print(f"ok  {name}")
    print(f"{len(tests)} tests passed")
