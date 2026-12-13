"""Server-rendered web UI for the English 52-Week Tracker (Flask).

Environment variables:
    DATABASE_PATH   SQLite file (default: data/study_tracker.db). Created on first run if missing.
    BACKUP_DIR      Snapshot folder (default: <db folder>/backups).
    APP_PASSWORD    Login password. Required when running on Render.
    SECRET_KEY      Session signing key (random per process if unset).
    TZ              Timezone for "today", e.g. Asia/Ho_Chi_Minh.
"""
from __future__ import annotations

import hmac
import logging
import os
import random
import re
import secrets
import sqlite3
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   send_file, session, url_for)

import db
import dbsync
import storage

SKILL_LABELS = {"vocab": "Từ vựng", "reading": "Đọc", "writing": "Viết",
                "listening": "Nghe", "speaking": "Nói"}
STATUS_LABELS = {"pending": "Chưa học", "in_progress": "Đang học", "completed": "Hoàn thành"}
SESSION_SKILLS = {"morning": ["reading", "vocab", "listening"], "evening": ["writing", "speaking"]}
WEEKDAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]

BACKUP_DIR = Path(os.environ.get("BACKUP_DIR") or db.DB_PATH.parent / "backups")
SNAPSHOT_KEEP = int(os.environ.get("SNAPSHOT_KEEP", "14"))
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
ON_RENDER = bool(os.environ.get("RENDER"))

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=ON_RENDER,
    MAX_CONTENT_LENGTH=int(os.environ.get("MAX_UPLOAD_MB", "100")) * 1024 * 1024,
)
STORAGE_ERROR = None
try:
    STORAGE = storage.from_env(db.DB_PATH.parent / "uploads")
except Exception as exc:  # noqa: BLE001 - bad B2 settings must not crash the app
    logging.getLogger("app").exception("B2 storage init failed")
    STORAGE = storage.LocalStorage(Path(os.environ.get("UPLOAD_DIR") or db.DB_PATH.parent / "uploads"))
    STORAGE_ERROR = str(exc) if isinstance(exc, storage.B2ConfigError) else f"{exc.__class__.__name__}: {exc}"

# Optional: keep the SQLite file in Backblaze B2 (for hosts whose disk is wiped, e.g. Render Free).
# If anything goes wrong here the app does NOT run on a fresh local DB: every page shows the
# setup screen (and /healthz fails), so an empty database can never overwrite the one in B2.
SYNC_ERROR = None
_boot = None
try:
    if STORAGE_ERROR and os.environ.get("DB_SYNC"):
        raise dbsync.SyncError(STORAGE_ERROR)
    SYNC = dbsync.from_env(db.DB_PATH, store=STORAGE)
    _pulled = SYNC.pull() if SYNC else False
    # Create the database (and seed the syllabus) once at startup if it does not exist yet.
    _boot = db.open_db()
    if SYNC and not _pulled:
        SYNC.push(_boot)  # first run: put the fresh database in B2
except Exception as exc:  # noqa: BLE001 - shown to the user on the setup page
    if not os.environ.get("DB_SYNC"):
        raise
    logging.getLogger("app").exception("B2 database sync failed at startup")
    SYNC, SYNC_ERROR = None, (str(exc) if isinstance(exc, dbsync.SyncError)
                              else f"Lỗi đồng bộ B2 khi khởi động: {exc.__class__.__name__}: {exc}")
finally:
    if _boot is not None:
        _boot.close()
if SYNC_ERROR:
    logging.getLogger("app").error("STARTUP BLOCKED: %s", SYNC_ERROR)
if STORAGE.kind == "b2" and not SYNC and not SYNC_ERROR:
    try:
        STORAGE.check()
    except Exception as exc:  # noqa: BLE001
        STORAGE_ERROR = str(exc)
if STORAGE_ERROR and not SYNC_ERROR:
    SYNC_ERROR = STORAGE_ERROR


# --------------------------------------------------------------------------- request lifecycle
def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = db.get_connection()
    return g.db


@app.teardown_appcontext
def _close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


PUBLIC_ENDPOINTS = {"login", "static", "healthz"}


@app.before_request
def _guard():
    if request.endpoint in PUBLIC_ENDPOINTS:
        return None
    if not APP_PASSWORD and ON_RENDER:
        return render_template("setup_required.html"), 503
    if SYNC_ERROR:
        return render_template("setup_required.html", sync_error=SYNC_ERROR), 503
    if APP_PASSWORD and not session.get("auth"):
        return redirect(url_for("login", next=request.full_path))
    if request.method == "POST":
        token = request.form.get("csrf", "")
        if not token or not hmac.compare_digest(token, session.get("csrf", "")):
            abort(400, "Phiên làm việc hết hạn, hãy tải lại trang.")
    try:
        db.snapshot_if_due(get_db(), BACKUP_DIR, keep=SNAPSHOT_KEEP)
    except OSError as exc:  # never block the UI because of a backup problem
        app.logger.warning("auto snapshot failed: %s", exc)
    if SYNC:
        try:
            if SYNC.dirty:  # retry a push that failed earlier
                SYNC.push(get_db())
            SYNC.push_daily(get_db())
        except Exception as exc:
            app.logger.warning("B2 sync retry failed: %s", exc)
    return None


