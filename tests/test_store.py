import json
import os
import unittest
from pathlib import Path
from unittest import mock

from claude_quota import store
from claude_quota.store import Record
from tests.helpers import tmpdir


class StoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tmpdir()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name) / "nested" / "state"

    def test_append_and_load_roundtrip(self):
        a = Record(ts=10.0, ok=True, util_5h=0.1, reset_5h=100.0, util_7d=0.2, reset_7d=200.0, cost_usd=0.0006)
        b = Record(ts=20.0, ok=False, error="timeout after 120 s")
        store.append(b, self.dir)
        store.append(a, self.dir)
        self.assertEqual(store.load(self.dir), [a, b])      # sorted by time
        self.assertEqual(store.last_ok(store.load(self.dir)), a)
        latest = json.loads((self.dir / store.LATEST_NAME).read_text())
        self.assertEqual(latest["ts"], 10.0)
        self.assertEqual([p.name for p in self.dir.iterdir() if p.suffix == ".tmp"], [])

    def test_load_skips_corrupt_lines(self):
        self.dir.mkdir(parents=True)
        good = json.dumps(Record(ts=5.0, ok=True, util_7d=0.1, reset_7d=9.0).to_dict())
        (self.dir / store.HISTORY_NAME).write_text(
            "not json\n\n" + good + "\n[1, 2]\n" + json.dumps({"ts": "x"}) + "\n" + '{"ts": 1, "ok": true, "util_7d": "high"}\n')
        self.assertEqual([r.ts for r in store.load(self.dir)], [5.0])

    def test_load_missing_file_is_empty(self):
        self.assertEqual(store.load(self.dir), [])
        self.assertIsNone(store.last_ok([]))

    def test_last_ok_skips_failures_and_records_without_weekly_data(self):
        good = Record(ts=1.0, ok=True, util_7d=0.1, reset_7d=5.0)
        recs = [good, Record(ts=2.0, ok=False, error="x"), Record(ts=3.0, ok=True, util_5h=0.1)]
        self.assertIs(store.last_ok(recs), good)

    def test_data_dir_precedence(self):
        with mock.patch.dict(os.environ, {"CLAUDE_QUOTA_DIR": "/a", "XDG_STATE_HOME": "/b"}):
            self.assertEqual(store.data_dir(), Path("/a"))
            self.assertEqual(store.data_dir("/c"), Path("/c"))
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": "/b"}):
            os.environ.pop("CLAUDE_QUOTA_DIR", None)
            self.assertEqual(store.data_dir(), Path("/b/claude-quota"))
        with mock.patch.dict(os.environ, {"HOME": "/h"}):
            os.environ.pop("CLAUDE_QUOTA_DIR", None)
            os.environ.pop("XDG_STATE_HOME", None)
            self.assertEqual(store.data_dir(), Path("/h/.local/state/claude-quota"))


if __name__ == "__main__":
    unittest.main()
