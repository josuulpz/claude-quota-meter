"""Expected weekly usage: a straight line, or the average of your own past weeks.

Units: usage in percentage points of the weekly limit (0..100); times in epoch seconds; the week is 7 blocks of
exactly 24 h counted from `reset - 7 days` (no daylight-saving adjustment, so every block has the same length).
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .store import Record

DAY_S = 86400.0
WEEK_S = 7 * DAY_S
WEEKS_MAX = 8      # most recent complete weeks averaged by the history curve
WEEKS_MIN = 3      # fewer complete weeks than this and the history curve falls back to the straight line


def week_key(reset: float) -> int:
    """Group measurements of the same week: reset times are rounded to the nearest minute."""
    return int(round(reset / 60.0)) * 60


def linear_points() -> List[float]:
    """Closing value of each of the 7 days on a straight line from 0 to 100."""
    return [100.0 * (k + 1) / 7 for k in range(7)]


def linear_value(week_start: float, now: float) -> float:
    return max(0.0, min(100.0, 100.0 * (now - week_start) / WEEK_S))


def closings(records: List[Record], reset: float) -> List[Optional[float]]:
    """Closing usage of each day of the week ending at `reset`: the highest weekly usage seen in that 24 h block.

    None for a day without measurements.
    """
    key = week_key(reset)
    start = key - WEEK_S
    result: List[Optional[float]] = [None] * 7
    for r in records:
        if not r.has_usage() or week_key(r.reset_7d) != key:
            continue
        k = int((r.ts - start) // DAY_S)
        pct = r.util_7d * 100.0
        if 0 <= k < 7 and (result[k] is None or pct > result[k]):
            result[k] = pct
    return result


def weeks(records: List[Record]) -> Dict[int, List[Optional[float]]]:
    """Closings of every week that has at least one measurement, keyed by week_key(reset), oldest first."""
    keys = sorted({week_key(r.reset_7d) for r in records if r.has_usage()})
    return {k: closings(records, k) for k in keys}


def history_points(records: List[Record], now: float) -> Tuple[Optional[List[float]], List[int]]:
    """(points, week keys used). points is None when there are fewer than WEEKS_MIN complete weeks.

    A complete week has ended before `now` and has a measurement on each of its 7 days. Points are the mean closing of
    each day over the last WEEKS_MAX complete weeks, never decreasing.
    """
    complete = [(k, c) for k, c in weeks(records).items() if k <= now and all(v is not None for v in c)]
    complete = complete[-WEEKS_MAX:]
    keys = [k for k, _ in complete]
    if len(complete) < WEEKS_MIN:
        return None, keys
    points = [sum(c[d] for _, c in complete) / len(complete) for d in range(7)]
    for d in range(1, 7):
        points[d] = max(points[d], points[d - 1])
    return points, keys


def value(points: List[float], week_start: float, now: float) -> float:
    """Expected usage at `now`: rises linearly inside each 24 h block from the previous day's closing to its own."""
    elapsed = now - week_start
    k = int(elapsed // DAY_S)
    if k < 0:
        return 0.0
    if k > 6:
        return points[6]
    previous = points[k - 1] if k > 0 else 0.0
    return previous + (points[k] - previous) * (elapsed - k * DAY_S) / DAY_S


def expected(kind: str, records: List[Record], week_start: float, now: float) -> Tuple[float, str]:
    """(expected usage in %, label) for `kind` in {"linear", "history"}; history falls back to linear and says so."""
    if kind == "history":
        points, keys = history_points(records, now)
        if points is not None:
            return value(points, week_start, now), "history curve of %d weeks" % len(keys)
        return (linear_value(week_start, now),
                "linear curve (history has %d complete weeks, %d needed)" % (len(keys), WEEKS_MIN))
    return linear_value(week_start, now), "linear curve"