NO_SYNC_ENDPOINTS = {"login", "logout"}


@app.after_request
def _sync_after_write(response):
    if (SYNC and request.method == "POST" and response.status_code < 400
            and request.endpoint not in NO_SYNC_ENDPOINTS):
        try:
            if SYNC.push(get_db()) == "conflict":
                flash("⚠️ Dữ liệu trên B2 vừa được thay đổi từ nơi khác (thường do đang deploy). "
                      "Thao tác vừa rồi được lưu riêng ở db/conflicts/ trên B2, hãy kiểm tra và làm lại nếu cần.", "error")
        except Exception as exc:
            app.logger.exception("B2 sync failed")
            flash(f"⚠️ Đã lưu nhưng chưa đồng bộ được lên B2 ({exc.__class__.__name__}). App sẽ tự thử lại.", "error")
    return response


@app.context_processor
def _inject():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return {
        "csrf_token": session["csrf"],
        "SKILL_LABELS": SKILL_LABELS,
        "STATUS_LABELS": STATUS_LABELS,
        "SKILLS": db.SKILLS,
        "SESSION_SKILLS": SESSION_SKILLS,
        "meta": db.load_syllabus_meta(),
        "LISTEN_ACTIVITIES": db.LISTEN_ACTIVITIES,
        "auth_enabled": bool(APP_PASSWORD),
        "today": date.today(),
    }


def _safe_next(default: str = "/") -> str:
    nxt = request.form.get("next") or request.args.get("next") or ""
    if nxt.startswith("/") and not nxt.startswith("//"):
        return nxt
    return default


