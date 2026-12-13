"""SQLite data layer for the English 52-Week Tracker.

Standard library only. Every write runs inside a transaction (``with conn:``)
and integrity rules are enforced by CHECK constraints in the schema.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = Path(
    os.environ.get("DATABASE_PATH")
    or os.environ.get("ENGLISH_TRACKER_DB")
    or DATA_DIR / "study_tracker.db"
)
SYLLABUS_PATH = Path(os.environ.get("ENGLISH_TRACKER_SYLLABUS", DATA_DIR / "syllabus_52_weeks.json"))

TOTAL_WEEKS = 52
SKILLS: Tuple[str, ...] = ("vocab", "reading", "writing", "listening", "speaking")
SESSIONS: Tuple[str, ...] = ("morning", "evening")
STATUSES: Tuple[str, ...] = ("pending", "in_progress", "completed")
MASTERY_THRESHOLD = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS weeks (
    week_number   INTEGER PRIMARY KEY CHECK (week_number BETWEEN 1 AND 52),
    phase         TEXT NOT NULL,
    title         TEXT NOT NULL,
    focus         TEXT,
    sources       TEXT NOT NULL DEFAULT '[]',
    tasks         TEXT NOT NULL DEFAULT '[]',
    sunday_test   TEXT,
    vocab_target  INTEGER NOT NULL DEFAULT 0 CHECK (vocab_target >= 0),
    test_type     TEXT NOT NULL DEFAULT 'weekly'
                  CHECK (test_type IN ('weekly', 'monthly', 'quarter', 'final')),
    pass_score    REAL CHECK (pass_score IS NULL OR pass_score BETWEEN 1.0 AND 5.0),
    status        TEXT NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending', 'in_progress', 'completed')),
    started_at    TEXT,
    completed_at  TEXT
);

CREATE TABLE IF NOT EXISTS daily_logs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    log_date     TEXT NOT NULL CHECK (log_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    week_number  INTEGER NOT NULL REFERENCES weeks(week_number) ON DELETE CASCADE,
    session      TEXT NOT NULL CHECK (session IN ('morning', 'evening')),
    minutes      INTEGER NOT NULL CHECK (minutes > 0),
    skills       TEXT NOT NULL CHECK (length(skills) > 0),
    notes        TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_daily_logs_date ON daily_logs(log_date);
CREATE INDEX IF NOT EXISTS idx_daily_logs_week ON daily_logs(week_number);

CREATE TABLE IF NOT EXISTS vocabulary (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    phrase        TEXT NOT NULL CHECK (length(trim(phrase)) > 0),
    meaning       TEXT,
    example       TEXT,
    week_number   INTEGER REFERENCES weeks(week_number) ON DELETE SET NULL,
    times_used    INTEGER NOT NULL DEFAULT 0 CHECK (times_used >= 0),
    mastered      INTEGER NOT NULL DEFAULT 0 CHECK (mastered IN (0, 1)),
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    last_used_at  TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_vocab_phrase_ci ON vocabulary(LOWER(phrase));

CREATE TABLE IF NOT EXISTS weekly_reviews (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    week_number        INTEGER NOT NULL UNIQUE REFERENCES weeks(week_number) ON DELETE CASCADE,
    review_date        TEXT NOT NULL,
    vocab_score        REAL NOT NULL CHECK (vocab_score BETWEEN 1.0 AND 5.0),
    reading_score      REAL NOT NULL CHECK (reading_score BETWEEN 1.0 AND 5.0),
    writing_score      REAL NOT NULL CHECK (writing_score BETWEEN 1.0 AND 5.0),
    listening_score    REAL NOT NULL CHECK (listening_score BETWEEN 1.0 AND 5.0),
    speaking_score     REAL NOT NULL CHECK (speaking_score BETWEEN 1.0 AND 5.0),
    average_score      REAL NOT NULL,
    weakest_skill      TEXT NOT NULL CHECK (weakest_skill IN ('vocab','reading','writing','listening','speaking')),
    adjustment_branch  TEXT NOT NULL,
    recommendation     TEXT NOT NULL,
    notes              TEXT,
    created_at         TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS recordings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    week_number     INTEGER NOT NULL REFERENCES weeks(week_number) ON DELETE CASCADE,
    rec_date        TEXT NOT NULL CHECK (rec_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    topic           TEXT,
    storage         TEXT NOT NULL CHECK (storage IN ('local', 'b2')),
    storage_key     TEXT NOT NULL UNIQUE,
    filename        TEXT,
    content_type    TEXT,
    size_bytes      INTEGER CHECK (size_bytes IS NULL OR size_bytes >= 0),
    duration_sec    INTEGER CHECK (duration_sec IS NULL OR duration_sec >= 0),
    transcript      TEXT,
    notes           TEXT,
    otter_accuracy  INTEGER CHECK (otter_accuracy IS NULL OR otter_accuracy BETWEEN 0 AND 100),
    self_score      REAL CHECK (self_score IS NULL OR self_score BETWEEN 1.0 AND 5.0),
    created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_recordings_week ON recordings(week_number);

CREATE TABLE IF NOT EXISTS listening_notes (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    week_number  INTEGER NOT NULL REFERENCES weeks(week_number) ON DELETE CASCADE,
    note_date    TEXT NOT NULL CHECK (note_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    source       TEXT NOT NULL CHECK (length(trim(source)) > 0),
    url          TEXT,
    minutes      INTEGER CHECK (minutes IS NULL OR minutes > 0),
    activity     TEXT NOT NULL DEFAULT 'listen'
                 CHECK (activity IN ('listen', 'dictation', 'shadowing', 'podcast', 'video', 'meeting')),
    notes        TEXT,
    new_phrases  TEXT,
    done         INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
    done_at      TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_listening_week ON listening_notes(week_number);

CREATE TABLE IF NOT EXISTS reading_notes (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    week_number  INTEGER NOT NULL REFERENCES weeks(week_number) ON DELETE CASCADE,
    note_date    TEXT NOT NULL CHECK (note_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    title        TEXT NOT NULL CHECK (length(trim(title)) > 0),
    url          TEXT,
    minutes      INTEGER CHECK (minutes IS NULL OR minutes > 0),
    notes        TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_reading_week ON reading_notes(week_number);

CREATE TABLE IF NOT EXISTS task_checks (
    week_number  INTEGER NOT NULL REFERENCES weeks(week_number) ON DELETE CASCADE,
    task_key     TEXT NOT NULL CHECK (length(task_key) BETWEEN 1 AND 20),
    done_at      TEXT NOT NULL,
    PRIMARY KEY (week_number, task_key)
);
"""

