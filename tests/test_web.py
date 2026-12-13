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
        for url in ["/", "/weeks", "/week/1", "/week/26", "/vocab", "/quiz", "/logs", "/guide", "/backup", "/practice", "/history"]:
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

    def test_reading_capture(self):
        tok = self._login()
        # the bundled articles are queued, and today's reading step opens one directly
        html = self.client.get("/reading").get_data(as_text=True)
        self.assertIn("Cần đọc", html)
        self.assertIn("LinkedIn summaries", html)
        home = self.client.get("/").get_data(as_text=True)
        self.assertRegex(home, r'href="/reading/\d+"')
        # own article with pasted body
        body = "## Title\n\nThe endpoint is zzidem <b> so retries are safe.\n\n- one\n- two"
        r = self.client.post("/reading", data={"csrf": tok, "title": "Own article", "body": body},
                             follow_redirects=True)
        html = r.get_data(as_text=True)
        self.assertIn('id="reader-body"', html)
        self.assertIn("<h2>Title</h2>", html)
        self.assertIn("<li>two</li>", html)
        self.assertIn("zzidem &lt;b&gt; so", html)                 # escaped, never raw HTML
        self.assertNotIn("<b> so retries", html)
        conn = self.app.db.get_connection()
        rid = conn.execute("SELECT MAX(id) FROM reading_notes").fetchone()[0]
        conn.close()
        # background capture from the reader returns JSON and marks the word on reload
        r = self.client.post(f"/reading/{rid}/word", headers={"X-Requested-With": "fetch"}, data={
            "csrf": tok, "phrase": "zzidem <b>", "meaning": "bất biến", "context": "The endpoint is zzidem <b>."})
        self.assertEqual(r.get_json()["ok"], True)
        bad = self.client.post(f"/reading/{rid}/word", headers={"X-Requested-With": "fetch"},
                               data={"csrf": tok, "phrase": "  "})
        self.assertEqual((bad.status_code, bad.get_json()["ok"]), (400, False))
        html = self.client.get(f"/reading/{rid}").get_data(as_text=True)
        self.assertIn('<mark class="got">zzidem &lt;b&gt;</mark>', html)
        self.assertIn("bất biến", self.client.get("/vocab?q=zzidem&scope=all").get_data(as_text=True))
        # finishing sends you back to Today and counts it
        r = self.client.post(f"/reading/{rid}/done", data={"csrf": tok}, follow_redirects=True)
        self.assertIn("Đã đọc xong", r.get_data(as_text=True))
        self.assertIn("Own article", self.client.get("/reading").get_data(as_text=True))
        # review flow
        self.assertEqual(self.client.get("/words/review").status_code, 200)
        conn = self.app.db.get_connection()
        vid = self.app.db.find_vocab(conn, "zzidem <b>")["id"]
        conn.execute("UPDATE vocabulary SET review_due='2000-01-01' WHERE id=?", (vid,))
        conn.commit(); conn.close()
        self.assertIn("Xem nghĩa", self.client.get("/words/review").get_data(as_text=True))
        r = self.client.post(f"/words/review/{vid}", data={"csrf": tok, "answer": "no"}, follow_redirects=True)
        self.assertIn("mai gặp lại", r.get_data(as_text=True))
        self.assertEqual(self.client.get("/reading/99999").status_code, 404)
        self.client.post(f"/reading/{rid}/delete", data={"csrf": tok})
        self.assertEqual(self.client.get(f"/reading/{rid}").status_code, 404)
        for url in ["/", "/practice", "/history", "/vocab"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)


if __name__ == "__main__":
    unittest.main()