# --------------------------------------------------------------------------- auth
@app.route("/login", methods=["GET", "POST"])
def login():
    if not APP_PASSWORD:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        if hmac.compare_digest(request.form.get("password", ""), APP_PASSWORD):
            session.clear()
            session.permanent = True
            session["auth"] = True
            return redirect(_safe_next(url_for("dashboard")))
        flash("Sai mật khẩu.", "error")
    return render_template("login.html", next=request.args.get("next", "/"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/healthz")
def healthz():
    if SYNC_ERROR:
        return {"ok": False, "error": SYNC_ERROR}, 503
    get_db().execute("SELECT 1").fetchone()
    return {"ok": True}


# --------------------------------------------------------------------------- dashboard
def _split_tasks(tasks):
    morning = [t.replace("[Sáng] ", "", 1) for t in tasks if t.startswith("[Sáng]")]
    evening = [t.replace("[Tối] ", "", 1) for t in tasks if t.startswith("[Tối]")]
    return morning, evening


def _practice_tiles(conn: sqlite3.Connection) -> list:
    """Tiles for the 'Luyện' hub: every place where you actively study, each with a live status."""
    week_no = db.get_current_week_number(conn)
    today_s = date.today().isoformat()
    one = lambda sql, *p: conn.execute(sql, p).fetchone()[0]  # noqa: E731
    unmastered = one("SELECT COUNT(*) FROM vocabulary WHERE mastered=0 AND week_number<=?", week_no)
    to_review = one("SELECT COUNT(*) FROM vocabulary WHERE review_due IS NOT NULL AND review_due <= ?", today_s)
    read_today = db.reading_done_today(conn)
    n_unread = one("SELECT COUNT(*) FROM reading_notes WHERE done=0")
    todo_listen = one("SELECT COUNT(*) FROM listening_notes WHERE done=0")
    listened_today = one("SELECT COUNT(*) FROM listening_notes WHERE done=1 AND note_date=?", today_s)
    rec_today = one("SELECT COUNT(*) FROM recordings WHERE rec_date=?", today_s)
    rec_week = one("SELECT COUNT(*) FROM recordings WHERE week_number=?", week_no)
    return [
        {"url": url_for("word_review"), "icon": "🔁", "label": "Ôn từ đã nhặt",
         "note": f"{to_review} từ cần ôn" if to_review else "Không có từ cần ôn", "hot": to_review > 0},
        {"url": url_for("reading"), "icon": "📖", "label": "Đọc & nhặt từ",
         "note": (f"{read_today} bài hôm nay" if read_today else "Chưa đọc hôm nay")
                 + (f" · {n_unread} bài cần đọc" if n_unread else "")},
        {"url": url_for("listening"), "icon": "🎧", "label": "Nghe",
         "note": (f"{listened_today} mục hôm nay" if listened_today else "Chưa nghe hôm nay")
                 + (f" · {todo_listen} cần nghe" if todo_listen else "")},
        {"url": url_for("speaking"), "icon": "🎙️", "label": "Nói",
         "note": f"{rec_today} bài hôm nay" if rec_today else f"Chưa nộp hôm nay · {rec_week} bài tuần này"},
        {"url": url_for("vocab", filter="unmastered"), "icon": "🔤", "label": "Kho từ vựng",
         "note": f"{unmastered} cụm cần dùng"},
        {"url": url_for("quiz"), "icon": "🧠", "label": "Quiz từ vựng", "note": "Mốc đạt 85%"},
    ]


def _history_tiles(conn: sqlite3.Connection) -> list:
    """Tiles for 'Xem lại': history, settings and help - things you look at, not do daily."""
    logs_today = conn.execute("SELECT COALESCE(SUM(minutes),0) FROM daily_logs WHERE log_date=?",
                              (date.today().isoformat(),)).fetchone()[0]
    last_dl = _last_download()
    return [
        {"url": url_for("logs"), "icon": "📒", "label": "Nhật ký học", "note": f"{logs_today} phút hôm nay"},
        {"url": url_for("weeks"), "icon": "🗺️", "label": "Lộ trình 52 tuần", "note": "Xem các tuần"},
        {"url": url_for("guide"), "icon": "📘", "label": "Hướng dẫn", "note": "Cách học"},
        {"url": url_for("backup"), "icon": "💾", "label": "Sao lưu",
         "note": ("B2 ✔ · " if SYNC else "") + (f"tải lần cuối {last_dl:%d/%m}" if last_dl else "chưa tải bản nào")},
    ]


def _today_steps(conn: sqlite3.Connection, week_no: int, done_sessions: set, is_sunday: bool) -> list:
    """The ordered 'what to do today' list. Each step: icon, label, detail, url, done."""
    today_s = date.today().isoformat()
    one = lambda sql, *p: conn.execute(sql, p).fetchone()[0]  # noqa: E731
    to_review = one("SELECT COUNT(*) FROM vocabulary WHERE review_due IS NOT NULL AND review_due <= ?", today_s)
    read_today = db.reading_done_today(conn)
    next_read = _next_to_read(conn)
    listened = one("SELECT COUNT(*) FROM listening_notes WHERE done=1 AND note_date=?", today_s)
    todo_listen = one("SELECT COUNT(*) FROM listening_notes WHERE done=0")
    rec_today = one("SELECT COUNT(*) FROM recordings WHERE rec_date=?", today_s)
    morning = [
        {"icon": "🔁", "label": "Ôn từ đã nhặt", "url": url_for("word_review"), "done": False,
         "detail": f"{to_review} từ đến hạn ôn", "skip": to_review == 0},
        {"icon": "📖", "label": "Đọc & nhặt từ mới",
         "url": url_for("reading_detail", rid=next_read["id"]) if next_read else url_for("reading"),
         "done": read_today > 0,
         "detail": f"{read_today} bài hôm nay" if read_today else
                   (f"Đọc ngay: {next_read['title']}" if next_read else "Thêm một bài để đọc")},
        {"icon": "🎧", "label": "Nghe", "url": url_for("listening"), "done": listened > 0,
         "detail": f"{listened} mục hôm nay" if listened else
                   (f"{todo_listen} mục đang chờ nghe" if todo_listen else "Nghe + ghi chú ý chính")},
        {"icon": "☀️", "label": "Ghi nhận ca sáng", "url": url_for("dashboard") + "#morning",
         "done": "morning" in done_sessions, "detail": "Ghi số phút & kỹ năng đã luyện"},
    ]
    evening = [
        {"icon": "🎙️", "label": "Nói & nộp bản ghi âm", "url": url_for("speaking"), "done": rec_today > 0,
         "detail": f"{rec_today} bài hôm nay" if rec_today else "Ghi âm, upload, dán transcript"},
        {"icon": "🌙", "label": "Ghi nhận ca tối", "url": url_for("dashboard") + "#evening",
         "done": "evening" in done_sessions, "detail": "Viết + nói xong thì ghi lại"},
    ]
    steps = [x for x in (evening + morning if datetime.now().hour >= 14 else morning + evening)
             if not x.get("skip")]
    if is_sunday and not db.get_review(conn, week_no):
        steps.insert(0, {"icon": "📊", "label": "Chấm điểm tuần " + str(week_no),
                         "url": url_for("week", n=week_no) + "#review", "done": False,
                         "detail": "Test Chủ Nhật + tự chấm 5 kỹ năng"})
    return steps


@app.get("/")
def dashboard():
    conn = get_db()
    week_no = db.get_current_week_number(conn)
    week = db.get_week(conn, week_no)
    morning_tasks, evening_tasks = _split_tasks(week["tasks"])
    today_logs = db.list_logs(conn, log_date=date.today().isoformat())
    done_sessions = {lg["session"] for lg in today_logs}
    is_sunday = date.today().weekday() == 6
    steps = _today_steps(conn, week_no, done_sessions, is_sunday)
    next_step = next((x for x in steps if not x["done"]), None)
    practice = db.list_vocab(conn, unmastered=True, max_week=week_no)
    # current week first, then oldest unmastered phrases
    practice = sorted(practice, key=lambda v: (v["week_number"] != week_no, v["times_used"], v["week_number"] or 0))[:3]
    stats = db.get_stats(conn)
    last_dl = _last_download()
    backup_reminder = last_dl is None or (datetime.now() - last_dl).days >= 7
    return render_template(
        "dashboard.html", week=week, morning_tasks=morning_tasks, evening_tasks=evening_tasks,
        done_sessions=done_sessions, practice=practice, stats=stats, steps=steps, next_step=next_step,
        steps_done=sum(1 for x in steps if x["done"]), weekday=WEEKDAYS[date.today().weekday()],
        is_sunday=is_sunday, now_hour=datetime.now().hour,
        backup_reminder=backup_reminder and stats["sessions"] > 0, last_review=stats["last_review"],
        checks=db.get_task_checks(conn, week_no),
        week_vocab_count=conn.execute("SELECT COUNT(*) FROM vocabulary WHERE week_number=?", (week_no,)).fetchone()[0],
    )


@app.get("/practice")
def practice():
    return render_template("practice.html", tiles=_practice_tiles(get_db()))


@app.get("/history")
def history():
    conn = get_db()
    chart = db.daily_minutes(conn, days=14)
    return render_template("history.html", tiles=_history_tiles(conn), stats=db.get_stats(conn), chart=chart,
                           max_minutes=max([m for _, m in chart] + [60]),
                           today_logs=db.list_logs(conn, log_date=date.today().isoformat()))


@app.get("/more")
def more():
    return redirect(url_for("history"), code=301)


# --------------------------------------------------------------------------- logs
@app.post("/log")
def add_log():
    f = request.form
    try:
        db.add_daily_log(
            get_db(), f.get("session", ""), int(f.get("minutes") or 0), f.getlist("skills"),
            week=int(f["week"]) if f.get("week") else None,
            log_date=f.get("date") or None, notes=(f.get("notes") or "").strip() or None,
        )
        flash("Đã ghi phiên học. Tốt lắm! 💪", "ok")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(_safe_next(url_for("dashboard")))


@app.post("/log/<int:log_id>/delete")
def delete_log(log_id: int):
    if db.delete_log(get_db(), log_id):
        flash("Đã xoá phiên học.", "ok")
    return redirect(_safe_next(url_for("logs")))


@app.get("/logs")
def logs():
    conn = get_db()
    return render_template("logs.html", logs=db.list_logs(conn, limit=200),
                           current_week=db.get_current_week_number(conn),
                           SESSION_SKILLS=SESSION_SKILLS)


# --------------------------------------------------------------------------- weeks
@app.get("/weeks")
def weeks():
    conn = get_db()
    rows = db.list_weeks(conn)
    phases = []
    for r in rows:
        if not phases or phases[-1][0] != r["phase"]:
            phases.append((r["phase"], []))
        phases[-1][1].append(r)
    return render_template("weeks.html", phases=phases, current=db.get_current_week_number(conn))


@app.get("/week/<int:n>")
def week(n: int):
    if not 1 <= n <= 52:
        abort(404)
    conn = get_db()
    w = db.get_week(conn, n)
    morning_tasks, evening_tasks = _split_tasks(w["tasks"])
    vocab_rows = db.list_vocab(conn, week=n)
    template = db.load_syllabus_meta().get("ai_prompt_template")
    ai_prompt = template.format(
        week=n, title=w["title"],
        phrases=", ".join(v["phrase"] for v in vocab_rows) or "(ôn tập các cụm đã học)",
    ) if template else None
    return render_template(
        "week.html", w=w, morning_tasks=morning_tasks, evening_tasks=evening_tasks, ai_prompt=ai_prompt,
        vocab=vocab_rows, logs=db.get_recent_logs(conn, week=n, limit=10),
        review=db.get_review(conn, n), current=db.get_current_week_number(conn),
        checks=db.get_task_checks(conn, n),
        recordings=db.list_recordings(conn, week=n, limit=20),
        listening=db.list_listening_notes(conn, week=n, limit=50),
        minutes=conn.execute("SELECT COALESCE(SUM(minutes),0) FROM daily_logs WHERE week_number=?",
                             (n,)).fetchone()[0],
    )


@app.post("/week/<int:n>/status")
def week_status(n: int):
    try:
        db.set_week_status(get_db(), n, request.form.get("status", ""))
        flash("Đã cập nhật trạng thái tuần.", "ok")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("week", n=n))


@app.post("/week/<int:n>/task/<key>")
def week_task(n: int, key: str):
    try:
        db.toggle_task(get_db(), n, key)
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(_safe_next(url_for("week", n=n)))


@app.post("/week/<int:n>/review")
def week_review(n: int):
    try:
        scores = {s: float(request.form.get(s, "")) for s in db.SKILLS}
        res = db.save_weekly_review(get_db(), scores, week=n,
                                    notes=(request.form.get("notes") or "").strip() or None)
    except ValueError as exc:
        flash(f"Không lưu được: {exc}", "error")
        return redirect(url_for("week", n=n) + "#review")
    flash(f"Đã chấm tuần {n} (TB {res['average']:.2f}) → nhánh {res['branch']}. "
          + (f"Tuần {res['next_week']} đã mở!" if res["next_week"] else "🎉 Hoàn thành 52 tuần!"), "ok")
    return redirect(url_for("week", n=n) + "#review")


# --------------------------------------------------------------------------- vocabulary
@app.get("/vocab")
def vocab():
    conn = get_db()
    a = request.args
    week_filter = int(a["w"]) if a.get("w", "").isdigit() and 1 <= int(a["w"]) <= 52 else None
    current = db.get_current_week_number(conn)
    scope = a.get("scope", "upto")
    rows = db.list_vocab(
        conn, week=week_filter, unmastered=a.get("filter") == "unmastered",
        search=a.get("q") or None, max_week=current if scope == "upto" and not week_filter else None,
    )
    if a.get("filter") == "mastered":
        rows = [r for r in rows if r["mastered"]]
    return render_template("vocab.html", rows=rows, args=a, current=current, scope=scope)


@app.post("/vocab")
def vocab_add():
    f = request.form
    try:
        _, created = db.add_or_update_vocab(
            get_db(), f.get("phrase", ""), meaning=(f.get("meaning") or "").strip() or None,
            example=(f.get("example") or "").strip() or None,
            week=int(f["week"]) if f.get("week") else None, used=bool(f.get("used")),
        )
        flash("Đã thêm cụm từ mới." if created else "Cụm từ đã có — đã cập nhật nghĩa/ví dụ.", "ok")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(_safe_next(url_for("vocab")))


@app.post("/vocab/<int:vid>/use")
def vocab_use(vid: int):
    try:
        row = db.mark_vocab_used(get_db(), str(vid))
        if row["mastered"] and row["times_used"] == db.MASTERY_THRESHOLD:
            flash(f"★ '{row['phrase']}' đã MASTERED!", "ok")
        else:
            flash(f"'{row['phrase']}': đã dùng {row['times_used']} lần.", "ok")
    except LookupError as exc:
        flash(str(exc), "error")
    return redirect(_safe_next(url_for("vocab")))


@app.post("/vocab/<int:vid>/delete")
def vocab_delete(vid: int):
    if db.delete_vocab(get_db(), vid):
        flash("Đã xoá cụm từ.", "ok")
    return redirect(_safe_next(url_for("vocab")))


# --------------------------------------------------------------------------- reading
@app.template_filter("highlight")
def _highlight(text, phrase):
    """Escape `text` and wrap occurrences of `phrase` in <mark> (case-insensitive)."""
    from markupsafe import Markup, escape
    safe, needle = str(escape(text or "")), str(escape((phrase or "").strip()))
    if not needle:
        return Markup(safe)
    return Markup(re.sub(re.escape(needle), lambda m: f"<mark>{m.group(0)}</mark>", safe, flags=re.I))


def _clean(name: str) -> str:
    return (request.form.get(name) or "").strip()


@app.template_filter("reader")
def _reader(body, words=()):
    """Render plain article text for the reader: blank line = paragraph, '## ' = heading, '- ' = bullet.
    Words already captured from this article are marked."""
    from markupsafe import Markup, escape
    needles = sorted({str(escape(w)).strip() for w in words if w and w.strip()}, key=len, reverse=True)
    pat = re.compile(r"(?<!\w)(" + "|".join(re.escape(n) for n in needles) + r")(?!\w)", re.I) if needles else None
    mark = (lambda t: pat.sub(lambda m: f'<mark class="got">{m.group(0)}</mark>', t)) if pat else (lambda t: t)
    out = []
    for block in re.split(r"\n\s*\n", (body or "").strip()):
        lines = [ln.rstrip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        buf, items = [], []
        def flush():
            if buf:
                out.append("<p>" + "<br>".join(mark(str(escape(x))) for x in buf) + "</p>")
                buf.clear()
            if items:
                out.append("<ul>" + "".join(f"<li>{mark(str(escape(x)))}</li>" for x in items) + "</ul>")
                items.clear()
        for ln in lines:
            if ln.startswith("## "):
                flush()
                out.append(f"<h2>{mark(str(escape(ln[3:])))}</h2>")
            elif ln.startswith("- "):
                if buf:
                    flush()
                items.append(ln[2:])
            else:
                if items:
                    flush()
                buf.append(ln)
        flush()
    return Markup("\n".join(out))


def _next_to_read(conn):
    rows = db.list_to_read(conn)
    return rows[0] if rows else None


@app.get("/reading")
def reading():
    conn = get_db()
    week_no = db.get_current_week_number(conn)
    return render_template("reading.html", queue=db.list_to_read(conn, week_no), done_rows=db.list_reading(conn),
                           week=week_no)


@app.post("/reading")
def reading_add():
    f = request.form
    try:
        rid = db.add_reading(get_db(), f.get("title", ""), week=int(f["week"]) if f.get("week") else None,
                             note_date=f.get("date") or None, url=f.get("url"), minutes=f.get("minutes"),
                             notes=f.get("notes"), body=f.get("body"))
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("reading"))
    return redirect(url_for("reading_detail", rid=rid))


@app.get("/reading/<int:rid>")
def reading_detail(rid: int):
    conn = get_db()
    r = db.get_reading(conn, rid)
    if r is None:
        abort(404)
    words = db.reading_words(conn, rid)
    return render_template("reading_detail.html", r=r, words=words, captured=[w["phrase"] for w in words])


@app.post("/reading/<int:rid>")
def reading_update(rid: int):
    f = request.form
    try:
        db.update_reading(get_db(), rid, f.get("title", ""), f.get("url"), f.get("minutes"), f.get("notes"),
                          f.get("body"))
        flash("Đã cập nhật bài đọc.", "ok")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("reading_detail", rid=rid))