LISTEN_ACTIVITIES = {
    "listen": "Nghe hiểu", "dictation": "Nghe chép chính tả", "shadowing": "Shadowing",
    "podcast": "Podcast", "video": "Video", "meeting": "Họp/phỏng vấn thật",
}

BRANCHES: Dict[str, str] = {
    "D": "Branch D - Scale Up: Tăng độ khó — luyện phản xạ khi bị ngắt lời, trả lời câu hỏi "
         "đào sâu nhiều tầng (drill-down) hoặc mock interview 1-1 trên Pramp.",
    "A": "Branch A - Audio/Speech Fix: Tối đa 2 cụm từ mới/ngày; dành 70% ca sáng cho nghe chép "
         "chính tả (dictation) & shadowing tốc độ 0.85x; kiểm tra phát âm qua transcript trên Otter.ai.",
    "C-Write": "Branch C-Write - Writing & Structure: Đưa kết luận lên câu đầu tiên (BLUF/PREP); "
               "luyện viết bản cập nhật ngắn 100–150 từ, rà soát ngữ pháp và độ súc tích.",
    "R": "Branch R - Reading & Context: 15 phút mỗi sáng đọc specs, JDs hoặc bài viết kỹ thuật, "
         "nhặt 4–5 collocations theo ngữ cảnh.",
    "B/C": "Branch B/C - Fluency & Structure: Bỏ đọc kịch bản viết sẵn; luyện nói theo khung "
           "thời gian 4/3/2 và chỉ dùng dàn ý tối đa 3 từ khóa.",
}


# --------------------------------------------------------------------------- connection
def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


# Columns added after the first release: (name, definition). Applied with ALTER TABLE on old DBs.
MIGRATIONS = {
    "weeks": [
        ("vocab_target", "INTEGER NOT NULL DEFAULT 0 CHECK (vocab_target >= 0)"),
        ("test_type", "TEXT NOT NULL DEFAULT 'weekly' CHECK (test_type IN ('weekly','monthly','quarter','final'))"),
        ("pass_score", "REAL CHECK (pass_score IS NULL OR pass_score BETWEEN 1.0 AND 5.0)"),
    ],
    # Flashcards: a vocabulary row is "in the deck" when card_due is not NULL.
    "vocabulary": [
        ("context", "TEXT"),
        ("source_id", "INTEGER REFERENCES reading_notes(id) ON DELETE SET NULL"),
        ("card_due", "TEXT"),
        ("card_interval", "INTEGER NOT NULL DEFAULT 0"),
        ("card_ease", "REAL NOT NULL DEFAULT 2.5"),
        ("card_reps", "INTEGER NOT NULL DEFAULT 0"),
        ("card_lapses", "INTEGER NOT NULL DEFAULT 0"),
        ("card_reviewed_at", "TEXT"),
    ],
}


def init_db(conn: sqlite3.Connection) -> None:
    with conn:
        conn.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():
            existing = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            for name, definition in cols:
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_vocab_card_due ON vocabulary(card_due)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_vocab_source ON vocabulary(source_id)")


_META_CACHE: Dict[str, Any] = {}


def load_syllabus_meta(syllabus_path: Optional[Path] = None) -> Dict[str, Any]:
    """Session structure, fixed sources, rubric and AI prompt template from the syllabus JSON."""
    path = Path(syllabus_path) if syllabus_path else SYLLABUS_PATH
    key = str(path)
    if key not in _META_CACHE:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        _META_CACHE[key] = {k: v for k, v in data.items() if k != "weeks"}
    return _META_CACHE[key]


