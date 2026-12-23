import contextlib
import io
import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from claude_quota import cli, report, store
from claude_quota.curve import DAY_S, WEEK_S
from tests import helpers

R0 = 1800172800.0       # 2027-01-17 08:00 UTC, a Sunday
NOW = R0 - 3.5 * DAY_S   # mid-week


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = helpers.tmpdir()
        self.addCleanup(self._tmp.cleanup)
        self.dir = os.path.join(self._tmp.name, "data")
        self.bin = helpers.make_fake_claude(self._tmp.name)
        patcher = mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "normal"})
        patcher.start()
        self.addCleanup(patcher.stop)
        for var in ("CLAUDE_QUOTA_DIR", "CLAUDE_QUOTA_TZ", "CLAUDE_QUOTA_CLAUDE_BIN"):
            os.environ.pop(var, None)

    def run_cli(self, *argv, now=NOW):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv), now=now)
        return code, out.getvalue(), err.getvalue()

    def seed(self, records):
        for r in records:
            store.append(r, Path(self.dir))

    # measure ---------------------------------------------------------------------------------------------------------
    def test_measure_records_and_prints(self):
        code, out, err = self.run_cli("measure", "--data-dir", self.dir, "--claude-bin", self.bin, "--tz", "UTC")
        self.assertEqual(code, 0, err)
        self.assertIn("5 h window: 42.0 %", out)
        self.assertIn("7 d window: 18.0 %, resets 2027-01-17 08:00", out)
        recs = store.load(Path(self.dir))
        self.assertEqual(len(recs), 1)
        self.assertTrue(recs[0].ok)

    def test_measure_json(self):
        code, out, _ = self.run_cli("measure", "--json", "--data-dir", self.dir, "--claude-bin", self.bin)
        self.assertEqual(code, 0)
        d = json.loads(out)
        self.assertEqual((d["util_5h"], d["util_7d"], d["ok"]), (0.42, 0.18, True))

    def test_measure_failure_is_recorded_and_fails(self):
        os.environ["FAKE_CLAUDE_MODE"] = "no_event"
        code, out, err = self.run_cli("measure", "--data-dir", self.dir, "--claude-bin", self.bin)
        self.assertEqual(code, 1)
        self.assertIn("measurement failed: no rate_limit_event", err)
        recs = store.load(Path(self.dir))
        self.assertEqual([r.ok for r in recs], [False])
        self.assertIn("rate_limit_event", recs[0].error)

    def test_measure_timeout_option(self):
        os.environ["FAKE_CLAUDE_MODE"] = "timeout"
        t0 = time.time()
        code, _, err = self.run_cli("measure", "--timeout", "0.5", "--data-dir", self.dir, "--claude-bin", self.bin)
        self.assertEqual(code, 1)
        self.assertIn("timeout after 0.5 s", err)
        self.assertLess(time.time() - t0, 20)

    def test_claude_bin_from_environment_and_missing_binary(self):
        os.environ["CLAUDE_QUOTA_CLAUDE_BIN"] = self.bin
        self.assertEqual(self.run_cli("measure", "--data-dir", self.dir)[0], 0)
        os.environ["CLAUDE_QUOTA_CLAUDE_BIN"] = os.path.join(self._tmp.name, "absent")
        code, _, err = self.run_cli("measure", "--data-dir", self.dir)
        self.assertEqual(code, 1)
        self.assertIn("not found", err)

    # status ----------------------------------------------------------------------------------------------------------
    def test_status_without_data(self):
        code, out, err = self.run_cli("status", "--data-dir", self.dir)
        self.assertEqual(code, 2)
        self.assertIn("no usable measurement", err)

    def test_status_shows_last_good_measurement_and_failed_attempt(self):
        self.seed([helpers.fresh(NOW, 0.3, u5=0.5, age_s=600), store.Record(ts=NOW - 60, ok=False, error="timeout after 120 s")])
        code, out, _ = self.run_cli("status", "--data-dir", self.dir, "--tz", "UTC")
        self.assertEqual(code, 0)
        self.assertIn("(10 min ago)", out)
        self.assertIn("5 h window: 50.0 %", out)
        self.assertIn("Last attempt", out)
        self.assertIn("timeout after 120 s", out)
        code, out, _ = self.run_cli("status", "--json", "--data-dir", self.dir)
        d = json.loads(out)
        self.assertEqual((d["util_7d"], d["age_min"], d["last_attempt_failed"]), (0.3, 10.0, True))

    # gate ------------------------------------------------------------------------------------------------------------
    def test_gate_exit_codes(self):
        self.assertEqual(self.run_cli("gate", "--data-dir", self.dir)[0], 2)
        self.seed([helpers.fresh(NOW, 0.40, reset_7d=R0)])
        code, out, _ = self.run_cli("gate", "--data-dir", self.dir)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("run: "), out)
        code, out, _ = self.run_cli("gate", "--data-dir", self.dir, "--max-5h", "10")
        self.assertEqual((code, out.split(":")[0]), (1, "wait"))
        code, out, _ = self.run_cli("gate", "--data-dir", self.dir, "--max-age", "0.5")
        self.assertEqual((code, out.split(":")[0]), (2, "no data"))

    def test_gate_options_are_validated(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for bad in (["--max-5h", "150"], ["--margin", "-1"], ["--max-age", "0"], ["--curve", "magic"]):
                with self.assertRaises(SystemExit) as cm:
                    cli.main(["gate"] + bad)
                self.assertEqual(cm.exception.code, 2)

    # history, time zones, week change --------------------------------------------------------------------------------
    def seed_weeks(self, resets_and_closings):
        for reset, closings in resets_and_closings:
            self.seed(helpers.week_records(reset, closings))

    def test_history_table(self):
        self.seed_weeks([(R0 - 2 * WEEK_S, [10, 20, 30, 40, 50, 60, 70]),
                         (R0 - WEEK_S, [20, 30, 40, 50, 60, 70, 80]),
                         (R0, [5, 15, None, 40, 50, 60, 71])])
        code, out, _ = self.run_cli("history", "--data-dir", self.dir, "--tz", "UTC", now=R0 - 3600)
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("Week start") and "Sun" in lines[0] and lines[0].split()[-1] == "Sat", out)
        self.assertEqual(lines[1].split(None, 2)[:2], ["2026-12-27", "08:00"])
        self.assertIn("10   20   30   40   50   60   70", lines[1])
        self.assertIn("-", lines[3])
        self.assertIn("(in progress)", lines[3])
        self.assertIn("5   15    -   40   50   60   71", lines[3])
        self.assertIn("linear: 2 complete weeks", lines[-1])

    def test_history_empty(self):
        self.assertIn("No usable measurements", self.run_cli("history", "--data-dir", self.dir)[1])

    def test_time_zone_changes_labels(self):
        self.seed_weeks([(R0, [10, 20, 30, 40, 50, 60, 70])])
        utc = self.run_cli("history", "--data-dir", self.dir, "--tz", "UTC")[1].splitlines()
        hon = self.run_cli("history", "--data-dir", self.dir, "--tz", "Pacific/Honolulu")[1].splitlines()
        self.assertEqual(utc[1].split()[:2], ["2027-01-10", "08:00"])
        self.assertEqual(hon[1].split()[:2], ["2027-01-09", "22:00"])      # UTC-10: the week starts on the previous day
        self.assertEqual(utc[0].split()[2], "Sun")
        self.assertEqual(hon[0].split()[2], "Sat")

    def test_tz_from_environment_and_unknown_zone(self):
        self.seed_weeks([(R0, [10] * 7)])
        os.environ["CLAUDE_QUOTA_TZ"] = "Asia/Tokyo"
        self.assertEqual(self.run_cli("history", "--data-dir", self.dir)[1].splitlines()[1].split()[:2],
                         ["2027-01-10", "17:00"])
        code, _, err = self.run_cli("history", "--data-dir", self.dir, "--tz", "Mars/Olympus")
        self.assertEqual(code, 2)
        self.assertIn("unknown time zone", err)

    @unittest.skipUnless(hasattr(time, "tzset"), "needs time.tzset")
    def test_system_time_zone_follows_dst(self):
        old = os.environ.get("TZ")
        self.addCleanup(lambda: (os.environ.__setitem__("TZ", old) if old is not None else os.environ.pop("TZ", None),
                                 time.tzset()))
        os.environ["TZ"] = "Europe/Madrid"
        time.tzset()
        winter, summer = 1800000000.0, 1800000000.0 + 180 * DAY_S    # 2027-01-15 08:00 UTC and mid-July
        self.assertEqual(report.fmt_time(winter, None), "2027-01-15 09:00")      # UTC+1
        self.assertEqual(report.fmt_time(summer, None), "2027-07-14 10:00")      # UTC+2
        self.assertEqual(report.fmt_time(winter, report.get_tz("UTC")), "2027-01-15 08:00")

    def test_week_change(self):
        """After the weekly reset the old measurement is no data; a new measurement is judged against the new week."""
        self.seed([helpers.fresh(R0 - 300, 0.99, reset_7d=R0)])
        self.assertEqual(self.run_cli("gate", "--data-dir", self.dir, now=R0 - 240)[0], 1)    # 99 % is over the 98 % cap
        self.assertEqual(self.run_cli("gate", "--data-dir", self.dir, "--max-age", "1000", now=R0 + 60)[0], 2)
        self.seed([helpers.fresh(R0 + 120, 0.01, reset_7d=R0 + WEEK_S, age_s=0)])
        self.assertEqual(self.run_cli("gate", "--data-dir", self.dir, now=R0 + 180)[0], 0)


if __name__ == "__main__":
    unittest.main()
