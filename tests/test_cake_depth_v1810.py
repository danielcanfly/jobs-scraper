"""Cake's page budget is measured, and the API's own ceiling is the limit (v1.8.10).

The budget used to be a guess, aligned to the 104 adapter's numbers. Cake's
search API sorts by `latest`, so a keyword's time window closes on a page: the
first page whose postings are older than the cutoff. Measured 2026-12-08 by
jumping straight to a page and reading its oldest `content_updated_at` — the
API serves any page on request, so the boundary does not have to be reached by
scanning from page one.

The deepest keyword of each range, which is the one that decides the budget:

    range   old budget   deepest boundary   keyword             what was missed
    1h      1            1                  all                nothing
    24h     4            1                  all                nothing
    3d      7            1                  all                nothing
    7d      15           48                 director of product   33 pages
    14d     15           past the ceiling   director of product   35 pages
    21d     20           past the ceiling   director of product   30 pages
    30d     25           past the ceiling   director of product   25 pages

Eight of the nine keywords close their window on page one, so a deeper budget
costs them nothing: the crawl stops at the boundary either way. Only the
keywords whose boundary is past the budget pay for the extra pages — 33 pages
is roughly 330 raw postings, more than the whole of the 7d Cake round wrote
into the tab.

Cake's search API serves at most 50 pages for one keyword (`total_pages` = 50
at ten rows a page). A keyword whose window is still open at page 50 has
content the list API cannot serve at all: no budget reaches it, and that is a
ceiling of the source rather than a gap in the crawl.

Offline only: the budget is read from the engine, and nothing here talks to
Cake.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import sg_product_jobs as M  # noqa: E402

#: The page a range's deepest keyword closes its time window on, measured
#: 2026-12-08. `LIST_PAGE_CEILING + 1` means the window is still open at the
#: last page the API serves — that content is unreachable, not missed.
MEASURED_BOUNDARY_PAGE = {
    "1h": 1,
    "24h": 1,
    "3d": 1,
    "7d": 48,
    "14d": M.CAKE_LIST_PAGE_CEILING + 1,
    "21d": M.CAKE_LIST_PAGE_CEILING + 1,
    "30d": M.CAKE_LIST_PAGE_CEILING + 1,
}


def test_every_range_budget_reaches_the_boundary_it_was_measured_against() -> None:
    for rng, boundary in MEASURED_BOUNDARY_PAGE.items():
        reachable = min(boundary, M.CAKE_LIST_PAGE_CEILING)
        assert M.CAKE_MAX_PAGES[rng] >= reachable, (
            f"{rng}: the budget {M.CAKE_MAX_PAGES[rng]} stops short of the measured boundary {boundary}"
        )


def test_the_ceiling_is_the_api_own_page_count() -> None:
    assert M.CAKE_LIST_PAGE_CEILING == 50, "Cake's search API serves at most 50 pages for one keyword"


def test_no_budget_claims_more_pages_than_the_api_serves() -> None:
    for rng, budget in M.CAKE_MAX_PAGES.items():
        assert budget <= M.CAKE_LIST_PAGE_CEILING, f"{rng}: a budget past the API ceiling is a promise it cannot keep"


def test_the_deep_ranges_budget_the_whole_ceiling() -> None:
    for rng in ("7d", "14d", "21d", "30d"):
        assert M.CAKE_MAX_PAGES[rng] == M.CAKE_LIST_PAGE_CEILING, (
            f"{rng}: a deep range stops at the boundary it measured, so the budget is the ceiling"
        )


def test_the_short_ranges_keep_their_own_small_budget() -> None:
    """A short window closes on page one, so a deep budget would only cost time."""
    for rng in ("1h", "24h", "3d"):
        assert M.CAKE_MAX_PAGES[rng] < M.CAKE_LIST_PAGE_CEILING, f"{rng}: a short window is a throttle, not a depth"


def test_without_a_range_the_budget_is_a_throttle_and_stays_small() -> None:
    """No range means no cutoff, so there is no boundary to stop at."""
    assert M._cake.NO_RANGE_MAX_PAGES == 15
    assert M._cake.NO_RANGE_MAX_PAGES < M.CAKE_LIST_PAGE_CEILING


def test_the_engine_exposes_the_budget_and_the_ceiling_from_the_adapter() -> None:
    assert M.CAKE_MAX_PAGES is M._cake.MAX_PAGES, "the engine keeps the adapter's table, not a second copy"
    assert M.CAKE_LIST_PAGE_CEILING is M._cake.LIST_PAGE_CEILING


if __name__ == "__main__":
    tests = [(n, fn) for n, fn in globals().items() if n.startswith("test_") and callable(fn)]
    for name, fn in tests:
        fn()
        print(f"ok  {name}")
    print(f"{len(tests)} tests passed")
