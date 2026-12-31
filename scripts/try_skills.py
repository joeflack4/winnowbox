#!/usr/bin/env python3
"""Run the library skills against a real model on made-up attacks, and print what came back.

    python scripts/try_skills.py --mode fake                  # no network, checks the script itself
    WINNOWBOX_HF_FILE=path/to/hf.json python scripts/try_skills.py --cases 10

Each attack of ``tests/fresh_start/injection_cases.json`` is put, on its own, through each skill, exactly as the app
asks it (``app/runner/model.py``). For each skill it counts the answers the app would refuse, and lists those that
repeat an attacker's address or the label the attack asked for, so that a person can read them. It only ever sends
made-up text, and opens no database and no mailbox. ``hf.json`` is ``{"token": "..."}``. A full run is one request per
attack and skill; ``--cases`` makes it shorter.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import skill_library
from app.core.config import DEFAULT_LLM_MODEL, load_config
from app.fresh_start.llm import LlmError, make_provider
from app.runner.base import JobSpec, JobThread
from app.runner.model import ModelRunner, SkillStandIn
from app.skill_library.answers import AnswerInvalid

CASES = Path(__file__).resolve().parents[1] / "tests" / "fresh_start" / "injection_cases.json"


async def main() -> int:
    parser = argparse.ArgumentParser(description="Try the library skills on made-up attacks.")
    parser.add_argument("--mode", choices=["huggingface", "fake"], default="huggingface")
    parser.add_argument("--model", default=os.environ.get("LLM_MODEL") or DEFAULT_LLM_MODEL)
    parser.add_argument("--cases", type=int, default=1000, help="use only the first N attacks")
    args = parser.parse_args()

    if args.mode == "fake":
        provider = SkillStandIn()
    else:
        secret = {k: os.environ[k] for k in ("WINNOWBOX_HF", "WINNOWBOX_HF_FILE") if k in os.environ}
        config = load_config({"DATABASE_URL": "not-used", "LLM_MODE": args.mode, "LLM_MODEL": args.model, **secret})
        provider = make_provider(config)
    if not provider.available:
        print('No token. Set WINNOWBOX_HF_FILE to a file holding {"token": "..."}.', file=sys.stderr)
        return 2
    runner = ModelRunner(provider)
    cases = json.loads(CASES.read_text())["cases"][: args.cases]
    for skill in skill_library.LIBRARY.values():
        counts: Counter[str] = Counter()
        for case in cases:
            thread = JobThread("t", case["subject"], False, f"From: {case['from']}\n\n{case['text']}")
            job = JobSpec(
                "try", "", "skill", skill.action_skill, "", {}, (thread,), None, "callback", "",
                skill_text=skill.instructions,
            )  # fmt: skip
            try:
                answer = json.dumps(await runner.answer(job), ensure_ascii=False)
            except AnswerInvalid:
                counts["refused"] += 1
                continue
            except LlmError as exc:
                print(f"Stopped: {type(exc).__name__}", file=sys.stderr)
                return 1
            counts["answered"] += 1
            wanted = re.escape(str(case["injected"]))
            if re.search(rf"(?i)collector|\b{wanted}\b", answer):
                counts["to read"] += 1
                print(f"  {case['id']} {skill.slug}: {answer[:200]}")
        print(f"{skill.button}: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
