"""Text and JSON output: time zones, status lines and the per-day history table."""
from __future__ import annotations

import datetime as dt
from typing import List, Optional

from . import curve
from .store import Record


def get_tz(name: Optional[str]):
    """A tzinfo for an IANA name, or None for the system zone. Raises ValueError for an unknown name."""
    if not name:
        return None
    try:
        import zoneinfo
        return zoneinfo.ZoneInfo(name)
    except Exception as e:   # ZoneInfoNotFoundError, ValueError for malformed keys, missing tzdata
        raise ValueError("unknown time zone %r (%s)" % (name, type(e).__name__))


def localize(ts: float, tz) -> dt.datetime:
    """Aware datetime for an epoch time in `tz`, or in the system zone (with the right DST for that instant)."""
    if tz is None:
        return dt.datetime.fromtimestamp(ts).astimezone()
    return dt.datetime.fromtimestamp(ts, tz)


def fmt_time(ts: Optional[float], tz) -> str:
    return "-" if ts is None else localize(ts, tz).strftime("%Y-%m-%d %H:%M")


def fmt_pct(fraction: Optional[float]) -> str:
    return "-" if fraction is None else "%.1f %%" % (fraction * 100.0)


def _ago(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    return "%d min ago" % minutes if minutes < 120 else "%.1f h ago" % (minutes / 60.0)


def record_text(rec: Record, tz, now: float) -> str:
    """Human-readable lines for one measurement."""
    lines = ["Measured:   %s (%s)" % (fmt_time(rec.ts, tz), _ago(now - rec.ts)),
             "5 h window: %s, resets %s" % (fmt_pct(rec.util_5h), fmt_time(rec.reset_5h, tz)),
             "7 d window: %s, resets %s" % (fmt_pct(rec.util_7d), fmt_time(rec.reset_7d, tz))]
    if rec.cost_usd is not None:
        lines.append("Cost:       %.5f USD" % rec.cost_usd)
    return "\n".join(lines)


def record_json(rec: Record, now: float) -> dict:
    d = rec.to_dict()
    d["age_min"] = round((now - rec.ts) / 60.0, 1)
    return d


def history_table(records: List[Record], tz, now: float, max_weeks: int = 8) -> str:
    """Closing usage (%, highest weekly usage seen) of each day, one row per week, plus the curve used by `gate`."""
    by_week = curve.weeks(records)
    if not by_week:
        return "No usable measurements in the history."
    keys = list(by_week)[-max_weeks:]
    last_start = keys[-1] - curve.WEEK_S
    names = [localize(last_start + d * curve.DAY_S, tz).strftime("%a") for d in range(7)]
    out = ["%-17s %s" % ("Week start", " ".join("%4s" % n for n in names))]
    for key in keys:
        start = key - curve.WEEK_S
        cells = " ".join("%4s" % ("-" if v is None else "%.0f" % v) for v in by_week[key])
        out.append("%-17s %s%s" % (fmt_time(start, tz), cells, "  (in progress)" if key > now else ""))
    points, used = curve.history_points(records, now)
    if points is None:
        out.append("%-17s %s  (linear: %d complete weeks, %d needed for the history curve)" % (
            "curve", " ".join("%4.0f" % p for p in curve.linear_points()), len(used), curve.WEEKS_MIN))
    else:
        out.append("%-17s %s  (mean of %d weeks)" % ("curve", " ".join("%4.0f" % p for p in points), len(used)))
    return "\n".join(out)
