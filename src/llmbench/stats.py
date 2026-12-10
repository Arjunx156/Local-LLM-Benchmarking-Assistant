"""The little statistics needed to avoid over-reading a small benchmark."""

from __future__ import annotations

import random
from collections.abc import Sequence
from math import sqrt

_Z = 1.96  # 95%


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def wilson(p: float, n: int) -> tuple[float, float]:
    """A 95% range for an average score p over n tasks.

    Unlike resampling, this stays wide when every answer is right or every answer is wrong.
    Part marks vary less than right-or-wrong ones, so for those it errs on the wide side.
    """
    z2 = _Z * _Z
    middle = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = _Z / (1 + z2 / n) * sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    return max(0.0, middle - half), min(1.0, middle + half)


def interval(groups: Sequence[Sequence[float]]) -> tuple[float, float] | None:
    """A 95% range for the average of several suite scores, each suite counting the same.

    Combines the suites' own ranges with Newcombe's square-and-add method.
    """
    groups = [g for g in groups if g]
    if not groups:
        return None
    below = above = 0.0
    for g in groups:
        p = mean(g)
        low, high = wilson(p, len(g))
        below += (p - low) ** 2
        above += (high - p) ** 2
    centre, k = mean([mean(g) for g in groups]), len(groups)
    return max(0.0, centre - sqrt(below) / k), min(1.0, centre + sqrt(above) / k)


def paired_p(first: Sequence[float], second: Sequence[float], rounds: int = 5000) -> float:
    """How often a gap this large would appear by chance between two equally good models.

    A sign-flip test on tasks both models answered. Exact for up to 14 differing tasks.
    """
    gaps = [a - b for a, b in zip(first, second, strict=True) if a != b]
    if not gaps:
        return 1.0
    seen = abs(sum(gaps)) - 1e-9
    if len(gaps) <= 14:
        hits = sum(
            abs(sum(g if mask >> i & 1 else -g for i, g in enumerate(gaps))) >= seen
            for mask in range(2 ** len(gaps))
        )
        return hits / 2 ** len(gaps)
    rng = random.Random(0)
    hits = sum(
        abs(sum(g if rng.random() < 0.5 else -g for g in gaps)) >= seen for _ in range(rounds)
    )
    return (hits + 1) / (rounds + 1)


def holm(p_values: Sequence[float]) -> list[float]:
    """Correct for making several comparisons at once."""
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    fixed, running = [0.0] * len(p_values), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, p_values[i] * (len(p_values) - rank)))
        fixed[i] = running
    return fixed