@app.post("/reading/<int:rid>/done")
def reading_done(rid: int):
    undo = request.form.get("undo") == "1"
    try:
        db.set_reading_done(get_db(), rid, not undo)
    except LookupError as exc:
        flash(str(exc), "error")
        return redirect(url_for("reading"))
    if undo:
        flash("Đã chuyển bài về danh sách cần đọc.", "ok")
        return redirect(url_for("reading_detail", rid=rid))
    flash("✔ Đã đọc xong! Còn việc nào hôm nay thì ở ngay bên dưới.", "ok")
    return redirect(url_for("dashboard"))


@app.post("/reading/<int:rid>/delete")
def reading_delete(rid: int):
    if db.delete_reading(get_db(), rid):
        flash("Đã xoá bài đọc (các từ đã nhặt vẫn được giữ).", "ok")
    return redirect(url_for("reading"))


@app.post("/reading/<int:rid>/word")
def reading_word(rid: int):
    """Capture a word. From the reader it is a background request (JSON) so the page keeps its place."""
    ajax = request.headers.get("X-Requested-With") == "fetch"
    try:
        _, created = db.capture_word(get_db(), request.form.get("phrase", ""), _clean("meaning"),
                                     _clean("context"), source_id=rid)
    except (ValueError, LookupError) as exc:
        if ajax:
            return {"ok": False, "error": str(exc)}, 400
        flash(str(exc), "error")
        return redirect(url_for("reading_detail", rid=rid) + "#capture")
    if ajax:
        return {"ok": True, "created": created, "phrase": request.form.get("phrase", "").strip()}
    flash("＋ Đã thêm vào kho từ vựng." if created else "Từ đã có trong kho — đã cập nhật nghĩa/câu.", "ok")
    return redirect(url_for("reading_detail", rid=rid) + "#capture")


