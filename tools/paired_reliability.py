"""Offline, paired comparison of two classifications against known labels."""

from collections import defaultdict
from random import Random


_CLASSES = frozenset("ASRTPMND")


def _mcnemar(improved, worsened):
    """Exact two-sided binomial test on discordant pairs."""
    n = improved + worsened
    if improved == worsened:
        return 1.0
    term = tail = 1
    for k in range(1, min(improved, worsened) + 1):
        term = term * (n - k + 1) // k
        tail += term
    return (2 * tail) / (1 << n)


def _ci95(values):
    """Nearest-rank 2.5th and 97.5th percentiles of integer net counts."""
    values.sort()
    n = len(values)
    return [values[(n - 1) // 40], values[(39 * n - 1) // 40]]


def stratified(rows, *, draws=5000, seed=314):
    """Compare after minus before on eligible, independently labelled games.

    Supply (appid, group, current, before, after, truth) once per game.
    Utility awards one point per correction and subtracts two per newly
    incorrect classification, both relative to current. Each bootstrap
    replicate samples the original number of games per group with replacement.
    Empty input gives zero counts and undefined (None) intervals and p-value.
    The exact McNemar tail is returned as a float. A 0.0 indicates underflow.
    Invalid rows, duplicate IDs or invalid draw/seed settings raise ValueError.
    """
    if type(draws) is not int or draws <= 0 or type(seed) is not int:
        raise ValueError("draws must be a positive integer and seed an integer")
    seen = set()
    groups = defaultdict(list)
    improved = worsened = utility = 0
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 6:
            raise ValueError("expected (appid, group, current, before, after, truth)")
        appid, group, current, before, after, truth = row
        if type(appid) is not int or appid <= 0 or appid in seen:
            raise ValueError("each appid must be a unique positive integer")
        if not isinstance(group, str) or not group.strip():
            raise ValueError("group must be a nonempty string")
        if any(not isinstance(c, str) or c not in _CLASSES for c in row[2:]):
            raise ValueError("current, before, after and truth must each be in ASRTPMND")
        seen.add(appid)
        hit = (after == truth) - (before == truth)
        score = hit * (2 if current == truth else 1)
        groups[group].append((hit, score))
        improved += hit > 0
        worsened += hit < 0
        utility += score

    sizes = {g: len(groups[g]) for g in sorted(groups)}
    rng = Random(seed)
    hits, scores = [], []
    if seen:
        # Sorting makes fixed-seed resampling independent of input order.
        strata = [sorted(groups[g]) for g in sizes]
        for _ in range(draws):
            hit = score = 0
            for pairs in strata:
                for h, s in rng.choices(pairs, k=len(pairs)):
                    hit += h
                    score += s
            hits.append(hit)
            scores.append(score)

    return {
        "n": len(seen), "groups": sizes, "draws": draws, "seed": seed,
        "improved": improved, "worsened": worsened,
        "hit_delta": improved - worsened, "hit_ci95": _ci95(hits) if seen else None,
        "utility_delta": utility, "utility_ci95": _ci95(scores) if seen else None,
        "mcnemar_p": _mcnemar(improved, worsened) if seen else None,
    }
