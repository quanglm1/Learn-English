"""Web smoke tests (need Flask: pip install -r requirements.txt)."""
import importlib
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import flask  # noqa: F401
except ImportError:  # pragma: no cover
    flask = None


@unittest.skipIf(flask is None, "Flask not installed")
class WebTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        os.environ["DATABASE_PATH"] = str(Path(cls.tmp.name) / "web.db")
        os.environ["APP_PASSWORD"] = "secret"
        import db
        importlib.reload(db)
        import app
        cls.app = importlib.reload(app)
        cls.client = cls.app.app.test_client()

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("DATABASE_PATH", None)
        os.environ.pop("APP_PASSWORD", None)
        cls.tmp.cleanup()

    def _login(self):
        self.client.post("/login", data={"password": "secret"})
        html = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf" value="([^"]+)"', html).group(1)

    def test_requires_login(self):
        c = self.app.app.test_client()
        self.assertEqual(c.get("/").status_code, 302)
        self.assertEqual(c.get("/healthz").status_code, 200)

    def test_pages_and_flows(self):
        tok = self._login()
        for url in ["/", "/weeks", "/week/1", "/week/26", "/vocab", "/quiz", "/logs", "/guide", "/backup", "/more"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        r = self.client.post("/log", data={"csrf": tok, "session": "morning", "minutes": 30,
                                           "skills": ["reading", "vocab"], "next": "/"}, follow_redirects=True)
        self.assertIn("Đã ghi phiên học", r.get_data(as_text=True))
        # CSRF is enforced
        self.client.post("/log", data={"session": "morning", "minutes": 30, "skills": ["reading"]})
        conn = self.app.db.get_connection()
        self.assertEqual(self.app.db.get_stats(conn)["sessions"], 1)
        conn.close()
        r = self.client.post("/week/1/review", data={"csrf": tok, "vocab": 4, "reading": 4, "writing": 4,
                                                     "listening": 4, "speaking": 4}, follow_redirects=True)
        self.assertIn("Branch D", r.get_data(as_text=True))
        self.assertEqual(self.client.get("/backup/download").data[:15], b"SQLite format 3")

    def test_listening_speaking(self):
        import io
        tok = self._login()
        r = self.client.post("/listening", data={"csrf": tok, "source": "Lenny's Podcast", "minutes": "10",
                                                 "activity": "podcast"}, follow_redirects=True)
        self.assertIn("Đã lưu ghi chú nghe", r.get_data(as_text=True))
        r = self.client.post("/speaking/upload", data={"csrf": tok, "week": "1", "topic": "Intro",
                                                       "file": (io.BytesIO(b"fake-audio"), "intro.m4a")},
                             content_type="multipart/form-data", follow_redirects=True)
        self.assertIn("Đã upload", r.get_data(as_text=True))
        conn = self.app.db.get_connection()
        rid = conn.execute("SELECT MAX(id) FROM recordings").fetchone()[0]
        conn.close()
        self.assertEqual(self.client.get(f"/media/{rid}").data, b"fake-audio")
        for url in ["/listening", "/speaking", "/week/1"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.client.post(f"/speaking/{rid}/delete", data={"csrf": tok})
        self.assertEqual(self.client.get(f"/media/{rid}").status_code, 404)

    def test_reading_and_flashcards(self):
        tok = self._login()
        for url in ["/reading", "/flashcards"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        r = self.client.post("/reading", data={"csrf": tok, "title": "Stripe docs", "url": "https://stripe.com",
                                               "minutes": "15"}, follow_redirects=True)
        html = r.get_data(as_text=True)
        self.assertIn("Nhặt từ mới", html)
        conn = self.app.db.get_connection()
        rid = conn.execute("SELECT MAX(id) FROM reading_notes").fetchone()[0]
        conn.close()
        r = self.client.post(f"/reading/{rid}/word", data={
            "csrf": tok, "phrase": "zzidem <b>", "meaning": "bất biến",
            "context": "The endpoint is zzidem <b> so retries are safe."}, follow_redirects=True)
        html = r.get_data(as_text=True)
        self.assertIn("Đã thêm thẻ", html)
        self.assertIn("<mark>zzidem &lt;b&gt;</mark>", html)     # highlighted and escaped
        self.assertNotIn("<b> so retries", html)
        html = self.client.get("/flashcards").get_data(as_text=True)
        self.assertIn("zzidem &lt;b&gt;", html)
        self.assertIn("Xem đáp án", html)
        conn = self.app.db.get_connection()
        vid = self.app.db.find_vocab(conn, "zzidem <b>")["id"]
        conn.close()
        # CSRF enforced, bad grade rejected, good grade reschedules
        r = self.client.post(f"/flashcards/{vid}/rate", data={"grade": "2"}, follow_redirects=True)
        self.assertIn("hết hạn", r.get_data(as_text=True))
        self.assertIn("Xem đáp án", self.client.get("/flashcards").get_data(as_text=True))  # still due
        r = self.client.post(f"/flashcards/{vid}/rate", data={"csrf": tok, "grade": "7"}, follow_redirects=True)
        self.assertIn("không hợp lệ", r.get_data(as_text=True))
        r = self.client.post(f"/flashcards/{vid}/rate", data={"csrf": tok, "grade": "2"}, follow_redirects=True)
        html = r.get_data(as_text=True)
        self.assertIn("gặp lại sau 1 ngày", html)
        self.assertIn("Đã ôn xong", html)
        # vocab page shows the deck toggle; toggling out then in works
        self.assertIn("🃏", self.client.get("/vocab").get_data(as_text=True))
        r = self.client.post(f"/vocab/{vid}/card", data={"csrf": tok, "next": "/vocab"}, follow_redirects=True)
        self.assertIn("ra khỏi bộ flashcard", r.get_data(as_text=True))
        self.assertEqual(self.client.get(f"/reading/{rid}").status_code, 200)
        self.assertEqual(self.client.get("/reading/99999").status_code, 404)
        self.client.post(f"/reading/{rid}/delete", data={"csrf": tok})
        self.assertEqual(self.client.get(f"/reading/{rid}").status_code, 404)
        for url in ["/", "/more", "/vocab"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)


if __name__ == "__main__":
    unittest.main()
