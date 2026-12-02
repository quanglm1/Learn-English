"""Unit tests (standard library unittest). Run: python3 -m unittest discover -s tests"""
import io
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db  # noqa: E402
import tracker  # noqa: E402


class TrackerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "t.db"
        self.conn = db.open_db(self.db_path)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    # FR-01
    def test_seed_loads_52_weeks_and_is_idempotent(self):
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM weeks").fetchone()[0], 52)
        db.set_week_status(self.conn, 1, "completed")
        self.assertEqual(db.seed_syllabus_if_empty(self.conn), 0)
        self.assertEqual(db.get_week(self.conn, 1)["status"], "completed")

    def test_phases_and_content(self):
        for n in range(1, 53):
            w = db.get_week(self.conn, n)
            self.assertTrue(w["tasks"] and w["sources"] and w["sunday_test"])
        self.assertTrue(db.get_week(self.conn, 1)["phase"].startswith("Q1"))
        self.assertTrue(db.get_week(self.conn, 14)["phase"].startswith("Q2"))
        self.assertTrue(db.get_week(self.conn, 27)["phase"].startswith("Q3"))
        self.assertTrue(db.get_week(self.conn, 52)["phase"].startswith("Q4"))

    def test_status_check_constraint(self):
        with self.assertRaises(sqlite3.IntegrityError):
            with self.conn:
                self.conn.execute("UPDATE weeks SET status='done' WHERE week_number=1")

    def test_current_week(self):
        self.assertEqual(db.get_current_week_number(self.conn), 1)
        db.set_week_status(self.conn, 1, "completed")
        self.assertEqual(db.get_current_week_number(self.conn), 2)

    # FR-02
    def test_daily_log_validation(self):
        db.add_daily_log(self.conn, "morning", 30, "reading,vocab", log_date="2026-01-05")
        self.assertEqual(db.get_week(self.conn, 1)["status"], "in_progress")
        with self.assertRaises(ValueError):
            db.add_daily_log(self.conn, "morning", 0, "reading")
        with self.assertRaises(ValueError):
            db.add_daily_log(self.conn, "noon", 10, "reading")
        with self.assertRaises(ValueError):
            db.add_daily_log(self.conn, "evening", 10, "cooking")
        with self.assertRaises(ValueError):
            db.add_daily_log(self.conn, "evening", 10, "writing", log_date="2026-13-01")

    # FR-03
    def test_vocab_case_insensitive_and_mastery(self):
        vid, created = db.add_or_update_vocab(self.conn, "Circle Back", meaning="quay lại")
        self.assertTrue(created)
        vid2, created2 = db.add_or_update_vocab(self.conn, "circle back", example="Let's circle back.")
        self.assertEqual(vid, vid2)
        self.assertFalse(created2)
        db.mark_vocab_used(self.conn, "CIRCLE BACK")
        row = db.mark_vocab_used(self.conn, str(vid))
        self.assertEqual(row["mastered"], 0)
        row = db.mark_vocab_used(self.conn, "circle back")
        self.assertEqual((row["times_used"], row["mastered"]), (3, 1))
        self.assertEqual(row["meaning"], "quay lại")
        with self.assertRaises(LookupError):
            db.mark_vocab_used(self.conn, "nonexistent phrase xyz")

    # FR-04
    def test_branches(self):
        def s(v, r, w, l, sp):
            return dict(vocab=v, reading=r, writing=w, listening=l, speaking=sp)
        self.assertEqual(db.compute_adjustment_branch(s(4, 4, 4, 3.5, 4))[0], "D")
        self.assertEqual(db.compute_adjustment_branch(s(4, 4, 2, 2.5, 4))[0], "A")
        self.assertEqual(db.compute_adjustment_branch(s(4, 4, 4, 4, 2.9))[0], "A")
        self.assertEqual(db.compute_adjustment_branch(s(4, 2, 2.5, 4, 4))[0], "C-Write")
        self.assertEqual(db.compute_adjustment_branch(s(4, 2.5, 3, 4, 4))[0], "R")
        code, _, weakest = db.compute_adjustment_branch(s(3, 3.2, 3.4, 3.1, 3.3))
        self.assertEqual((code, weakest), ("B/C", "vocab"))
        with self.assertRaises(ValueError):
            db.compute_adjustment_branch(s(6, 3, 3, 3, 3))

    def test_review_advances_weeks(self):
        res = db.save_weekly_review(self.conn, dict(vocab=3, reading=3, writing=3, listening=3, speaking=3), week=1)
        self.assertEqual(res["next_week"], 2)
        self.assertEqual(db.get_week(self.conn, 1)["status"], "completed")
        self.assertEqual(db.get_week(self.conn, 2)["status"], "in_progress")
        # Re-review overwrites, does not duplicate
        db.save_weekly_review(self.conn, dict(vocab=4, reading=4, writing=4, listening=4, speaking=4), week=1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM weekly_reviews").fetchone()[0], 1)
        self.assertEqual(db.get_review(self.conn, 1)["adjustment_branch"], "D")

    # FR-05
    def test_streak(self):
        t = date(2026, 3, 10)
        self.assertEqual(db.compute_streak(["2026-03-10", "2026-03-09", "2026-03-07"], t), 2)
        self.assertEqual(db.compute_streak(["2026-03-09", "2026-03-08"], t), 2)
        self.assertEqual(db.compute_streak(["2026-03-08"], t), 0)

    def test_stats(self):
        db.add_daily_log(self.conn, "morning", 40, "reading,vocab,listening")
        db.add_daily_log(self.conn, "evening", 50, "writing,speaking")
        s = db.get_stats(self.conn)
        self.assertEqual((s["total_minutes"], s["sessions"], s["streak"]), (90, 2, 1))
        self.assertEqual(s["total_hours"], 1.5)
        self.assertEqual(s["vocab_total"], 260)

    def test_cli_smoke(self):
        old = db.DB_PATH
        db.DB_PATH = self.db_path
        try:
            for argv in (["week"], ["week", "-w", "30"], ["stats"], ["vocab-list", "--unmastered"],
                         ["log", "--session", "morning", "--minutes", "30", "--skills", "reading,writing"],
                         ["vocab-add", "touch base", "--used"], ["vocab-use", "touch base"],
                         ["review", "--vocab", "3", "--reading", "3", "--writing", "2", "--listening", "3",
                          "--speaking", "3"], ["set-week", "5", "in_progress"]):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(tracker.main(argv), 0, argv)
        finally:
            db.DB_PATH = old


if __name__ == "__main__":
    unittest.main()
