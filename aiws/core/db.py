"""Base dati comune (SQLite): progetti, note, file collegati, memoria, elementi salvati dai moduli."""
import json
import sqlite3
import time
from contextlib import contextmanager

from . import DATA
from .audit import SECRET_VALUE

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', archived INTEGER NOT NULL DEFAULT 0, created TEXT);
CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, title TEXT, body TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS project_files(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, path TEXT NOT NULL, UNIQUE(project_id, path));
CREATE TABLE IF NOT EXISTS memory(id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, created TEXT);
CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, title TEXT NOT NULL, data TEXT NOT NULL, updated TEXT);
"""


def _now() -> str:
    return time.strftime("%d/%m/%Y %H:%M")


@contextmanager
def connect():
    db = sqlite3.connect(DATA / "data.db", timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.executescript(SCHEMA)
        with db:
            yield db
    finally:
        db.close()


def rows(sql: str, *args) -> list:
    with connect() as db:
        return [dict(r) for r in db.execute(sql, args)]


def execute(sql: str, *args) -> int:
    with connect() as db:
        return db.execute(sql, args).lastrowid


def _text(value, name: str, limit: int, required: bool = True) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(f"Manca: {name}.")
    return text[:limit]


# --- progetti ------------------------------------------------------------------------------------
def projects(archived: bool = False) -> list:
    return rows("SELECT * FROM projects WHERE archived=? ORDER BY id DESC", int(archived))


def project(project_id) -> dict:
    found = rows("SELECT * FROM projects WHERE id=?", int(project_id))
    if not found:
        raise ValueError("Progetto non trovato.")
    p = found[0]
    p["notes"] = rows("SELECT * FROM notes WHERE project_id=? ORDER BY id DESC", p["id"])
    p["files"] = rows("SELECT * FROM project_files WHERE project_id=? ORDER BY path", p["id"])
    return p


def project_action(data: dict) -> int:
    action = data.get("action")
    if action == "create":
        return execute("INSERT INTO projects(name,description,created) VALUES(?,?,?)",
                       _text(data.get("name"), "nome del progetto", 100),
                       _text(data.get("description"), "descrizione", 2000, False), _now())
    pid = project(data.get("id"))["id"]
    if action == "update":
        execute("UPDATE projects SET name=?, description=? WHERE id=?", _text(data.get("name"), "nome", 100),
                _text(data.get("description"), "descrizione", 2000, False), pid)
    elif action in ("archive", "restore"):
        execute("UPDATE projects SET archived=? WHERE id=?", int(action == "archive"), pid)
    elif action == "note":
        execute("INSERT INTO notes(project_id,title,body,updated) VALUES(?,?,?,?)", pid,
                _text(data.get("title"), "titolo", 150, False) or "Nota", _text(data.get("body"), "testo della nota", 20000), _now())
    elif action == "delnote":
        execute("DELETE FROM notes WHERE id=? AND project_id=?", int(data.get("item")), pid)
    elif action == "file":
        from ..security import sandbox
        path = sandbox.resolve_path(_text(data.get("path"), "percorso", 500))
        if not path.exists():
            raise ValueError(f"Non esiste: {path}")
        execute("INSERT OR IGNORE INTO project_files(project_id,path) VALUES(?,?)", pid, str(path))
    elif action == "delfile":  # scollega soltanto: il file resta sul disco
        execute("DELETE FROM project_files WHERE id=? AND project_id=?", int(data.get("item")), pid)
    else:
        raise ValueError("Azione sconosciuta.")
    return pid


# --- memoria -------------------------------------------------------------------------------------
def memory() -> list:
    return rows("SELECT * FROM memory ORDER BY id")


def memory_action(data: dict):
    action = data.get("action")
    if action == "delete":
        execute("DELETE FROM memory WHERE id=?", int(data.get("id")))
        return
    text = _text(data.get("text"), "testo", 500)
    if SECRET_VALUE.search(text) or "password" in text.lower():
        raise ValueError("Non salvo password, chiavi o altri segreti nella memoria.")
    if action == "add":
        execute("INSERT INTO memory(text,created) VALUES(?,?)", text, _now())
    elif action == "update":
        execute("UPDATE memory SET text=? WHERE id=?", text, int(data.get("id")))
    else:
        raise ValueError("Azione sconosciuta.")


# --- elementi dei moduli (automazioni) -------------------------------------------------------------
def items(kind: str) -> list:
    return [dict(r, data=json.loads(r["data"])) for r in rows("SELECT * FROM items WHERE kind=? ORDER BY title", kind)]


def item(item_id) -> dict:
    found = rows("SELECT * FROM items WHERE id=?", int(item_id))
    if not found:
        raise ValueError("Elemento non trovato.")
    return dict(found[0], data=json.loads(found[0]["data"]))


def save_automation(data: dict) -> int:
    title = _text(data.get("title"), "nome dell'automazione", 100)
    steps = [str(s).strip()[:500] for s in data.get("steps", []) if str(s).strip()]
    if not steps or len(steps) > 15:
        raise ValueError("Servono da 1 a 15 passi.")
    body = json.dumps({"steps": steps}, ensure_ascii=False)
    if data.get("id"):
        execute("UPDATE items SET title=?, data=?, updated=? WHERE id=? AND kind='automation'", title, body, _now(), int(data["id"]))
        return int(data["id"])
    return execute("INSERT INTO items(kind,title,data,updated) VALUES('automation',?,?,?)", title, body, _now())


def delete_item(item_id):
    execute("DELETE FROM items WHERE id=?", int(item_id))
