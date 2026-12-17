"""Root pytest configuration. Shared fixtures live in tests/pgfixtures.py (database).

``tests/conftest.py`` belongs to WP5; this file belongs to WP0 so that every package can use
the database fixtures from the start.

Smoke subset: a bare ``pytest`` runs only the tests named in ``tests/smoke.txt`` (about 10%: sign-in, CSRF,
idempotency, sync, Gmail writes, classify, callback security, migrations, private-data scan, contract).
``pytest --all`` or ``TEST_ALL=1`` runs everything. Asking for particular files, node IDs, ``-k`` or ``-m``
always runs exactly what you asked for. A test missing from the list still runs in the full run.
"""

import fnmatch
import os
from pathlib import Path

import pytest

pytest_plugins = ["tests.pgfixtures"]

SMOKE_FILE = Path(__file__).parent / "tests" / "smoke.txt"
_STATE: dict[str, object] = {}


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add --all (run every test) and --smoke-strict (fail when a smoke entry matches nothing)."""
    group = parser.getgroup("smoke")
    group.addoption("--all", action="store_true", default=False, help="run every test, not just tests/smoke.txt")
    group.addoption(
        "--smoke-strict", action="store_true", default=False, help="fail if a tests/smoke.txt entry matches no test"
    )


def _entries() -> list[str]:
    lines = (line.strip() for line in SMOKE_FILE.read_text().splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def _wants_smoke(config: pytest.Config) -> bool:
    """True for a bare run: no --all, no TEST_ALL, no files or node IDs, no -k and no -m."""
    if config.getoption("all") or os.environ.get("TEST_ALL", "").lower() in {"1", "true", "yes"}:
        return False
    if config.args_source is not pytest.Config.ArgsSource.TESTPATHS:
        return False
    return not (config.getoption("keyword") or config.getoption("markexpr"))


def _matches(entry: str, nodeid: str) -> bool:
    path, _, name = entry.partition("::")
    item_path, _, rest = nodeid.partition("::")
    if item_path != path:
        return False
    if not name:
        return True
    return fnmatch.fnmatchcase(rest.split("[", 1)[0].rsplit("::", 1)[-1], name)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Keep only the smoke tests on a bare run."""
    if not _wants_smoke(config):
        return
    entries = _entries()
    used: set[str] = set()
    kept: list[pytest.Item] = []
    dropped: list[pytest.Item] = []
    for item in items:
        hit = [e for e in entries if _matches(e, item.nodeid)]
        used.update(hit)
        (kept if hit else dropped).append(item)
    stale = [e for e in entries if e not in used]
    _STATE.update(total=len(items), kept=len(kept), stale=stale)
    if stale and config.getoption("smoke_strict"):
        raise pytest.UsageError("tests/smoke.txt entries match no test (renamed or removed?): " + ", ".join(stale))
    config.hook.pytest_deselected(items=dropped)
    items[:] = kept


def pytest_report_collectionfinish(config: pytest.Config) -> list[str]:
    """Say which subset ran, and name stale smoke entries."""
    if "kept" not in _STATE:
        return [] if _wants_smoke(config) else ["tests: all (smoke subset off)"]
    lines = [
        f"tests: smoke subset, {_STATE['kept']} of {_STATE['total']} (run `pytest --all` or TEST_ALL=1 for everything)"
    ]
    stale = _STATE.get("stale")
    if isinstance(stale, list) and stale:
        lines.append("WARNING: tests/smoke.txt entries match no test: " + ", ".join(str(entry) for entry in stale))
    return lines
