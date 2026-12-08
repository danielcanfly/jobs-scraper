"""A tag that got no Release can still be released (v1.8.10).

The 2026-12-07 GitHub Actions disruption left v1.8.9 with a pushed tag and no
Release object: the job that turns a tag into a Release never ran, because
GitHub did not start a workflow for that tag push at all — the tag push
produced no run record, and the main push's run died at startup. The tag is
still there, and a Release is a record: it can be built afterwards without
moving the tag object and without a credential of anyone's.

The trigger is `workflow_dispatch` with a `tag` input. The dispatched run
checks out the tag it was asked to release, runs the same test suite against
that tag's own code, and hands the same release job the tag by name instead of
by ref.

These tests read the workflow as text. The repository has no YAML parser in
any of its environments, and the contract here is about the words in the file
rather than about a parse tree.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def _text() -> str:
    assert WORKFLOW.exists(), f"missing {WORKFLOW}"
    return WORKFLOW.read_text(encoding="utf-8")


def test_the_workflow_can_be_dispatched_by_hand() -> None:
    text = _text()
    assert "workflow_dispatch:" in text, "CI must be dispatchable by hand"
    assert re.search(r"workflow_dispatch:\s*\n\s+inputs:", text), "the dispatch must take an input"


def test_the_dispatch_input_is_a_required_tag() -> None:
    block = _text().split("workflow_dispatch:", 1)[1]
    assert re.search(r"^\s+tag:", block, re.M), "the dispatch input must be named tag"
    assert re.search(r"required:\s*true", block), "the tag input must be required — an empty tag releases nothing"
    assert re.search(r"type:\s*string", block), "the tag input must be a string"


def test_the_release_job_runs_for_a_dispatched_tag() -> None:
    text = _text()
    assert "github.event_name == 'workflow_dispatch'" in text, "the release job must accept a dispatch"
    assert "inputs.tag != ''" in text, "the release job must require a named tag"


def test_a_tag_push_still_releases_itself() -> None:
    text = _text()
    assert "startsWith(github.ref, 'refs/tags/v')" in text, "a tag push must still release itself"
    assert "needs: test" in text, "the release job must still wait for the tests"


def test_the_dispatched_run_checks_out_the_tag_it_releases() -> None:
    text = _text()
    assert text.count("ref: ${{ inputs.tag || github.ref }}") >= 2, (
        "both jobs must check out the tag being released, so the tests that guard it are the tag's own tests"
    )


def test_the_release_job_names_the_dispatched_tag() -> None:
    text = _text()
    assert 'tag="${{ inputs.tag || github.ref_name }}"' in text, (
        "the release job must release the dispatched tag, not the branch it was dispatched from"
    )


def test_a_dispatch_reads_nobody_s_secret() -> None:
    text = _text()
    used = set(re.findall(r"secrets\.(\w+)", text))
    assert used == {"GITHUB_TOKEN"}, f"the workflow must read only the token GitHub mints, found: {sorted(used)}"


def test_a_dispatch_does_not_widen_the_workflow_permissions() -> None:
    text = _text()
    assert "permissions:\n  contents: read" in text, "the workflow keeps contents: read"
    # contents: write stays on the release job alone.
    assert text.count("contents: write") == 1, "only the release job may write"


if __name__ == "__main__":
    tests = [(n, fn) for n, fn in globals().items() if n.startswith("test_") and callable(fn)]
    for name, fn in tests:
        fn()
        print(f"ok  {name}")
    print(f"{len(tests)} tests passed")
