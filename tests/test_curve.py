import unittest

from claude_quota import curve
from claude_quota.curve import DAY_S, WEEK_S
from tests.helpers import week_records

R0 = 1800172800   # an arbitrary weekly reset (epoch seconds)


class CurveTests(unittest.TestCase):
    def test_linear_value(self):
        start = R0 - WEEK_S
        self.assertEqual(curve.linear_value(start, start), 0.0)
        self.assertAlmostEqual(curve.linear_value(start, start + 3.5 * DAY_S), 50.0)
        self.assertEqual(curve.linear_value(start, R0), 100.0)
        self.assertEqual(curve.linear_value(start, start - 5), 0.0)
        self.assertEqual(curve.linear_value(start, R0 + 5), 100.0)

    def test_closings_use_the_highest_value_of_each_block(self):
        recs = week_records(R0, [10, 20, None, 40, 50, 60, 70])
        recs.append(week_records(R0, [15])[0])   # a second, higher measurement on day 1
        got = curve.closings(recs, R0)
        self.assertEqual(got, [15, 20, None, 40, 50, 60, 70])

    def test_closings_ignore_other_weeks_and_failures(self):
        recs = week_records(R0, [10] * 7) + week_records(R0 - WEEK_S, [90] * 7)
        self.assertEqual(curve.closings(recs, R0), [10.0] * 7)

    def test_reset_jitter_of_seconds_is_the_same_week(self):
        recs = week_records(R0, [10, 20, 30, 40, 50, 60, 70])
        recs[2].reset_7d += 7
        self.assertEqual(curve.closings(recs, R0)[2], 30.0)

    def history(self, weeks):
        recs = []
        for i, c in enumerate(weeks):
            recs += week_records(R0 - (len(weeks) - i) * WEEK_S, c)
        return recs

    def test_history_needs_three_complete_weeks(self):
        recs = self.history([[10, 20, 30, 40, 50, 60, 70], [20, 30, 40, 50, 60, 70, 80]])
        points, used = curve.history_points(recs, R0)
        self.assertIsNone(points)
        self.assertEqual(len(used), 2)
        value, label = curve.expected("history", recs, R0 - WEEK_S, R0 - WEEK_S + 3.5 * DAY_S)
        self.assertAlmostEqual(value, 50.0)   # fell back to the straight line
        self.assertIn("2 complete weeks", label)

    def test_history_mean_and_monotonic(self):
        recs = self.history([[10, 20, 30, 40, 50, 60, 70],
                             [20, 30, 40, 50, 60, 70, 80],
                             [30, 40, 50, 60, 70, 80, 90]])
        points, used = curve.history_points(recs, R0)
        self.assertEqual(len(used), 3)
        self.assertEqual([round(p, 6) for p in points], [20, 30, 40, 50, 60, 70, 80])

    def test_incomplete_and_unfinished_weeks_are_skipped(self):
        recs = self.history([[10, 20, 30, 40, 50, 60, 70]] * 3)
        recs += week_records(R0 - 4 * WEEK_S, [10, None, 30, 40, 50, 60, 70])   # a gap day
        recs += week_records(R0 + WEEK_S, [5, 10, 15, 20, 25, 30, 35])          # still running
        points, used = curve.history_points(recs, R0 + 3 * DAY_S)
        self.assertEqual(len(used), 3)
        self.assertEqual([round(p) for p in points], [10, 20, 30, 40, 50, 60, 70])

    def test_only_the_last_eight_weeks_count(self):
        weeks = [[1] * 7] * 3 + [[50] * 7] * 8
        points, used = curve.history_points(self.history(weeks), R0)
        self.assertEqual(len(used), 8)
        self.assertEqual(points[0], 50.0)

    def test_value_interpolates_inside_a_day(self):
        pts = [10, 20, 30, 40, 50, 60, 70]
        start = R0 - WEEK_S
        self.assertAlmostEqual(curve.value(pts, start, start), 0.0)
        self.assertAlmostEqual(curve.value(pts, start, start + 0.5 * DAY_S), 5.0)
        self.assertAlmostEqual(curve.value(pts, start, start + 1 * DAY_S), 10.0)    # start of day 2
        self.assertAlmostEqual(curve.value(pts, start, start + 1.5 * DAY_S), 15.0)
        self.assertAlmostEqual(curve.value(pts, start, R0 + 10), 70.0)
        self.assertEqual(curve.value(pts, start, start - 1), 0.0)


if __name__ == "__main__":
    unittest.main()
