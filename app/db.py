"""SQLite storage. One connection behind a lock is plenty for a small group."""
import json
import sqlite3
import threading
import time
import uuid

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, password TEXT NOT NULL, admin INTEGER NOT NULL DEFAULT 0,
  must_change INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL, settings TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, until INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meetings (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL,
  started_at INTEGER NOT NULL, duration_ms INTEGER NOT NULL DEFAULT 0,
  use_ai INTEGER NOT NULL DEFAULT 1, summary TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
  media TEXT NOT NULL DEFAULT '', media_kind TEXT NOT NULL DEFAULT '', media_offset_ms INTEGER NOT NULL DEFAULT 0,
  media_seq INTEGER NOT NULL DEFAULT 0, progress REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS topics (id INTEGER PRIMARY KEY, name TEXT NOT NULL, about TEXT NOT NULL DEFAULT '', insight TEXT NOT NULL DEFAULT '', insight_at INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS files (id INTEGER PRIMARY KEY, topic_id INTEGER REFERENCES topics(id) ON DELETE SET NULL, name TEXT NOT NULL, text TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meeting_files (
  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE, file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE, PRIMARY KEY (meeting_id, file_id));
CREATE TABLE IF NOT EXISTS speakers (
  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE, key TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY (meeting_id, key));
CREATE TABLE IF NOT EXISTS asks (
  id INTEGER PRIMARY KEY, topic_id INTEGER REFERENCES topics(id) ON DELETE CASCADE, question TEXT NOT NULL, answer TEXT NOT NULL, sources TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS lines (
  id INTEGER PRIMARY KEY, meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  at_ms INTEGER NOT NULL, speaker TEXT NOT NULL, text TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS lines_meeting ON lines(meeting_id, at_ms);
CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY, meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, at_ms INTEGER NOT NULL DEFAULT 0, label TEXT NOT NULL DEFAULT '', text TEXT NOT NULL,
  created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY, meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  text TEXT NOT NULL, owner TEXT NOT NULL DEFAULT '', done INTEGER NOT NULL DEFAULT 0);
"""
# Added after the first versions: their tables get these columns when the app starts.
OWNER = {"user_id": "INTEGER REFERENCES users(id) ON DELETE CASCADE"}  # empty until the first account is made
NEW_COLUMNS = {
    "meetings": {"kind": "TEXT NOT NULL DEFAULT 'allgemein'", "topic_id": "INTEGER REFERENCES topics(id) ON DELETE SET NULL", "prep": "TEXT NOT NULL DEFAULT ''", "details": "TEXT NOT NULL DEFAULT ''", "translate_to": "TEXT NOT NULL DEFAULT ''", **OWNER},
    "lines": {"translation": "TEXT NOT NULL DEFAULT ''"},
    "notes": {"comment": "TEXT NOT NULL DEFAULT ''"},
    "topics": OWNER, "files": OWNER, "asks": OWNER,
}
lock = threading.RLock()
_conn: sqlite3.Connection | None = None


def open_db() -> None:
    global _conn
    config.MEDIA.mkdir(parents=True, exist_ok=True)
    _conn = sqlite3.connect(config.DATA / "mitblick.db", check_same_thread=False, isolation_level=None)
    _conn.row_factory = sqlite3.Row
    _conn.execute("PRAGMA foreign_keys=ON")
    _conn.execute("PRAGMA journal_mode=WAL")
    _conn.executescript(SCHEMA)
    for table, columns in NEW_COLUMNS.items():
        there = {r["name"] for r in _conn.execute(f"PRAGMA table_info({table})")}
        for name, kind in columns.items():
            if name not in there:
                _conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


def rows(sql: str, *args) -> list[dict]:
    with lock:
        return [dict(r) for r in _conn.execute(sql, args).fetchall()]


def one(sql: str, *args) -> dict | None:
    found = rows(sql, *args)
    return found[0] if found else None


def run(sql: str, *args) -> int:
    """Runs a change; answers the new row's id."""
    with lock:
        return _conn.execute(sql, args).lastrowid


def dump(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False)


def personal(uid: int | None) -> dict:
    """What a person set for themselves; before there are accounts, what the settings file says."""
    user = one("SELECT settings FROM users WHERE id=?", uid) if uid else None
    stored = json.loads(user["settings"]) if user else config.load()
    return {k: stored.get(k, config.DEFAULTS[k]) for k in config.PERSONAL}


def now_ms() -> int:
    return int(time.time() * 1000)


def new_meeting(uid: int, title: str, mode: str, status: str, use_ai: bool) -> dict:
    mid = uuid.uuid4().hex
    run("INSERT INTO meetings(id,user_id,title,mode,status,started_at,use_ai) VALUES(?,?,?,?,?,?,?)", mid, uid, title, mode, status, now_ms(), int(use_ai))
    return meeting(mid)


def meeting(mid: str) -> dict | None:
    return one("SELECT * FROM meetings WHERE id=?", mid)


def update(mid: str, **changes) -> None:
    # The names come from this program only, never from a request.
    run(f"UPDATE meetings SET {','.join(k + '=?' for k in changes)} WHERE id=?", *changes.values(), mid)


def add_note(mid: str, kind: str, text: str, at_ms: int = 0, label: str = "") -> dict:
    nid = run("INSERT INTO notes(meeting_id,kind,at_ms,label,text,created_at) VALUES(?,?,?,?,?,?)", mid, kind, at_ms, label, text, now_ms())
    return one("SELECT * FROM notes WHERE id=?", nid)


def transcript(mid: str) -> list[dict]:
    return rows("SELECT * FROM lines WHERE meeting_id=? ORDER BY at_ms, id", mid)


def names(mid: str) -> dict[str, str]:
    """The names given to the voices of a meeting."""
    return {r["key"]: r["name"] for r in rows("SELECT key, name FROM speakers WHERE meeting_id=?", mid)}
