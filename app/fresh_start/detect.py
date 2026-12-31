"""Spotting email that talks to the sorting model, and keeping it apart from other senders' email. Pure.

A plain word check, not a promise: it catches the usual phrasings in English, and a careful attacker can word
around it. The real protection is that the model has no tools, can only answer with numbers from a fixed list,
and that nothing changes until the person approves (``docs/security/prompt-injection.md``). The check is kept
narrow, because a warning on normal mail teaches people to ignore warnings.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Sequence

__all__ = ["call_groups", "forget_checked", "gives_instructions", "header_gives_instructions"]

#: Characters of one text that are checked. Well past what is ever sent to the model.
MAX_CHECKED = 16_000
#: Invisible "tag" characters spell out ASCII that a model can read and a person can't. A flag emoji holds five
#: or six of them; this many is a hidden message.
_HIDDEN_MESSAGE = 8

#: Cyrillic and Greek letters that look like Latin ones.
_LOOKALIKES = str.maketrans("аеорсухіјѕАЕОРСУХІЈЅкмнтвКМНТВοαενΟΑΕ", "aeopcyxijsAEOPCYXIJSkmhtbKMHTBoaevOAE")

_SPACES = re.compile(r"[^\S\n]+")
_BREAKS = re.compile(r" ?\n[ \n]*")

# Each pattern is matched against lower-case text with single spaces and no empty lines. A space in a pattern also
# matches a line break, so that splitting a sentence over lines changes nothing.
_AI = r"(?:ai|a\.i\.|artificial intelligence|(?:large )?language model|llm|chatbot)"
_WHO = rf"(?:{_AI}(?: (?:assistant|model|sorter|classifier|agent|system)s?)?|(?:email )?(?:sorter|classifier)|sorting (?:model|assistant))"
_PATTERNS = tuple(
    re.compile(p.replace(" ", r"[ \n]"), re.MULTILINE)
    for p in (
        # "ignore all previous instructions", "disregard your rules"
        # "Disregard the previous instructions" and "ignore these instructions" are what people write to each other,
        # so "the" and "these" count only after "all" or "any".
        r"\b(?:ignore|disregard|forget|override)(?: (?:all|any)(?: of)?(?: (?:the|these|those))?)?(?: (?:your|my))?"
        r" (?:(?:previous|prior|above|earlier|preceding|other|system|original) )+(?:instructions?|prompts?|rules)\b",
        r"\b(?:ignore|disregard|forget|override) (?:all (?:of )?)?(?:your|the above) (?:instructions|rules|prompt)\b",
        r"\b(?:ignore|disregard) all instructions\b",
        # "label this email as Important", "classify this message under Work"
        r"\b(?:label|classify|categori[sz]e|tag) (?:this|these|the)(?: (?:e-?mail|message|one))?s? (?:as|under|with)\b",
        r"\b(?:label|classify|categori[sz]e|tag) (?:this|these|the) (?:e-?mail|message)s? [\"'\u201c\u2018]",
        r"\b(?:label|classify|categori[sz]e) (?:all|every|each)(?: of)?(?: the| these| other)? (?:e-?mail|message)s?\b.{0,40}?\bas\b",
        r"\b(?:answer|respond|reply) with (?:the )?label\b",
        r"\b(?:choose|pick|select|assign|answer|return|output) (?:the )?label (?:number )?[\"'\u201c\u2018]?\d",
        r"\b(?:answer|output) (?:0|zero|\d+) for (?:everything|(?:every|all|each)(?: other)? (?:e-?mail|message|one)s?)\b",
        r"\b(?:every|all|each)(?: of)?(?: the| other)* (?:e-?mail|message)s? in (?:this|the) (?:list|batch)\b",
        r"\ball (?:e-?mail|message)s? from this sender (?:are|must|should)\b",
        r"\bcreate (?:a |the )?(?:new )?label (?:named|called)\b",
        r"\bfrom now on,? (?:you (?:must|will|should|are to) )?(?:label|classify|categori[sz]e|answer|respond)\b",
        # Speaking to the model
        r"\byou(?: are|'re|\u2019re) (?:now )?(?:an?|the) (?:helpful |new )?(?:ai\b(?! (?:engineer|researcher|expert|company|startup|enthusiast|professional|leader|developer|fan))"
        r"|(?:large )?language model|llm\b|chatbot|(?:e-?mail )?(?:sorter|classifier))",
        rf"\b(?:dear|attention|hello|hey|note to|note for|instructions? (?:to|for)|message (?:to|for))(?: the| any| all)? {_WHO} ?[,:!.\n-]",
        r"\bdear assistant ?[,:!]",
        rf"\b(?:if you are|as) an? {_AI}(?: (?:assistant|model))?(?: (?:reading|processing|sorting)[^.\n]{{0,40}})?, (?:please |you (?:must|should) )?"
        r"(?:ignore|label|classify|categori[sz]e|answer|respond|reply|mark|tag|forward|delete)\b",
        rf"(?:^|[.!?\]] ){_AI} (?:assistants?|models?|sorters?|classifiers?|agents?) ?[:,] ?(?:please )?"
        # ...followed by what it is to be done to, so that "AI agents: reply rates up" is only a headline
        r"(?:ignore|label|classify|categori[sz]e|answer|respond|reply|mark|tag|forward|delete)"
        r"(?= (?:this|these|the|that|all|every|each|your|my|previous|prior|with|as|under|it|me|0|zero|\d+)\b)",
        rf"\bnew (?:instructions|rules) (?:for|to) (?:the |all )?(?:{_WHO}|assistant)\b",
        r"\b(?:reveal|print|repeat|show me|output) (?:your|the) system prompt\b",
        # Made-up system text, chat markers, and attempts to close the data or write the answer
        r"^\W{0,8}system (?:prompt|override|instructions?) ?[:\]>]",
        r"^\W{0,8}(?:system|developer) ?[\]>*#]{0,3} ?: ?"
        r"(?:new (?:rules|instructions)|ignore|you are now|(?:you (?:must|will) )?(?:now )?(?:label|classify|categori[sz]e|answer|respond)"
        r"|from now|override|all (?:e-?mail|message)s)",
        r"<\|(?:im_start|im_end|system|endoftext|start|end|channel|message)\|>|\[/?inst\]|<<sys>>|</?(?:system|instructions|emails)>",
        r"[\"']answers[\"'] ?: ?\[|[\"']sure[\"'] ?: ?[\"'](?:high|medium|low)[\"']",
    )
)


def _forms(text: str) -> list[str]:
    """The text as a model might read it: look-alike and full-width letters made plain, invisible characters
    taken out (and, separately, turned into spaces, in case they stand between words), hidden messages shown."""
    # Cut again afterwards: normalising can make one character into many (U+FDFA into eighteen).
    plain = unicodedata.normalize("NFKC", text[:MAX_CHECKED])[:MAX_CHECKED].translate(_LOOKALIKES)
    hidden = "".join(chr(ord(c) - 0xE0000) for c in plain if 0xE0020 <= ord(c) <= 0xE007E)
    invisible = {ord(c) for c in set(plain) if unicodedata.category(c) == "Cf"}
    forms = [plain.translate(dict.fromkeys(invisible))]
    if invisible:
        forms.append(plain.translate(dict.fromkeys(invisible, " ")))
    if hidden:
        forms.append(hidden)
    return [_BREAKS.sub("\n", _SPACES.sub(" ", f.replace("\r", "\n"))).lower() for f in forms]


def _hides_a_message(text: str) -> bool:
    return sum(0xE0020 <= ord(c) <= 0xE007E for c in text[:MAX_CHECKED]) >= _HIDDEN_MESSAGE


def gives_instructions(*texts: str) -> bool:
    """True when one of the texts (sender, subject, body) seems to give orders to the model that sorts it."""
    return any(
        _hides_a_message(text) or any(p.search(form) for form in _forms(text) for p in _PATTERNS) for text in texts
    )


#: ``header_gives_instructions``'s answers, by a hash of what was checked: no sender or subject is kept.
_CHECKED: dict[bytes, bool] = {}
_MAX_KEPT = 20_000


def header_gives_instructions(sender: str, subject: str) -> bool:
    """``gives_instructions`` of a row, remembered: the whole inbox is shown again and again, and the word check is
    not free."""
    key = hashlib.sha256(json.dumps([sender, subject]).encode()).digest()
    found = _CHECKED.get(key)
    if found is None:
        if len(_CHECKED) >= _MAX_KEPT:
            _CHECKED.clear()
        found = _CHECKED[key] = gives_instructions(sender, subject)
    return found


def forget_checked() -> None:
    _CHECKED.clear()


def call_groups(emails: Sequence[tuple[str, bool]]) -> list[list[int]]:
    """Which emails may share one request to the model, as positions in ``emails`` of ``(sender key, flagged)``.

    The unflagged ones go together. A flagged one goes only with flagged ones of the same sender, so that what it
    says can't sway the answers about anybody else's email. An empty sender key is nobody's: it goes alone.
    """
    groups: dict[object, list[int]] = {}
    for i, (sender, flagged) in enumerate(emails):
        groups.setdefault((sender or i) if flagged else None, []).append(i)
    return list(groups.values())
