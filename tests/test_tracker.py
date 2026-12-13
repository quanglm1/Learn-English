"""Unit tests (standard library unittest). Run: python3 -m unittest discover -s tests"""
import io
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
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
        vid, created = db.add_or_update_vocab(self.conn, "Ping Me Later", meaning="quay lại")
        self.assertTrue(created)
        vid2, created2 = db.add_or_update_vocab(self.conn, "ping me later", example="Ping me later today.")
        self.assertEqual(vid, vid2)
        self.assertFalse(created2)
        db.mark_vocab_used(self.conn, "PING ME LATER")
        row = db.mark_vocab_used(self.conn, str(vid))
        self.assertEqual(row["mastered"], 0)
        row = db.mark_vocab_used(self.conn, "ping me later")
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

    def test_benchmark_and_migration(self):
        res = db.save_weekly_review(self.conn, dict(vocab=2, reading=2, writing=2, listening=2.5, speaking=2), week=4)
        self.assertEqual(res["benchmark"]["target"], 2.5)
        self.assertFalse(res["benchmark"]["passed"])
        res = db.save_weekly_review(self.conn, dict(vocab=4, reading=4, writing=4, listening=4, speaking=3.9), week=52)
        self.assertFalse(res["benchmark"]["passed"])  # final requires every skill >= 4.0
        self.assertIsNone(db.save_weekly_review(self.conn, dict(vocab=3, reading=3, writing=3, listening=3, speaking=3), week=1)["benchmark"])

    def test_reseed_keeps_progress_and_user_words(self):
        db.set_week_status(self.conn, 3, "completed")
        db.add_or_update_vocab(self.conn, "my own phrase", meaning="x", week=3)
        db.mark_vocab_used(self.conn, "oversee")
        db.seed_syllabus_if_empty(self.conn)
        self.assertEqual(db.get_week(self.conn, 3)["status"], "completed")
        self.assertIsNotNone(db.find_vocab(self.conn, "my own phrase"))
        self.assertEqual(db.find_vocab(self.conn, "oversee")["times_used"], 1)

    def test_backup_restore_roundtrip(self):
        backups = Path(self.tmp.name) / "backups"
        db.add_daily_log(self.conn, "morning", 30, "reading")
        snap = db.make_snapshot(self.conn, backups)
        db.add_daily_log(self.conn, "evening", 30, "writing")
        safety = db.restore_from_file(self.conn, snap, backups)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM daily_logs").fetchone()[0], 1)
        self.assertTrue(safety.exists())
        bad = Path(self.tmp.name) / "bad.db"
        bad.write_bytes(b"not a database")
        with self.assertRaises(ValueError):
            db.restore_from_file(self.conn, bad, backups)

    def test_listening_notes_and_tasks(self):
        nid = db.add_listening_note(self.conn, "BBC 6 Minute English", url="https://bbc.co.uk", minutes=6)
        self.assertTrue(db.toggle_listening_done(self.conn, nid))
        self.assertFalse(db.toggle_listening_done(self.conn, nid))
        self.assertEqual(len(db.list_listening_notes(self.conn, status="todo")), 1)
        with self.assertRaises(ValueError):
            db.add_listening_note(self.conn, "x", url="javascript:alert(1)")
        with self.assertRaises(ValueError):
            db.add_listening_note(self.conn, "  ")
        self.assertTrue(db.toggle_task(self.conn, 1, "m0"))
        self.assertIn("m0", db.get_task_checks(self.conn, 1))
        self.assertFalse(db.toggle_task(self.conn, 1, "m0"))
        with self.assertRaises(ValueError):
            db.toggle_task(self.conn, 1, "../x")

    def test_recordings_and_local_storage(self):
        import io
        import storage
        store = storage.LocalStorage(Path(self.tmp.name) / "up")
        key = storage.make_key(3, "My Intro!!.m4a")
        self.assertTrue(key.startswith("w03/") and key.endswith(".m4a"))
        size = store.save(io.BytesIO(b"abc"), key, "audio/mp4")
        rid = db.add_recording(self.conn, "local", key, week=3, filename="My Intro!!.m4a", size_bytes=size)
        db.update_recording(self.conn, rid, otter_accuracy="85", self_score="3.5", transcript=" hi ")
        row = db.get_recording(self.conn, rid)
        self.assertEqual((row["otter_accuracy"], row["self_score"], row["transcript"]), (85, 3.5, "hi"))
        with self.assertRaises(ValueError):
            db.update_recording(self.conn, rid, otter_accuracy="120")
        with self.assertRaises(ValueError):
            storage.safe_ext("virus.exe")
        with self.assertRaises(ValueError):
            store.path("../../etc/passwd")
        store.delete(key)
        self.assertFalse(store.path(key).exists())

    def test_full_vocabulary_targets(self):
        for w in range(1, 53):
            target = db.get_week(self.conn, w)["vocab_target"]
            self.assertEqual(len(db.list_vocab(self.conn, week=w)), target, w)
            for v in db.list_vocab(self.conn, week=w):
                self.assertTrue(v["meaning"] and v["example"], v["phrase"])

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
        self.assertEqual(s["vocab_total"], 840)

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


class ReadingTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.open_db(Path(self.tmp.name) / "r.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_capture_word_goes_to_vocabulary(self):
        rid = db.add_reading(self.conn, "Stripe docs", url="https://stripe.com/docs", minutes=15)
        vid, created = db.capture_word(self.conn, "flibbertigibbet", "người lắm chuyện", "A flibbertigibbet.", rid)
        self.assertTrue(created)
        row = db.find_vocab(self.conn, "flibbertigibbet")
        self.assertEqual((row["source_id"], row["context"], row["meaning"]),
                         (rid, "A flibbertigibbet.", "người lắm chuyện"))
        self.assertEqual([r for r in db.list_to_read(self.conn) if r["id"] == rid][0]["word_count"], 1)
        vid2, created2 = db.capture_word(self.conn, "Flibbertigibbet", "mới", None, rid)
        self.assertEqual((vid2, created2), (vid, False))
        self.assertEqual(db.find_vocab(self.conn, "flibbertigibbet")["meaning"], "mới")
        with self.assertRaises(LookupError):
            db.capture_word(self.conn, "x", source_id=9999)
        with self.assertRaises(ValueError):
            db.add_reading(self.conn, "  ")
        with self.assertRaises(ValueError):
            db.add_reading(self.conn, "t", url="javascript:alert(1)")

    def test_spaced_review_loop(self):
        vid, _ = db.capture_word(self.conn, "flibbertigibbet", "x")
        self.assertEqual(db.due_reviews(self.conn), [])                       # just met it: first look is tomorrow
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        self.assertEqual(db.due_reviews(self.conn, tomorrow)[0]["id"], vid)
        d = date(2026, 1, 1)
        seen = []
        for _ in range(4):
            seen.append(db.review_word(self.conn, vid, True, d)["review_due"])
        self.assertEqual(seen, ["2026-01-04", "2026-01-08", "2026-01-15", "2026-01-31"])
        row = db.review_word(self.conn, vid, False, d)                        # forgot -> restart
        self.assertEqual((row["review_step"], row["review_due"]), (0, "2026-01-02"))
        for _ in range(5):
            row = db.review_word(self.conn, vid, True, d)
        self.assertIsNone(row["review_due"])                                  # finished all rounds
        with self.assertRaises(LookupError):
            db.review_word(self.conn, vid, True, d)

    def test_library_seed_queue_and_done(self):
        items = self.conn.execute("SELECT COUNT(*) FROM reading_notes WHERE done=0 AND body IS NOT NULL").fetchone()[0]
        self.assertGreaterEqual(items, 9)
        self.assertEqual(db.seed_reading_library(self.conn), 0)               # idempotent
        queue = db.list_to_read(self.conn, 3)
        self.assertEqual(queue[0]["week_number"], 3)                           # this week first
        self.assertEqual([r["week_number"] for r in queue[1:3]], [2, 1])       # then older, newest first
        rid = queue[0]["id"]
        self.assertEqual(db.reading_done_today(self.conn), 0)
        db.set_reading_done(self.conn, rid, True)
        self.assertEqual(db.reading_done_today(self.conn), 1)
        self.assertNotIn(rid, [r["id"] for r in db.list_to_read(self.conn, 3)])
        self.assertEqual(db.list_reading(self.conn)[0]["id"], rid)
        db.delete_reading(self.conn, rid)                                      # deleted stays deleted
        self.conn.close()
        self.conn = db.open_db(Path(self.tmp.name) / "r.db")
        self.assertIsNone(db.get_reading(self.conn, rid))

    def test_old_db_migrates_and_delete_keeps_words(self):
        old = Path(self.tmp.name) / "old.db"
        raw = sqlite3.connect(old)
        raw.executescript("CREATE TABLE vocabulary (id INTEGER PRIMARY KEY AUTOINCREMENT, phrase TEXT NOT NULL,"
                          " meaning TEXT, example TEXT, week_number INTEGER, times_used INTEGER NOT NULL DEFAULT 0,"
                          " mastered INTEGER NOT NULL DEFAULT 0, created_at TEXT, last_used_at TEXT);"
                          "INSERT INTO vocabulary (phrase) VALUES ('legacy');")
        raw.close()
        conn = db.get_connection(old)
        db.init_db(conn)
        self.assertTrue({"context", "source_id"} <= {r[1] for r in conn.execute("PRAGMA table_info(vocabulary)")})
        conn.close()
        rid = db.add_reading(self.conn, "Article")
        db.capture_word(self.conn, "leverage", "tận dụng", source_id=rid)
        self.assertTrue(db.delete_reading(self.conn, rid))
        self.assertIsNone(db.find_vocab(self.conn, "leverage")["source_id"])
        self.assertIn("reading_notes", db.export_json(self.conn))


if __name__ == "__main__":
    unittest.main()
