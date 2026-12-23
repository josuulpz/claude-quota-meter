# claude-quota-meter

[Español](README.es.md)

A small command line tool that measures how much of your Claude subscription you have used (the 5-hour window and the
weekly window), keeps a history, compares the weekly usage with a curve, and tells an automated job whether it should
run now or wait.

It is an unofficial tool, written for personal use with one's own account. It is not affiliated with or endorsed by
Anthropic. Please read [Limitations](#limitations) before relying on it.

## The problem

Scheduled jobs that call `claude` (nightly summaries, batch work, agents) compete with your interactive use for the same
subscription limits. If they run blindly they can burn the week early and block you when you need Claude, or they can
leave a lot of quota unused. This tool gives such jobs a cheap, scriptable answer to "is there room right now?":

```sh
claude-quota gate && ./my-nightly-job.sh
```

## Requirements and installation

- Python 3.10 or newer. No third-party dependencies.
- The Claude Code CLI (`claude`), logged in with the subscription account you want to measure.

```sh
git clone https://github.com/josuulpz/claude-quota-meter.git
cd claude-quota-meter
pipx install .          # or: python -m venv .venv && .venv/bin/pip install .
claude-quota --help
```

Run the tests (they use a fake `claude`; no network, no quota):

```sh
python -m unittest discover -v
```

## Usage

All commands accept `--data-dir DIR` and `--tz ZONE`. `measure` also accepts `--claude-bin PATH` and `--timeout SECONDS`.

### `measure [--json]`

Takes a measurement and records it (failures are recorded too).

```console
$ claude-quota measure
Measured:   2027-01-20 20:00 (0 min ago)
5 h window: 63.0 %, resets 2027-01-20 23:20
7 d window: 37.0 %, resets 2027-01-24 08:00
Cost:       0.00068 USD
```

Exit code 0 if usage was read and recorded, 1 otherwise (the reason goes to stderr).

### `status [--json]`

Shows the last good measurement from the history. Measures nothing and spends nothing. Exit code 2 if the history has no
usable measurement.

```console
$ claude-quota status
Measured:   2027-01-20 20:00 (20 min ago)
5 h window: 63.0 %, resets 2027-01-20 23:20
7 d window: 37.0 %, resets 2027-01-24 08:00
Cost:       0.00068 USD
```

If the most recent attempt failed, an extra `Last attempt ... failed: <reason>` line is shown.

### `gate [--max-5h P] [--curve linear|history] [--margin P] [--max-age MIN]`

Decides from the history; it does not measure. Exit codes:

| Code | Meaning |
|---|---|
| 0 | may run |
| 1 | wait |
| 2 | no usable data: empty history, last measurement older than `--max-age`, or the weekly window has reset since it |

The reason is printed on stdout.

```console
$ claude-quota gate
run: 5 h window at 63.0 % (limit 80 %); weekly usage 37.0 %, ceiling 52.2 % (linear curve 50.2 % + margin 2, cap 98 %), 83.7 h to reset

$ claude-quota gate --max-5h 60
wait: 5 h window at 63.0 %, limit 60 %
```

Thresholds:

| Option | Default | Meaning |
|---|---|---|
| `--max-5h P` | 80 | wait if the 5 h window is at or above P % |
| `--curve` | `linear` | expected weekly usage: a straight line from 0 % to 100 % over the week, or the mean of your last complete weeks |
| `--margin P` | 2 | percentage points allowed above the curve |
| `--max-age MIN` | 60 | exit 2 if the last measurement is older than MIN minutes |

The task may run when the weekly usage is at or below `min(98, curve(now) + margin)`. The 98 % cap is fixed: the gate
never plans to use the whole week. If the 5 h window has already reset since the last measurement, its usage counts as 0 %.

### `history [--weeks N]`

Closing usage (%, the highest weekly usage seen) for each day of the week, one row per week, and the curve that
`gate --curve history` would use. The example numbers below are made up.

```console
$ claude-quota history
Week start         Sun  Mon  Tue  Wed  Thu  Fri  Sat
2026-12-20 08:00     8   19   31   44   52   63   78
2026-12-27 08:00    12   22   30   41   55   66   81
2027-01-03 08:00     6   18   29   43   57   71   86
2027-01-10 08:00    10   21   35   47   58   69   84
2027-01-17 08:00     9   20   33   37    -    -    -  (in progress)
curve                9   20   31   44   56   67   82  (mean of 4 weeks)
```

All outputs in this README are examples with made-up numbers.

## Configuration

| What | How |
|---|---|
| History directory | `--data-dir`, else `$CLAUDE_QUOTA_DIR`, else `$XDG_STATE_HOME/claude-quota`, else `~/.local/state/claude-quota` |
| `claude` executable | `--claude-bin`, else `$CLAUDE_QUOTA_CLAUDE_BIN`, else `claude` from `PATH` |
| Time zone (display only) | `--tz`, else `$CLAUDE_QUOTA_TZ`, else the system zone |

The history directory holds `history.jsonl` (one JSON object per attempt) and `latest.json` (the last attempt, rewritten
atomically, handy for other scripts). Utilizations are stored as fractions (0..1), reset times as epoch seconds (UTC).

## Scheduling

`measure` has to run periodically so that `gate` has fresh data. Remember that each measurement opens the 5 h window if
none is open (see Limitations), so choose the interval accordingly.

### systemd (user units)

`~/.config/systemd/user/claude-quota.service`:

```ini
[Unit]
Description=Measure Claude subscription usage

[Service]
Type=oneshot
Environment=CLAUDE_QUOTA_CLAUDE_BIN=%h/.local/bin/claude
ExecStart=%h/.local/bin/claude-quota measure
```

`~/.config/systemd/user/claude-quota.timer`:

```ini
[Unit]
Description=Measure Claude subscription usage every 30 minutes

[Timer]
OnCalendar=*:0/30
Persistent=true

[Install]
WantedBy=timers.target
```

```sh
systemctl --user enable --now claude-quota.timer
```

To make another service run only when the gate allows it, add `ExecCondition=` (exit codes 1 to 254 skip the unit
without marking it failed, so both "wait" and "no data" skip it):

```ini
[Service]
ExecCondition=%h/.local/bin/claude-quota gate --curve history --margin 3
ExecStart=%h/bin/my-nightly-job.sh
```

### cron

cron has a minimal `PATH`, so use absolute paths:

```cron
*/30 * * * * CLAUDE_QUOTA_CLAUDE_BIN=$HOME/.local/bin/claude $HOME/.local/bin/claude-quota measure >/dev/null 2>&1
15 3 * * *   $HOME/.local/bin/claude-quota gate && $HOME/bin/my-nightly-job.sh
```

## How it works

1. `measure` runs a minimal call: `claude -p "Reply only: OK" --model haiku --max-turns 1 --no-session-persistence
   --tools "" --strict-mcp-config --output-format stream-json --verbose`, in an empty temporary directory, with hooks
   disabled.
2. With `--output-format stream-json --verbose` the CLI emits a `rate_limit_event` containing
   `rate_limit_info.unifiedWindows.five_hour` and `.seven_day`, each with `utilization` (a fraction from 0 to 1) and
   `resetsAt` (epoch seconds). Those four numbers are what gets recorded, together with the cost the CLI reports for
   the call.
3. The week is split into 7 blocks of exactly 24 h counted from `reset - 7 days`. The closing value of a day is the
   highest weekly usage measured in its block.
4. The linear curve is `100 * elapsed / 7 days`. The history curve is, for each day, the mean closing value of the last
   8 complete weeks (at least 3 are required, each with a measurement on every day; otherwise it falls back to the
   straight line and the reason says so), never decreasing, interpolated linearly inside each 24 h block.
5. `gate` applies the rules above to the last good measurement.

If the event is missing, malformed, out of range, or the call times out, `measure` records the failure with its reason and
exits with 1. Nothing is ever invented from missing data.

## Limitations

- Not official and not affiliated with Anthropic. It reads output of the `claude` CLI that is not a documented, stable
  interface. A CLI update can change or remove the `rate_limit_event`; the tool validates what it reads and fails with
  an explicit error, but it will stop working until it is adapted.
- Measuring is not free: each `measure` is a real (minimal) call that counts against your usage. In one test call the CLI
  reported an API-equivalent cost of about 0.0007 USD. It also **opens the 5 h window** if none is open, which starts
  its countdown. Do not measure more often than you need.
- `gate` only knows the usage at the moment of the last measurement. Usage by other clients since then is invisible
  until the next `measure`.
- The curves are simple heuristics, not a prediction of anything. The history curve needs several complete, gap-free
  weeks; days without a measurement invalidate their week.
- The 24 h blocks ignore daylight saving changes; the time zone only affects how times are displayed.
- The limit mechanics (windows, how utilization is computed) are Anthropic's and can change at any time.
- Only tested on Linux, with a fake `claude` in the tests plus one real call used to record the sample output format.
- Meant for personal use with your own account. The tool only reads usage; it does not try to bypass any limit. Check the
  terms of your plan before automating anything.

## License

MIT, see [LICENSE](LICENSE).
