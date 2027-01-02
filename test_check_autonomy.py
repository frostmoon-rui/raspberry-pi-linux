"""Offline tests for the read-only CM4 autonomy health checker."""
from contextlib import closing, redirect_stdout
import io
import json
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
            self.assertEqual(report["telemetry_details"], {})
            self.assertEqual(report["desire_rows"], 1)

    def test_future_user_version_fails_safely(self):
        with TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "autonomy.local.sqlite3"
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute("PRAGMA user_version=99")
            report = check_autonomy.inspect_autonomy_runtime(tmp)
            self.assertFalse(report["ok"])
            self.assertTrue(any("user_version" in w for w in report["warnings"]))


    def test_diagnostics_and_live_wal(self):
        with TemporaryDirectory() as tmp, closing(sqlite3.connect(Path(tmp) / "autonomy.local.sqlite3")) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE social_reviews(x);
                INSERT INTO social_reviews VALUES (1),(2);
                CREATE TABLE social_memories_v3(x);
                INSERT INTO social_memories_v3 VALUES (1);
                CREATE TABLE autonomy_telemetry_daily(day,metric,detail,count);
            """)
            db.executemany("INSERT INTO autonomy_telemetry_daily VALUES(?,?,?,?)", [
                (f"2026-01-{day:02}", "memory_filtered", "topic", 1) for day in range(1, 9)])
            for bad in ["", "unreviewed", "raw text", "topic\n", "x"*49, "1"*10, None]:
                db.execute("INSERT INTO autonomy_telemetry_daily VALUES('2026-01-08','memory_filtered',?,1)", (bad,))
                db.execute("INSERT INTO autonomy_telemetry_daily VALUES('2026-01-08',?,'topic',1)", (bad,))
            db.commit()
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(check_autonomy.main([tmp, "--warn-wal-mb", "0"]), 0)
            info = json.loads(output.getvalue())
            self.assertEqual(info["telemetry_details"], {"memory_filtered": {"topic": 7}})
            self.assertEqual(info["social_reviews"], 2)
            self.assertEqual(info["social_memories_v3"], 1)
            self.assertEqual(info["wal_bytes"], (Path(tmp) / "autonomy.local.sqlite3-wal").stat().st_size)
            self.assertIn("wal_above_threshold", info["warnings"])
            self.assertNotIn("wal_above_threshold", check_autonomy.inspect_autonomy_runtime(tmp)["warnings"])

    def test_undated_store_and_missing_wal(self):
        with TemporaryDirectory() as tmp:
            with closing(sqlite3.connect(Path(tmp) / "autonomy.local.sqlite3")) as db:
                db.executescript("""
                    CREATE TABLE autonomy_telemetry_daily(metric, detail, count);
                    INSERT INTO autonomy_telemetry_daily VALUES ('review_skipped','single_turn_casual',2);
                """)
            info = check_autonomy.inspect_autonomy_runtime(tmp)
            self.assertEqual(info["telemetry_details"], {"review_skipped": {"single_turn_casual": 2}})
            self.assertEqual(info["wal_bytes"], 0)


if __name__ == "__main__":
    unittest.main()
