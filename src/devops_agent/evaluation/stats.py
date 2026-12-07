from __future__ import annotations

import math

Z95 = 1.959963984540054


def wilson_interval(passed: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    if n <= 0:
        return None
    phat = min(1.0, max(0.0, passed / n))
    denom = 1.0 + z * z / n
    centre = (phat + z * z / (2 * n)) / denom
    margin = z * math.sqrt(phat * (1 - phat) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def _normal_cdf(value: float) -> float:
    return 0.5 * (1.0 + math.erf(value / math.sqrt(2.0)))


def two_proportion_p(p1: float, n1: int, p2: float, n2: int) -> float | None:
    if n1 <= 0 or n2 <= 0:
        return None
    pooled = (p1 * n1 + p2 * n2) / (n1 + n2)
    variance = pooled * (1 - pooled) * (1 / n1 + 1 / n2)
    if variance <= 0:
        return None
    z = abs(p1 - p2) / math.sqrt(variance)
    return max(0.0, min(1.0, 2 * (1 - _normal_cdf(z))))


def is_significant(p1: float, n1: int, p2: float, n2: int, alpha: float = 0.05) -> bool | None:
    p_value = two_proportion_p(p1, n1, p2, n2)
    if p_value is None:
        return None
    return p_value < alpha
