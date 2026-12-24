"""SQLite storage. One small file, no server."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT,
  refresh_token TEXT, scopes TEXT NOT NULL DEFAULT '', chat_session TEXT, lang TEXT);
CREATE TABLE IF NOT EXISTS trips(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title TEXT NOT NULL, destination TEXT, start_date TEXT, end_date TEXT,
  timezone TEXT, currency TEXT NOT NULL, budget REAL, notes TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY, trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, title TEXT NOT NULL, day TEXT, start_time TEXT, end_day TEXT, end_time TEXT,
  tz TEXT, end_tz TEXT, location TEXT, details TEXT, cost REAL, currency TEXT,
  confirmation TEXT, booked INTEGER NOT NULL DEFAULT 0, calendar_event_id TEXT);
CREATE TABLE IF NOT EXISTS ended_sessions(id TEXT PRIMARY KEY, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pins(  -- placed by hand or imported; `place` is what the item's location said then
  item_id INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
  lat REAL NOT NULL, lon REAL NOT NULL, place TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS geocodes(query TEXT PRIMARY KEY, found TEXT NOT NULL, looked_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS people(
  id INTEGER PRIMARY KEY, trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
  name TEXT NOT NULL, is_me INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS expenses(
  id INTEGER PRIMARY KEY, trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
  item_id INTEGER REFERENCES items(id) ON DELETE SET NULL,
  kind TEXT NOT NULL, title TEXT NOT NULL, category TEXT NOT NULL, day TEXT NOT NULL,
  amount REAL NOT NULL, currency TEXT NOT NULL, rate REAL NOT NULL,
  payer_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  to_id INTEGER REFERENCES people(id) ON DELETE CASCADE,
  split TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS expenses_trip ON expenses(trip_id, day);
CREATE TABLE IF NOT EXISTS expense_shares(
  expense_id INTEGER NOT NULL REFERENCES expenses(id) ON DELETE CASCADE,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  weight REAL NOT NULL, PRIMARY KEY(expense_id, person_id));
CREATE TABLE IF NOT EXISTS receipts(
  id INTEGER PRIMARY KEY, trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
  expense_id INTEGER UNIQUE REFERENCES expenses(id) ON DELETE CASCADE,
  media TEXT NOT NULL, data BLOB NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS checklist(
  id INTEGER PRIMARY KEY, trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
  text TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS watches(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL,
  origin TEXT NOT NULL, destination TEXT NOT NULL, depart_date TEXT NOT NULL, return_date TEXT,
  adults INTEGER NOT NULL DEFAULT 1, cabin TEXT NOT NULL DEFAULT 'economy', max_stops INTEGER,
  currency TEXT NOT NULL, target_price REAL, paid_price REAL,
  active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
  last_checked TEXT, next_check TEXT NOT NULL, last_error TEXT, last_alert_price REAL,
  last_scan TEXT, next_scan TEXT, scan_note TEXT,
  by_email INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS deals(
  id INTEGER PRIMARY KEY, watch_id INTEGER NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
  found_at TEXT NOT NULL, site TEXT NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL,
  price REAL, currency TEXT, trip_type TEXT NOT NULL, dates_match TEXT NOT NULL,
  travel_period TEXT, book_by TEXT, simulated INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS deal_alerts(
  watch_id INTEGER NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
  url TEXT NOT NULL, price REAL NOT NULL, PRIMARY KEY(watch_id, url));
CREATE TABLE IF NOT EXISTS prices(
  id INTEGER PRIMARY KEY, watch_id INTEGER NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
  checked_at TEXT NOT NULL, price REAL NOT NULL, airline TEXT, stops INTEGER, duration_min INTEGER,
  departs TEXT, level TEXT, typical_low REAL, typical_high REAL, source TEXT NOT NULL, url TEXT);
CREATE INDEX IF NOT EXISTS prices_watch ON prices(watch_id, checked_at);
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  watch_id INTEGER REFERENCES watches(id) ON DELETE CASCADE,
  trip_id INTEGER REFERENCES trips(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
  created_at TEXT NOT NULL, emailed INTEGER NOT NULL DEFAULT 0,  -- 1 sent, -1 waiting to be sent
  read INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS chat(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tool_calls(call_id TEXT PRIMARY KEY, result TEXT, is_error INTEGER);
CREATE TABLE IF NOT EXISTS quota(name TEXT, month TEXT, used INTEGER NOT NULL, PRIMARY KEY(name, month));
CREATE TABLE IF NOT EXISTS drive_files(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  trip_id INTEGER REFERENCES trips(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, ref INTEGER NOT NULL, file_id TEXT NOT NULL, digest TEXT NOT NULL,
  PRIMARY KEY(user_id, kind, ref));
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DATA_DIR / "travel.db", timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init() -> None:
    with connect() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        if "by_email" not in {r["name"] for r in c.execute("PRAGMA table_info(watches)")}:  # made before 24 Dec 2026
            c.execute("ALTER TABLE watches ADD COLUMN by_email INTEGER NOT NULL DEFAULT 1")
        if "find_places" not in {r["name"] for r in c.execute("PRAGMA table_info(users)")}:
            # Off until someone turns it on: OpenStreetMap wants its free search used by choice, knowing its rules.
            c.execute("ALTER TABLE users ADD COLUMN find_places INTEGER NOT NULL DEFAULT 0")
        if "my_map" not in {r["name"] for r in c.execute("PRAGMA table_info(trips)")}:  # the id of a Google My Maps map
            c.execute("ALTER TABLE trips ADD COLUMN my_map TEXT")


def rows(sql: str, *args) -> list[dict]:
    with connect() as c:
        return [dict(r) for r in c.execute(sql, args)]


def one(sql: str, *args) -> dict | None:
    with connect() as c:
        r = c.execute(sql, args).fetchone()
        return dict(r) if r else None


def run(sql: str, *args) -> int:
    """Execute a write. Returns the number of rows it changed."""
    with connect() as c:
        return c.execute(sql, args).rowcount


def insert(table: str, **values) -> int:
    # Column names always come from code (model fields), never from a request.
    cols = ",".join(values)
    marks = ",".join("?" * len(values))
    with connect() as c:
        return c.execute(f"INSERT INTO {table}({cols}) VALUES({marks})", tuple(values.values())).lastrowid


def update(table: str, row_id: int, **values) -> None:
    if values:
        sets = ",".join(f"{k}=?" for k in values)
        run(f"UPDATE {table} SET {sets} WHERE id=?", *values.values(), row_id)


def kv_get(key: str) -> str | None:
    r = one("SELECT value FROM kv WHERE key=?", key)
    return r["value"] if r else None


def kv_set(key: str, value: str) -> None:
    run("INSERT INTO kv VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, value)
