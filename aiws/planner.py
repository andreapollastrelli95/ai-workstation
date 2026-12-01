"""CU Avanzato: procedure (workflow), coda di obiettivi, orari e memoria. Tutto resta sul PC.

La coda e gli orari avviano solo il normale ciclo dell'agente: conferme e blocchi sono gli stessi."""
import json
import platform
import re
import shutil
import threading
import time
from pathlib import Path

from .core import audit, db, load_config, log, save_config

MAX_QUEUE = 10
LATE = 10  # minuti: un orario passato da più tempo (app chiusa) non viene recuperato


def _clean(value, name: str, limit: int) -> str:
    text = str(value or "").strip()[:limit]
    if not text:
        raise ValueError(f"Manca: {name}.")
    if audit.SECRET_VALUE.search(text) or re.search(r"password\s*[:=è]", text, re.I):
        raise ValueError("Non salvo password, chiavi o altri segreti.")
    return text


# --- procedure -----------------------------------------------------------------------------------
def workflows() -> list:
    return db.items("workflow")


def save_workflow(data: dict) -> int:
    title = _clean(data.get("title"), "nome della procedura", 100)
    goal = _clean(data.get("goal"), "obiettivo", 4000)
    steps = [_clean(s, "passo", 300) for s in data.get("steps") or [] if str(s).strip()][:15]
    at = str(data.get("at") or "").strip()
    if at and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
        raise ValueError("L'orario va scritto così: 18:30.")
    body = {"goal": goal, "steps": steps, "at": at, "last": ""}
    if data.get("id"):
        body["last"] = db.item(data["id"])["data"].get("last", "")
        db.execute("UPDATE items SET title=?, data=?, updated=datetime('now') WHERE id=? AND kind='workflow'",
                   title, json.dumps(body, ensure_ascii=False), int(data["id"]))
        return int(data["id"])
    return db.execute("INSERT INTO items(kind,title,data,updated) VALUES('workflow',?,?,datetime('now'))",
                      title, json.dumps(body, ensure_ascii=False))


def _workflow(item_id) -> dict:
    found = db.item(item_id)
    if found["kind"] != "workflow":
        raise ValueError("Procedura non trovata.")
    return found


def duplicate(item_id) -> int:
    w = _workflow(item_id)
    return save_workflow(dict(w["data"], title=w["title"][:90] + " (copia)", at=""))


def delete(item_id):
    _workflow(item_id)
    db.delete_item(item_id)


def request_of(item_id) -> str:
    data = _workflow(item_id)["data"]
    if not data["steps"]:
        return data["goal"]
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(data["steps"], 1))
    return (f"{data['goal']}\n\nSegui questa procedura salvata, un passo alla volta; adattala solo se qualcosa è "
            f"cambiato e dillo:\n{steps}")


# --- coda e orari --------------------------------------------------------------------------------
class Queue:
    """Un obiettivo alla volta. STOP svuota la coda: dopo uno stop non deve ripartire nulla da solo."""

    def __init__(self, agent):
        self.agent = agent
        self.items = []
        self.lock = threading.Lock()
        agent.on_stop = self.clear

    def add(self, request: str):
        request = str(request or "").strip()[:8000]
        if not request:
            raise ValueError("Scrivi prima l'obiettivo.")
        with self.lock:
            if len(self.items) >= MAX_QUEUE:
                raise ValueError(f"La coda è piena ({MAX_QUEUE} obiettivi).")
            self.items.append(request)

    def remove(self, index: int):
        with self.lock:
            if 0 <= index < len(self.items):
                del self.items[index]

    def clear(self):
        with self.lock:
            self.items = []

    def titles(self) -> list:
        with self.lock:
            return [r.split("\n")[0][:90] for r in self.items]

    def due(self, now=None):
        """Mette in coda le procedure il cui orario è appena arrivato (al massimo una volta al giorno)."""
        now = now or time.localtime()
        today, minutes = time.strftime("%Y-%m-%d", now), now.tm_hour * 60 + now.tm_min
        for w in workflows():
            data = w["data"]
            if not data.get("at") or data.get("last") == today:
                continue
            hour, minute = map(int, data["at"].split(":"))
            if 0 <= minutes - hour * 60 - minute < LATE:
                self.add(request_of(w["id"]))
                data["last"] = today
                db.execute("UPDATE items SET data=? WHERE id=?", json.dumps(data, ensure_ascii=False), w["id"])
                log.info("procedura %s messa in coda per orario", w["id"])

    def step(self):
        if self.agent.running:
            return
        with self.lock:
            if not self.items:
                return
            request = self.items.pop(0)
        try:
            self.agent.start(request, module="advanced", project=load_config()["active_project"] or None, careful=True)
        except ValueError:  # nel frattempo l'utente ha avviato altro
            with self.lock:
                self.items.insert(0, request)

    def loop(self):
        checked = 0.0
        while True:
            time.sleep(1)
            try:
                if time.time() - checked > 30:
                    checked = time.time()
                    self.due()
                self.step()
            except Exception:
                log.exception("coda")


# --- memoria -------------------------------------------------------------------------------------
def pc_facts() -> str:
    disk = shutil.disk_usage(Path.home().anchor)
    return (f"Questo PC: Windows {platform.release()} (build {platform.version()}), processore {platform.machine()}, "
            f"disco di sistema da {disk.total // 10 ** 9} GB.")


def memory_action(data: dict):
    action = data.get("action")
    if action == "toggle":
        save_config({"memory_on": data.get("on") is True})
    elif action == "pc":  # solo su richiesta: nessuna raccolta automatica
        for old in db.memory():
            if old["text"].startswith("Questo PC:"):
                db.memory_action({"action": "delete", "id": old["id"]})
        db.memory_action({"action": "add", "text": pc_facts()})
    else:
        db.memory_action(data)


def export() -> dict:
    return {"memoria": [m["text"] for m in db.memory()],
            "procedure": [dict(w["data"], nome=w["title"]) for w in workflows()]}