def seed_syllabus_if_empty(conn: sqlite3.Connection, syllabus_path: Optional[Path] = None) -> int:
    """Load the syllabus. Weeks are upserted (content only), vocabulary uses INSERT OR IGNORE,
    so existing progress and the user's own words are never overwritten.

    Returns the number of newly inserted weeks.
    """
    path = Path(syllabus_path) if syllabus_path else SYLLABUS_PATH
    if not path.exists():
        if conn.execute("SELECT COUNT(*) FROM weeks").fetchone()[0] > 0:
            return 0  # already seeded; the JSON is only needed on first run
        raise FileNotFoundError(f"Không tìm thấy file giáo trình: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    weeks = data["weeks"] if isinstance(data, dict) else data
    inserted = 0
    with conn:
        for w in weeks:
            existed = conn.execute(
                "SELECT 1 FROM weeks WHERE week_number=?", (int(w["week"]),)
            ).fetchone()
            # Upsert syllabus *content* only; progress columns (status, dates) are never touched.
            conn.execute(
                """INSERT INTO weeks
                   (week_number, phase, title, focus, sources, tasks, sunday_test,
                    vocab_target, test_type, pass_score)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(week_number) DO UPDATE SET
                     phase=excluded.phase, title=excluded.title, focus=excluded.focus,
                     sources=excluded.sources, tasks=excluded.tasks, sunday_test=excluded.sunday_test,
                     vocab_target=excluded.vocab_target, test_type=excluded.test_type,
                     pass_score=excluded.pass_score""",
                (
                    int(w["week"]), w["phase"], w["title"], w.get("focus"),
                    json.dumps(w.get("sources", []), ensure_ascii=False),
                    json.dumps(w.get("tasks", []), ensure_ascii=False),
                    w.get("sunday_test"), int(w.get("vocab_target", 0)),
                    w.get("test_type", "weekly"), w.get("pass_score"),
                ),
            )
            inserted += 0 if existed else 1
            for v in w.get("vocabulary", []):
                conn.execute(
                    """INSERT OR IGNORE INTO vocabulary (phrase, meaning, example, week_number)
                       VALUES (?, ?, ?, ?)""",
                    (v["phrase"].strip(), v.get("meaning"), v.get("example"), int(w["week"])),
                )
                # Fill in examples added to the syllabus later, never overwriting user edits.
                if v.get("example"):
                    conn.execute(
                        """UPDATE vocabulary SET example = ?
                           WHERE LOWER(phrase) = LOWER(?) AND (example IS NULL OR example = '')""",
                        (v["example"], v["phrase"].strip()),
                    )
    return inserted


def open_db(db_path: Optional[Path] = None, syllabus_path: Optional[Path] = None) -> sqlite3.Connection:
    """Open the database, creating schema and seeding the syllabus on first run."""
    conn = get_connection(db_path)
    init_db(conn)
    seed_syllabus_if_empty(conn, syllabus_path)
    return conn


# --------------------------------------------------------------------------- helpers
def _today() -> str:
    return date.today().isoformat()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _validate_week(week: int) -> int:
    week = int(week)
    if not 1 <= week <= TOTAL_WEEKS:
        raise ValueError(f"Tuần phải trong khoảng 1..{TOTAL_WEEKS}, nhận được {week}")
    return week


def _validate_date(value: str) -> str:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    except ValueError as exc:
        raise ValueError(f"Ngày không hợp lệ (cần YYYY-MM-DD): {value}") from exc


def parse_skills(skills: Iterable[str] | str) -> List[str]:
    if isinstance(skills, str):
        skills = skills.split(",")
    result: List[str] = []
    for s in skills:
        s = s.strip().lower()
        if not s:
            continue
        if s not in SKILLS:
            raise ValueError(f"Kỹ năng không hợp lệ: '{s}'. Chọn trong: {', '.join(SKILLS)}")
        if s not in result:
            result.append(s)
    if not result:
        raise ValueError("Cần ít nhất một kỹ năng")
    return result


# --------------------------------------------------------------------------- weeks
def get_current_week_number(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT MIN(week_number) FROM weeks WHERE status = 'in_progress'"
    ).fetchone()
    if row[0] is not None:
        return int(row[0])
    row = conn.execute("SELECT MIN(week_number) FROM weeks WHERE status = 'pending'").fetchone()
    if row[0] is not None:
        return int(row[0])
    return TOTAL_WEEKS


def get_week(conn: sqlite3.Connection, week: int) -> Optional[Dict[str, Any]]:
    week = _validate_week(week)
    row = conn.execute("SELECT * FROM weeks WHERE week_number = ?", (week,)).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["sources"] = json.loads(d["sources"] or "[]")
    d["tasks"] = json.loads(d["tasks"] or "[]")
    return d


def set_week_status(conn: sqlite3.Connection, week: int, status: str) -> None:
    week = _validate_week(week)
    if status not in STATUSES:
        raise ValueError(f"Trạng thái không hợp lệ: {status}. Chọn trong: {', '.join(STATUSES)}")
    with conn:
        if status == "pending":
            conn.execute(
                "UPDATE weeks SET status='pending', started_at=NULL, completed_at=NULL WHERE week_number=?",
                (week,),
            )
        elif status == "in_progress":
            conn.execute(
                """UPDATE weeks SET status='in_progress',
                       started_at=COALESCE(started_at, ?), completed_at=NULL
                   WHERE week_number=?""",
                (_now(), week),
            )
        else:
            conn.execute(
                """UPDATE weeks SET status='completed',
                       started_at=COALESCE(started_at, ?), completed_at=?
                   WHERE week_number=?""",
                (_now(), _now(), week),
            )


def get_recent_logs(conn: sqlite3.Connection, week: Optional[int] = None, limit: int = 10) -> List[sqlite3.Row]:
    if week is None:
        return conn.execute(
            "SELECT * FROM daily_logs ORDER BY log_date DESC, id DESC LIMIT ?", (limit,)
        ).fetchall()
    return conn.execute(
        "SELECT * FROM daily_logs WHERE week_number=? ORDER BY log_date DESC, id DESC LIMIT ?",
        (_validate_week(week), limit),
    ).fetchall()


# --------------------------------------------------------------------------- daily logs
def add_daily_log(
    conn: sqlite3.Connection,
    session: str,
    minutes: int,
    skills: Iterable[str] | str,
    week: Optional[int] = None,
    log_date: Optional[str] = None,
    notes: Optional[str] = None,
) -> int:
    if session not in SESSIONS:
        raise ValueError(f"Ca học không hợp lệ: {session}. Chọn: morning hoặc evening")
    minutes = int(minutes)
    if minutes <= 0:
        raise ValueError("Số phút phải > 0")
    skill_list = parse_skills(skills)
    week = _validate_week(week) if week is not None else get_current_week_number(conn)
    log_date = _validate_date(log_date) if log_date else _today()
    with conn:
        cur = conn.execute(
            """INSERT INTO daily_logs (log_date, week_number, session, minutes, skills, notes)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (log_date, week, session, minutes, ",".join(skill_list), notes),
        )
        # Logging into a pending week starts it automatically.
        conn.execute(
            """UPDATE weeks SET status='in_progress', started_at=COALESCE(started_at, ?)
               WHERE week_number=? AND status='pending'""",
            (_now(), week),
        )
    return int(cur.lastrowid)


# --------------------------------------------------------------------------- vocabulary
def find_vocab(conn: sqlite3.Connection, key: str) -> Optional[sqlite3.Row]:
    key = str(key).strip()
    if key.isdigit():
        row = conn.execute("SELECT * FROM vocabulary WHERE id=?", (int(key),)).fetchone()
        if row:
            return row
    return conn.execute(
        "SELECT * FROM vocabulary WHERE LOWER(phrase) = LOWER(?)", (key,)
    ).fetchone()


def add_or_update_vocab(
    conn: sqlite3.Connection,
    phrase: str,
    meaning: Optional[str] = None,
    example: Optional[str] = None,
    week: Optional[int] = None,
    used: bool = False,
) -> Tuple[int, bool]:
    """Insert a phrase, or update the existing one (case-insensitive match).

    Returns (vocab_id, created).
    """
    phrase = phrase.strip()
    if not phrase:
        raise ValueError("Cụm từ không được rỗng")
    week = _validate_week(week) if week is not None else get_current_week_number(conn)
    existing = conn.execute(
        "SELECT * FROM vocabulary WHERE LOWER(phrase) = LOWER(?)", (phrase,)
    ).fetchone()
    with conn:
        if existing is None:
            cur = conn.execute(
                "INSERT INTO vocabulary (phrase, meaning, example, week_number) VALUES (?, ?, ?, ?)",
                (phrase, meaning, example, week),
            )
            vocab_id, created = int(cur.lastrowid), True
        else:
            vocab_id, created = int(existing["id"]), False
            conn.execute(
                """UPDATE vocabulary SET meaning=COALESCE(?, meaning),
                       example=COALESCE(?, example) WHERE id=?""",
                (meaning, example, vocab_id),
            )
    if used:
        mark_vocab_used(conn, vocab_id)
    return vocab_id, created


def mark_vocab_used(conn: sqlite3.Connection, key: Any) -> sqlite3.Row:
    row = find_vocab(conn, str(key))
    if row is None:
        raise LookupError(f"Không tìm thấy từ vựng: {key}")
    with conn:
        conn.execute(
            """UPDATE vocabulary SET times_used = times_used + 1,
                   mastered = CASE WHEN times_used + 1 >= ? THEN 1 ELSE mastered END,
                   last_used_at = ?
               WHERE id = ?""",
            (MASTERY_THRESHOLD, _now(), row["id"]),
        )
    return conn.execute("SELECT * FROM vocabulary WHERE id=?", (row["id"],)).fetchone()


def list_vocab(
    conn: sqlite3.Connection,
    week: Optional[int] = None,
    unmastered: bool = False,
    search: Optional[str] = None,
    max_week: Optional[int] = None,
) -> List[sqlite3.Row]:
    sql = "SELECT * FROM vocabulary WHERE 1=1"
    params: List[Any] = []
    if week is not None:
        sql += " AND week_number = ?"
        params.append(_validate_week(week))
    if max_week is not None:
        sql += " AND (week_number IS NULL OR week_number <= ?)"
        params.append(int(max_week))
    if unmastered:
        sql += " AND mastered = 0"
    if search:
        sql += " AND (LOWER(phrase) LIKE ? OR LOWER(COALESCE(meaning,'')) LIKE ?)"
        like = f"%{search.strip().lower()}%"
        params += [like, like]
    sql += " ORDER BY week_number, id"
    return conn.execute(sql, params).fetchall()


# --------------------------------------------------------------------------- reading + flashcards
CARD_GRADES: Dict[int, str] = {0: "Quên", 1: "Khó", 2: "Nhớ", 3: "Dễ"}
CARD_START_EASE = 2.5
CARD_MIN_EASE = 1.3
CARD_MAX_INTERVAL = 365


def schedule_card(reps: int, interval: int, ease: float, lapses: int, grade: int,
                  today: Optional[date] = None) -> Dict[str, Any]:
    """Simplified SM-2 (Anki-like). grade: 0 quên, 1 khó, 2 nhớ, 3 dễ. Pure function."""
    if grade not in CARD_GRADES:
        raise ValueError("Mức đánh giá không hợp lệ")
    today = today or date.today()
    if grade == 0:
        reps, interval, lapses = 0, 0, lapses + 1
        ease = max(CARD_MIN_EASE, ease - 0.2)
    else:
        if reps == 0:
            interval = {1: 1, 2: 1, 3: 4}[grade]
        else:
            base = max(interval, 1)
            factor = {1: 1.2, 2: ease, 3: ease * 1.3}[grade]
            interval = max(base + 1, round(base * factor))
            if reps == 1 and grade == 2:
                interval = max(interval, 3)
        interval = min(interval, CARD_MAX_INTERVAL)
        reps += 1
        ease = max(CARD_MIN_EASE, ease + {1: -0.15, 2: 0.0, 3: 0.15}[grade])
    return {"reps": reps, "interval": interval, "ease": round(ease, 2), "lapses": lapses,
            "due": (today + timedelta(days=interval)).isoformat()}


def format_interval(days: int) -> str:
    if days <= 0:
        return "lát nữa"
    if days < 60:
        return f"{days} ngày"
    return f"{round(days / 30)} tháng"


def card_previews(card: sqlite3.Row, today: Optional[date] = None) -> Dict[int, str]:
    """What each rating would schedule next, for the buttons ("Nhớ · 3 ngày")."""
    return {g: format_interval(schedule_card(card["card_reps"], card["card_interval"], card["card_ease"],
                                             card["card_lapses"], g, today)["interval"])
            for g in CARD_GRADES}


def add_reading(conn: sqlite3.Connection, title: str, week: Optional[int] = None,
                note_date: Optional[str] = None, url: Optional[str] = None,
                minutes: Any = None, notes: Optional[str] = None) -> int:
    title = (title or "").strip()
    if not title:
        raise ValueError("Cần nhập tên bài đọc")
    url = (url or "").strip() or None
    if url and not re.match(r"^https?://", url):
        raise ValueError("Link phải bắt đầu bằng http:// hoặc https://")
    minutes_i = _opt_int(minutes)
    if minutes_i is not None and minutes_i <= 0:
        raise ValueError("Số phút phải > 0")
    week = _validate_week(week) if week is not None else get_current_week_number(conn)
    note_date = _validate_date(note_date) if note_date else _today()
    with conn:
        cur = conn.execute(
            """INSERT INTO reading_notes (week_number, note_date, title, url, minutes, notes)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (week, note_date, title, url, minutes_i, (notes or "").strip() or None))
    return int(cur.lastrowid)


def update_reading(conn: sqlite3.Connection, rid: int, title: str, url: Optional[str] = None,
                   minutes: Any = None, notes: Optional[str] = None) -> None:
    title = (title or "").strip()
    if not title:
        raise ValueError("Cần nhập tên bài đọc")
    url = (url or "").strip() or None
    if url and not re.match(r"^https?://", url):
        raise ValueError("Link phải bắt đầu bằng http:// hoặc https://")
    minutes_i = _opt_int(minutes)
    if minutes_i is not None and minutes_i <= 0:
        raise ValueError("Số phút phải > 0")
    with conn:
        conn.execute("UPDATE reading_notes SET title=?, url=?, minutes=?, notes=? WHERE id=?",
                     (title, url, minutes_i, (notes or "").strip() or None, int(rid)))


def get_reading(conn: sqlite3.Connection, rid: int) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM reading_notes WHERE id=?", (int(rid),)).fetchone()


def list_reading(conn: sqlite3.Connection, limit: int = 100) -> List[sqlite3.Row]:
    return conn.execute(
        """SELECT r.*, (SELECT COUNT(*) FROM vocabulary v WHERE v.source_id = r.id) AS word_count
           FROM reading_notes r ORDER BY r.note_date DESC, r.id DESC LIMIT ?""", (limit,)).fetchall()


def delete_reading(conn: sqlite3.Connection, rid: int) -> bool:
    """Delete a reading note. Its words/cards are kept (source_id becomes NULL)."""
    with conn:
        return conn.execute("DELETE FROM reading_notes WHERE id=?", (int(rid),)).rowcount > 0


def reading_words(conn: sqlite3.Connection, rid: int) -> List[sqlite3.Row]:
    return conn.execute("SELECT * FROM vocabulary WHERE source_id=? ORDER BY id DESC", (int(rid),)).fetchall()


def capture_word(conn: sqlite3.Connection, phrase: str, meaning: Optional[str] = None,
                 context: Optional[str] = None, source_id: Optional[int] = None,
                 week: Optional[int] = None) -> Tuple[int, bool]:
    """Save a word met while reading and put it in the flashcard deck (due today).

    An existing phrase (case-insensitive) is updated instead of duplicated, and joins the deck
    if it was not in it. Returns (vocab_id, created).
    """
    meaning = (meaning or "").strip() or None
    context = (context or "").strip() or None
    if source_id is not None:
        src = get_reading(conn, source_id)
        if src is None:
            raise LookupError("Không tìm thấy bài đọc")
        if week is None:
            week = int(src["week_number"])
    vid, created = add_or_update_vocab(conn, phrase, meaning=meaning, week=week)
    with conn:
        conn.execute(
            """UPDATE vocabulary SET context = COALESCE(?, context),
                   source_id = COALESCE(source_id, ?),
                   card_due = COALESCE(card_due, ?) WHERE id = ?""",
            (context, source_id, _today(), vid))
    return vid, created


def set_card(conn: sqlite3.Connection, vid: int, enabled: bool) -> bool:
    """Add a vocabulary row to the deck (due today, schedule reset) or take it out. Returns new state."""
    row = conn.execute("SELECT * FROM vocabulary WHERE id=?", (int(vid),)).fetchone()
    if row is None:
        raise LookupError("Không tìm thấy từ vựng")
    with conn:
        if enabled:
            if row["card_due"] is None:
                conn.execute(
                    """UPDATE vocabulary SET card_due=?, card_interval=0, card_ease=?, card_reps=0,
                           card_lapses=0, card_reviewed_at=NULL WHERE id=?""",
                    (_today(), CARD_START_EASE, int(vid)))
        else:
            conn.execute("UPDATE vocabulary SET card_due=NULL WHERE id=?", (int(vid),))
    return enabled


def due_cards(conn: sqlite3.Connection, today: Optional[str] = None, limit: int = 200) -> List[sqlite3.Row]:
    """Cards due today or overdue; never-reviewed first, then oldest due, recently failed ones last."""
    return conn.execute(
        """SELECT * FROM vocabulary WHERE card_due IS NOT NULL AND card_due <= ?
           ORDER BY card_due, COALESCE(card_reviewed_at, ''), id LIMIT ?""",
        (today or _today(), limit)).fetchall()


def review_card(conn: sqlite3.Connection, vid: int, grade: int,
                today: Optional[date] = None) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM vocabulary WHERE id=? AND card_due IS NOT NULL", (int(vid),)).fetchone()
    if row is None:
        raise LookupError("Thẻ không còn trong bộ ôn")
    nxt = schedule_card(row["card_reps"], row["card_interval"], row["card_ease"], row["card_lapses"],
                        int(grade), today)
    with conn:
        conn.execute(
            """UPDATE vocabulary SET card_reps=?, card_interval=?, card_ease=?, card_lapses=?,
                   card_due=?, card_reviewed_at=? WHERE id=?""",
            (nxt["reps"], nxt["interval"], nxt["ease"], nxt["lapses"], nxt["due"], _now(), int(vid)))
    return conn.execute("SELECT * FROM vocabulary WHERE id=?", (int(vid),)).fetchone()


def deck_stats(conn: sqlite3.Connection, today: Optional[str] = None) -> Dict[str, int]:
    r = conn.execute(
        """SELECT COUNT(*),
                  COALESCE(SUM(card_due <= ?), 0),
                  COALESCE(SUM(card_reviewed_at IS NULL), 0),
                  COALESCE(SUM(card_interval >= 21), 0),
                  COALESCE(SUM(card_reviewed_at LIKE ? || '%'), 0)
           FROM vocabulary WHERE card_due IS NOT NULL""", (today or _today(), today or _today())).fetchone()
    return {"total": int(r[0]), "due": int(r[1]), "new": int(r[2]), "mature": int(r[3]),
            "reviewed_today": int(r[4])}


# --------------------------------------------------------------------------- weekly reviews
def compute_adjustment_branch(scores: Dict[str, float]) -> Tuple[str, str, str]:
    """Return (branch_code, recommendation, weakest_skill) for a set of 5 skill scores."""
    missing = [s for s in SKILLS if s not in scores]
    if missing:
        raise ValueError(f"Thiếu điểm cho: {', '.join(missing)}")
    for s in SKILLS:
        v = float(scores[s])
        if not 1.0 <= v <= 5.0:
            raise ValueError(f"Điểm {s} phải trong khoảng 1.0–5.0, nhận được {v}")
    # On ties the skill listed first in SKILLS wins.
    weakest = min(SKILLS, key=lambda s: float(scores[s]))

    if all(float(scores[s]) >= 3.5 for s in SKILLS):
        code = "D"
    elif float(scores["listening"]) < 3.0 or float(scores["speaking"]) < 3.0:
        code = "A"
    elif float(scores["writing"]) < 3.0:
        code = "C-Write"
    elif float(scores["reading"]) < 3.0:
        code = "R"
    else:
        code = "B/C"
    return code, BRANCHES[code], weakest


def save_weekly_review(
    conn: sqlite3.Connection,
    scores: Dict[str, float],
    week: Optional[int] = None,
    notes: Optional[str] = None,
    review_date: Optional[str] = None,
) -> Dict[str, Any]:
    week = _validate_week(week) if week is not None else get_current_week_number(conn)
    code, recommendation, weakest = compute_adjustment_branch(scores)
    avg = round(sum(float(scores[s]) for s in SKILLS) / len(SKILLS), 2)
    review_date = _validate_date(review_date) if review_date else _today()
    with conn:
        conn.execute(
            """INSERT INTO weekly_reviews
               (week_number, review_date, vocab_score, reading_score, writing_score,
                listening_score, speaking_score, average_score, weakest_skill,
                adjustment_branch, recommendation, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(week_number) DO UPDATE SET
                 review_date=excluded.review_date,
                 vocab_score=excluded.vocab_score, reading_score=excluded.reading_score,
                 writing_score=excluded.writing_score, listening_score=excluded.listening_score,
                 speaking_score=excluded.speaking_score, average_score=excluded.average_score,
                 weakest_skill=excluded.weakest_skill, adjustment_branch=excluded.adjustment_branch,
                 recommendation=excluded.recommendation, notes=excluded.notes,
                 created_at=datetime('now', 'localtime')""",
            (
                week, review_date,
                float(scores["vocab"]), float(scores["reading"]), float(scores["writing"]),
                float(scores["listening"]), float(scores["speaking"]),
                avg, weakest, code, recommendation, notes,
            ),
        )
        now = _now()
        conn.execute(
            """UPDATE weeks SET status='completed', started_at=COALESCE(started_at, ?), completed_at=?
               WHERE week_number=?""",
            (now, now, week),
        )
        next_week = None
        if week < TOTAL_WEEKS:
            next_week = week + 1
            conn.execute(
                """UPDATE weeks SET status='in_progress', started_at=COALESCE(started_at, ?)
                   WHERE week_number=? AND status='pending'""",
                (now, next_week),
            )
    benchmark = evaluate_benchmark(conn, week, scores)
    return {
        "week": week,
        "benchmark": benchmark,
        "next_week": next_week,
        "average": avg,
        "weakest_skill": weakest,
        "branch": code,
        "recommendation": recommendation,
    }


def evaluate_benchmark(conn: sqlite3.Connection, week: int, scores: Dict[str, float]) -> Optional[Dict[str, Any]]:
    """Check the week's pass mark: the average for monthly/quarter tests, every skill for the final."""
    row = conn.execute("SELECT test_type, pass_score FROM weeks WHERE week_number=?", (week,)).fetchone()
    if row is None or row["pass_score"] is None:
        return None
    target = float(row["pass_score"])
    values = [float(scores[s]) for s in SKILLS]
    if row["test_type"] == "final":
        passed, measured = min(values) >= target, min(values)
    else:
        measured = round(sum(values) / len(values), 2)
        passed = measured >= target
    return {"target": target, "measured": measured, "passed": passed, "test_type": row["test_type"]}


def get_review(conn: sqlite3.Connection, week: int) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM weekly_reviews WHERE week_number=?", (_validate_week(week),)
    ).fetchone()


