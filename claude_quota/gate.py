"""The run/wait decision.

Exit codes of `claude-quota gate`: 0 = may run, 1 = wait, 2 = no usable data.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from . import curve
from .store import Record, last_ok

RUN, WAIT, NO_DATA = 0, 1, 2

DEFAULT_MAX_5H = 80.0     # % of the 5 h window at or above which the gate says wait
DEFAULT_MARGIN = 2.0      # percentage points allowed above the curve
DEFAULT_MAX_AGE_MIN = 60.0
HARD_CEILING = 98.0       # weekly usage is never allowed to be planned beyond this %


@dataclass
class Decision:
    code: int
    reason: str


def _pct(fraction: float) -> float:
    return round(fraction * 100.0, 6)   # rounded so that 0.57 * 100 compares equal to 57


def decide(records: List[Record], now: float, max_5h: float = DEFAULT_MAX_5H, kind: str = "linear",
           margin: float = DEFAULT_MARGIN, max_age_min: float = DEFAULT_MAX_AGE_MIN) -> Decision:
    """Decide from the history alone; nothing is measured here.

    wait if the 5 h usage is >= max_5h, or the weekly usage is > min(HARD_CEILING, curve(now) + margin).
    no data if there is no usable measurement, the last one is older than max_age_min, or the weekly window has
    reset since it was taken. If the 5 h window has reset since the measurement, its usage counts as 0.
    """
    rec = last_ok(records)
    if rec is None:
        return Decision(NO_DATA, "no usable measurement in the history; run `claude-quota measure` first")
    age_min = (now - rec.ts) / 60.0
    if age_min > max_age_min:
        return Decision(NO_DATA, "last measurement is %.0f min old (maximum %g min)" % (age_min, max_age_min))
    if rec.reset_7d <= now:
        return Decision(NO_DATA, "the weekly window reset after the last measurement; measure again")

    week_start = rec.reset_7d - curve.WEEK_S
    u7 = _pct(rec.util_7d)
    exp, label = curve.expected(kind, records, week_start, now)
    ceiling = min(HARD_CEILING, exp + margin)
    hours_left = (rec.reset_7d - now) / 3600.0
    weekly = "weekly usage %.1f %%, ceiling %.1f %% (%s %.1f %% + margin %g, cap %g %%), %.1f h to reset" % (
        u7, ceiling, label, exp, margin, HARD_CEILING, hours_left)
    if round(u7, 6) > round(ceiling, 6):
        return Decision(WAIT, weekly + ": above the ceiling")

    if rec.util_5h is not None and rec.reset_5h is not None:
        expired = rec.reset_5h <= now
        u5 = 0.0 if expired else _pct(rec.util_5h)
        note = " (window reset since the measurement)" if expired else ""
        if u5 >= max_5h:
            return Decision(WAIT, "5 h window at %.1f %%, limit %g %%%s" % (u5, max_5h, note))
        return Decision(RUN, "5 h window at %.1f %% (limit %g %%)%s; %s" % (u5, max_5h, note, weekly))
    return Decision(RUN, "no 5 h figure in the measurement; " + weekly)
