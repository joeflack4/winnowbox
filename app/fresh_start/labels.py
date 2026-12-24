"""Preset labels, and matching them to the labels a person already has. Pure.

The person's own labels always go first. A preset that means the same as one of them (by name or by one of
its other names, ignoring case, simple plurals and ``&``/``and``) gives way to it.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from app.domain.classify import classify_label_names
from app.domain.models import GmailLabel, GroupingSettings

__all__ = ["MAX_RUN_LABELS", "PRESETS", "Preset", "RunLabel", "label_key", "match_presets", "run_labels"]

#: Most labels one run offers to the model. The person's own come first, in their saved order.
MAX_RUN_LABELS = 150
_MAX_ABOUT = 200


@dataclass(frozen=True, slots=True)
class Preset:
    """A label Winnowbox can suggest. ``description`` is what the model reads to choose it."""

    key: str
    name: str
    description: str
    aliases: tuple[str, ...] = ()
    default_on: bool = False


PRESETS: tuple[Preset, ...] = (
    Preset(
        "bills",
        "Bills & invoices",
        "Money the person is asked to pay: invoices, bills, statements with an amount due, payment reminders.",
        ("Bills", "Invoices", "Payments due", "Utilities"),
        True,
    ),
    Preset(
        "receipts",
        "Receipts & orders",
        "Proof of something already bought or paid: order confirmations, receipts, refunds, renewals.",
        ("Receipts", "Orders", "Purchases", "Shopping"),
        True,
    ),
    Preset(
        "deliveries",
        "Deliveries",
        "Where a parcel is: shipped, out for delivery, delivered, ready to collect, returned.",
        ("Shipping", "Packages", "Parcels", "Tracking"),
    ),
    Preset(
        "banking",
        "Banking & money",
        "Banks, cards, savings, pensions, investments and transfers: alerts and statements with nothing to pay.",
        ("Banking", "Bank", "Finance", "Finances", "Money", "Investments"),
        True,
    ),
    Preset(
        "travel",
        "Travel",
        "Flights, trains, hotels, car hire and trip plans.",
        ("Trips", "Flights", "Hotels", "Holidays", "Vacation"),
        True,
    ),
    Preset(
        "health",
        "Health",
        "Doctors, dentists, pharmacies, test results, appointments and fitness.",
        ("Medical", "Healthcare", "Doctor", "Wellness"),
    ),
    Preset(
        "personal",
        "Family & friends",
        "Notes from people the person knows privately: family, friends, neighbours.",
        ("Family", "Friends", "Personal", "People"),
        True,
    ),
    Preset(
        "work",
        "Work",
        "Messages from colleagues and managers about projects, documents and tasks at work.",
        ("Projects", "Office", "Job"),
        True,
    ),
    Preset(
        "meetings",
        "Meetings & calendar",
        "Invitations, changes and reminders for a meeting or call at a set time.",
        ("Meetings", "Calendar", "Invites", "Appointments"),
        True,
    ),
    Preset(
        "newsletters",
        "Newsletters",
        "Regular reading the person subscribed to: articles, digests, blogs. Not mainly selling something.",
        ("News", "Newsletter", "Reading", "Digests"),
        True,
    ),
    Preset(
        "promotions",
        "Promotions",
        "Advertising from shops and services: sales, discounts, coupons, new products, upgrades.",
        ("Promos", "Marketing", "Offers", "Deals", "Ads"),
        True,
    ),
    Preset(
        "accounts",
        "Accounts & security",
        "Sign-in alerts, codes, password resets, email confirmation, changes to an account or its terms.",
        ("Accounts", "Security", "Logins", "Passwords", "OTP"),
        True,
    ),
    Preset(
        "job-search",
        "Job search",
        "Looking for a job: job alerts, recruiters, applications, interviews, offers.",
        ("Jobs", "Job hunt", "Careers", "Recruiting", "Recruiters"),
    ),
    Preset(
        "school",
        "School & courses",
        "Schools, teachers, universities, online courses and homework.",
        ("School", "Education", "Learning", "Courses", "University"),
    ),
    Preset(
        "home",
        "Home & property",
        "Rent, mortgage, landlord, repairs, estate agents and building notices.",
        ("Home", "House", "Housing", "Apartment", "Property", "Rent"),
    ),
    Preset(
        "insurance",
        "Insurance",
        "Policies, claims and cover for health, car, home or travel.",
        ("Policies",),
    ),
    Preset(
        "government",
        "Tax & government",
        "Tax returns and forms, permits, elections, councils and other public offices.",
        ("Taxes", "Tax", "Government", "Legal"),
    ),
    Preset(
        "events",
        "Events & tickets",
        "Concerts, shows, sports, festivals and local events: tickets and details of going.",
        ("Events", "Tickets", "Concerts"),
    ),
    Preset(
        "social",
        "Social & communities",
        "Social networks, forums and mailing lists: follows, likes, comments, friend requests, group posts.",
        ("Social", "Social media", "Forums", "Groups", "Mailing lists"),
        True,
    ),
    Preset(
        "notifications",
        "Notifications",
        "Automatic messages from apps and work tools: builds, servers, comments on documents, usage limits.",
        ("Alerts", "Updates", "Automated", "System", "Monitoring"),
        True,
    ),
    Preset(
        "support",
        "Customer support",
        "Replies about a help request, complaint or case the person opened.",
        ("Support", "Support tickets", "Help desk", "Customer service"),
    ),
    Preset(
        "pitches",
        "Sales pitches",
        "A stranger writing to sell a service to the person or their business, often as a personal note.",
        ("Cold email", "Pitches", "Outreach", "Cold emails"),
    ),
    Preset(
        "community",
        "Causes & clubs",
        "Charities, volunteering, donations, petitions, local clubs and faith groups.",
        ("Charity", "Donations", "Volunteering", "Causes", "Clubs", "Nonprofits"),
    ),
)

_BY_KEY = {p.key: p for p in PRESETS}


@dataclass(frozen=True, slots=True)
class RunLabel:
    """One label a run may suggest. The model knows it only by its number in the run's list."""

    name: str
    about: str = ""


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def label_key(name: str) -> str:
    """A form of ``name`` that is equal for labels meaning the same: ``Bills & Invoices`` = ``bill and invoice``."""
    words = re.findall(r"[^\W_]+", name.casefold().replace("&", " and "))
    return " ".join(_singular(w) for w in words)


