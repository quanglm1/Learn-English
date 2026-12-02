#!/usr/bin/env python3
"""English 52-Week Tracker — command line interface.

Usage examples:
    python3 tracker.py week
    python3 tracker.py log --session morning --minutes 45 --skills reading,vocab,listening
    python3 tracker.py vocab-add "circle back" --meaning "quay lại bàn sau" --used
    python3 tracker.py review --vocab 3.5 --reading 4 --writing 3 --listening 2.5 --speaking 3
    python3 tracker.py stats
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from typing import List, Optional

import db

SKILL_LABELS = {
    "vocab": "Từ vựng",
    "reading": "Đọc",
    "writing": "Viết",
    "listening": "Nghe",
    "speaking": "Nói",
}
STATUS_LABELS = {
    "pending": "⏳ pending",
    "in_progress": "▶ in_progress",
    "completed": "✔ completed",
}


def _line(char: str = "─", width: int = 72) -> str:
    return char * width


def _bar(value: float, maximum: float, width: int = 20) -> str:
    filled = int(round(width * value / maximum)) if maximum else 0
    return "█" * filled + "░" * (width - filled)


# --------------------------------------------------------------------------- commands
def cmd_week(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    week_no = args.week or db.get_current_week_number(conn)
    w = db.get_week(conn, week_no)
    if not w:
        print(f"Không có dữ liệu cho tuần {week_no}")
        return 1
    print(_line("═"))
    print(f"TUẦN {w['week_number']}/52 · {w['phase']} · {STATUS_LABELS[w['status']]}")
    print(f"{w['title']}")
    if w.get("focus"):
        print(f"Trọng tâm: {w['focus']}")
    print(_line("═"))

    print("\n📚 Nguồn học liệu:")
    for s in w["sources"]:
        print(f"  • {s}")
    print("\n📝 Bài tập (Sáng = nạp: reading/vocab/listening · Tối = xuất: writing/speaking):")
    for t in w["tasks"]:
        print(f"  • {t}")
    print(f"\n🎯 Bài test Chủ Nhật:\n  {w['sunday_test']}")

    vocab = db.list_vocab(conn, week=week_no)
    print(f"\n🔤 Từ vựng tuần ({len(vocab)}):")
    for v in vocab:
        mark = "★" if v["mastered"] else " "
        meaning = f" — {v['meaning']}" if v["meaning"] else ""
        print(f"  {mark} [{v['id']:>3}] {v['phrase']}{meaning}  (dùng {v['times_used']}/{db.MASTERY_THRESHOLD})")

    logs = db.get_recent_logs(conn, week=week_no, limit=10)
    print(f"\n🕒 10 phiên học gần nhất của tuần:")
    if not logs:
        print("  (chưa có)")
    for lg in logs:
        notes = f" — {lg['notes']}" if lg["notes"] else ""
        print(f"  {lg['log_date']} {lg['session']:<7} {lg['minutes']:>4}' [{lg['skills']}]{notes}")

    review = db.get_review(conn, week_no)
    if review:
        print("\n📊 Đánh giá Chủ Nhật:")
        print("  " + "  ".join(f"{SKILL_LABELS[s]} {review[s + '_score']:.1f}" for s in db.SKILLS))
        print(f"  TB {review['average_score']:.2f} · yếu nhất: {SKILL_LABELS[review['weakest_skill']]}")
        print(f"  → {review['recommendation']}")
    return 0


def cmd_set_week(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    db.set_week_status(conn, args.week_number, args.status)
    print(f"Tuần {args.week_number} → {STATUS_LABELS[args.status]}")
    return 0


def cmd_log(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    skills = db.parse_skills(args.skills)
    recommended = {"morning": {"reading", "vocab", "listening"}, "evening": {"writing", "speaking"}}
    log_id = db.add_daily_log(
        conn, args.session, args.minutes, skills, week=args.week, log_date=args.date, notes=args.notes
    )
    row = conn.execute("SELECT * FROM daily_logs WHERE id=?", (log_id,)).fetchone()
    print(f"✔ Đã ghi log #{log_id}: {row['log_date']} · tuần {row['week_number']} · "
          f"{row['session']} · {row['minutes']} phút · {row['skills']}")
    off = [s for s in skills if s not in recommended[args.session]]
    if off:
        target = "nạp (reading,vocab,listening)" if args.session == "morning" else "xuất (writing,speaking)"
        print(f"  ℹ Gợi ý: ca {args.session} nên tập trung khối {target}; ngoài khối: {', '.join(off)}")
    return 0


def cmd_vocab_add(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    vocab_id, created = db.add_or_update_vocab(
        conn, args.phrase, meaning=args.meaning, example=args.example, week=args.week, used=args.used
    )
    row = conn.execute("SELECT * FROM vocabulary WHERE id=?", (vocab_id,)).fetchone()
    action = "Đã thêm" if created else "Đã cập nhật"
    print(f"✔ {action} [{row['id']}] '{row['phrase']}' (tuần {row['week_number']}, "
          f"dùng {row['times_used']}, mastered={'có' if row['mastered'] else 'chưa'})")
    return 0


def cmd_vocab_use(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    row = db.mark_vocab_used(conn, args.key)
    msg = f"✔ '{row['phrase']}' đã dùng {row['times_used']} lần"
    if row["mastered"]:
        msg += " · ★ MASTERED"
    else:
        msg += f" · còn {db.MASTERY_THRESHOLD - row['times_used']} lần nữa để mastered"
    print(msg)
    return 0


def cmd_vocab_list(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    rows = db.list_vocab(conn, week=args.week, unmastered=args.unmastered)
    if not rows:
        print("(không có từ vựng phù hợp)")
        return 0
    print(f"{'ID':>4}  {'W':>2}  {'Dùng':>4}  {'★':1}  Cụm từ — nghĩa")
    print(_line())
    for v in rows:
        meaning = f" — {v['meaning']}" if v["meaning"] else ""
        print(f"{v['id']:>4}  {v['week_number'] or '-':>2}  {v['times_used']:>4}  "
              f"{'★' if v['mastered'] else ' '}  {v['phrase']}{meaning}")
        if v["example"]:
            print(f"{'':>17}e.g. {v['example']}")
    print(_line())
    print(f"Tổng: {len(rows)}")
    return 0


def cmd_review(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    scores = {s: getattr(args, s) for s in db.SKILLS}
    result = db.save_weekly_review(conn, scores, week=args.week, notes=args.notes)
    print(_line("═"))
    print(f"📊 ĐÁNH GIÁ CHỦ NHẬT — TUẦN {result['week']}")
    print(_line("═"))
    for s in db.SKILLS:
        print(f"  {SKILL_LABELS[s]:<8} {scores[s]:.1f}  {_bar(scores[s], 5.0)}")
    print(f"\n  Trung bình: {result['average']:.2f} · Yếu nhất: {SKILL_LABELS[result['weakest_skill']]}")
    print(f"\n🔀 {result['recommendation']}")
    print(f"\n✔ Tuần {result['week']} → completed", end="")
    if result["next_week"]:
        print(f" · Tuần {result['next_week']} → in_progress")
    else:
        print(" · 🎉 Hoàn thành lộ trình 52 tuần!")
    return 0


def cmd_stats(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    s = db.get_stats(conn)
    print(_line("═"))
    print("📈 THỐNG KÊ TIẾN ĐỘ")
    print(_line("═"))
    print(f"  Tuần hiện tại       : {s['current_week']}")
    print(f"  Tuần hoàn thành     : {s['weeks_completed']}/52  {_bar(s['weeks_completed'], 52)}")
    print(f"  Tổng thời gian      : {s['total_minutes']} phút ({s['total_hours']} giờ)")
    print(f"  Số phiên học        : {s['sessions']} · {s['study_days']} ngày có học")
    ps = s["per_session_minutes"]
    print(f"  Ca sáng / ca tối    : {ps.get('morning', 0)} / {ps.get('evening', 0)} phút")
    print(f"  🔥 Chuỗi ngày học   : {s['streak']} ngày")
    print(f"  Từ vựng             : {s['vocab_total']} cụm · đã dùng {s['vocab_used']} · "
          f"★ mastered {s['vocab_mastered']}")
    print("\n  Số phiên theo kỹ năng:")
    mx = max(s["skill_sessions"].values()) or 1
    for k, v in s["skill_sessions"].items():
        print(f"    {SKILL_LABELS[k]:<8} {v:>4}  {_bar(v, mx, 15)}")
    lr = s["last_review"]
    print("\n  Kế hoạch điều chỉnh gần nhất:")
    if lr:
        print(f"    Tuần {lr['week_number']} (TB {lr['average_score']:.2f}, yếu nhất "
              f"{SKILL_LABELS[lr['weakest_skill']]}): {lr['recommendation']}")
    else:
        print("    (chưa có đánh giá Chủ Nhật nào)")
    return 0


# --------------------------------------------------------------------------- parser
def _score(value: str) -> float:
    try:
        v = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{value}' không phải số")
    if not 1.0 <= v <= 5.0:
        raise argparse.ArgumentTypeError("điểm phải trong khoảng 1.0–5.0")
    return v


def _week(value: str) -> int:
    try:
        v = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{value}' không phải số nguyên")
    if not 1 <= v <= 52:
        raise argparse.ArgumentTypeError("tuần phải trong khoảng 1..52")
    return v


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tracker.py", description="English 52-Week Tracker (Python 3 + SQLite)")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("week", help="Xem chi tiết tuần hiện tại hoặc tuần N")
    sp.add_argument("-w", "--week", type=_week)
    sp.set_defaults(func=cmd_week)

    sp = sub.add_parser("set-week", help="Cập nhật trạng thái tuần")
    sp.add_argument("week_number", type=_week)
    sp.add_argument("status", choices=db.STATUSES)
    sp.set_defaults(func=cmd_set_week)

    sp = sub.add_parser("log", help="Ghi log phiên học")
    sp.add_argument("--session", required=True, choices=db.SESSIONS)
    sp.add_argument("--minutes", required=True, type=int)
    sp.add_argument("--skills", required=True, help="vd: reading,vocab,listening")
    sp.add_argument("-w", "--week", type=_week)
    sp.add_argument("--date", help="YYYY-MM-DD (mặc định hôm nay)")
    sp.add_argument("--notes")
    sp.set_defaults(func=cmd_log)

    sp = sub.add_parser("vocab-add", help="Thêm mới hoặc cập nhật từ vựng")
    sp.add_argument("phrase")
    sp.add_argument("--meaning")
    sp.add_argument("--example")
    sp.add_argument("-w", "--week", type=_week)
    sp.add_argument("--used", action="store_true", help="Tính luôn 1 lần sử dụng")
    sp.set_defaults(func=cmd_vocab_add)

    sp = sub.add_parser("vocab-use", help="Tăng số lần sử dụng thêm 1")
    sp.add_argument("key", help="ID hoặc cụm từ")
    sp.set_defaults(func=cmd_vocab_use)

    sp = sub.add_parser("vocab-list", help="Liệt kê từ vựng")
    sp.add_argument("-w", "--week", type=_week)
    sp.add_argument("--unmastered", action="store_true")
    sp.set_defaults(func=cmd_vocab_list)

    sp = sub.add_parser("review", help="Lưu điểm đánh giá Chủ Nhật (1.0–5.0)")
    sp.add_argument("-w", "--week", type=_week)
    for s in db.SKILLS:
        sp.add_argument(f"--{s}", required=True, type=_score)
    sp.add_argument("--notes")
    sp.set_defaults(func=cmd_review)

    sp = sub.add_parser("stats", help="Báo cáo tổng hợp tiến độ")
    sp.set_defaults(func=cmd_stats)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # Windows consoles
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    conn = db.open_db()
    try:
        return args.func(conn, args)
    except (ValueError, LookupError, FileNotFoundError, sqlite3.IntegrityError) as exc:
        print(f"✖ Lỗi: {exc}", file=sys.stderr)
        return 2
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
