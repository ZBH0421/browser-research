"""
sqlite_store.py — SQLite-backed seen_urls storage.
DB file: browser_research/seen_urls.db
"""
import re
import hashlib
import sqlite3
import datetime
from pathlib import Path
from urllib.parse import urlparse, urlunparse

DB_PATH = Path(__file__).parent / "seen_urls.db"
TTL_DAYS = 180


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=WAL")
    return con


def normalize_url(url: str) -> str:
    """Strip query string and fragment — canonical form for dedup."""
    try:
        p = urlparse(url)
        return urlunparse((p.scheme, p.netloc, p.path, "", "", ""))
    except Exception:
        return url


def _title_hash(title: str) -> str:
    """MD5 of lowercased, punctuation-stripped title."""
    t = title.lower()
    t = re.sub(r"[^\w\s]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return hashlib.md5(t.encode()).hexdigest()


def init_db() -> None:
    """Create tables and indexes if not exist."""
    with _conn() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS seen_urls (
                url        TEXT PRIMARY KEY,
                ticker     TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_ticker ON seen_urls (ticker)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_created ON seen_urls (created_at)")
        con.execute("""
            CREATE TABLE IF NOT EXISTS title_hashes (
                hash       TEXT PRIMARY KEY,
                ticker     TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_th_created ON title_hashes (created_at)")


def load_all_seen() -> set:
    """Load all normalized URLs seen within TTL_DAYS into a memory set."""
    cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=TTL_DAYS)).isoformat()
    with _conn() as con:
        rows = con.execute(
            "SELECT url FROM seen_urls WHERE created_at > ?", (cutoff,)
        ).fetchall()
    return {normalize_url(row[0]) for row in rows}


def insert_urls(ticker: str, urls: list) -> None:
    """Batch insert normalized URLs for a ticker (ignore duplicates)."""
    if not urls:
        return
    now = datetime.datetime.utcnow().isoformat()
    rows = [(normalize_url(url), ticker, now) for url in urls]
    with _conn() as con:
        con.executemany(
            "INSERT OR IGNORE INTO seen_urls (url, ticker, created_at) VALUES (?, ?, ?)",
            rows,
        )


def title_is_seen(title: str, hours: int = 48) -> bool:
    """Return True if this title (by hash) was seen within the last N hours."""
    h = _title_hash(title)
    cutoff = (datetime.datetime.utcnow() - datetime.timedelta(hours=hours)).isoformat()
    with _conn() as con:
        row = con.execute(
            "SELECT 1 FROM title_hashes WHERE hash = ? AND created_at > ? LIMIT 1",
            (h, cutoff),
        ).fetchone()
    return row is not None


def insert_title_hashes(ticker: str, titles: list[str]) -> None:
    """Batch insert title hashes (ignore duplicates)."""
    if not titles:
        return
    now = datetime.datetime.utcnow().isoformat()
    rows = [(_title_hash(t), ticker, now) for t in titles]
    with _conn() as con:
        con.executemany(
            "INSERT OR IGNORE INTO title_hashes (hash, ticker, created_at) VALUES (?, ?, ?)",
            rows,
        )


def ticker_is_initialized(ticker: str) -> bool:
    """Return True if ticker has any non-expired records in seen_urls."""
    cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=TTL_DAYS)).isoformat()
    with _conn() as con:
        row = con.execute(
            "SELECT 1 FROM seen_urls WHERE ticker = ? AND created_at > ? LIMIT 1",
            (ticker, cutoff),
        ).fetchone()
    return row is not None


def cleanup_old_urls() -> int:
    """Delete expired rows from both tables. Returns deleted count."""
    cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=TTL_DAYS)).isoformat()
    with _conn() as con:
        cur = con.execute("DELETE FROM seen_urls WHERE created_at < ?", (cutoff,))
        con.execute("DELETE FROM title_hashes WHERE created_at < ?", (cutoff,))
    return cur.rowcount