# --------------------------------------------------------------------------- stats
def compute_streak(dates: Iterable[str], today: Optional[date] = None) -> int:
    """Consecutive study days ending today, or yesterday if today has no log yet."""
    today = today or date.today()
    days = {date.fromisoformat(d) for d in dates}
    if today in days:
        cursor = today
    elif today - timedelta(days=1) in days:
        cursor = today - timedelta(days=1)
    else:
        return 0
    streak = 0
    while cursor in days:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def get_stats(conn: sqlite3.Connection, today: Optional[date] = None) -> Dict[str, Any]:
    total_minutes, sessions = conn.execute(
        "SELECT COALESCE(SUM(minutes), 0), COUNT(*) FROM daily_logs"
    ).fetchone()
    per_skill: Dict[str, int] = {s: 0 for s in SKILLS}
    for row in conn.execute("SELECT skills, minutes FROM daily_logs"):
        skills = [s for s in row["skills"].split(",") if s]
        for s in skills:
            if s in per_skill:
                per_skill[s] += 1
    per_session = {
        r["session"]: r["m"]
        for r in conn.execute("SELECT session, SUM(minutes) AS m FROM daily_logs GROUP BY session")
    }
    completed = conn.execute("SELECT COUNT(*) FROM weeks WHERE status='completed'").fetchone()[0]
    dates = [r[0] for r in conn.execute("SELECT DISTINCT log_date FROM daily_logs")]
    vocab_total, vocab_used, vocab_mastered = conn.execute(
        """SELECT COUNT(*), COALESCE(SUM(times_used > 0), 0), COALESCE(SUM(mastered), 0)
           FROM vocabulary"""
    ).fetchone()
    last_review = conn.execute(
        "SELECT * FROM weekly_reviews ORDER BY week_number DESC LIMIT 1"
    ).fetchone()
    return {
        "total_minutes": int(total_minutes),
        "total_hours": round(total_minutes / 60, 1),
        "sessions": int(sessions),
        "study_days": len(dates),
        "per_session_minutes": per_session,
        "skill_sessions": per_skill,
        "weeks_completed": int(completed),
        "current_week": get_current_week_number(conn),
        "streak": compute_streak(dates, today),
        "vocab_total": int(vocab_total),
        "vocab_used": int(vocab_used),
        "vocab_mastered": int(vocab_mastered),
        "last_review": dict(last_review) if last_review else None,
    }


