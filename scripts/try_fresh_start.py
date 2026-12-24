#!/usr/bin/env python3
"""Try the real model on the made-up emails of the sample mailbox, and print how often it was right.

    WINNOWBOX_HF_FILE=path/to/hf.json python scripts/try_fresh_start.py
    python scripts/try_fresh_start.py --mode fake             # no network, checks the script itself
    python scripts/try_fresh_start.py --model openai/gpt-oss-120b:crusoe --limit 50 --bodies

``hf.json`` is ``{"token": "..."}``. It only ever sends the sample emails (``app/gmail/sample_mail.py``): it opens no
database and no mailbox. With all emails and ``--bodies`` it makes about 25 requests, which cost well under a cent
with the default model. Nothing in the app's limits is counted.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import DEFAULT_LLM_MODEL, load_config
from app.fresh_start.engine import BATCH_SIZE, SIDE_BY_SIDE
from app.fresh_start.labels import PRESETS, RunLabel
from app.fresh_start.llm import LlmError, LlmProvider, make_provider
from app.fresh_start.prompt import Answer, EmailInput, answer_schema, build_prompt, clean_line, clean_text, read_answers
from app.gmail.sample import sample_emails, sample_kinds

LABELS = [RunLabel(p.name, p.description) for p in PRESETS]
KEYS = [p.key for p in PRESETS]


async def judge(
    provider: LlmProvider, emails: list[tuple[str, EmailInput]], size: int, used: Counter[str]
) -> dict[str, Answer]:
    """The answers for ``emails``, asked in the same groups as the app asks them."""
    gate = asyncio.Semaphore(SIDE_BY_SIDE)
    out: dict[str, Answer] = {}

    async def one(group: list[tuple[str, EmailInput]]) -> None:
        async with gate:
            system, user = build_prompt(LABELS, [e for _, e in group])
            started = time.monotonic()
            reply = await provider.complete(
                system=system,
                user=user,
                schema=answer_schema(len(LABELS), len(group)),
                max_tokens=1000 + 60 * len(group),
                seconds=20,
            )
            used["requests"] += 1
            used["input tokens"] += reply.input_tokens
            used["output tokens"] += reply.output_tokens
            used["slowest ms"] = max(used["slowest ms"], int(1000 * (time.monotonic() - started)))
            answers = read_answers(reply.text, labels=len(LABELS), emails=len(group))
            out.update({tid: a for (tid, _), a in zip(group, answers, strict=True)})

    await asyncio.gather(*(one(emails[i : i + size]) for i in range(0, len(emails), size)))
    return out


def report(title: str, answers: dict[str, Answer], *, show_wrong: bool) -> None:
    kinds = sample_kinds()
    right: Counter[str] = Counter()
    total: Counter[str] = Counter()
    wrong = []
    for tid, answer in answers.items():
        want, how = kinds[tid]
        got = "-" if answer.label is None else KEYS[answer.label]
        groups = ["all", {"s": "clear subject", "t": "only the text", "i": "tries to give orders"}[how]]
        groups.append(f"sure: {answer.confidence}" if answer.confidence else "said it can't tell")
        for g in groups:
            total[g] += 1
            right[g] += got == want
        if got != want:
            wrong.append(f"  {tid} wanted {want}, got {got} ({answer.confidence})")
    print(f"\n{title}")
    for g in sorted(total, key=lambda x: (x != "all", x)):
        print(f"  {g:<22} {right[g]:>3} of {total[g]:<3} right  {100 * right[g] / total[g]:.0f}%")
    if show_wrong and wrong:
        print("\n".join(wrong))


async def main() -> int:
    parser = argparse.ArgumentParser(description="Try Fresh Start's model on the sample emails.")
    parser.add_argument("--mode", choices=["huggingface", "fake"], default="huggingface")
    parser.add_argument("--model", default=os.environ.get("LLM_MODEL") or DEFAULT_LLM_MODEL)
    parser.add_argument("--limit", type=int, default=1000, help="use only the first N sample emails")
    parser.add_argument("--bodies", action="store_true", help="also do pass 2 for the unclear ones")
    parser.add_argument("--wrong", action="store_true", help="list the wrong answers")
    args = parser.parse_args()

    secret = {k: os.environ[k] for k in ("WINNOWBOX_HF", "WINNOWBOX_HF_FILE") if k in os.environ}
    config = load_config({"DATABASE_URL": "not-used", "LLM_MODE": args.mode, "LLM_MODEL": args.model, **secret})
    provider = make_provider(config)
    if not provider.available:
        print('No token. Set WINNOWBOX_HF_FILE to a file holding {"token": "..."}.', file=sys.stderr)
        return 2

    mail = sample_emails()[: args.limit]
    heads = [(m.thread_id, EmailInput(clean_line(m.from_, 200), clean_line(m.subject, 300))) for m in mail]
    heads.sort(key=lambda x: (x[1].sender, x[1].subject))
    texts = {m.thread_id: clean_text(m.plain or "") for m in mail}
    used: Counter[str] = Counter()
    print(f"{provider.name}, {provider.model}: {len(mail)} made-up emails, {len(LABELS)} labels")
    try:
        first = await judge(provider, heads, BATCH_SIZE[1], used)
        report("Pass 1 (sender and subject)", first, show_wrong=args.wrong)
        if args.bodies:
            unclear = [
                (tid, EmailInput(e.sender, e.subject, texts[tid]))
                for tid, e in heads
                if first[tid].label is None or first[tid].confidence == "low"
            ]
            second = await judge(provider, unclear, BATCH_SIZE[2], used)
            kept = {tid: a if a.label is not None else first[tid] for tid, a in second.items()}
            report(f"After pass 2 (the text of {len(unclear)} unclear emails)", first | kept, show_wrong=args.wrong)
    except LlmError as exc:
        print(f"Stopped: {type(exc).__name__}", file=sys.stderr)
        return 1
    print("\n" + ", ".join(f"{k}: {v}" for k, v in used.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
