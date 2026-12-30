"""Offline tests for the read-only CM4 autonomy health checker."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import check_autonomy


class CheckAutonomyTests(unittest.TestCase):
    def test_missing_db_returns_ok_without_creating_files(self):
        with TemporaryDirectory() as tmp:
            report = check_autonomy.inspect_autonomy_runtime(tmp)
            self.assertTrue(report["ok"])
            self.assertFalse(report["db_exists"])
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_valid_user_version_3_db_reports_anonymous_metadata(self):
        with TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "autonomy.local.sqlite3"
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("PRAGMA user_version=3")
                db.execute("CREATE TABLE autonomy_desires(bot INT, topic TEXT)")
                db.execute("INSERT INTO autonomy_desires VALUES(1, 'tool_recovery')")
                db.execute("CREATE TABLE autonomy_desire_proposals(bot INT, capability_key TEXT)")
                db.execute("CREATE TABLE autonomy_telemetry_daily(bot INT, day TEXT)")
            report = check_autonomy.inspect_autonomy_runtime(tmp)
            self.assertTrue(report["ok"])
            self.assertEqual(report["user_version"], 3)
            self.assertTrue(report["has_proposals_table"])
            self.assertTrue(report["has_telemetry_table"])
            self.assertEqual(report["desire_rows"], 1)

    def test_future_user_version_fails_safely(self):
        with TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "autonomy.local.sqlite3"
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute("PRAGMA user_version=99")
            report = check_autonomy.inspect_autonomy_runtime(tmp)
            self.assertFalse(report["ok"])
            self.assertTrue(any("user_version" in w for w in report["warnings"]))


if __name__ == "__main__":
    unittest.main()