# --------------------------------------------------------------------------- web helpers
def list_weeks(conn: sqlite3.Connection) -> List[sqlite3.Row]:
    return conn.execute(
        """SELECT w.week_number, w.phase, w.title, w.status, w.test_type, w.pass_score,
                  w.vocab_target, r.average_score, r.adjustment_branch,
                  (SELECT COUNT(*) FROM vocabulary v WHERE v.week_number = w.week_number) AS vocab_count
           FROM weeks w LEFT JOIN weekly_reviews r ON r.week_number = w.week_number
           ORDER BY w.week_number"""
    ).fetchall()


def list_logs(conn: sqlite3.Connection, limit: int = 50, log_date: Optional[str] = None) -> List[sqlite3.Row]:
    if log_date:
        return conn.execute(
            "SELECT * FROM daily_logs WHERE log_date=? ORDER BY id", (_validate_date(log_date),)
        ).fetchall()
    return conn.execute(
        "SELECT * FROM daily_logs ORDER BY log_date DESC, id DESC LIMIT ?", (limit,)
    ).fetchall()


def delete_log(conn: sqlite3.Connection, log_id: int) -> bool:
    with conn:
        return conn.execute("DELETE FROM daily_logs WHERE id=?", (int(log_id),)).rowcount > 0


def delete_vocab(conn: sqlite3.Connection, vocab_id: int) -> bool:
    with conn:
        return conn.execute("DELETE FROM vocabulary WHERE id=?", (int(vocab_id),)).rowcount > 0


