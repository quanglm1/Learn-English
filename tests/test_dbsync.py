"""DB sync to an S3-compatible store (runs only when moto[server] + boto3 are installed)."""
import socket
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import boto3
    from moto.server import ThreadedMotoServer
except ImportError:  # pragma: no cover
    boto3 = None

import db  # noqa: E402


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@unittest.skipIf(boto3 is None, "boto3/moto not installed")
class DBSyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = _free_port()
        cls.server = ThreadedMotoServer(port=cls.port, verbose=False)
        cls.server.start()
        cls.client = boto3.client("s3", endpoint_url=f"http://127.0.0.1:{cls.port}", region_name="us-east-1",
                                  aws_access_key_id="k", aws_secret_access_key="s")
        cls.client.create_bucket(Bucket="eng")

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def _instance(self):
        import dbsync
        path = Path(tempfile.mkdtemp()) / "t.db"
        sync = dbsync.DBSync(self.client, "eng", path, key="db/test.db")
        pulled = sync.pull()
        conn = db.open_db(path)
        if not pulled:
            sync.push(conn)
        return sync, conn

    def test_roundtrip_and_conflict(self):
        a_sync, a = self._instance()
        db.add_daily_log(a, "morning", 30, "reading")
        self.assertEqual(a_sync.push(a), "ok")

        b_sync, b = self._instance()  # fresh disk -> pulls A's data
        self.assertEqual(b.execute("SELECT COUNT(*) FROM daily_logs").fetchone()[0], 1)

        c_sync, c = self._instance()
        db.add_daily_log(b, "evening", 20, "speaking")
        self.assertEqual(b_sync.push(b), "ok")
        db.add_daily_log(c, "evening", 99, "writing")  # stale instance writes
        self.assertEqual(c_sync.push(c), "conflict")
        minutes = sorted(r[0] for r in c.execute("SELECT minutes FROM daily_logs"))
        self.assertEqual(minutes, [20, 30])  # adopted remote
        keys = [o["Key"] for o in self.client.list_objects_v2(Bucket="eng", Prefix="db/conflicts/")["Contents"]]
        self.assertEqual(len(keys), 1)  # the stale write is kept, not lost

    def test_rejects_corrupt_remote(self):
        import dbsync
        self.client.put_object(Bucket="eng", Key="db/bad.db", Body=b"not sqlite")
        sync = dbsync.DBSync(self.client, "eng", Path(tempfile.mkdtemp()) / "t.db", key="db/bad.db")
        with self.assertRaises(ValueError):
            sync.pull()


if __name__ == "__main__":
    unittest.main()
