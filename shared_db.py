"""shared_db.py — Single source of truth for all job tracking data.

Replaces:  sent_jobs.txt  |  seen_jobs table (inline)  |  training_data.csv
Tables:    seen_jobs  |  applications  |  source_stats  |  health_checks  |  later_queue
"""
import sqlite3
import os
import re
import csv
import xxhash
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Shared DB lives in the workspace directory alongside all scripts
DB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs.db")

# Legacy CSV kept alive so training_data.csv stays compatible with future ML work
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
TRAINING_CSV = os.path.join(DATA_DIR, "training_data.csv")


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------

def get_conn():
    conn = sqlite3.connect(DB_FILE, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

def init_db():
    conn = get_conn()
    c = conn.cursor()

    # Cross-pipeline dedup index (content-hash keyed)
    c.execute("""CREATE TABLE IF NOT EXISTS seen_jobs (
        hash            TEXT PRIMARY KEY,
        source          TEXT,
        pipeline        TEXT DEFAULT 'telegram',
        first_seen_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""")

    # Full application lifecycle funnel
    c.execute("""CREATE TABLE IF NOT EXISTS applications (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        hash            TEXT UNIQUE,
        title           TEXT,
        company         TEXT,
        source_channel  TEXT,
        pipeline        TEXT DEFAULT 'telegram',
        raw_text        TEXT,
        link            TEXT,
        status          TEXT DEFAULT 'seen',
        seen_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        applied_at      TIMESTAMP,
        responded_at    TIMESTAMP,
        interview_at    TIMESTAMP,
        offer_at        TIMESTAMP,
        rejected_at     TIMESTAMP,
        later_at        TIMESTAMP,
        notes           TEXT
    )""")

    # Per-source channel quality counters
    c.execute("""CREATE TABLE IF NOT EXISTS source_stats (
        source          TEXT PRIMARY KEY,
        total_delivered INTEGER DEFAULT 0,
        total_applied   INTEGER DEFAULT 0,
        total_trashed   INTEGER DEFAULT 0,
        total_later     INTEGER DEFAULT 0,
        last_seen_at    TIMESTAMP,
        updated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""")

    # Pipeline health — detect dead scrapers
    c.execute("""CREATE TABLE IF NOT EXISTS health_checks (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        pipeline    TEXT,
        jobs_found  INTEGER DEFAULT 0,
        run_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""")

    # Jobs marked "Later" waiting to be resurfaced
    c.execute("""CREATE TABLE IF NOT EXISTS later_queue (
        hash        TEXT PRIMARY KEY,
        resend_at   TIMESTAMP,
        resent      INTEGER DEFAULT 0
    )""")

    conn.commit()
    conn.close()
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(TRAINING_CSV):
        with open(TRAINING_CSV, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(["text", "label", "source", "timestamp"])


init_db()


# ---------------------------------------------------------------------------
# Dedup
# ---------------------------------------------------------------------------

def compute_hash(text: str) -> str:
    clean = re.sub(r"https?://\S+", "", text).lower()
    clean = re.sub(r"\s+", "", clean)
    return xxhash.xxh64(clean).hexdigest()


def is_duplicate(text: str):
    """Returns (is_dup: bool, hash: str)."""
    if not text:
        return True, "empty"
    h = compute_hash(text)
    conn = get_conn()
    try:
        row = conn.execute("SELECT hash FROM seen_jobs WHERE hash = ?", (h,)).fetchone()
        return row is not None, h
    finally:
        conn.close()


def mark_as_seen(hash_: str, source: str, pipeline: str = "telegram",
                 title: str = "", company: str = "", raw_text: str = "", link: str = ""):
    conn = get_conn()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO seen_jobs (hash, source, pipeline) VALUES (?,?,?)",
            (hash_, source, pipeline),
        )
        conn.execute(
            """INSERT OR IGNORE INTO applications
               (hash, title, company, source_channel, pipeline, raw_text, link, status)
               VALUES (?,?,?,?,?,?,?, 'seen')""",
            (hash_, title, company, source, pipeline, raw_text[:2000], link),
        )
        conn.execute(
            """INSERT INTO source_stats (source, total_delivered, last_seen_at)
               VALUES (?, 1, CURRENT_TIMESTAMP)
               ON CONFLICT(source) DO UPDATE SET
                 total_delivered = total_delivered + 1,
                 last_seen_at    = CURRENT_TIMESTAMP,
                 updated_at      = CURRENT_TIMESTAMP""",
            (source,),
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Application status lifecycle
# ---------------------------------------------------------------------------

_STATUS_COLS = {
    "applied":   "applied_at",
    "responded": "responded_at",
    "interview": "interview_at",
    "offer":     "offer_at",
    "rejected":  "rejected_at",
    "later":     "later_at",
}

_SOURCE_COUNTERS = {
    "applied":  "total_applied",
    "trashed":  "total_trashed",
    "later":    "total_later",
}


def update_status(hash_: str, status: str, label: int | None = None):
    """Update application status and write to training CSV if label provided."""
    ts = datetime.now(timezone.utc).isoformat()
    conn = get_conn()
    try:
        conn.execute("UPDATE applications SET status=? WHERE hash=?", (status, hash_))
        if status in _STATUS_COLS:
            conn.execute(
                f"UPDATE applications SET {_STATUS_COLS[status]}=? WHERE hash=?",
                (ts, hash_),
            )
        if status in _SOURCE_COUNTERS:
            col = _SOURCE_COUNTERS[status]
            conn.execute(
                f"""UPDATE source_stats SET {col}={col}+1
                    WHERE source=(SELECT source_channel FROM applications WHERE hash=?)""",
                (hash_,),
            )
        conn.commit()

        # Mirror to CSV for future ML training
        if label is not None:
            row = conn.execute(
                "SELECT raw_text, source_channel FROM applications WHERE hash=?", (hash_,)
            ).fetchone()
            if row:
                with open(TRAINING_CSV, "a", newline="", encoding="utf-8") as f:
                    csv.writer(f).writerow([
                        (row["raw_text"] or "").replace("\n", " "),
                        label,
                        row["source_channel"] or "unknown",
                        ts,
                    ])
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Later queue
# ---------------------------------------------------------------------------

def enqueue_later(hash_: str, hours: int = 24):
    from datetime import timedelta
    resend_at = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()
    conn = get_conn()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO later_queue (hash, resend_at, resent) VALUES (?,?,0)",
            (hash_, resend_at),
        )
        conn.commit()
    finally:
        conn.close()


def pop_due_later():
    """Return applications due for resurfacing and mark them resent."""
    now = datetime.now(timezone.utc).isoformat()
    conn = get_conn()
    try:
        rows = conn.execute(
            """SELECT a.hash, a.raw_text, a.title, a.company, a.source_channel, a.link
               FROM later_queue lq
               JOIN applications a ON a.hash = lq.hash
               WHERE lq.resend_at <= ? AND lq.resent = 0""",
            (now,),
        ).fetchall()
        if rows:
            hashes = [r["hash"] for r in rows]
            conn.execute(
                f"UPDATE later_queue SET resent=1 WHERE hash IN ({','.join('?'*len(hashes))})",
                hashes,
            )
            conn.commit()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Queries used by bot commands
# ---------------------------------------------------------------------------

def get_funnel_stats(days: int = 7) -> dict:
    conn = get_conn()
    try:
        rows = conn.execute(
            f"""SELECT status, COUNT(*) as cnt FROM applications
                WHERE seen_at >= datetime('now','-{days} days') GROUP BY status"""
        ).fetchall()
        return {r["status"]: r["cnt"] for r in rows}
    finally:
        conn.close()


def get_source_quality(limit: int = 15) -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute(
            """SELECT source, total_delivered, total_applied, total_trashed,
                  CASE WHEN total_delivered>0
                       THEN ROUND(100.0*total_applied/total_delivered,1)
                       ELSE 0 END AS approval_rate
               FROM source_stats
               ORDER BY total_applied DESC, approval_rate DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_applied_jobs(days: int = 30) -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute(
            """SELECT title, company, source_channel, link, applied_at, status
               FROM applications
               WHERE applied_at IS NOT NULL
                 AND applied_at >= datetime('now',?)
               ORDER BY applied_at DESC""",
            (f"-{days} days",),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_followup_due(days: int = 7) -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute(
            """SELECT hash, title, company, link, applied_at, source_channel
               FROM applications
               WHERE status='applied'
                 AND applied_at < datetime('now',?)
                 AND responded_at IS NULL""",
            (f"-{days} days",),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_application(hash_: str) -> dict | None:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM applications WHERE hash=?", (hash_,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Health checks
# ---------------------------------------------------------------------------

def log_health(pipeline: str, jobs_found: int):
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO health_checks (pipeline, jobs_found) VALUES (?,?)",
            (pipeline, jobs_found),
        )
        conn.commit()
    finally:
        conn.close()


def is_pipeline_dead(pipeline: str, n: int = 3) -> bool:
    """True if the last n runs all returned 0 jobs."""
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT jobs_found FROM health_checks WHERE pipeline=? ORDER BY run_at DESC LIMIT ?",
            (pipeline, n),
        ).fetchall()
        if len(rows) < n:
            return False
        return all(r["jobs_found"] == 0 for r in rows)
    finally:
        conn.close()