@app.get("/words/review")
def word_review():
    conn = get_db()
    due = db.due_reviews(conn)
    return render_template("word_review.html", card=due[0] if due else None, remaining=len(due),
                           waiting=conn.execute("SELECT COUNT(*) FROM vocabulary WHERE review_due > ?",
                                                (date.today().isoformat(),)).fetchone()[0])


@app.post("/words/review/<int:vid>")
def word_review_answer(vid: int):
    try:
        remembered = request.form.get("answer") == "yes"
        row = db.review_word(get_db(), vid, remembered)
        if not remembered:
            flash(f"“{row['phrase']}”: mai gặp lại.", "ok")
        elif row["review_due"] is None:
            flash(f"★ “{row['phrase']}” đã qua hết các vòng ôn!", "ok")
    except LookupError as exc:
        flash(str(exc), "error")
    return redirect(url_for("word_review"))


# --------------------------------------------------------------------------- listening
def _week_arg(default=None):
    v = request.args.get("w", "")
    return int(v) if v.isdigit() and 1 <= int(v) <= 52 else default


@app.get("/listening")
def listening():
    conn = get_db()
    current = db.get_current_week_number(conn)
    week_filter = _week_arg()
    status = request.args.get("status") or None
    w = db.get_week(conn, week_filter or current)
    listen_task = next((t.split(": ", 1)[-1] for t in w["tasks"] if t.startswith("[Sáng] Nghe")), "")
    rows = db.list_listening_notes(conn, week=week_filter, status=status)
    totals = conn.execute("SELECT COUNT(*), COALESCE(SUM(done),0), COALESCE(SUM(CASE WHEN done=1 THEN minutes END),0)"
                          " FROM listening_notes").fetchone()
    return render_template("listening.html", rows=rows, current=current, week_filter=week_filter,
                           status=status, listen_task=listen_task, totals=totals, week=w)


