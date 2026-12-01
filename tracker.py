"""SQLite tracker: seen jobs (dedupe) + application pipeline.

Usage:
  python tracker.py list
  python tracker.py status <id> applied [--notes "..."]
  python tracker.py export [tracker.md]

Statuses: new, packet_ready, applied, followup, interview, rejected, skipped
"""
import argparse
import sqlite3
from datetime import datetime
from pathlib import Path

DB = Path(__file__).parent / "job_hunt.db"
STATUSES = ["new", "packet_ready", "applied", "followup", "interview", "rejected", "skipped"]


def connect():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.execute(
        """CREATE TABLE IF NOT EXISTS seen_jobs (
            dedupe_key TEXT PRIMARY KEY, title TEXT, company TEXT, url TEXT,
            first_seen TEXT, last_score INTEGER)"""
    )
    con.execute(
        """CREATE TABLE IF NOT EXISTS tracked (
            id INTEGER PRIMARY KEY AUTOINCREMENT, dedupe_key TEXT, title TEXT,
            company TEXT, url TEXT, score INTEGER, status TEXT DEFAULT 'new',
            applied_date TEXT, notes TEXT, packet_path TEXT, created TEXT,
            source TEXT)"""
    )
    _migrate(con)
    con.commit()
    return con


def _migrate(con):
    """Add columns introduced after a database already exists.

    CREATE TABLE IF NOT EXISTS does nothing to an existing table, so a laptop
    with a job_hunt.db from an earlier run would raise
    "no such column: source" on every insert. Add missing columns in place.
    """
    have = {r[1] for r in con.execute("PRAGMA table_info(tracked)")}
    for column, decl in (("source", "TEXT"),):
        if column not in have:
            con.execute(f"ALTER TABLE tracked ADD COLUMN {column} {decl}")


def init_db():
    con = connect()
    con.close()


def is_seen(key):
    con = connect()
    row = con.execute("SELECT 1 FROM seen_jobs WHERE dedupe_key=?", (key,)).fetchone()
    con.close()
    return row is not None


def mark_seen(key, job, score):
    con = connect()
    con.execute(
        """INSERT OR REPLACE INTO seen_jobs
           (dedupe_key, title, company, url, first_seen, last_score)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (key, job.title, job.company, job.url,
         datetime.now().isoformat(timespec="seconds"), score),
    )
    con.commit()
    con.close()


def add_tracked(job, score, packet_path):
    con = connect()
    cur = con.execute(
        """INSERT INTO tracked
           (dedupe_key, title, company, url, score, status, packet_path,
            created, source)
           VALUES (?, ?, ?, ?, ?, 'packet_ready', ?, ?, ?)""",
        (job.dedupe_key, job.title, job.company, job.url, score, packet_path,
         datetime.now().isoformat(timespec="seconds"), getattr(job, "source", "")),
    )
    con.commit()
    tid = cur.lastrowid
    con.close()
    return tid


def set_source(tid, source):
    con = connect()
    con.execute("UPDATE tracked SET source=? WHERE id=?", (source, tid))
    con.commit()
    con.close()


def backfill_source(get_source):
    """Fill in source for rows created before the column existed.

    get_source(row) -> str | None; called only for rows with a NULL source.
    """
    con = connect()
    rows = con.execute("SELECT * FROM tracked WHERE source IS NULL OR source=''").fetchall()
    filled = 0
    for row in rows:
        try:
            src = get_source(row)
        except Exception:
            src = None
        if src:
            con.execute("UPDATE tracked SET source=? WHERE id=?", (src, row["id"]))
            filled += 1
    con.commit()
    con.close()
    return filled


def set_status(tid, status, notes=None):
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    con = connect()
    if status == "applied":
        con.execute(
            "UPDATE tracked SET status=?, applied_date=? WHERE id=?",
            (status, datetime.now().date().isoformat(), tid),
        )
    elif notes:
        con.execute("UPDATE tracked SET status=?, notes=? WHERE id=?", (status, notes, tid))
    else:
        con.execute("UPDATE tracked SET status=? WHERE id=?", (status, tid))
    con.commit()
    con.close()


def list_tracked(status=None):
    con = connect()
    if status:
        rows = con.execute(
            "SELECT * FROM tracked WHERE status=? ORDER BY score DESC", (status,)
        ).fetchall()
    else:
        rows = con.execute("SELECT * FROM tracked ORDER BY score DESC").fetchall()
    con.close()
    return rows


def export_markdown(path):
    rows = list_tracked()
    lines = [
        "# Application tracker",
        "",
        "| ID | Status | Score | Title | Company | Applied |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['id']} | {r['status']} | {r['score']} | {r['title']} | "
            f"{r['company']} | {r['applied_date'] or ''} |"
        )
    Path(path).write_text("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser(description="Job application tracker")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    s = sub.add_parser("status")
    s.add_argument("id", type=int)
    s.add_argument("value")
    s.add_argument("--notes", default=None)
    e = sub.add_parser("export")
    e.add_argument("path", nargs="?", default="tracker.md")
    args = ap.parse_args()
    init_db()
    if args.cmd == "list":
        for r in list_tracked():
            print(
                f"#{r['id']} [{r['status']}] score={r['score']} "
                f"{r['title']} @ {r['company']} ({r['applied_date'] or '-'})"
            )
    elif args.cmd == "status":
        set_status(args.id, args.value, args.notes)
        print(f"#{args.id} -> {args.value}")
    elif args.cmd == "export":
        export_markdown(args.path)
        print(f"Exported to {args.path}")


if __name__ == "__main__":
    main()
