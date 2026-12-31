"""Putting emails into as few AI calls as the limits allow. Pure."""

from __future__ import annotations

from collections.abc import Sequence

__all__ = ["pack"]


def pack(sizes: Sequence[int], *, most: int, budget: int | None = None, alone: Sequence[bool] = ()) -> list[list[int]]:
    """Positions of ``sizes`` in groups of at most ``most``, whose sizes add up to at most ``budget``. Every
    position is in exactly one group: one bigger than the budget, or marked ``alone``, gets a group of its own."""
    groups: list[list[int]] = []
    current: list[int] = []
    apart: list[list[int]] = []
    used = 0
    for i, size in enumerate(sizes):
        if alone and alone[i]:
            apart.append([i])
            continue
        if current and (len(current) >= most or (budget is not None and used + size > budget)):
            groups.append(current)
            current, used = [], 0
        current.append(i)
        used += size
    if current:
        groups.append(current)
    return groups + apart
