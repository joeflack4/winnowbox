"""The served OpenAPI (``create_app().openapi()``) matches ``docs/api/openapi.yaml``: 64 routes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from app.main import create_app

SPEC = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.yaml"
METHODS = {"get", "post", "put", "patch", "delete"}


def operations(doc: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(m.upper(), p): op for p, item in doc["paths"].items() for m, op in item.items() if m in METHODS}


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setenv("TEST_HOOKS", "1")
    monkeypatch.setenv("GMAIL_MODE", "demo")
    doc: dict[str, Any] = create_app().openapi()
    return doc


@pytest.fixture
def spec() -> dict[str, Any]:
    doc: dict[str, Any] = yaml.safe_load(SPEC.read_text())
    return doc


def test_same_paths_methods_and_operation_ids(served: dict[str, Any], spec: dict[str, Any]) -> None:
    want, got = operations(spec), operations(served)
    assert len(want) == 64
    assert set(got) == set(want)
    for key, op in want.items():
        assert got[key]["operationId"] == op["operationId"], key


def test_same_success_statuses_and_bodies(served: dict[str, Any], spec: dict[str, Any]) -> None:
    want, got = operations(spec), operations(served)
    for key, op in want.items():
        assert successes(got[key]) == successes(op), key
        assert ("requestBody" in got[key]) == ("requestBody" in op) or key[1] == "/api/classify-all", key


def test_path_parameters_match(served: dict[str, Any], spec: dict[str, Any]) -> None:
    for (method, path), op in operations(spec).items():
        names = {p["name"] for p in operations(served)[(method, path)].get("parameters", []) if p["in"] == "path"}
        assert names == set(path_params(path)), (method, path, op["operationId"])


def path_params(path: str) -> list[str]:
    return [part[1:-1] for part in path.split("/") if part.startswith("{")]


def successes(op: dict[str, Any]) -> set[str]:
    return {c for c in op["responses"] if c.startswith("2")}
