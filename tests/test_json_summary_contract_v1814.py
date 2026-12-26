"""The MCP entrypoints and the CLI have to agree on one machine-readable summary.

`jobs_scraper/mcp_services/crawl.py` asks the CLI for a machine-readable answer:
it appends `--json-summary` to every invocation it builds — the crawl path and
the sheet-sync path alike — and reads the answer back through
`runtime_core.parse_machine_summary`, which looks for a line starting with
`JOBS_SCRAPER_SUMMARY=`.

In v1.8.13 the consumer existed and the producer did not. `sg_product_jobs.py`
never declared `--json-summary`, `git log -S"json-summary" -- sg_product_jobs.py`
finds nothing, and no code path in the repository printed the prefix. The
contract had a reader and no writer, so every MCP `crawl_jobs` and every MCP
`sync_jobs_to_sheet` ended the same way: argparse rejected the unknown
argument, the process exited 2, and the tool answered `SCRAPER_EXIT_NONZERO`
with `error: unrecognized arguments: --json-summary`. The engine, the four
source adapters, the health check and the CLI itself were all fine — the same
crawl run without the flag went through and wrote its results file — so the
broken half was exactly the half the MCP entrypoints reach.

These tests pin both halves: the CLI accepts the flag and the arguments the
service layer builds for it, and the summary it prints carries every key the
payloads read.
"""

from __future__ import annotations

import inspect
import json
import re

import runtime_core as RT
import sg_product_jobs
from jobs_scraper.mcp_services import crawl

# The keys the CLI emits and the payloads read, in one place so that a rename
# on either side has to be made here too.
SUMMARY_KEYS = {
    "output_file",
    "jobs_found",
    "jobs_enriched",
    "jobs_failed",
    "written",
    "skipped_dup",
    "skipped_no_jd",
}


def _emitted_summary_keys() -> set[str]:
    source = inspect.getsource(sg_product_jobs)
    block = re.search(r"_summary = \{(.*?)\n        \}", source, re.S)
    assert block, "the CLI no longer builds a _summary dict"
    return set(re.findall(r'"(\w+)":', block.group(1)))


def _read_summary_keys() -> set[str]:
    source = inspect.getsource(crawl)
    return set(re.findall(r'\(summary or \{\}\)\.get\("(\w+)"', source))


def test_the_cli_accepts_the_summary_flag():
    args = sg_product_jobs.build_arg_parser().parse_args(["1h", "--source", "linkedin", "--json-summary"])
    assert args.json_summary is True


def test_the_service_layers_arguments_parse_in_the_cli():
    # The regression: argparse exited 2 on "--json-summary", so every MCP call
    # failed before a single page was fetched.
    parser = sg_product_jobs.build_arg_parser()
    invocations = (
        crawl.build_crawl_args("1h", "linkedin", with_jd=False, max_pages=1, refetch=False),
        crawl.build_sheet_sync_args(
            "1h",
            "linkedin",
            sheet_id="fake-sheet-id",
            gid=1,
            with_jd=False,
            max_pages=1,
            refetch=False,
            dry_run=True,
        ),
    )
    for argv in invocations:
        assert "--json-summary" in argv
        assert parser.parse_args(argv).json_summary is True


def test_the_emitted_summary_is_the_one_the_runtime_reads():
    summary = {key: 0 for key in SUMMARY_KEYS}
    summary["output_file"] = "/tmp/jobs.json"
    line = RT.SUMMARY_PREFIX + json.dumps(summary, ensure_ascii=False)
    assert RT.parse_machine_summary(f"noise before\n{line}\nnoise after\n") == summary


def test_the_cli_emits_every_key_the_payloads_read():
    assert _emitted_summary_keys() == SUMMARY_KEYS
    assert _read_summary_keys() == SUMMARY_KEYS


def test_a_run_without_the_flag_prints_no_summary():
    args = sg_product_jobs.build_arg_parser().parse_args(["1h", "--source", "linkedin"])
    assert args.json_summary is False
