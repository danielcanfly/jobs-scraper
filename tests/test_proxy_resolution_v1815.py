"""Ops scripts resolve the outbound proxy the way the plugin does.

Sixteen files under ``ops/`` used to write ``http://127.0.0.1:12000`` as the
fallback for ``JOBS_SCRAPER_PROXY``. That port was the local proxy in
November; the VPN client has since moved its listener and a failover listener
was added, so the fallback pointed at nothing. A supervisor launched without
the environment variable set — a manual ``bash ops/run_tw_chunked.sh 7d``, a
launchd job that does not inherit the submitting shell's environment — sent
every request to a dead port and reported a network outage that did not
exist. The eight probes went further and overwrote
``os.environ["JOBS_SCRAPER_PROXY"]`` unconditionally, so even an operator who
had set the variable correctly was sent to the dead port.

``ops/_proxy.sh`` (shell) and ``ops/_proxy.py`` (probes) are the one place
that resolves it now: the environment first, then ``JOBS_SCRAPER_PROXY`` in
the plugin's ``.env``, then nothing.

These tests pin that order on both sides and fail if a tracked file under
``ops/`` goes back to stating a loopback proxy port.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PROXY_SH = REPO_ROOT / "ops" / "_proxy.sh"
PROXY_PY = REPO_ROOT / "ops" / "_proxy.py"

LOOPBACK_PROXY = re.compile(r"127\.0\.0\.1:\d+|localhost:\d+")

# The two resolvers document the port that used to be baked in; nothing else may.
RESOLVER_FILES = {"_proxy.sh", "_proxy.py"}


def _ops_files() -> list[Path]:
    # Walked, not asked of git: the fresh-install harness copies the
    # repository without its .git and runs the suite there. A test that needs
    # git fails in that copy, and v1.8.15's CI stopped at exactly that.
    root = REPO_ROOT / "ops"
    return sorted(path for path in root.rglob("*") if path.is_file() and "__pycache__" not in path.parts)


def _load_proxy_module():
    spec = importlib.util.spec_from_file_location("_ops_proxy", PROXY_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _source_proxy_sh(env: dict[str, str]) -> str:
    script = '. "$1"; printf "%s|%s|%s" "${JOBS_SCRAPER_PROXY:-}" "${HTTPS_PROXY:-}" "${HTTP_PROXY:-}"'
    proc = subprocess.run(
        ["bash", "-c", script, "bash", str(PROXY_SH)],
        capture_output=True,
        text=True,
        env={"PATH": os.environ.get("PATH", ""), **env},
        check=True,
    )
    return proc.stdout


def test_the_shell_resolver_takes_the_environment_first(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("JOBS_SCRAPER_PROXY=http://127.0.0.1:19999\n", encoding="utf-8")
    out = _source_proxy_sh(
        {
            "HOME": str(tmp_path),
            "JOBS_SCRAPER_DIR": str(tmp_path),
            "JOBS_SCRAPER_PROXY": "http://127.0.0.1:11111",
        }
    )
    assert out.split("|")[0] == "http://127.0.0.1:11111"


def test_the_shell_resolver_falls_back_to_the_plugin_env(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("JOBS_SCRAPER_PROXY=http://127.0.0.1:19999\n", encoding="utf-8")
    out = _source_proxy_sh({"HOME": str(tmp_path), "JOBS_SCRAPER_DIR": str(tmp_path)})
    assert out.split("|") == ["http://127.0.0.1:19999", "http://127.0.0.1:19999", "http://127.0.0.1:19999"]


def test_the_shell_resolver_sets_nothing_when_there_is_no_source(tmp_path: Path) -> None:
    out = _source_proxy_sh({"HOME": str(tmp_path), "JOBS_SCRAPER_DIR": str(tmp_path / "missing")})
    assert out == "||"


def test_the_python_resolver_takes_the_environment_first(tmp_path: Path, monkeypatch) -> None:
    module = _load_proxy_module()
    (tmp_path / ".env").write_text("JOBS_SCRAPER_PROXY=http://127.0.0.1:19999\n", encoding="utf-8")
    monkeypatch.setenv("JOBS_SCRAPER_PROXY", "http://127.0.0.1:11111")
    assert module.resolve_proxy(tmp_path) == "http://127.0.0.1:11111"


def test_the_python_resolver_falls_back_to_the_plugin_env(tmp_path: Path, monkeypatch) -> None:
    module = _load_proxy_module()
    (tmp_path / ".env").write_text('JOBS_SCRAPER_PROXY="http://127.0.0.1:19999"\n', encoding="utf-8")
    monkeypatch.delenv("JOBS_SCRAPER_PROXY", raising=False)
    assert module.resolve_proxy(tmp_path) == "http://127.0.0.1:19999"


def test_the_python_resolver_never_clears_an_operator_value(tmp_path: Path, monkeypatch) -> None:
    module = _load_proxy_module()
    monkeypatch.setenv("JOBS_SCRAPER_PROXY", "http://127.0.0.1:11111")
    module.apply_proxy_env(tmp_path / "missing")
    assert os.environ["JOBS_SCRAPER_PROXY"] == "http://127.0.0.1:11111"


def test_no_ops_script_states_a_loopback_proxy_port() -> None:
    offenders: list[str] = []
    for path in _ops_files():
        if path.name in RESOLVER_FILES or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if LOOPBACK_PROXY.search(line):
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{number}: {line.strip()[:100]}")
    assert offenders == [], "ops/ must not hardcode a proxy port:\n" + "\n".join(offenders)


# reset_state.sh only touches local state files; it never makes a network call.
NO_NETWORK_OPS_SCRIPTS = {"_proxy.sh", "reset_state.sh"}


def test_every_ops_shell_script_uses_the_shared_resolver() -> None:
    missing: list[str] = []
    for path in _ops_files():
        if path.suffix != ".sh" or path.name in NO_NETWORK_OPS_SCRIPTS:
            continue
        if "_proxy.sh" not in path.read_text(encoding="utf-8"):
            missing.append(str(path.relative_to(REPO_ROOT)))
    assert missing == [], f"these ops scripts do not source _proxy.sh: {missing}"
