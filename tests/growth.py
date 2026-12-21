"""Growth check: does the cost of an operation grow with the square of its input?

Seen twice in kit:behaviour-pin (pin-selftest-quadratic in 580a26a, pin-diff-quadratic in 334d31e: 100k lines took
461 s), each found by a reviewer after the fact. A wall-clock bound ("under 10 s") passes on a fast machine and on an
input that does not trigger the slow path, so it does not guard this. This helper times the operation at size n and at
factor * n and compares the two, which a slow CI runner does not change:

    linear: ratio about `factor` (4), n log n: a little above, quadratic: about factor squared (16)

`bound` (default 8, between the two) is the largest ratio that passes. Each size is timed `repeats` times and the minimum
is used (noise only adds time). With `calibrate=True` n is doubled until the operation at n takes at least `floor`
seconds (or `max_n` is reached), so a fast machine measures real work and not timer noise; an operation that stays below
`floor` even at `max_n` is accepted (it is not growing fast enough to matter).

    make(n) -> a zero-argument callable that does the work for size n (build the input outside the callable: only the
    call is timed).

`assert_not_quadratic(make, n, ...)` raises AssertionError naming the sizes, times and ratio; the message says what to do
(find the loop over the input that runs once per item of the input). Stdlib only."""
from __future__ import annotations

import time
from typing import Callable


def best_time(op: Callable[[], object], repeats: int) -> float:
    """The fastest of `repeats` runs of op, in seconds."""
    best = float("inf")
    for _ in range(repeats):
        started = time.perf_counter()
        op()
        best = min(best, time.perf_counter() - started)
    return best


def growth(make: Callable[[int], Callable[[], object]], n: int, factor: int = 4, repeats: int = 3,
           calibrate: bool = False, floor: float = 0.02, max_n: int = 200_000) -> tuple[int, float, float]:
    """(n used, seconds at n, seconds at factor * n)."""
    small = best_time(make(n), repeats)
    while calibrate and small < floor and n * 2 <= max_n:
        n *= 2
        small = best_time(make(n), repeats)
    return n, small, best_time(make(n * factor), repeats)


def assert_not_quadratic(make: Callable[[int], Callable[[], object]], n: int, what: str = "the operation", factor: int = 4,
                         repeats: int = 3, bound: float = 8.0, calibrate: bool = False, floor: float = 0.02,
                         max_n: int = 200_000) -> float:
    """Fail when the time at factor * n is more than `bound` times the time at n; returns the ratio."""
    used, small, large = growth(make, n, factor, repeats, calibrate, floor, max_n)
    ratio = large / max(small, 1e-9)
    if calibrate and small < floor:  # fast even at max_n: nothing to measure, nothing quadratic
        return ratio
    if ratio > bound:
        raise AssertionError(
            f"{what} grows faster than linearly: size {used} took {small:.3f} s, size {used * factor} took {large:.3f} s "
            f"(ratio {ratio:.1f}; linear is about {factor}, quadratic about {factor * factor}, limit {bound}). "
            "Look for a loop over the input that does work proportional to the input on every pass, and bound or "
            "window that work (kit:behaviour-pin does this with a window of lines around the first difference).")
    return ratio
