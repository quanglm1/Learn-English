"""Keep the SQLite file in Backblaze B2 so the app can run on hosts with an ephemeral disk
(e.g. Render Free).

Flow:
  * boot  -> pull(): download db/study_tracker.db from B2 (404 = first run, start fresh).
             Any other error aborts startup, so an empty DB never overwrites the real one.
  * every successful write request -> push(): consistent copy (SQLite backup API) uploaded to B2.
  * once a day -> push_daily(): extra copy under db/daily/YYYY-MM-DD.db.
  * conflict guard: before uploading, compare the remote ETag with the one we last saw. If another
    instance wrote in between (e.g. during a deploy), our copy is saved under db/conflicts/ and the
    remote version is adopted, so nothing is silently overwritten.

Enable with DB_SYNC=b2 plus the B2_* variables used by storage.py.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import tempfile
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import db

log = logging.getLogger("dbsync")


class SyncError(RuntimeError):
    pass


class DBSync:
    def __init__(self, client, bucket: str, db_path: Path, key: str = "db/study_tracker.db"):
        self.client = client
        self.bucket = bucket
        self.db_path = Path(db_path)
        self.key = key
        self.etag: Optional[str] = None
        self.dirty = False
        self.last_push: Optional[datetime] = None
        self.last_error: Optional[str] = None
        self.last_daily: Optional[str] = None
        self.conflicts = 0
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def _head_etag(self, key: Optional[str] = None) -> Optional[str]:
        from botocore.exceptions import ClientError
        try:
            return self.client.head_object(Bucket=self.bucket, Key=key or self.key)["ETag"]
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in ("404", "NoSuchKey", "NotFound"):
                return None
            raise

    def _snapshot(self, conn: sqlite3.Connection) -> Path:
        tmp = Path(tempfile.mkdtemp()) / "sync.db"
        return db.backup_to(conn, tmp)

    def _put(self, key: str, path: Path) -> str:
        with open(path, "rb") as f:
            res = self.client.put_object(Bucket=self.bucket, Key=key, Body=f,
                                         ContentType="application/x-sqlite3")
        return res["ETag"]

    # ------------------------------------------------------------------ public API
    def pull(self) -> bool:
        """Download the remote DB over the local file. Returns False if none exists yet."""
        with self._lock:
            etag = self._head_etag()
            if etag is None:
                log.info("no remote database at %s; starting fresh", self.key)
                return False
            # Download next to the target so os.replace stays on one filesystem
            # (/tmp is often a different device, e.g. on Render -> EXDEV).
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=self.db_path.parent,
                                            prefix=".remote-", suffix=".db")
            os.close(fd)
            tmp = Path(tmp_name)
            try:
                self.client.download_file(self.bucket, self.key, str(tmp))
                db.validate_backup_file(tmp)
                for suffix in ("-wal", "-shm"):
                    Path(str(self.db_path) + suffix).unlink(missing_ok=True)
                os.replace(tmp, self.db_path)
            finally:
                tmp.unlink(missing_ok=True)
            self.etag = etag
            log.info("pulled database from B2 (%s)", self.key)
            return True

    def push(self, conn: sqlite3.Connection) -> str:
        """Upload the current DB. Returns 'ok' or 'conflict'."""
        with self._lock:
            snap = self._snapshot(conn)
            try:
                remote = self._head_etag()
                if remote is not None and self.etag is not None and remote != self.etag:
                    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                    self._put(f"db/conflicts/study_tracker-{stamp}.db", snap)
                    self.conflicts += 1
                    log.warning("remote DB changed by another instance; local copy saved to db/conflicts/")
                    # adopt the remote version
                    tmp = Path(tempfile.mkdtemp()) / "remote.db"
                    self.client.download_file(self.bucket, self.key, str(tmp))
                    db.validate_backup_file(tmp)
                    src = sqlite3.connect(str(tmp))
                    try:
                        src.backup(conn)
                    finally:
                        src.close()
                    self.etag = remote
                    self.dirty = False
                    return "conflict"
                self.etag = self._put(self.key, snap)
                self.dirty = False
                self.last_push = datetime.now()
                self.last_error = None
                return "ok"
            except Exception as exc:
                self.dirty = True
                self.last_error = f"{exc.__class__.__name__}: {exc}"
                raise
            finally:
                snap.unlink(missing_ok=True)

    def push_daily(self, conn: sqlite3.Connection) -> bool:
        today = date.today().isoformat()
        if self.last_daily == today:
            return False
        key = f"db/daily/study_tracker-{today}.db"
        if self._head_etag(key) is None:
            snap = self._snapshot(conn)
            try:
                self._put(key, snap)
            finally:
                snap.unlink(missing_ok=True)
        self.last_daily = today
        return True


def from_env(db_path: Path, store=None) -> Optional[DBSync]:
    if os.environ.get("DB_SYNC", "").lower() != "b2":
        return None
    import storage
    try:
        store = store if store is not None else storage.from_env(db_path.parent / "uploads")
        if store.kind != "b2":
            raise SyncError("DB_SYNC=b2 nhưng chưa khai báo đủ B2_KEY_ID, B2_APP_KEY, B2_BUCKET")
        store.check()
    except storage.B2ConfigError as exc:
        raise SyncError(str(exc)) from exc
    return DBSync(store.client, store.bucket, db_path, key=os.environ.get("B2_DB_KEY", "db/study_tracker.db"))
