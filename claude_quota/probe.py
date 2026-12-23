"""Take one measurement by running a minimal `claude -p` call and reading its `rate_limit_event`.

The event is emitted by the Claude Code CLI with `--output-format stream-json --verbose`. Its format is not a
documented, stable interface, so everything is validated and any surprise becomes a ProbeError with a clear message.
Expected shape (only these fields are read)::

    {"type": "rate_limit_event",
     "rate_limit_info": {"unifiedWindows": {
         "five_hour": {"utilization": 0.42, "resetsAt": 1800003600},
         "seven_day": {"utilization": 0.18, "resetsAt": 1800172800}}}}

`utilization` is a fraction (0..1) and `resetsAt` is epoch seconds.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import time
from typing import Optional, Tuple

from .store import Record

DEFAULT_TIMEOUT_S = 120.0
PROMPT = "Reply only: OK"


class ProbeError(Exception):
    """The measurement could not be taken; the message says why."""


def build_command(claude_bin: str) -> list:
    """Minimal, cheap call: one turn, no tools, no MCP servers, no hooks, nothing persisted."""
    return [claude_bin, "-p", PROMPT, "--model", "haiku", "--max-turns", "1",
            "--no-session-persistence", "--tools", "", "--setting-sources", "user",
            "--settings", '{"disableAllHooks": true}', "--strict-mcp-config",
            "--output-format", "stream-json", "--verbose"]


def _number(window: dict, key: str, name: str, low: float, high: float) -> float:
    value = window.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProbeError("rate_limit_event: %s.%s is missing or not a number (the CLI output format may have changed)"
                         % (name, key))
    if not low <= value <= high:
        raise ProbeError("rate_limit_event: %s.%s = %r is outside the expected range %g..%g (the CLI output format may "
                         "have changed)" % (name, key, value, low, high))
    return float(value)


def parse_stream(text: str) -> Tuple[dict, Optional[float]]:
    """Read the stream-json output; return ({window: {utilization, resetsAt}}, cost_usd or None).

    Raises ProbeError if there is no usable rate_limit_event.
    """
    event = None
    cost = None
    lines = bad = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        lines += 1
        try:
            d = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if not isinstance(d, dict):
            bad += 1
            continue
        if d.get("type") == "rate_limit_event":
            event = d
        elif d.get("type") == "result":
            c = d.get("total_cost_usd")
            if isinstance(c, (int, float)) and not isinstance(c, bool):
                cost = float(c)
    if event is None:
        if lines == 0:
            raise ProbeError("claude produced no output")
        if bad == lines:
            raise ProbeError("claude output is not stream-json (%d unparsable lines)" % bad)
        raise ProbeError("no rate_limit_event in the output (%d lines, %d unparsable); this CLI version may not emit it, "
                         "or the account has no subscription limits" % (lines, bad))
    info = event.get("rate_limit_info")
    windows = info.get("unifiedWindows") if isinstance(info, dict) else None
    if not isinstance(windows, dict):
        raise ProbeError("rate_limit_event has no rate_limit_info.unifiedWindows (the CLI output format may have changed)")
    out = {}
    for name in ("five_hour", "seven_day"):
        w = windows.get(name)
        if not isinstance(w, dict):
            raise ProbeError("rate_limit_event has no window %r (found: %s)" % (name, ", ".join(sorted(windows)) or "none"))
        out[name] = {"utilization": _number(w, "utilization", name, 0.0, 1.0),
                     "resetsAt": _number(w, "resetsAt", name, 0.0, 1e11)}
    return out, cost


def measure(claude_bin: str = "claude", timeout: float = DEFAULT_TIMEOUT_S, now: Optional[float] = None) -> Record:
    """Run the probe and return a Record. A failure is returned as a record with ok=False and `error` set."""
    ts = time.time() if now is None else now
    try:
        with tempfile.TemporaryDirectory(prefix="claude-quota-") as cwd:   # neutral cwd: no project settings are read
            proc = subprocess.run(build_command(claude_bin), stdin=subprocess.DEVNULL, capture_output=True,
                                  text=True, errors="replace", timeout=timeout, cwd=cwd)
        windows, cost = parse_stream(proc.stdout)
    except FileNotFoundError:
        return Record(ts=ts, ok=False, error="claude executable not found: %s (use --claude-bin)" % claude_bin)
    except subprocess.TimeoutExpired:
        return Record(ts=ts, ok=False, error="timeout after %g s" % timeout)
    except OSError as e:
        return Record(ts=ts, ok=False, error="could not run %s: %s" % (claude_bin, e.strerror or type(e).__name__))
    except ProbeError as e:
        return Record(ts=ts, ok=False, error=str(e))
    return Record(ts=ts, ok=True, util_5h=windows["five_hour"]["utilization"], reset_5h=windows["five_hour"]["resetsAt"],
                  util_7d=windows["seven_day"]["utilization"], reset_7d=windows["seven_day"]["resetsAt"], cost_usd=cost)