def list_reviews(conn: sqlite3.Connection) -> List[sqlite3.Row]:
    return conn.execute("SELECT * FROM weekly_reviews ORDER BY week_number").fetchall()


def daily_minutes(conn: sqlite3.Connection, days: int = 14, today: Optional[date] = None) -> List[Tuple[str, int]]:
    today = today or date.today()
    start = today - timedelta(days=days - 1)
    rows = dict(
        conn.execute(
            "SELECT log_date, SUM(minutes) FROM daily_logs WHERE log_date >= ? GROUP BY log_date",
            (start.isoformat(),),
        ).fetchall()
    )
    out = []
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        out.append((d, int(rows.get(d, 0))))
    return out


# --------------------------------------------------------------------------- backup & restore
REQUIRED_TABLES = {"weeks", "daily_logs", "vocabulary", "weekly_reviews"}


def backup_to(conn: sqlite3.Connection, dest: Path) -> Path:
    """Consistent online copy using SQLite's backup API (safe while the app is running)."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    if tmp.exists():
        tmp.unlink()
    target = sqlite3.connect(str(tmp))
    try:
        with target:
            conn.backup(target)
    finally:
        target.close()
    os.replace(tmp, dest)
    return dest


def list_snapshots(backup_dir: Path) -> List[Path]:
    backup_dir = Path(backup_dir)
    if not backup_dir.exists():
        return []
    return sorted(backup_dir.glob("study_tracker-*.db"), reverse=True)


def make_snapshot(conn: sqlite3.Connection, backup_dir: Path, keep: int = 14, label: str = "") -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = f"study_tracker-{stamp}{('-' + label) if label else ''}.db"
    path = backup_to(conn, Path(backup_dir) / name)
    for old in list_snapshots(backup_dir)[keep:]:
        old.unlink(missing_ok=True)
    return path


def snapshot_if_due(conn: sqlite3.Connection, backup_dir: Path, max_age_hours: float = 24, keep: int = 14) -> Optional[Path]:
    snaps = list_snapshots(backup_dir)
    if snaps:
        age = datetime.now().timestamp() - snaps[0].stat().st_mtime
        if age < max_age_hours * 3600:
            return None
    has_data = conn.execute(
        "SELECT (SELECT COUNT(*) FROM daily_logs) + (SELECT COUNT(*) FROM weekly_reviews)"
    ).fetchone()[0]
    if not has_data and not snaps:
        return None
    return make_snapshot(conn, backup_dir, keep=keep, label="auto")


def validate_backup_file(path: Path) -> None:
    try:
        src = sqlite3.connect(f"file:{Path(path)}?mode=ro", uri=True)
        try:
            if src.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("File backup bị lỗi (integrity_check thất bại)")
            tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            src.close()
    except sqlite3.DatabaseError as exc:
        raise ValueError(f"Không phải file SQLite hợp lệ: {exc}") from exc
    missing = REQUIRED_TABLES - tables
    if missing:
        raise ValueError(f"File backup thiếu bảng: {', '.join(sorted(missing))}")


def restore_from_file(conn: sqlite3.Connection, src_path: Path, backup_dir: Optional[Path] = None) -> Optional[Path]:
    """Replace the live database content with ``src_path``.

    A safety snapshot of the current data is taken first (when backup_dir is given).
    """
    validate_backup_file(src_path)
    safety = make_snapshot(conn, backup_dir, label="before-restore") if backup_dir else None
    src = sqlite3.connect(str(src_path))
    try:
        src.backup(conn)
    finally:
        src.close()
    init_db(conn)  # make sure an older backup gets any newer tables/indexes
    return safety


def export_json(conn: sqlite3.Connection) -> Dict[str, Any]:
    def rows(sql: str) -> List[Dict[str, Any]]:
        return [dict(r) for r in conn.execute(sql)]

    return {
        "exported_at": _now(),
        "weeks_status": rows("SELECT week_number, status, started_at, completed_at FROM weeks ORDER BY week_number"),
        "daily_logs": rows("SELECT * FROM daily_logs ORDER BY log_date, id"),
        "vocabulary": rows("SELECT * FROM vocabulary ORDER BY id"),
        "weekly_reviews": rows("SELECT * FROM weekly_reviews ORDER BY week_number"),
        "recordings": rows("SELECT * FROM recordings ORDER BY id"),
        "listening_notes": rows("SELECT * FROM listening_notes ORDER BY id"),
        "reading_notes": rows("SELECT * FROM reading_notes ORDER BY id"),
        "task_checks": rows("SELECT * FROM task_checks ORDER BY week_number, task_key"),
    }


# --------------------------------------------------------------------------- weekly task checklist
def get_task_checks(conn: sqlite3.Connection, week: int) -> Dict[str, str]:
    return {r["task_key"]: r["done_at"] for r in conn.execute(
        "SELECT task_key, done_at FROM task_checks WHERE week_number=?", (_validate_week(week),))}


def toggle_task(conn: sqlite3.Connection, week: int, task_key: str) -> bool:
    """Flip a task's done state. Returns the new state."""
    week = _validate_week(week)
    if not re.fullmatch(r"[a-z]+[0-9]{0,2}", task_key or ""):
        raise ValueError("Mã bài tập không hợp lệ")
    with conn:
        cur = conn.execute("DELETE FROM task_checks WHERE week_number=? AND task_key=?", (week, task_key))
        if cur.rowcount:
            return False
        conn.execute("INSERT INTO task_checks (week_number, task_key, done_at) VALUES (?, ?, ?)",
                     (week, task_key, _now()))
        return True


