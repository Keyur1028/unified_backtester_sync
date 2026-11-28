import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from market_policy import DATA_MODE, UNIVERSE, restrict_market
from runs import Runs


class LiveMarketTests(unittest.TestCase):
    def test_defaults_and_explicit_restrictions(self):
        self.assertEqual(restrict_market({"expression": "rank(close)"})["universe"], UNIVERSE)
        for payload in ({"universe": "NIFTY100"}, {"data_mode": "sample"}, {"universe": None}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                restrict_market(payload)

    def test_existing_runs_are_filtered_before_execution_or_cancellation(self):
        with TemporaryDirectory() as directory:
            store = Runs(Path(directory) / "runs.sqlite3")
            with patch.object(store, "work"):
                store.start()
                store.thread.join()
            legacy_config = {"data_mode": "sample", "universe": UNIVERSE, "expression": "rank(close)"}
            with store.db() as db:
                db.execute("INSERT INTO runs (id, config, status, created_at) VALUES (?, ?, 'queued', ?)",
                           ("old-sample", json.dumps(legacy_config), "2025-01-01"))
            self.assertIsNone(store.claim())
            self.assertIsNone(store.get("old-sample"))
            self.assertIsNone(store.cancel("old-sample"))
            self.assertEqual(store.list(25)["total"], 0)
            with store.db() as db:
                self.assertEqual(db.execute("SELECT status FROM runs WHERE id='old-sample'").fetchone()[0], "queued")
            live = store.submit({"data_mode": DATA_MODE, "universe": UNIVERSE,
                                 "expression": "rank(close)", "name": "Momentum"})
            self.assertEqual(store.list(25, query="momentum")["items"][0]["id"], live["id"])
            self.assertEqual(store.claim()["id"], live["id"])
            self.assertEqual(store.cancel(live["id"])["status"], "cancelling")


if __name__ == "__main__":
    unittest.main()
