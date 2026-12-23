import json
import os
import unittest

from claude_quota import probe
from tests import helpers


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = helpers.tmpdir()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        self.bin = helpers.make_fake_claude(self.dir)
        self._env = dict(os.environ)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        os.environ.clear()
        os.environ.update(self._env)

    def run_mode(self, mode, timeout=20):
        os.environ["FAKE_CLAUDE_MODE"] = mode
        return probe.measure(self.bin, timeout=timeout, now=1000.0)

    def custom(self, lines):
        path = os.path.join(self.dir, "custom.jsonl")
        with open(path, "w") as f:
            f.write("\n".join(json.dumps(x) if not isinstance(x, str) else x for x in lines) + "\n")
        os.environ["FAKE_CLAUDE_CUSTOM"] = path
        return self.run_mode("custom")

    def event(self, windows):
        return {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": windows}}

    def test_normal_event(self):
        rec = self.run_mode("normal")
        self.assertTrue(rec.ok, rec.error)
        self.assertEqual(rec.ts, 1000.0)
        self.assertEqual(rec.util_5h, helpers.FIX_U5)
        self.assertEqual(rec.reset_5h, helpers.FIX_RESET_5H)
        self.assertEqual(rec.util_7d, helpers.FIX_U7)
        self.assertEqual(rec.reset_7d, helpers.FIX_RESET_7D)
        self.assertAlmostEqual(rec.cost_usd, 0.00068229)
        self.assertIsNone(rec.error)

    def test_command_is_minimal_and_runs_in_neutral_cwd(self):
        args_file = os.path.join(self.dir, "args.txt")
        os.environ["FAKE_CLAUDE_ARGS"] = args_file
        self.assertTrue(self.run_mode("normal").ok)
        with open(args_file) as f:
            text = f.read()
        for expected in ("-p", "--model\nhaiku", "--max-turns\n1", "--no-session-persistence",
                         "--output-format\nstream-json", "--verbose", "--strict-mcp-config"):
            self.assertIn(expected, text)
        cwd = text.strip().splitlines()[-1]
        self.assertNotEqual(os.path.realpath(cwd[4:]), os.path.realpath(os.getcwd()))

    def test_no_event(self):
        rec = self.run_mode("no_event")
        self.assertFalse(rec.ok)
        self.assertIn("no rate_limit_event", rec.error)
        self.assertIsNone(rec.util_7d)

    def test_corrupt_output(self):
        rec = self.run_mode("corrupt")
        self.assertFalse(rec.ok)
        self.assertIn("not stream-json", rec.error)

    def test_empty_output(self):
        rec = self.run_mode("empty")
        self.assertFalse(rec.ok)
        self.assertIn("no output", rec.error)

    def test_timeout(self):
        rec = self.run_mode("timeout", timeout=0.5)
        self.assertFalse(rec.ok)
        self.assertIn("timeout after 0.5 s", rec.error)

    def test_missing_binary(self):
        rec = probe.measure(os.path.join(self.dir, "nope"), timeout=5, now=1.0)
        self.assertFalse(rec.ok)
        self.assertIn("not found", rec.error)

    def test_nonzero_exit_with_valid_event_still_counts(self):
        rec = self.run_mode("error_exit")
        self.assertTrue(rec.ok)

    def test_corrupt_lines_around_a_valid_event(self):
        rec = self.custom(["garbage", self.event({"five_hour": {"utilization": 0.5, "resetsAt": 10},
                                                  "seven_day": {"utilization": 0.25, "resetsAt": 20}}), "{broken"])
        self.assertTrue(rec.ok, rec.error)
        self.assertEqual((rec.util_5h, rec.util_7d), (0.5, 0.25))
        self.assertIsNone(rec.cost_usd)

    def test_changed_format_is_a_clear_error(self):
        cases = {
            "no unifiedWindows": ({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed"}},
                                  "unifiedWindows"),
            "missing window": (self.event({"five_hour": {"utilization": 0.1, "resetsAt": 5}}), "seven_day"),
            "percent instead of fraction": (self.event({"five_hour": {"utilization": 42, "resetsAt": 5},
                                                        "seven_day": {"utilization": 0.1, "resetsAt": 5}}),
                                            "outside the expected range"),
            "string reset": (self.event({"five_hour": {"utilization": 0.4, "resetsAt": "soon"},
                                         "seven_day": {"utilization": 0.1, "resetsAt": 5}}), "resetsAt"),
        }
        for name, (line, text) in cases.items():
            with self.subTest(name):
                rec = self.custom([line])
                self.assertFalse(rec.ok)
                self.assertIn(text, rec.error)


if __name__ == "__main__":
    unittest.main()
