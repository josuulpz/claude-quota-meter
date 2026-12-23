"""Measurement records and the on-disk history.

Units: utilizations are stored as fractions (0..1), exactly as the CLI reports them; reset times are epoch seconds
(UTC); costs are USD. The history is a JSON Lines file with one record per attempt, failures included.
"""
from __future__ import annotations

import dataclasses
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

HISTORY_NAME = "history.jsonl"
LATEST_NAME = "latest.json"


@dataclass
class Record:
    ts: float                          # when the measurement was taken (epoch seconds)
    ok: bool                           # True only if usage data was read
    util_5h: Optional[float] = None    # fraction 0..1 of the 5 h window
    reset_5h: Optional[float] = None   # epoch seconds
    util_7d: Optional[float] = None    # fraction 0..1 of the weekly window
    reset_7d: Optional[float] = None   # epoch seconds
    cost_usd: Optional[float] = None
    error: Optional[str] = None        # why the measurement failed (ok is False)

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Record":
        """Build a record from a dict, raising ValueError if it does not look like one."""
        if not isinstance(d, dict):
            raise ValueError("record is not an object")
        ts = d.get("ts")
        if isinstance(ts, bool) or not isinstance(ts, (int, float)):
            raise ValueError("record has no numeric ts")
        rec = cls(ts=float(ts), ok=bool(d.get("ok")))
        for name in ("util_5h", "reset_5h", "util_7d", "reset_7d", "cost_usd"):
            v = d.get(name)
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
                raise ValueError("field %s is not a number" % name)
            setattr(rec, name, None if v is None else float(v))
        err = d.get("error")
        rec.error = None if err is None else str(err)
        return rec

    def has_usage(self) -> bool:
        """True if the record carries both weekly values needed to compare against a curve."""
        return self.ok and self.util_7d is not None and self.reset_7d is not None


def data_dir(override: Optional[str] = None) -> Path:
    """Directory holding the history: --data-dir, $CLAUDE_QUOTA_DIR, $XDG_STATE_HOME/claude-quota or ~/.local/state/claude-quota."""
    if override:
        return Path(override).expanduser()
    env = os.environ.get("CLAUDE_QUOTA_DIR")
    if env:
        return Path(env).expanduser()
    state = os.environ.get("XDG_STATE_HOME")
    base = Path(state).expanduser() if state else Path.home() / ".local" / "state"
    return base / "claude-quota"


def append(rec: Record, directory: Path) -> None:
    """Append `rec` to the history (one single write) and atomically rewrite latest.json."""
    directory.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(rec.to_dict(), ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(str(directory / HISTORY_NAME), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)
    tmp = directory / ("%s.%d.tmp" % (LATEST_NAME, os.getpid()))
    try:
        tmp.write_text(json.dumps(rec.to_dict(), ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(str(tmp), str(directory / LATEST_NAME))
    finally:
        if tmp.exists():
            tmp.unlink()


def load(directory: Path) -> List[Record]:
    """All valid records, oldest first. A missing file gives an empty list; unreadable lines are skipped."""
    path = directory / HISTORY_NAME
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return []
    records = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            records.append(Record.from_dict(json.loads(line)))
        except ValueError:
            continue
    records.sort(key=lambda r: r.ts)
    return records


def last_ok(records: List[Record]) -> Optional[Record]:
    """The most recent record that carries weekly usage, or None."""
    for rec in reversed(records):
        if rec.has_usage():
            return rec
    return None
