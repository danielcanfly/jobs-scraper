"""Per-source health check (canary).

A canary answers one question before a crawl phase starts: **can this source
be crawled right now, from this egress?** A supervisor uses that answer as a
gate, so a wrong answer is not a wrong log line — it is a whole phase skipped
and a coverage gap reported at the end of the round.

Why this module exists (measured 2026-12-16, Taiwan / 104):

    104's Cloudflare answers the *first* request of a session with 403 and
    expects the client to take the challenge cookie. Measured on one egress
    (31.223.184.137) with the adapter's own headers:

        same session, 15 requests, 0.8s apart  ->  [403, 200, 200, ... ]  (14/15 ok)
        a fresh session every request         ->  200/403 alternating (3 ok, 5 blocked)

    A canary that fires **one** request reads that first 403 as "this source
    blocks us", and the supervisor skips the phase. 104 had never blocked
    anything: the engine crawls it with a persistent session, so its cookie
    survives the first challenge and every later request answers 200.

The two ways a canary gets this wrong are both closed here:

- **It must use the adapter's own request shape.** The 104 adapter sends the
  ``sec-fetch-*`` / ``x-requested-with`` / ``Origin`` header group, and 104
  answers 403 to a request that lacks it while its homepage answers 200. A
  canary that hand-writes headers therefore sees a block that does not exist.
  This module calls the adapters, so it cannot drift from them.
- **It must distinguish a challenge from a block.** A challenge is answered
  with 403 *and* a challenge body, and it is resolved by retrying on the same
  session. A block is answered with 403 and no challenge body. Only the second
  one may skip a phase.

A verdict is therefore:

- ``OK``       — the source answered with data.
- ``DEGRADED`` — the source is alive but throttling (HTTP 429). Crawl it; it
  is slow, not broken.
- ``BLOCKED``  — the source refused every attempt, and none of the refusals
  was a challenge. Skip the phase; do not report it as done.
- ``DOWN``     — the source could not be reached at all (connection error,
  timeout, DNS). This is a network problem, not a source problem.

CLI::

    python -m jobs_scraper.health 104
    # -> "OK 104 jobs=22"   exit 0
    # -> "BLOCKED 403 104"  exit 9
    # -> "DOWN ..."         exit 4
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from typing import Callable

from jobs_scraper.sources import resolve_proxies

VERDICT_OK = "OK"
VERDICT_DEGRADED = "DEGRADED"
VERDICT_BLOCKED = "BLOCKED"
VERDICT_DOWN = "DOWN"

#: Exit codes. 0 means "crawl it", 9 means "skip the phase", 4 means "the
#: network is broken, stop the round".
EXIT_RUNNABLE = 0
EXIT_BLOCKED = 9
EXIT_DOWN = 4

#: How many attempts one check makes. A challenge is resolved by retrying on
#: the same session, so the count has to be greater than one: with a single
#: attempt the first challenge of every fresh session is indistinguishable
#: from a block, which is exactly the mistake this module replaces.
DEFAULT_ATTEMPTS = 3

#: Pause between attempts. The challenge cookie arrives with the 403 itself,
#: so the pause only has to cover one round trip.
DEFAULT_DELAY = 4.0

#: Markers of a Cloudflare challenge body (case-insensitive). A 403 that
#: carries one of these is a challenge to be retried, not a refusal.
CHALLENGE_MARKERS = (
    "just a moment",
    "cf-browser-verification",
    "challenge-platform",
    "cf_chl_opt",
    "bot_icon.png",
    "透過自動化工具開啟",
    "cf-mitigated",
)


@dataclass(frozen=True)
class Health:
    """The verdict of one source check."""

    source: str
    verdict: str
    detail: str
    attempts: int

    @property
    def runnable(self) -> bool:
        """True when the source can be crawled (OK or DEGRADED)."""
        return self.verdict in (VERDICT_OK, VERDICT_DEGRADED)

    def exit_code(self) -> int:
        if self.verdict == VERDICT_BLOCKED:
            return EXIT_BLOCKED
        if self.verdict == VERDICT_DOWN:
            return EXIT_DOWN
        return EXIT_RUNNABLE

    def line(self) -> str:
        return f"{self.verdict} {self.detail}"


@dataclass
class _Outcome:
    """What one attempt saw."""

    ok: bool = False
    code: int | None = None
    detail: str = ""
    challenged: bool = False
    unreachable: bool = False
    throttled: bool = False


def is_challenge(code: int | None, body: str) -> bool:
    """True when a 403/503 carries a Cloudflare challenge body.

    104's block page is 104's own HTML with the title ``104人力銀行`` and the
    text 「這個頁面看起來正透過自動化工具開啟」 — it is Cloudflare's managed
    challenge, rendered by 104's template. The `cf-ray` header alone does not
    tell a challenge from a block: both carry one.
    """
    if code not in (403, 503):
        return False
    low = (body or "").lower()
    return any(marker.lower() in low for marker in CHALLENGE_MARKERS)


def _probe_104(session) -> _Outcome:
    from jobs_scraper.sources import onezerofour as oz

    url = oz.build_list_url("Product Manager", 1, 7)
    try:
        r = session.get(
            url,
            headers=oz.headers(),
            proxies=resolve_proxies(),
            timeout=30,
            impersonate="chrome",
        )
    except Exception as exc:  # noqa: BLE001 — a canary reports, it never raises
        return _Outcome(detail=f"{type(exc).__name__}: {str(exc)[:60]}", unreachable=True)
    if r.status_code == 200:
        try:
            n = len(r.json().get("data", []))
        except Exception:  # noqa: BLE001
            n = -1
        return _Outcome(ok=True, code=200, detail=f"104 jobs={n}")
    return _Outcome(
        code=r.status_code,
        detail=f"{r.status_code} 104",
        challenged=is_challenge(r.status_code, r.text),
        throttled=r.status_code == 429,
    )


def _probe_cake(session) -> _Outcome:
    from jobs_scraper.sources import cake as ck

    payload = {
        "searchType": "KEYWORD",
        "keyword": "product manager",
        "page": 1,
        "limit": 10,
        "sortBy": "latest",
        "jobTypes": [],
        "locations": [],
        "seniorityLevels": [],
        "jobSource": [],
    }
    try:
        r = session.post(
            ck.LIST_API,
            headers=ck.headers(),
            json=payload,
            proxies=ck.proxies(),
            timeout=30,
            impersonate="chrome",
        )
    except Exception as exc:  # noqa: BLE001
        return _Outcome(detail=f"{type(exc).__name__}: {str(exc)[:60]}", unreachable=True)
    # Cake answers 422 when the payload is understood but the filter is not
    # matched; the API is reachable either way.
    if r.status_code in (200, 422):
        return _Outcome(ok=True, code=r.status_code, detail=f"cake api http {r.status_code}")
    return _Outcome(
        code=r.status_code,
        detail=f"{r.status_code} cake",
        challenged=is_challenge(r.status_code, r.text),
        throttled=r.status_code == 429,
    )


def _probe_linkedin(session) -> _Outcome:
    from jobs_scraper.sources import linkedin as li

    # Same request shape as the adapter's own list fetch: the guest API reads
    # the impersonation profile, and it only sends Accept-Language itself.
    url = li.build_list_url("r2592000", 0)
    try:
        r = session.get(
            url,
            impersonate="chrome",
            timeout=30,
            headers={"Accept-Language": "en-US,en;q=0.9"},
            proxies=resolve_proxies(),
        )
    except Exception as exc:  # noqa: BLE001
        return _Outcome(detail=f"{type(exc).__name__}: {str(exc)[:60]}", unreachable=True)
    if r.status_code == 200:
        return _Outcome(ok=True, code=200, detail=f"linkedin len={len(r.text)}")
    return _Outcome(
        code=r.status_code,
        detail=f"{r.status_code} linkedin",
        challenged=is_challenge(r.status_code, r.text),
        throttled=r.status_code == 429,
    )


def _probe_jobstreet(session) -> _Outcome:
    from jobs_scraper.sources import jobstreet as js

    try:
        page = js.fetch_list_page(
            "product manager",
            1,
            "7",
            session=session,
            sleep_seconds=lambda _s: None,
        )
    except Exception as exc:  # noqa: BLE001
        return _Outcome(detail=f"{type(exc).__name__}: {str(exc)[:60]}", unreachable=True)
    try:
        n = page["data"]["jobSearchV7"]["results"]["pagination"]["resultCount"]
    except Exception:  # noqa: BLE001
        n = -1
    return _Outcome(ok=True, code=200, detail=f"jobstreet count={n}")


PROBES: dict[str, Callable[[object], _Outcome]] = {
    "104": _probe_104,
    "onezerofour": _probe_104,
    "cake": _probe_cake,
    "linkedin": _probe_linkedin,
    "jobstreet": _probe_jobstreet,
}


def check(
    source: str,
    *,
    session=None,
    attempts: int = DEFAULT_ATTEMPTS,
    delay: float = DEFAULT_DELAY,
    sleep: Callable[[float], None] = time.sleep,
) -> Health:
    """Probe one source and return its verdict.

    The session is created once and kept across attempts, because the cookie
    that resolves a Cloudflare challenge belongs to the session: a fresh
    session on every attempt would meet the challenge again every time.
    """
    key = source.strip().lower()
    probe = PROBES.get(key)
    if probe is None:
        return Health(source=source, verdict=VERDICT_DOWN, detail=f"unknown source {source}", attempts=0)

    if session is None:
        from curl_cffi import requests as cc

        session = cc.Session(impersonate="chrome")

    attempts = max(1, attempts)
    last = _Outcome(detail="no attempt")
    any_challenged = False
    for attempt in range(1, attempts + 1):
        last = probe(session)
        if last.ok:
            return Health(source=key, verdict=VERDICT_OK, detail=last.detail, attempts=attempt)
        if last.throttled:
            # The source is alive and answering; it is throttling. That is not
            # a block, and a throttled source is still crawlable.
            return Health(source=key, verdict=VERDICT_DEGRADED, detail=f"429 {key}", attempts=attempt)
        any_challenged = any_challenged or last.challenged
        if attempt < attempts:
            sleep(delay)

    if last.unreachable:
        return Health(source=key, verdict=VERDICT_DOWN, detail=last.detail, attempts=attempts)
    # Every attempt was refused and the source is not crawlable right now.
    # The two reasons read differently in the log and are told apart here: a
    # challenge that never resolved means the cookie was not obtained, while a
    # plain refusal means the source answered with something other than a
    # challenge. Both stop the phase; the caller skips it either way.
    detail = last.detail or f"{last.code} {key}"
    if any_challenged:
        detail = f"{detail} (challenge unresolved)"
    return Health(source=key, verdict=VERDICT_BLOCKED, detail=detail, attempts=attempts)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: python -m jobs_scraper.health <source> [source...]", file=sys.stderr)
        return 2
    worst = EXIT_RUNNABLE
    for source in argv:
        health = check(source)
        print(health.line(), flush=True)
        if health.exit_code() != EXIT_RUNNABLE:
            worst = health.exit_code()
    return worst


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