@app.post("/listening")
def listening_add():
    f = request.form
    try:
        db.add_listening_note(
            get_db(), f.get("source", ""), week=int(f["week"]) if f.get("week") else None,
            note_date=f.get("date") or None, url=f.get("url") or None, minutes=f.get("minutes"),
            activity=f.get("activity") or "listen", notes=(f.get("notes") or "").strip() or None,
            new_phrases=(f.get("new_phrases") or "").strip() or None, done=bool(f.get("done")),
        )
        flash("Đã lưu ghi chú nghe.", "ok")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(_safe_next(url_for("listening")))


@app.post("/listening/<int:nid>/toggle")
def listening_toggle(nid: int):
    try:
        done = db.toggle_listening_done(get_db(), nid)
        flash("✔ Đã đánh dấu đã nghe." if done else "Đã chuyển về chưa nghe.", "ok")
    except LookupError as exc:
        flash(str(exc), "error")
    return redirect(_safe_next(url_for("listening")))


@app.post("/listening/<int:nid>")
def listening_update(nid: int):
    f = request.form
    try:
        db.update_listening_note(get_db(), nid, source=f.get("source", "").strip() or "?",
                                 url=f.get("url", "").strip(), minutes=f.get("minutes"),
                                 activity=f.get("activity") or "listen", notes=f.get("notes", "").strip(),
                                 new_phrases=f.get("new_phrases", "").strip())
        flash("Đã cập nhật ghi chú.", "ok")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(_safe_next(url_for("listening")))