def match_presets(existing: Sequence[str]) -> dict[str, str]:
    """``{preset key: the person's own label}`` for every preset the person already has a label for.

    Whole names are tried before the last part of a nested label (``Finance/Bills`` is a ``Bills``). One own
    label stands for one preset at most, and a preset's name is tried before its other names.
    """
    whole: dict[str, str] = {}
    leaf: dict[str, str] = {}
    for name in existing:
        whole.setdefault(label_key(name), name)
        if "/" in name:
            leaf.setdefault(label_key(name.rsplit("/", 1)[1]), name)
    found: dict[str, str] = {}
    taken: set[str] = set()
    for table in (whole, leaf):
        for names_of in (lambda p: (p.name,), lambda p: p.aliases):
            for preset in PRESETS:
                if preset.key in found:
                    continue
                for candidate in names_of(preset):
                    own = table.get(label_key(candidate))
                    if own is not None and own not in taken:
                        found[preset.key] = own
                        taken.add(own)
                        break
    return found


def unknown_presets(keys: Collection[str]) -> list[str]:
    return sorted(k for k in set(keys) if k not in _BY_KEY)


def run_labels(
    labels: Sequence[GmailLabel],
    settings: GroupingSettings,
    preset_keys: Collection[str],
    descriptions: Mapping[str, str] | None = None,
) -> list[RunLabel]:
    """The labels one run may suggest: the person's own first, then the presets switched on that they lack.

    Own labels follow the inbox's rules (``classify_label_names``): no ``?labels``, no ``priority:`` and other
    excluded ones. ``descriptions`` are the person's own words about a label (Classification page).
    """
    own = classify_label_names(labels, settings)
    matched = match_presets(own)
    hints = {name: _BY_KEY[key].description for key, name in matched.items()}
    said = {k.casefold(): v.strip() for k, v in (descriptions or {}).items()}
    out = [RunLabel(n, (said.get(n.casefold()) or hints.get(n, ""))[:_MAX_ABOUT]) for n in own]
    # A name already in the mailbox but never suggested (excluded, or a system label) must not come back as new.
    taken = {x.name.casefold() for x in labels}
    out += [
        RunLabel(p.name, p.description)
        for p in PRESETS
        if p.key in preset_keys and p.key not in matched and p.name.casefold() not in taken
    ]
    return out[:MAX_RUN_LABELS]
