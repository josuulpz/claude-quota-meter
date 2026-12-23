"""Shared test helpers: a fake `claude` executable and builders for history records."""
import os
import stat
import sys
import tempfile
from pathlib import Path

from claude_quota.curve import DAY_S, WEEK_S
from claude_quota.store import Record

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE_NORMAL = FIXTURES / "stream_normal.jsonl"

# Values stored in stream_normal.jsonl (made-up example numbers).
FIX_U5, FIX_RESET_5H, FIX_U7, FIX_RESET_7D = 0.42, 1800003600, 0.18, 1800172800

FAKE_SCRIPT = """#!{python}
import os, sys, time
mode = os.environ.get("FAKE_CLAUDE_MODE", "normal")
args_file = os.environ.get("FAKE_CLAUDE_ARGS")
if args_file:
    with open(args_file, "w") as f:
        f.write("\\n".join(sys.argv[1:]) + "\\ncwd=" + os.getcwd() + "\\n")
fixture = os.environ["FAKE_CLAUDE_FIXTURE"]
if mode == "timeout":
    time.sleep(30)
elif mode == "corrupt":
    sys.stdout.write("\\x00\\x01 not json at all\\n{{broken\\n")
elif mode == "empty":
    pass
elif mode == "no_event":
    for line in open(fixture):
        if '"rate_limit_event"' not in line:
            sys.stdout.write(line)
elif mode == "error_exit":
    sys.stdout.write(open(fixture).read())
    sys.exit(3)
elif mode == "custom":
    sys.stdout.write(open(os.environ["FAKE_CLAUDE_CUSTOM"]).read())
else:
    sys.stdout.write(open(fixture).read())
"""


def make_fake_claude(directory: str) -> str:
    """Write an executable fake `claude` into `directory`; its behaviour comes from FAKE_CLAUDE_MODE."""
    path = os.path.join(directory, "claude")
    with open(path, "w") as f:
        f.write(FAKE_SCRIPT.format(python=sys.executable))
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    os.environ["FAKE_CLAUDE_FIXTURE"] = str(FIXTURE_NORMAL)
    return path


def week_records(reset, closings):
    """One measurement at noon of each day with a closing value (percent); None skips the day."""
    start = reset - WEEK_S
    out = []
    for k, pct in enumerate(closings):
        if pct is None:
            continue
        out.append(Record(ts=start + k * DAY_S + DAY_S / 2, ok=True, util_5h=0.1, reset_5h=start + k * DAY_S + 20000,
                          util_7d=pct / 100.0, reset_7d=reset))
    return out


def fresh(now, u7, u5=0.1, reset_7d=None, reset_5h=None, age_s=60):
    """A measurement taken `age_s` before `now`."""
    return Record(ts=now - age_s, ok=True, util_5h=u5, reset_5h=now + 3600 if reset_5h is None else reset_5h,
                  util_7d=u7, reset_7d=now + 3.5 * DAY_S if reset_7d is None else reset_7d)


def tmpdir():
    return tempfile.TemporaryDirectory(prefix="cq-test-")
