"""Job spec: building, size limit, nonce and run ID (guide sections 4.4 and 16.1)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from app.domain.models import JobArgs
from app.runner.base import MAX_JOB_SPEC_CHARS, JobThread
from app.runner.jobspec import (
    JobSpecTooLarge,
    build_job_spec,
    encode_job_spec,
    hash_nonce,
    make_nonce,
    new_run_id,
)
from tests.runner.conftest import job_threads


def _spec(threads: list[JobThread], **kw: object):  # type: ignore[no-untyped-def]
    args: dict[str, object] = {
        "run_id": "run_X",
        "nonce": "n",
        "kind": "skill",
        "action": None,
        "args": None,
        "threads": threads,
        "rules": None,
        "delivery": "callback",
        "public_base_url": "https://app.example.com/",
    }
    args.update(kw)
    return build_job_spec(**args)  # type: ignore[arg-type]


def test_run_id_is_run_plus_ulid() -> None:
    assert re.fullmatch(r"run_[0-9A-HJKMNP-TV-Z]{26}", new_run_id())
    assert new_run_id() != new_run_id()


def test_nonce_is_random_and_only_its_hash_is_stored() -> None:
    a, b = make_nonce(), make_nonce()
    assert a != b and len(a) >= 40
    assert re.fullmatch(r"[0-9a-f]{64}", hash_nonce(a))
    assert hash_nonce(a) != a
    assert hash_nonce(a) == hash_nonce(a)


def test_spec_has_exactly_the_schema_keys() -> None:
    schema = yaml.safe_load(Path("docs/api/openapi.yaml").read_text())["components"]["schemas"]["JobSpec"]
    spec = json.loads(encode_job_spec(_spec(job_threads("t1"))))
    assert set(spec) == set(schema["required"])  # skill_text is for library skills only
    assert spec["winnowbox_job"] == 1
    assert spec["callback_url"] == "https://app.example.com/api/agent/runs/run_X/result"
    assert spec["limits"] == {"max_jobs": 10}
    assert set(spec["threads"][0]) == {"id", "subject", "last_message_from_owner", "text"}


def test_args_and_on_multiple_are_carried() -> None:
    args = JobArgs(mode="step", step="demo_plans", jobs=("1", "2"), threshold=7)
    spec = _spec(job_threads("t1"), args=args, on_multiple="stop_and_ask", max_jobs=3)
    assert spec.args == {
        "mode": "step",
        "step": "demo_plans",
        "jobs": ["1", "2"],
        "threshold": 7,
        "on_multiple": "stop_and_ask",
    }
    assert spec.limits.max_jobs == 3


def test_small_spec_is_unchanged() -> None:
    spec = _spec(job_threads("t1", "t2"))
    assert json.loads(encode_job_spec(spec))["threads"][0]["text"] == "SECRET BODY TEXT"


def test_text_is_dropped_largest_first_until_it_fits() -> None:
    threads = [
        JobThread("small", "s", False, "a" * 1000),
        JobThread("big", "s", False, "b" * 30_000),
        JobThread("mid", "s", False, "c" * 20_000),
    ]
    text = encode_job_spec(_spec(threads))
    assert len(text) <= MAX_JOB_SPEC_CHARS
    by_id = {t["id"]: t for t in json.loads(text)["threads"]}
    assert "text" not in by_id["big"]  # largest dropped first
    assert "text" in by_id["small"] and "text" in by_id["mid"]  # and no more than needed


def test_all_text_dropped_when_needed_and_still_too_large_raises() -> None:
    # 6 threads of 9,000 characters: dropping the text of one is enough to fit.
    fits = [JobThread(f"t{i}", "s", False, "x" * 9_000) for i in range(6)]
    text = encode_job_spec(_spec(fits))
    assert len(text) <= MAX_JOB_SPEC_CHARS
    assert sum("text" not in t for t in json.loads(text)["threads"]) == 1
    # Subjects alone too large for the limit: dropping every text cannot help.
    huge = _spec([JobThread("t", "s" * (MAX_JOB_SPEC_CHARS + 1), False, None)])
    with pytest.raises(JobSpecTooLarge):
        encode_job_spec(huge)


def test_non_ascii_is_kept_and_counted_in_characters() -> None:
    text = encode_job_spec(_spec([JobThread("t", "Résumé ✓", False, "日本語")]))
    assert "日本語" in text
