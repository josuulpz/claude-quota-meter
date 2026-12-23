import unittest

from claude_quota import gate
from claude_quota.curve import DAY_S, WEEK_S
from tests.helpers import fresh, week_records

NOW = 1800000000.0
RESET = NOW + 3.5 * DAY_S    # so `NOW` is exactly mid-week: the straight line is at 50 %


def decide(u7, **kw):
    u5 = kw.pop("u5", 0.1)
    recs = kw.pop("records", None)
    rec = fresh(NOW, u7, u5=u5, reset_7d=kw.pop("reset_7d", RESET), age_s=kw.pop("age_s", 60))
    return gate.decide((recs or []) + [rec], NOW, **kw)


class GateTests(unittest.TestCase):
    def test_no_data(self):
        d = gate.decide([], NOW)
        self.assertEqual(d.code, gate.NO_DATA)
        self.assertIn("no usable measurement", d.reason)

    def test_failed_measurements_only_is_no_data(self):
        from claude_quota.store import Record
        d = gate.decide([Record(ts=NOW - 10, ok=False, error="timeout after 120 s")], NOW)
        self.assertEqual(d.code, gate.NO_DATA)

    def test_weekly_boundary_equal_runs_above_waits(self):
        self.assertEqual(decide(0.50).code, gate.RUN)
        self.assertEqual(decide(0.52).code, gate.RUN)      # exactly curve 50 + margin 2
        d = decide(0.5201)
        self.assertEqual(d.code, gate.WAIT)
        self.assertIn("above the ceiling", d.reason)

    def test_margin_option(self):
        self.assertEqual(decide(0.55, margin=5).code, gate.RUN)
        self.assertEqual(decide(0.5501, margin=5).code, gate.WAIT)
        self.assertEqual(decide(0.50, margin=0).code, gate.RUN)
        self.assertEqual(decide(0.5001, margin=0).code, gate.WAIT)

    def test_five_hour_boundary_at_limit_waits(self):
        self.assertEqual(decide(0.2, u5=0.79).code, gate.RUN)
        d = decide(0.2, u5=0.80)
        self.assertEqual(d.code, gate.WAIT)
        self.assertIn("5 h window at 80.0 %", d.reason)
        self.assertEqual(decide(0.2, u5=0.95, max_5h=96).code, gate.RUN)
        self.assertEqual(decide(0.2, u5=0.96, max_5h=96).code, gate.WAIT)

    def test_expired_five_hour_window_counts_as_zero(self):
        rec = fresh(NOW, 0.2, u5=0.99, reset_7d=RESET, reset_5h=NOW - 1)
        d = gate.decide([rec], NOW)
        self.assertEqual(d.code, gate.RUN)
        self.assertIn("reset since the measurement", d.reason)

    def test_max_age_boundary(self):
        self.assertEqual(decide(0.2, age_s=3600, max_age_min=60).code, gate.RUN)     # exactly 60 min
        d = decide(0.2, age_s=3601, max_age_min=60)
        self.assertEqual(d.code, gate.NO_DATA)
        self.assertIn("old", d.reason)

    def test_hard_ceiling_near_the_end_of_the_week(self):
        reset = NOW + 3600                       # one hour left: the line is at 99.4 %
        self.assertEqual(decide(0.98, reset_7d=reset, margin=5).code, gate.RUN)
        self.assertEqual(decide(0.981, reset_7d=reset, margin=5).code, gate.WAIT)

    def test_week_change_after_the_last_measurement_is_no_data(self):
        d = decide(0.2, reset_7d=NOW - 1)
        self.assertEqual(d.code, gate.NO_DATA)
        self.assertIn("reset", d.reason)

    def test_new_week_with_fresh_measurement_uses_the_new_week(self):
        old = week_records(NOW - 3.5 * DAY_S, [90] * 7)             # last week closed at 90 %
        self.assertEqual(decide(0.03, reset_7d=NOW + 6.9 * DAY_S, records=old).code, gate.RUN)

    def test_history_curve_with_enough_weeks(self):
        recs = []
        for i in range(3):   # weeks that ran lower than the line: 4 .. 24 %
            recs += week_records(RESET - (i + 1) * WEEK_S, [4, 8, 12, 16, 20, 24, 28])
        # mid-week (day 4, first hour): curve between closing day 3 (12) and day 4 (16) -> 12 + 4 * 0.5 = 14
        self.assertEqual(decide(0.16, records=recs, kind="history").code, gate.RUN)    # 14 + 2
        d = decide(0.1601, records=recs, kind="history")
        self.assertEqual(d.code, gate.WAIT)
        self.assertIn("history curve of 3 weeks", d.reason)
        self.assertEqual(decide(0.1601, records=recs, kind="linear").code, gate.RUN)   # line is at 50 %

    def test_history_curve_falls_back_to_linear_and_says_so(self):
        d = decide(0.5, kind="history")
        self.assertEqual(d.code, gate.RUN)
        self.assertIn("linear curve (history has 0 complete weeks", d.reason)


if __name__ == "__main__":
    unittest.main()
