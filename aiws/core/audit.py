"""Registro di controllo in SQLite: solo aggiunta (trigger) e catena di hash per scoprire manomissioni."""
import hashlib
import json
import re
import sqlite3
import threading
import time

from . import DATA

_lock = threading.Lock()
FIELDS = ("ts", "task_id", "model", "tool", "params", "verdict", "result", "ms")
SECRET_VALUE = re.compile(r"(AIza[\w-]{20,}|sk-[\w-]{16,}|gh[pousr]_\w{20,}|Bearer\s+[\w.-]{16,}|"
                          r"(?i:password|passwd|token|secret|api[_-]?key)\s*[=:]\s*\S+)")
CONTENT_KEYS = ("content", "text", "search", "replace")


def _connect():
    db = sqlite3.connect(DATA / "audit.db", timeout=10)
    db.executescript(
        "CREATE TABLE IF NOT EXISTS steps(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, task_id TEXT, model TEXT,"
        " tool TEXT, params TEXT, verdict TEXT, result TEXT, ms INTEGER, hash TEXT);"
        "CREATE TRIGGER IF NOT EXISTS no_update BEFORE UPDATE ON steps BEGIN SELECT RAISE(ABORT,'audit immutabile'); END;"
        "CREATE TRIGGER IF NOT EXISTS no_delete BEFORE DELETE ON steps BEGIN SELECT RAISE(ABORT,'audit immutabile'); END;")
    return db


def redact(text: str) -> str:
    return SECRET_VALUE.sub("[nascosto]", text)


def sanitize(args) -> str:
    if isinstance(args, dict):
        args = {k: (f"{str(v)[:60]}… ({len(str(v))} caratteri)" if k in CONTENT_KEYS and len(str(v)) > 60 else v)
                for k, v in args.items()}
    return redact(json.dumps(args, ensure_ascii=False))[:1000]


def _chain(previous: str, row: tuple) -> str:
    return hashlib.sha256((previous + json.dumps(row, ensure_ascii=False)).encode()).hexdigest()


def record(task_id: str, model: str, tool: str, args, verdict: str, result: str = "", ms: int = 0):
    row = (time.strftime("%Y-%m-%d %H:%M:%S"), task_id, model, tool, sanitize(args), verdict,
           redact(result)[:500], int(ms))
    with _lock:
        db = _connect()
        try:
            with db:
                last = db.execute("SELECT hash FROM steps ORDER BY id DESC LIMIT 1").fetchone()
                db.execute(f"INSERT INTO steps({','.join(FIELDS)},hash) VALUES({','.join('?' * 9)})",
                           row + (_chain(last[0] if last else "", row),))
        finally:
            db.close()


def steps(task_id: str) -> list:
    db = _connect()
    try:
        rows = db.execute(f"SELECT {','.join(FIELDS)} FROM steps WHERE task_id=? ORDER BY id", (task_id,)).fetchall()
    finally:
        db.close()
    return [dict(zip(FIELDS, r)) for r in rows]


def verify() -> bool:
    db = _connect()
    try:
        previous = ""
        for r in db.execute(f"SELECT {','.join(FIELDS)},hash FROM steps ORDER BY id"):
            if _chain(previous, tuple(r[:-1])) != r[-1]:
                return False
            previous = r[-1]
        return True
    finally:
        db.close()