@app.post("/listening/<int:nid>/delete")
def listening_delete(nid: int):
    if db.delete_listening_note(get_db(), nid):
        flash("Đã xoá ghi chú.", "ok")
    return redirect(_safe_next(url_for("listening")))


# --------------------------------------------------------------------------- speaking (recordings)
@app.get("/speaking")
def speaking():
    conn = get_db()
    current = db.get_current_week_number(conn)
    week_filter = _week_arg()
    w = db.get_week(conn, week_filter or current)
    speak_task = next((t.split(": ", 1)[-1] for t in w["tasks"] if t.startswith("[Tối] Nói")), "")
    return render_template("speaking.html", rows=db.list_recordings(conn, week=week_filter),
                           current=current, week_filter=week_filter, speak_task=speak_task, week=w,
                           storage_kind=STORAGE.kind, max_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
                           accept=",".join(sorted(storage.ALLOWED_EXT)) + ",audio/*")


@app.post("/speaking/upload")
def speaking_upload():
    f = request.form
    up = request.files.get("file")
    if not up or not up.filename:
        flash("Chưa chọn file ghi âm.", "error")
        return redirect(_safe_next(url_for("speaking")))
    conn = get_db()
    key = None
    try:
        ext = storage.safe_ext(up.filename)
        week = int(f["week"]) if f.get("week") else db.get_current_week_number(conn)
        if not 1 <= week <= 52:
            raise ValueError("Tuần phải trong khoảng 1..52")
        prefix = getattr(STORAGE, "prefix", "")
        key = storage.make_key(week, up.filename, prefix)
        ctype = storage.CONTENT_TYPES.get(ext, up.mimetype or "application/octet-stream")
        size = STORAGE.save(up.stream, key, ctype)
        db.add_recording(conn, STORAGE.kind, key, week=week, rec_date=f.get("date") or None,
                         topic=(f.get("topic") or "").strip() or None, filename=up.filename,
                         content_type=ctype, size_bytes=size, notes=(f.get("notes") or "").strip() or None)
        flash("🎙️ Đã upload bài nói.", "ok")
    except ValueError as exc:
        flash(str(exc), "error")
    except Exception as exc:  # storage/network errors
        app.logger.exception("upload failed")
        if key:
            try:
                STORAGE.delete(key)
            except Exception:
                pass
        flash(f"Upload thất bại: {exc.__class__.__name__}. Kiểm tra cấu hình B2.", "error")
    return redirect(_safe_next(url_for("speaking")))


@app.get("/media/<int:rid>")
def media(rid: int):
    row = db.get_recording(get_db(), rid)
    if row is None:
        abort(404)
    if row["storage"] == "b2":
        if STORAGE.kind != "b2":
            abort(404)
        return redirect(STORAGE.url(row["storage_key"]))
    store = STORAGE if STORAGE.kind == "local" else storage.LocalStorage(
        Path(os.environ.get("UPLOAD_DIR") or db.DB_PATH.parent / "uploads"))
    try:
        path = store.path(row["storage_key"])
    except ValueError:
        abort(404)
    if not path.exists():
        abort(404)
    return send_file(path, mimetype=row["content_type"] or None, conditional=True,
                     download_name=row["filename"] or path.name)


@app.post("/speaking/<int:rid>")
def speaking_update(rid: int):
    f = request.form
    try:
        db.update_recording(get_db(), rid, topic=f.get("topic", ""), transcript=f.get("transcript", ""),
                            notes=f.get("notes", ""), otter_accuracy=f.get("otter_accuracy", ""),
                            self_score=f.get("self_score", ""))
        flash("Đã lưu nhận xét bài nói.", "ok")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(_safe_next(url_for("speaking")) + f"#rec-{rid}")


@app.post("/speaking/<int:rid>/delete")
def speaking_delete(rid: int):
    row = db.delete_recording_row(get_db(), rid)
    if row is not None:
        try:
            if row["storage"] == STORAGE.kind:
                STORAGE.delete(row["storage_key"])
        except Exception:
            app.logger.exception("delete object failed")
        flash("Đã xoá bài nói.", "ok")
    return redirect(_safe_next(url_for("speaking")))


# --------------------------------------------------------------------------- quiz
def _int_arg(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(request.args.get(name, default))))
    except (TypeError, ValueError):
        return default


