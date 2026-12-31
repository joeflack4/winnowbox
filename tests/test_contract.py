"""The pydantic models in app/api/schemas.py must equal docs/api/openapi.yaml.

Checked per schema: same property names (by wire name), same required set, same enum
values, and the same closed/open (additionalProperties) setting on request bodies.
WP5 adds the check that the *served* routes match the YAML paths.
"""

from __future__ import annotations

import inspect
import typing
from pathlib import Path
from typing import Any

import pytest
import yaml
from openapi_spec_validator import validate
from pydantic import BaseModel

from app.api import schemas
from app.gmail import base as gmail_base
from app.runner import base as runner_base

ROOT = Path(__file__).resolve().parent.parent
SPEC: dict[str, Any] = yaml.safe_load((ROOT / "docs/api/openapi.yaml").read_text())
COMPONENTS: dict[str, dict[str, Any]] = SPEC["components"]["schemas"]

#: Inline objects in the YAML that are named models in schemas.py.
INLINE_MODELS = {"ErrorBody", "GmailStatus", "RunnerStatusBody", "SyncStatus", "SessionMode", "Progress"}
#: Python-only helpers.
HELPERS = {"Model", "StrictModel"}


def flatten(schema: dict[str, Any]) -> dict[str, Any]:
    """Merge allOf parts into one {properties, required, additionalProperties}."""
    props: dict[str, Any] = {}
    required: list[str] = []
    closed = False
    for part in schema.get("allOf", []):
        ref = part.get("$ref")
        sub = flatten(COMPONENTS[ref.rsplit("/", 1)[1]]) if ref else flatten(part)
        props |= sub["properties"]
        required += sub["required"]
        closed = closed or sub["closed"]
    props |= schema.get("properties", {})
    required += schema.get("required", [])
    closed = closed or schema.get("additionalProperties") is False
    return {"properties": props, "required": sorted(set(required)), "closed": closed}


def object_schemas() -> list[str]:
    return sorted(
        name
        for name, s in COMPONENTS.items()
        if (s.get("type") == "object" or "allOf" in s)
        and "properties" in flatten(s)
        and (flatten(s)["properties"] or "allOf" in s or s.get("type") == "object")
    )


def test_spec_is_valid_openapi() -> None:
    validate(SPEC)


def test_every_route_has_unique_operation_id() -> None:
    ids = [op["operationId"] for p in SPEC["paths"].values() for op in p.values() if isinstance(op, dict)]
    assert len(ids) == len(set(ids))
    assert len(ids) == 98  # frozen: adding or removing a route needs the lead's sign-off


def test_state_changing_session_routes_require_csrf_and_idempotency() -> None:
    exempt = {
        "login",
        "logout",
        "signup",
        "changePassword",
        "deleteAccount",
        "startGmailConnection",
        "finishGmailConnection",
        "deleteGmailConnection",
        "answerDifferentGmailMailbox",  # once answered, a repeat does nothing
        # No idempotency key: it would keep a hash of an API key, and each is harmless to repeat.
        "addAiKey",
        "changeAiModel",
        "testAiKey",
        "removeAiKey",
        "chooseAi",
        "chooseAiForClassify",
        "switchHostedAi",  # harmless to repeat
        "startOpenRouter",
        "finishOpenRouter",
        # A job is its own and used once; a stored response would hold a prompt or an answer.
        "answerLocalJob",
        "keepLocalJob",
        "cancelLocalJob",
        "nextLocalFreshStart",
        "postRunResult",
        "billingWebhook",
        "testReset",
        "testGmailFailNext",
        "testGmailAddMessage",
        "testRunnerComplete",
        "testClock",
        "testHostedAi",
    }
    for path, item in SPEC["paths"].items():
        for method, op in item.items():
            if method not in {"post", "put", "patch", "delete"} or op["operationId"] in exempt:
                continue
            refs = {p["$ref"].rsplit("/", 1)[1] for p in op.get("parameters", []) if "$ref" in p}
            assert {"CsrfToken", "IdempotencyKey"} <= refs, f"{method} {path}"


@pytest.mark.parametrize("name", object_schemas())
def test_model_matches_schema(name: str) -> None:
    model = getattr(schemas, name, None)
    assert inspect.isclass(model) and issubclass(model, BaseModel), f"app/api/schemas.py lacks {name}"
    spec = flatten(COMPONENTS[name])
    js = model.model_json_schema(
        by_alias=True, mode="serialization" if name.endswith(("Result", "Run")) else "validation"
    )
    py_props = set(js.get("properties", {}))
    assert py_props == set(spec["properties"]), f"{name}: properties differ"
    assert sorted(js.get("required", [])) == spec["required"], f"{name}: required differs"
    if spec["closed"]:
        assert js.get("additionalProperties") is False, f"{name}: should refuse extra properties"


def test_no_model_without_schema() -> None:
    known = set(COMPONENTS) | INLINE_MODELS | HELPERS
    for name, obj in vars(schemas).items():
        if inspect.isclass(obj) and issubclass(obj, BaseModel) and obj.__module__ == schemas.__name__:
            assert name in known, f"{name} is in schemas.py but not in openapi.yaml"


def literal_values(tp: Any) -> set[str]:
    return set(typing.get_args(tp))


@pytest.mark.parametrize("name", sorted(n for n, s in COMPONENTS.items() if s.get("type") == "string" and "enum" in s))
def test_enum_matches_literal(name: str) -> None:
    literal = getattr(schemas, name, None)
    assert literal is not None, f"schemas.py lacks {name}"
    assert literal_values(literal) == set(COMPONENTS[name]["enum"])


def test_internal_literals_match_wire_enums() -> None:
    assert literal_values(gmail_base.GmailOp) == literal_values(schemas.GmailOp)
    assert literal_values(gmail_base.GmailFailure) == literal_values(schemas.GmailFailure)
    assert literal_values(runner_base.RunKind) == literal_values(schemas.RunKind)
    assert literal_values(runner_base.Delivery) == literal_values(schemas.Delivery)
    assert literal_values(runner_base.RunnerMode) == literal_values(schemas.RunnerMode)
    assert literal_values(runner_base.AgentStatus) == literal_values(schemas.AgentStatus)


def test_visibility_variants() -> None:
    spec = set(COMPONENTS["Visibility"]["discriminator"]["mapping"])
    py = {
        typing.get_args(m.model_fields["type"].annotation)[0]
        for m in (
            schemas.VisibilityAll,
            schemas.VisibilityUncategorized,
            schemas.VisibilityLabelPrefix,
            schemas.VisibilityAi,
            schemas.VisibilityTopBar,
        )
    }
    assert spec == py


def test_job_spec_to_dict_matches_schema() -> None:
    spec = runner_base.JobSpec(
        run_id="run_X",
        nonce="n",
        kind="skill",
        skill="s",
        extra_prompt="",
        args={},
        rules=None,
        threads=(runner_base.JobThread("t1", "s", False),),
        delivery="callback",
        callback_url="https://app.example.com/x",
    )
    d = spec.to_dict()
    assert set(d) == set(COMPONENTS["JobSpec"]["required"])  # skill_text is for library skills only
    schemas.JobSpec.model_validate(d)
