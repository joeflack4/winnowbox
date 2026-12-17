"""Fixtures for the script tests: fake tools on PATH and the scripts loaded as modules."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from tests.scripts.fakes import Fakes, install

ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS = ROOT / "scripts"


def load_script(name: str) -> ModuleType:
    """Import scripts/NAME.py fresh (the folder isn't a package)."""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(f"script_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def fakes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fakes:
    """Fake gcloud, security and curl first on PATH, with empty state."""
    tools = install(tmp_path)
    monkeypatch.setenv("PATH", tools.env["PATH"])
    monkeypatch.setenv("FAKE_STATE", str(tools.state))
    return tools