@app.get("/quiz")
def quiz():
    conn = get_db()
    current = db.get_current_week_number(conn)
    wto = _int_arg("to", current, 1, 52)
    wfrom = _int_arg("from", max(1, current - 3), 1, 52)
    if wfrom > wto:
        wfrom, wto = wto, wfrom
    n = _int_arg("n", 30, 5, 100)
    mode = "en" if request.args.get("mode") == "en" else "vi"
    only_unmastered = request.args.get("unmastered") == "1"
    rows = conn.execute(
        "SELECT * FROM vocabulary WHERE week_number BETWEEN ? AND ?"
        + (" AND mastered = 0" if only_unmastered else "")
        + " AND meaning IS NOT NULL AND meaning <> ''",
        (wfrom, wto),
    ).fetchall()
    items = random.sample(rows, min(n, len(rows)))
    return render_template("quiz.html", items=items, wfrom=wfrom, wto=wto, n=n, mode=mode,
                           only_unmastered=only_unmastered)


# --------------------------------------------------------------------------- guide
@app.get("/guide")
def guide():
    return render_template("guide.html", branches=db.BRANCHES)


# --------------------------------------------------------------------------- backup
DOWNLOAD_MARK = BACKUP_DIR / ".last_download"


def _last_download():
    try:
        return datetime.fromtimestamp(DOWNLOAD_MARK.stat().st_mtime)
    except OSError:
        return None


def _mark_download():
    try:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        DOWNLOAD_MARK.touch()
    except OSError:
        pass


@app.get("/backup")
def backup():
    snaps = [
        {"name": p.name, "size": p.stat().st_size,
         "time": datetime.fromtimestamp(p.stat().st_mtime)}
        for p in db.list_snapshots(BACKUP_DIR)
    ]
    return render_template("backup.html", snaps=snaps, db_path=db.DB_PATH, backup_dir=BACKUP_DIR,
                           keep=SNAPSHOT_KEEP, last_download=_last_download(), on_render=ON_RENDER,
                           sync=SYNC)


@app.post("/backup/sync")
def backup_sync():
    # the after_request hook performs the push for every successful POST
    if SYNC:
        flash("Đã đồng bộ database lên Backblaze B2.", "ok")
    else:
        flash("Chưa bật đồng bộ B2 (DB_SYNC=b2).", "error")
    return redirect(url_for("backup"))


@app.post("/backup/snapshot")
def backup_snapshot():
    p = db.make_snapshot(get_db(), BACKUP_DIR, keep=SNAPSHOT_KEEP, label="manual")
    flash(f"Đã tạo bản sao lưu {p.name}", "ok")
    return redirect(url_for("backup"))


@app.get("/backup/download")
def backup_download():
    tmpdir = Path(tempfile.mkdtemp())
    name = f"study_tracker-{datetime.now():%Y%m%d-%H%M%S}.db"
    path = db.backup_to(get_db(), tmpdir / name)
    _mark_download()
    return send_file(path, as_attachment=True, download_name=name, mimetype="application/x-sqlite3")


@app.get("/backup/file/<name>")
def backup_file(name: str):
    match = [p for p in db.list_snapshots(BACKUP_DIR) if p.name == name]
    if not match:
        abort(404)
    _mark_download()
    return send_file(match[0], as_attachment=True, download_name=name)


@app.get("/backup/export.json")
def backup_export():
    import json
    tmpdir = Path(tempfile.mkdtemp())
    name = f"english-tracker-{datetime.now():%Y%m%d-%H%M%S}.json"
    path = tmpdir / name
    path.write_text(json.dumps(db.export_json(get_db()), ensure_ascii=False, indent=2), encoding="utf-8")
    _mark_download()
    return send_file(path, as_attachment=True, download_name=name, mimetype="application/json")


@app.post("/backup/restore")
def backup_restore():
    upload = request.files.get("file")
    snapshot_name = request.form.get("snapshot")
    if request.form.get("confirm") != "KHÔI PHỤC":
        flash("Hãy gõ đúng chữ KHÔI PHỤC để xác nhận.", "error")
        return redirect(url_for("backup"))
    tmpdir = Path(tempfile.mkdtemp())
    if upload and upload.filename:
        src = tmpdir / "upload.db"
        upload.save(src)
    elif snapshot_name:
        match = [p for p in db.list_snapshots(BACKUP_DIR) if p.name == snapshot_name]
        if not match:
            abort(404)
        src = tmpdir / "snapshot.db"
        src.write_bytes(match[0].read_bytes())
    else:
        flash("Chưa chọn file hoặc bản sao lưu.", "error")
        return redirect(url_for("backup"))
    try:
        safety = db.restore_from_file(get_db(), src, BACKUP_DIR)
        flash(f"Khôi phục thành công. Dữ liệu cũ đã được lưu ở {safety.name}.", "ok")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("backup"))


@app.errorhandler(413)
def _too_large(_err):
    flash(f"File quá lớn (tối đa {app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)} MB).", "error")
    return redirect(url_for("speaking"))


@app.errorhandler(400)
def _bad_request(err):
    flash(getattr(err, "description", "Yêu cầu không hợp lệ"), "error")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=True)
