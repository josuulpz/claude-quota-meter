"""Command line interface: measure, status, gate, history."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import List, Optional

from . import __version__, gate as gate_mod, probe, report, store


def _pct_arg(text: str) -> float:
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("%r is not a number" % text)
    if not 0.0 <= v <= 100.0:
        raise argparse.ArgumentTypeError("%r is outside 0..100" % text)
    return v


def _positive(text: str) -> float:
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("%r is not a number" % text)
    if v <= 0:
        raise argparse.ArgumentTypeError("%r must be greater than 0" % text)
    return v


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", metavar="DIR",
                        help="where the history lives (default: $CLAUDE_QUOTA_DIR, else $XDG_STATE_HOME/claude-quota, "
                             "else ~/.local/state/claude-quota)")
    common.add_argument("--tz", metavar="ZONE",
                        help="IANA time zone for displayed times (default: $CLAUDE_QUOTA_TZ, else the system zone)")

    p = argparse.ArgumentParser(prog="claude-quota", description="Measure Claude subscription usage (5 h and weekly "
                                "windows) and decide whether an automated task should run. Unofficial.")
    p.add_argument("--version", action="version", version="claude-quota " + __version__)
    sub = p.add_subparsers(dest="command", required=True, metavar="COMMAND")

    m = sub.add_parser("measure", parents=[common], help="take a measurement now and record it",
                       description="Run one minimal `claude -p` call (Haiku) and record the usage it reports. This "
                                   "spends a tiny amount of quota and OPENS the 5 h window if none is open.")
    m.add_argument("--json", action="store_true", help="print the record as JSON")
    m.add_argument("--claude-bin", metavar="PATH",
                   help="claude executable (default: $CLAUDE_QUOTA_CLAUDE_BIN, else `claude` from PATH)")
    m.add_argument("--timeout", type=_positive, default=probe.DEFAULT_TIMEOUT_S, metavar="SECONDS",
                   help="give up after this many seconds (default: %(default)g)")

    s = sub.add_parser("status", parents=[common], help="show the last measurement (measures nothing)")
    s.add_argument("--json", action="store_true", help="print the record as JSON")

    g = sub.add_parser("gate", parents=[common], help="exit 0 if a task may run, 1 if it should wait, 2 if no data",
                       description="Decide from the recorded history (nothing is measured). Exit codes: 0 = may run, "
                                   "1 = wait, 2 = no usable data (no measurement, too old, or the week has reset).")
    g.add_argument("--max-5h", type=_pct_arg, default=gate_mod.DEFAULT_MAX_5H, metavar="P",
                   help="wait if the 5 h window is at or above P %% (default: %(default)g)")
    g.add_argument("--curve", choices=("linear", "history"), default="linear",
                   help="expected weekly usage: a straight line over the week, or the mean of your last complete weeks "
                        "(default: %(default)s)")
    g.add_argument("--margin", type=_pct_arg, default=gate_mod.DEFAULT_MARGIN, metavar="P",
                   help="percentage points allowed above the curve (default: %(default)g); the ceiling never exceeds "
                        + ("%g %%%%" % gate_mod.HARD_CEILING))
    g.add_argument("--max-age", type=_positive, default=gate_mod.DEFAULT_MAX_AGE_MIN, metavar="MIN",
                   help="exit 2 if the last measurement is older than MIN minutes (default: %(default)g)")

    h = sub.add_parser("history", parents=[common], help="table of daily closings per week")
    h.add_argument("--weeks", type=int, default=8, metavar="N", help="how many weeks to show (default: %(default)d)")
    return p


def _tz(args):
    return report.get_tz(args.tz or os.environ.get("CLAUDE_QUOTA_TZ"))


def cmd_measure(args, now: float) -> int:
    directory = store.data_dir(args.data_dir)
    claude_bin = args.claude_bin or os.environ.get("CLAUDE_QUOTA_CLAUDE_BIN") or "claude"
    rec = probe.measure(claude_bin, timeout=args.timeout)
    write_error = None
    try:
        store.append(rec, directory)
    except OSError as e:
        write_error = "could not write the history in %s: %s" % (directory, e.strerror or type(e).__name__)
        print("claude-quota: " + write_error, file=sys.stderr)
    if args.json:
        print(json.dumps(rec.to_dict(), ensure_ascii=False))
    elif rec.ok:
        print(report.record_text(rec, _tz(args), rec.ts))
    if not rec.ok:
        print("claude-quota: measurement failed: %s" % rec.error, file=sys.stderr)
    return 0 if rec.ok and write_error is None else 1


def cmd_status(args, now: float) -> int:
    records = store.load(store.data_dir(args.data_dir))
    rec = store.last_ok(records)
    if rec is None:
        print("claude-quota: no usable measurement in the history", file=sys.stderr)
        return 2
    last = records[-1]
    if args.json:
        d = report.record_json(rec, now)
        d["last_attempt_failed"] = not last.has_usage()
        print(json.dumps(d, ensure_ascii=False))
    else:
        print(report.record_text(rec, _tz(args), now))
        if last is not rec and not last.has_usage():
            print("Last attempt (%s) failed: %s" % (report.fmt_time(last.ts, _tz(args)), last.error or "no usage data"))
    return 0


def cmd_gate(args, now: float) -> int:
    records = store.load(store.data_dir(args.data_dir))
    d = gate_mod.decide(records, now, max_5h=args.max_5h, kind=args.curve, margin=args.margin, max_age_min=args.max_age)
    word = {gate_mod.RUN: "run", gate_mod.WAIT: "wait", gate_mod.NO_DATA: "no data"}[d.code]
    print("%s: %s" % (word, d.reason))
    return d.code


def cmd_history(args, now: float) -> int:
    records = store.load(store.data_dir(args.data_dir))
    print(report.history_table(records, _tz(args), now, max_weeks=max(1, args.weeks)))
    return 0


COMMANDS = {"measure": cmd_measure, "status": cmd_status, "gate": cmd_gate, "history": cmd_history}


def main(argv: Optional[List[str]] = None, now: Optional[float] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args, time.time() if now is None else now)
    except ValueError as e:
        print("claude-quota: %s" % e, file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0