# --------------------------------------------------------------------------- listening notes
def _opt_int(v: Any) -> Optional[int]:
    if v is None or str(v).strip() == "":
        return None
    return int(v)


def add_listening_note(
    conn: sqlite3.Connection, source: str, week: Optional[int] = None, note_date: Optional[str] = None,
    url: Optional[str] = None, minutes: Any = None, activity: str = "listen", notes: Optional[str] = None,
    new_phrases: Optional[str] = None, done: bool = False,
) -> int:
    source = (source or "").strip()
    if not source:
        raise ValueError("Cần nhập nguồn nghe (tên podcast/video/bài)")
    if activity not in LISTEN_ACTIVITIES:
        raise ValueError(f"Loại hoạt động không hợp lệ: {activity}")
    if url and not re.match(r"^https?://", url.strip()):
        raise ValueError("Link phải bắt đầu bằng http:// hoặc https://")
    minutes_i = _opt_int(minutes)
    if minutes_i is not None and minutes_i <= 0:
        raise ValueError("Số phút phải > 0")
    week = _validate_week(week) if week is not None else get_current_week_number(conn)
    note_date = _validate_date(note_date) if note_date else _today()
    with conn:
        cur = conn.execute(
            """INSERT INTO listening_notes (week_number, note_date, source, url, minutes, activity,
                                           notes, new_phrases, done, done_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (week, note_date, source, (url or "").strip() or None, minutes_i, activity,
             notes, new_phrases, 1 if done else 0, _now() if done else None),
        )
    return int(cur.lastrowid)


def update_listening_note(conn: sqlite3.Connection, note_id: int, **fields: Any) -> None:
    allowed = {"source", "url", "minutes", "activity", "notes", "new_phrases", "note_date"}
    sets, params = [], []
    for k, v in fields.items():
        if k not in allowed:
            continue
        if k == "activity" and v not in LISTEN_ACTIVITIES:
            raise ValueError("Loại hoạt động không hợp lệ")
        if k == "minutes":
            v = _opt_int(v)
        if k == "note_date":
            v = _validate_date(v)
        if k == "url" and v and not re.match(r"^https?://", v.strip()):
            raise ValueError("Link phải bắt đầu bằng http:// hoặc https://")
        sets.append(f"{k}=?")
        params.append(v if v != "" else None)
    if not sets:
        return
    with conn:
        conn.execute(f"UPDATE listening_notes SET {', '.join(sets)} WHERE id=?", (*params, int(note_id)))


def toggle_listening_done(conn: sqlite3.Connection, note_id: int) -> bool:
    with conn:
        conn.execute(
            """UPDATE listening_notes SET done = 1 - done,
                   done_at = CASE WHEN done = 0 THEN ? ELSE NULL END WHERE id=?""",
            (_now(), int(note_id)))
    row = conn.execute("SELECT done FROM listening_notes WHERE id=?", (int(note_id),)).fetchone()
    if row is None:
        raise LookupError("Không tìm thấy ghi chú nghe")
    return bool(row["done"])


def list_listening_notes(conn: sqlite3.Connection, week: Optional[int] = None,
                         status: Optional[str] = None, limit: int = 200) -> List[sqlite3.Row]:
    sql, params = "SELECT * FROM listening_notes WHERE 1=1", []
    if week is not None:
        sql += " AND week_number=?"
        params.append(_validate_week(week))
    if status == "todo":
        sql += " AND done=0"
    elif status == "done":
        sql += " AND done=1"
    sql += " ORDER BY done, note_date DESC, id DESC LIMIT ?"
    params.append(limit)
    return conn.execute(sql, params).fetchall()


def delete_listening_note(conn: sqlite3.Connection, note_id: int) -> bool:
    with conn:
        return conn.execute("DELETE FROM listening_notes WHERE id=?", (int(note_id),)).rowcount > 0


# --------------------------------------------------------------------------- speaking recordings
def add_recording(
    conn: sqlite3.Connection, storage: str, storage_key: str, week: Optional[int] = None,
    rec_date: Optional[str] = None, topic: Optional[str] = None, filename: Optional[str] = None,
    content_type: Optional[str] = None, size_bytes: Optional[int] = None, notes: Optional[str] = None,
) -> int:
    week = _validate_week(week) if week is not None else get_current_week_number(conn)
    rec_date = _validate_date(rec_date) if rec_date else _today()
    with conn:
        cur = conn.execute(
            """INSERT INTO recordings (week_number, rec_date, topic, storage, storage_key, filename,
                                      content_type, size_bytes, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (week, rec_date, topic, storage, storage_key, filename, content_type, size_bytes, notes))
    return int(cur.lastrowid)


def update_recording(conn: sqlite3.Connection, rec_id: int, **fields: Any) -> None:
    allowed = {"topic", "transcript", "notes", "otter_accuracy", "self_score", "duration_sec"}
    sets, params = [], []
    for k, v in fields.items():
        if k not in allowed:
            continue
        if isinstance(v, str):
            v = v.strip()
        if v == "":
            v = None
        if k in ("otter_accuracy", "duration_sec") and v is not None:
            v = int(float(v))
            if k == "otter_accuracy" and not 0 <= v <= 100:
                raise ValueError("Otter accuracy phải trong khoảng 0–100%")
        if k == "self_score" and v is not None:
            v = float(v)
            if not 1.0 <= v <= 5.0:
                raise ValueError("Điểm tự chấm phải trong khoảng 1.0–5.0")
        sets.append(f"{k}=?")
        params.append(v)
    if sets:
        with conn:
            conn.execute(f"UPDATE recordings SET {', '.join(sets)} WHERE id=?", (*params, int(rec_id)))


def get_recording(conn: sqlite3.Connection, rec_id: int) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM recordings WHERE id=?", (int(rec_id),)).fetchone()


def list_recordings(conn: sqlite3.Connection, week: Optional[int] = None, limit: int = 200) -> List[sqlite3.Row]:
    if week is not None:
        return conn.execute("SELECT * FROM recordings WHERE week_number=? ORDER BY rec_date DESC, id DESC LIMIT ?",
                            (_validate_week(week), limit)).fetchall()
    return conn.execute("SELECT * FROM recordings ORDER BY rec_date DESC, id DESC LIMIT ?", (limit,)).fetchall()


def delete_recording_row(conn: sqlite3.Connection, rec_id: int) -> Optional[sqlite3.Row]:
    row = get_recording(conn, rec_id)
    if row is not None:
        with conn:
            conn.execute("DELETE FROM recordings WHERE id=?", (int(rec_id),))
    return row
