"""SQLite data layer for the English 52-Week Tracker.

Standard library only. Every write runs inside a transaction (``with conn:``)
and integrity rules are enforced by CHECK constraints in the schema.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = Path(os.environ.get("ENGLISH_TRACKER_DB", DATA_DIR / "study_tracker.db"))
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
"""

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
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    with conn:
        conn.executescript(SCHEMA)


def seed_syllabus_if_empty(conn: sqlite3.Connection, syllabus_path: Optional[Path] = None) -> int:
    """Load the syllabus with INSERT OR IGNORE so existing progress is never overwritten.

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
            cur = conn.execute(
                """INSERT OR IGNORE INTO weeks
                   (week_number, phase, title, focus, sources, tasks, sunday_test)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    int(w["week"]), w["phase"], w["title"], w.get("focus"),
                    json.dumps(w.get("sources", []), ensure_ascii=False),
                    json.dumps(w.get("tasks", []), ensure_ascii=False),
                    w.get("sunday_test"),
                ),
            )
            inserted += cur.rowcount
            for v in w.get("vocabulary", []):
                conn.execute(
                    """INSERT OR IGNORE INTO vocabulary (phrase, meaning, example, week_number)
                       VALUES (?, ?, ?, ?)""",
                    (v["phrase"].strip(), v.get("meaning"), v.get("example"), int(w["week"])),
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


def list_vocab(conn: sqlite3.Connection, week: Optional[int] = None, unmastered: bool = False) -> List[sqlite3.Row]:
    sql = "SELECT * FROM vocabulary WHERE 1=1"
    params: List[Any] = []
    if week is not None:
        sql += " AND week_number = ?"
        params.append(_validate_week(week))
    if unmastered:
        sql += " AND mastered = 0"
    sql += " ORDER BY week_number, id"
    return conn.execute(sql, params).fetchall()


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
    return {
        "week": week,
        "next_week": next_week,
        "average": avg,
        "weakest_skill": weakest,
        "branch": code,
        "recommendation": recommendation,
    }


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
