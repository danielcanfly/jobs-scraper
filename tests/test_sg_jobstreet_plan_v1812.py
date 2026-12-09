"""The JobStreet supervisor has a plan for every range the chain uses (v1.8.12).

The supervisor chunks on the keyword axis and gives each keyword a page span.
The plan it uses was written per range: 7d, 14d and 30d had one, and 21d did
not — the engine knows 21d (its own budget for that range is 168 pages), but
the supervisor exited 2 with "PLAN 尚未定義", so a 21d JobStreet round was
impossible.

The plan is measured, not guessed: a keyword's span has to reach the bottom of
its own pool, and the pool is the number of results the API reports for that
keyword and range. Measured 2026-12-09 (the GraphQL adapter reports the pool
as `pagination.resultCount` — the old REST `totalCount` field is long gone):

    range | product manager | product director | director of product | head of product | product lead
    7d    | 520              | 382                | 388                   | 184                | 1098
    14d   | 912              | 653                | 646                   | 362                | 1838
    21d   | 1319             | 942                | 964                   | 517                | 2700
    30d   | 1725             | 1231               | 1241                  | 675                | 3488

These tests read the supervisor as text. The repository has no YAML or shell
parser in any of its environments, and the contract here is about the words in
the file.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from jobs_scraper.sources import jobstreet as JS  # noqa: E402

SCRIPT = REPO_ROOT / "ops" / "run_sg_jobstreet.sh"

#: The pool the API reports for each keyword and range (results, not pages).
#: 7d is the supervisor's own 2026-11-23 measurement; the rest was measured
#: 2026-12-09 with the GraphQL adapter.
MEASURED_POOL = {
    "7d": {
        "product manager": 520,
        "product director": 382,
        "director of product": 388,
        "head of product": 184,
        "product lead": 1098,
    },
    "14d": {
        "product manager": 912,
        "product director": 653,
        "director of product": 646,
        "head of product": 362,
        "product lead": 1838,
    },
    "21d": {
        "product manager": 1319,
        "product director": 942,
        "director of product": 964,
        "head of product": 517,
        "product lead": 2700,
    },
    "30d": {
        "product manager": 1725,
        "product director": 1231,
        "director of product": 1241,
        "head of product": 675,
        "product lead": 3488,
    },
}


def _script() -> str:
    assert SCRIPT.exists(), f"missing {SCRIPT}"
    return SCRIPT.read_text(encoding="utf-8")


def _plans() -> dict[str, dict[str, list[tuple[int, int]]]]:
    """Every range's plan, parsed out of the supervisor's case block."""
    text = _script()
    plans: dict[str, dict[str, list[tuple[int, int]]]] = {}
    for match in re.finditer(r"^(\w+d)\)\s*$", text, re.M):
        label = match.group(1)
        rest = text[match.end() :]
        start = rest.find('PLAN="')
        if start == -1:
            continue
        end = rest.find('"', start + len('PLAN="'))
        plan: dict[str, list[tuple[int, int]]] = {}
        for line in rest[start + len('PLAN="') : end].splitlines():
            if "|" not in line:
                continue
            keyword, spans = line.split("|", 1)
            plan[keyword.strip()] = [(int(a), int(b)) for a, b in (span.split("-") for span in spans.split(","))]
        plans[label] = plan
    return plans


def test_every_range_the_engine_knows_has_a_plan() -> None:
    """A range with no plan is a range the supervisor cannot crawl."""
    plans = _plans()
    for label in ("7d", "14d", "21d", "30d"):
        assert label in plans, f"no plan for {label}"
    assert "21d" in _script().split("PLAN 尚未定義 range=$RANGE (已知: ")[1].split(")")[0]


def test_a_plan_covers_every_keyword_exactly_once() -> None:
    for label, plan in _plans().items():
        assert sorted(plan) == sorted(JS.DEFAULT_KEYWORDS), label
        assert len(plan) == len(JS.DEFAULT_KEYWORDS), label


def test_a_keyword_spans_its_pages_without_gaps() -> None:
    for label, plan in _plans().items():
        for keyword, spans in plan.items():
            assert spans[0][0] == 1, f"{label}/{keyword} must start at page 1"
            for (_, end), (next_start, _) in zip(spans, spans[1:]):
                assert next_start == end + 1, f"{label}/{keyword} skips a page"


def test_a_plan_reaches_the_bottom_of_every_pool() -> None:
    """The last page has to be past the pool, or the crawl stops short."""
    for label, plan in _plans().items():
        for keyword, spans in plan.items():
            pages = MEASURED_POOL[label][keyword] // JS.PAGE_SIZE + 1
            assert spans[-1][1] >= pages, f"{label}/{keyword}: last page {spans[-1][1]} < pool bottom {pages}"


def test_a_plan_leaves_headroom_past_the_pool() -> None:
    """The pool grows every day; the last page is deliberately deeper."""
    for label, plan in _plans().items():
        for keyword, spans in plan.items():
            pool = MEASURED_POOL[label][keyword] // JS.PAGE_SIZE
            assert spans[-1][1] >= pool + 10, f"{label}/{keyword}: no headroom past the pool"


def test_the_21d_plan_leaves_the_documented_headroom() -> None:
    plan = _plans()["21d"]
    for keyword, spans in plan.items():
        pool = MEASURED_POOL["21d"][keyword] // JS.PAGE_SIZE
        assert spans[-1][1] >= pool + 15, f"21d/{keyword}: headroom is smaller than the documented 15 pages"


def test_no_plan_asks_for_more_pages_than_the_engine_budget() -> None:
    for label, plan in _plans().items():
        budget = JS.MAX_PAGES[label]
        for keyword, spans in plan.items():
            assert spans[-1][1] <= budget, f"{label}/{keyword}: plan reaches {spans[-1][1]} pages, budget is {budget}"


if __name__ == "__main__":
    tests = [(n, fn) for n, fn in globals().items() if n.startswith("test_") and callable(fn)]
    for name, fn in tests:
        fn()
        print(f"ok  {name}")
    print(f"{len(tests)} tests passed")
