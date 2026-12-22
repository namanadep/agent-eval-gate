"""The few statistics the reports need, written out so they can be explained."""

import math
import random
from collections.abc import Sequence


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for k successes in n trials. Behaves well near 0 and 1."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    scale = 1 + z * z / n
    return max(0.0, (centre - margin) / scale), min(1.0, (centre + margin) / scale)


def cluster_bootstrap(
    clusters: Sequence[Sequence[float]], rounds: int = 2000, seed: int = 7
) -> tuple[float, float]:
    """95% interval for a mean. Resamples whole scenarios, since their trials are related."""
    if not clusters:
        return 0.0, 1.0
    rng = random.Random(seed)
    totals = [(sum(c), len(c)) for c in clusters]
    means = []
    for _ in range(rounds):
        picked = rng.choices(totals, k=len(totals))
        means.append(sum(s for s, _ in picked) / sum(n for _, n in picked))
    means.sort()
    return means[int(0.025 * rounds)], means[int(0.975 * rounds) - 1]


def percentile(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)] if ordered else 0.0


def agreement(a: Sequence[bool], b: Sequence[bool]) -> dict:
    """Raw agreement, Cohen's kappa and the confusion matrix. a is the judge, b the labeller."""
    if len(a) != len(b) or not a:
        raise ValueError("need two label lists of the same non-zero length")
    n = len(a)
    pairs = list(zip(a, b, strict=True))
    matrix = {
        "judge_pass_label_pass": sum(x and y for x, y in pairs),
        "judge_pass_label_fail": sum(x and not y for x, y in pairs),
        "judge_fail_label_pass": sum(y and not x for x, y in pairs),
        "judge_fail_label_fail": sum(not x and not y for x, y in pairs),
    }
    observed = sum(x == y for x, y in pairs) / n
    chance = (sum(a) * sum(b) + (n - sum(a)) * (n - sum(b))) / n**2
    # If both sides give one identical label to everything, kappa is undefined, not perfect.
    kappa = None if chance == 1 else (observed - chance) / (1 - chance)
    return {"n": n, "agreement": observed, "kappa": kappa, "matrix": matrix}
