"""Classification: the ``done`` rule, result checks, rules text (guide section 10.3). Pure."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from app.domain.grouping import IGNORED_LABEL, to_label_view
from app.domain.models import (
    Category,
    ClassificationRules,
    ClassifyItem,
    ClassifyPartition,
    ClassifyValidation,
    GmailLabel,
    GmailThread,
    GroupingSettings,
)
from app.domain.text import last_message_text, remove_signature, split_quoted
from app.runner.base import MAX_THREADS_PER_RUN

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

__all__ = [
    "SKIP_CLASSIFY_LABELS",
    "chunk_threads",
    "classify_label_names",
    "is_done_text",
    "partition_for_classify",
    "render_rules_text",
    "validate_classify_result",
]

MAX_LABEL_CHARS = 100
#: Threads carrying one of these labels are never classified, by classify and classify-all: another workflow
#: archives them, or the owner ignored them.
SKIP_CLASSIFY_LABELS: frozenset[str] = frozenset({"hierarchified-to-archive", IGNORED_LABEL})
_BAD_LABEL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def is_done_text(text: str) -> bool:
    """True when the message is exactly ``done`` in any capitalisation.

    Quoted history and the signature are removed first, so ``done`` followed by a quote still
    matches. ``done.``, ``all done`` and an empty body do not.
    """
    new_text, _quoted = split_quoted(text)
    return remove_signature(new_text).strip().lower() == "done"


def partition_for_classify(threads: Sequence[GmailThread], *, archive_done: bool) -> ClassifyPartition:
    """Split Uncategorized threads into those the app archives (the newest message is only ``done``) and the rest.

    Needs threads read with ``full=True``. Whoever wrote the newest message does not matter.
    """
    to_archive: list[str] = []
    to_classify: list[str] = []
    for thread in threads:
        if not thread.messages:
            continue
        if archive_done and is_done_text(last_message_text(thread)):
            to_archive.append(thread.id)
        else:
            to_classify.append(thread.id)
    return ClassifyPartition(to_archive=tuple(to_archive), to_classify=tuple(to_classify))


def chunk_threads(thread_ids: Sequence[str], size: int = MAX_THREADS_PER_RUN) -> list[list[str]]:
    """Split into runs of at most ``size`` threads, dropping repeated IDs and keeping order."""
    if size < 1:
        raise ValueError("size must be at least 1")
    unique = list(dict.fromkeys(thread_ids))
    return [unique[i : i + size] for i in range(0, len(unique), size)]


def _valid_new_name(name: str, settings: GroupingSettings) -> bool:
    if not name or len(name) > MAX_LABEL_CHARS or _BAD_LABEL_CHARS.search(name):
        return False
    if settings.ai_prefix and name.startswith(settings.ai_prefix):
        return False
    return to_label_view(GmailLabel(id="", name=name, type="user"), settings)[2]


def validate_classify_result(
    items: Sequence[ClassifyItem],
    *,
    thread_ids: Collection[str],
    labels: Sequence[GmailLabel],
    settings: GroupingSettings,
    allow_new_labels: bool,
) -> ClassifyValidation:
    """Check a classify result. Reasons: ``unknown_thread``, ``duplicate``, ``unknown_label``, ``invalid_label``.

    A label must be an existing base label (matched ignoring case, the stored spelling is used) or,
    with ``allow_new_labels``, a valid new name. The first item for a thread wins.
    """
    base_labels: dict[str, str] = {}
    system_names: set[str] = set()
    for label in labels:
        if label.type == "system":
            system_names.add(label.name.casefold())
            continue
        is_ai, base, groupable = to_label_view(label, settings)
        if groupable and not is_ai:
            base_labels.setdefault(base.casefold(), base)
    known = set(thread_ids)
    seen: set[str] = set()
    new_names: dict[str, str] = {}
    accepted: list[tuple[str, str]] = []
    rejected: list[tuple[str, str]] = []
    for item in items:
        if item.thread_id not in known:
            rejected.append((item.thread_id, "unknown_thread"))
            continue
        if item.thread_id in seen:
            rejected.append((item.thread_id, "duplicate"))
            continue
        if _BAD_LABEL_CHARS.search(item.label):
            rejected.append((item.thread_id, "invalid_label"))
            continue
        name = " ".join(item.label.split())
        folded = name.casefold()
        if folded in base_labels:
            seen.add(item.thread_id)
            accepted.append((item.thread_id, base_labels[folded]))
        elif not allow_new_labels:
            rejected.append((item.thread_id, "unknown_label" if name else "invalid_label"))
        elif folded in system_names or not _valid_new_name(name, settings):
            rejected.append((item.thread_id, "invalid_label"))
        else:
            seen.add(item.thread_id)
            canonical = new_names.setdefault(folded, name)
            accepted.append((item.thread_id, canonical))
    return ClassifyValidation(accepted=tuple(accepted), rejected=tuple(rejected), create_base=tuple(new_names.values()))


def classify_label_names(labels: Sequence[GmailLabel], settings: GroupingSettings) -> list[str]:
    """Every label Claude may choose: the groupable base labels (no AI ``?labels``, no excluded ones such as
    ``priority:``), in the owner's saved order, the rest alphabetically ignoring case."""
    names = {
        base: None
        for is_ai, base, groupable in (to_label_view(x, settings) for x in labels if x.type == "user")
        if groupable and not is_ai
    }
    order = {name.casefold(): i for i, name in enumerate(settings.label_order)}
    return sorted(names, key=lambda n: (order.get(n.casefold(), len(order)), n.casefold()))


def render_rules_text(rules: ClassificationRules, label_names: Sequence[str] | None = None) -> str:
    """The rules as plain text, for the preview on the Classification page and ``JobSpec.rules.text``.

    With ``label_names`` (see ``classify_label_names``) every one of those labels is listed, with what the owner
    wrote about it (description, keywords, examples) or its name alone, so Claude can always choose. Without,
    only the saved categories are listed.
    """
    lines = ["Classify each email into exactly one of the categories below."]
    if rules.general.strip():
        lines += ["", "General instructions:", rules.general.strip()]
    lines += ["", "Categories:"]
    saved = {c.label.casefold(): c for c in rules.categories}
    categories = (
        list(rules.categories)
        if label_names is None
        else [
            saved.get(n.casefold()) or Category(label=n, description="", keywords=(), examples=()) for n in label_names
        ]
    )
    if not categories:
        lines.append("(none defined)")
    bare = False
    for category in categories:
        entry = f"- {category.label}"
        if category.description.strip():
            entry += f": {category.description.strip()}"
        lines.append(entry)
        if category.keywords:
            lines.append("  Keywords: " + ", ".join(category.keywords))
        for example in category.examples:
            lines.append(f"  Example: {example}")
        bare = bare or not (category.description.strip() or category.keywords or category.examples)
    lines.append("")
    if bare:
        lines.append("A category with no details after its name has none written yet: judge it by its name.")
    if rules.allow_new_labels:
        lines.append("If no category fits, you may suggest a new short label name.")
    else:
        lines.append("Use only the category labels above. If none fits, leave the email out.")
    return "\n".join(lines)
