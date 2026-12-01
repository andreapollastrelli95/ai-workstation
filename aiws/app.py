"""Server locale, scorciatoia globale Ctrl+Alt+Q, pulsante STOP flottante e finestra dell'app."""
import ctypes
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import tkinter
import urllib.request
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import __version__, agent, cu, doctor, documents, macros, modules, planner, providers, remote, software, wintools
from .browser import edge_path
from .core import DATA, STOP, artifacts, audit, db, encrypt, load_config, log, prewarm, rollback, save_config
from . import safety
from .security import sandbox

PORT = int(os.environ.get("AIWS_PORT", "47615"))
WEB = Path(__file__).resolve().parent.parent / "web"
UI_EVENTS = []
AGENT = agent.Agent(UI_EVENTS.append)
HOTKEY = {"ok": False}
REMOTE = remote.Remote(AGENT)
QUEUE = planner.Queue(AGENT)


def token() -> str:
    path = DATA / "token"
    if not path.exists():
        path.write_text(secrets.token_urlsafe(24))
    return path.read_text().strip()


TOKEN = token()


def public_settings() -> dict:
    cfg = load_config()
    cfg["has_gemini_key"] = bool(cfg.pop("gemini_key_enc"))
    cfg["macro_count"] = macros.count()
    for key in ("remote_refresh_enc", "remote_secret_enc", "supabase_key"):
        cfg.pop(key, None)
    return cfg


def change_settings(data: dict) -> dict:
    changes = {}
    if data.get("provider") in ("lmstudio", "gemini"):
        changes["provider"] = data["provider"]
    if data.get("mode") in ("prudente", "normale", "autonomo"):
        changes["mode"] = data["mode"]
    for key in ("lmstudio_model", "gemini_model"):
        if str(data.get(key, "")).strip():
            changes[key] = str(data[key]).strip()
    url = str(data.get("lmstudio_url", "")).strip()
    if url:
        if urlsplit(url).hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("LM Studio deve essere su questo PC (127.0.0.1).")
        changes["lmstudio_url"] = url
    if "active_project" in data:
        changes["active_project"] = db.project(data["active_project"])["id"] if data["active_project"] else 0
    if data.get("clear_macros"):
        macros.clear()
    for key in ("vision", "fallback_local", "macros"):
        if key in data:
            changes[key] = data[key] is True
    for key, low, high in (("max_actions", 3, 100), ("max_seconds", 60, 3600), ("compact_turns", 5, 100)):
        if key in data:
            changes[key] = max(low, min(high, int(data[key])))
    if isinstance(data.get("folders"), list):
        folders = [str(Path(f.strip())) for f in data["folders"] if f.strip()]
        for f in folders:
            p = Path(f).resolve()
            blocked = any(p == r or r in p.parents or p in r.parents for r in sandbox._system_roots())
            if not p.is_dir() or p == Path(p.anchor) or p == Path.home().resolve() or blocked:
                raise ValueError(f"Cartella non autorizzabile: {f} (scegli sottocartelle specifiche).")
        changes["folders"] = folders
    if data.get("gemini_key"):
        changes["gemini_key_enc"] = encrypt(str(data["gemini_key"]).strip())
    if data.get("remove_gemini_key"):
        changes["gemini_key_enc"] = ""
    save_config(changes)
    return public_settings()


def friendly(e: Exception) -> str:
    """Messaggi chiari per l'utente; i dettagli tecnici imprevisti finiscono solo nel registro."""
    if isinstance(e, (ValueError, RuntimeError, OSError, safety.Blocked, providers.ProviderError)) \
            and not isinstance(e, json.JSONDecodeError):
        return str(e)
    log.error("richiesta non riuscita", exc_info=e)
    return "Richiesta non riuscita. Il dettaglio è nel registro dell'app."


def save_result(data: dict) -> dict:
    """Esporta il risultato di un'attività in un documento e/o lo collega a un progetto."""
    task = agent.load_task(str(data.get("id", "")))
    project = db.project(data["project"])["id"] if data.get("project") else None
    out = {"path": ""}
    if data.get("format"):
        STOP.reset()
        rollback.begin(task["id"])
        content = str(data.get("content") or task["result"])
        path = documents.export_result(task["request"].split("\n")[0], content, data["format"])
        audit.record(task["id"], "", "esporta", {"path": str(path)}, "richiesto dall'utente", "ok")
        out["path"] = str(path)
    if project:
        task["project"] = project
        (DATA / "tasks" / f"{task['id']}.json").write_text(json.dumps(task, ensure_ascii=False), encoding="utf-8")
        if AGENT.task and AGENT.task["id"] == task["id"]:
            AGENT.task["project"] = project
        if out["path"]:
            db.project_action({"action": "file", "id": project, "path": out["path"]})
    return out


def remote_status() -> dict:
    return {"linked": REMOTE.enabled, "status": REMOTE.status, "email": load_config()["remote_email"]}


def cu_get(q: dict):
    what = q.get("what")
    if what == "workflows":
        return planner.workflows()
    if what == "memory":
        return {"on": load_config()["memory_on"], "items": db.memory()}
    if what == "export":
        return planner.export()
    if what == "doctor":
        return doctor.run()
    if what == "software":
        return software.search(q.get("q", ""))
    if what == "details":
        return {"text": software.details(q.get("id", ""))}
    raise ValueError("Richiesta sconosciuta.")


def cu_post(data: dict) -> dict:
    action = data.get("action")
    project = load_config()["active_project"] or None
    if action == "queue":
        QUEUE.add(data.get("request"))
    elif action == "unqueue":
        QUEUE.remove(int(data.get("index", -1)))
    elif action == "save_workflow":
        return {"id": planner.save_workflow(data)}
    elif action == "duplicate":
        return {"id": planner.duplicate(data.get("id"))}
    elif action == "delete_workflow":
        planner.delete(data.get("id"))
    elif action == "run_workflow":
        return {"id": AGENT.start(planner.request_of(data.get("id")), module="advanced", project=project)}
    elif action == "queue_workflow":
        QUEUE.add(planner.request_of(data.get("id")))
    elif action == "memory":
        planner.memory_action(dict(data.get("change") or {}))
    elif action == "install":  # parte l'agente: l'installazione vera chiede conferma
        return {"id": AGENT.start(software.install_request(data.get("package")), module="advanced", project=project,
                                  careful=True)}
    elif action == "project":
        return {"id": new_project(data, project)}
    else:
        raise ValueError("Azione sconosciuta.")
    return {"ok": True}


def new_project(data: dict, project) -> str:
    """Project Builder: crea una cartella nuova in Documenti e avvia lì il modulo Crea Software."""
    name = str(data.get("name", "")).strip()
    goal = str(data.get("goal", "")).strip()
    if not re.fullmatch(r"[\w][\w .-]{0,40}", name) or name.endswith((".", " ")):
        raise ValueError("Nome della cartella: lettere, numeri, spazi, trattini (massimo 40).")
    if not goal:
        raise ValueError("Descrivi che cosa deve fare il progetto.")
    if AGENT.running:
        raise ValueError("C'è già un'attività in corso.")
    folder = sandbox.resolve_path(f"Documenti/{name}")
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise ValueError(f"«{name}» esiste già in Documenti e non è vuota: scegli un altro nome.")
    folder.mkdir(exist_ok=True)
    audit.record("manuale", "", "make_dir", {"path": str(folder)}, "richiesto dall'utente", "ok")
    request = modules.compose("code", goal, {"folder": str(folder)})
    return AGENT.start(request, module="code", project=project, root=str(folder))


def test_provider() -> str:
    STOP.reset() if not AGENT.running else None
    p = providers.Provider()
    p.prepare()
    tool = [{"type": "function", "function": {"name": "conferma", "description": "Conferma il collegamento",
             "parameters": {"type": "object", "properties": {}}}}]
    reply = p.chat([{"role": "user", "content": "Chiama lo strumento conferma."}], tool)
    used = "con uso degli strumenti" if reply.get("tool_calls") else "ma NON ha usato lo strumento: modello poco adatto"
    return f"Collegamento riuscito: {p.label}, {used}."


class Handler(BaseHTTPRequestHandler):
    server_version = "AIWorkstation"

    def log_message(self, *args):
        pass

    def _send(self, code: int, body, content_type="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def _allowed(self) -> bool:
        return self.headers.get("Host") == f"127.0.0.1:{PORT}" and \
            secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN)

    def do_GET(self):
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            return self._send(200, (WEB / "index.html").read_bytes(), "text/html")
        if u.path in ("/cu.js", "/cu_tools.js"):
            return self._send(200, (WEB / u.path[1:]).read_bytes(), "text/javascript")
        icon = WEB.parent / "aiws.ico"
        if u.path == "/icon.ico" and icon.exists():
            return self._send(200, icon.read_bytes(), "image/x-icon")
        if not self._allowed():
            return self._send(403, {"error": "non autorizzato"})
        try:
            if u.path == "/api/state":
                t = AGENT.task
                task = {k: t[k] for k in ("id", "request", "status", "plan", "events", "result", "model", "actions")} if t else None
                if task:
                    task["module"] = t.get("module", "computer")
                    task["project"] = t.get("project")
                    task["chat"] = t.get("chat", [])
                    task["seconds"], task["ai_calls"] = t.get("seconds"), t.get("ai_calls")
                    if task["module"] == "advanced":
                        task.update(steps=t.get("steps", []), progress=cu.progress(t), report=t.get("report", ""),
                                    elapsed=cu.elapsed(t, AGENT.running), interventions=t.get("interventions", 0),
                                    paused=AGENT.paused)
                return self._send(200, {"running": AGENT.running, "task": task, "pending": AGENT.pending,
                                        "undo": rollback.pending(t["id"]) if t else 0, "queue": QUEUE.titles(),
                                        "hotkey": HOTKEY["ok"], "version": __version__})
            if u.path == "/api/cu":
                return self._send(200, cu_get(q))
            if u.path == "/api/screen":
                return self._send(200, cu.screen_png(), "image/png")
            if u.path == "/api/history":
                return self._send(200, agent.history(30, q.get("module", ""), q.get("project") or None))
            if u.path == "/api/projects":
                return self._send(200, {"active": db.projects(), "archived": db.projects(True)})
            if u.path == "/api/project":
                p = db.project(q.get("id"))
                p["tasks"] = agent.history(20, project=p["id"])
                p["artifacts"] = [{"id": t["id"], **a} for t in p["tasks"] for a in artifacts.listing(t["id"])]
                return self._send(200, p)
            if u.path == "/api/memory":
                return self._send(200, db.memory())
            if u.path == "/api/automations":
                return self._send(200, db.items("automation"))
            if u.path == "/api/artifacts_all":
                return self._send(200, artifacts.everything())
            if u.path == "/api/task":
                t = agent.load_task(q.get("id", ""))
                t.pop("messages", None)
                t["undo"] = rollback.pending(t["id"])
                return self._send(200, t)
            if u.path == "/api/audit":
                return self._send(200, {"steps": audit.steps(q.get("id", "")), "intact": audit.verify()})
            if u.path == "/api/artifacts":
                return self._send(200, artifacts.listing(q.get("id", "")))
            if u.path == "/api/artifact":
                return self._send(200, {"content": artifacts.read(q.get("id", ""), q.get("name", ""), int(q.get("v", 1)))})
            if u.path == "/api/settings":
                return self._send(200, public_settings())
            if u.path == "/api/remote":
                return self._send(200, remote_status())
            self._send(404, {"error": "non trovato"})
        except Exception as e:
            self._send(400, {"error": friendly(e)})

    def do_POST(self):
        if not self._allowed():
            return self._send(403, {"error": "non autorizzato"})
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            path = self.path
            if path == "/api/start":
                if data.get("resume"):
                    return self._send(200, {"id": AGENT.start(resume_id=data["resume"])})
                module = data.get("module", "computer")
                request = data.get("request", "")
                fields = dict(data.get("fields") or {})
                project = load_config()["active_project"] or None
                root = ""
                if module == "code":
                    folder = fields.get("folder") or modules.project_folder(project)
                    if not folder:
                        raise ValueError("Indica la cartella del progetto, oppure collega una cartella al progetto attivo.")
                    fields["folder"] = str(sandbox.resolve_path(folder))
                    root = fields["folder"]
                if module not in ("computer", "advanced"):
                    request = modules.compose(module, request, fields)
                return self._send(200, {"id": AGENT.start(request, module=module, project=project,
                                                          economy=data.get("economy") is True, root=root)})
            if path == "/api/remote":
                action = data.get("action")
                if action == "connect":
                    return self._send(200, dict(code=REMOTE.connect(str(data.get("email", "")), str(data.get("password", ""))), **remote_status()))
                if action == "code" and REMOTE.enabled:
                    return self._send(200, dict(code=REMOTE.code(), **remote_status()))
                if action == "disconnect":
                    REMOTE.disconnect()
                    return self._send(200, remote_status())
                raise ValueError("Azione non valida.")
            if path == "/api/save_result":
                if AGENT.running:
                    raise ValueError("Attendi la fine dell'attività in corso.")
                return self._send(200, save_result(data))
            if path == "/api/projects":
                pid = db.project_action(data)
                if data.get("action") == "archive" and load_config()["active_project"] == pid:
                    save_config({"active_project": 0})
                return self._send(200, {"id": pid})
            if path == "/api/memory":
                db.memory_action(data)
                return self._send(200, db.memory())
            if path == "/api/automations":
                if data.get("delete"):
                    db.delete_item(data["delete"])
                    return self._send(200, {"ok": True})
                return self._send(200, {"id": db.save_automation(data)})
            if path == "/api/artifact_save":
                task_id = data.get("id") or time.strftime("%Y%m%d-%H%M%S-manuale")
                version = artifacts.save(task_id, data.get("name", ""), str(data.get("content", "")))
                return self._send(200, {"id": task_id, "version": version})
            if path == "/api/reply":
                return self._send(200, {"id": AGENT.say(str(data.get("id", "")), data.get("text", ""))})
            if path == "/api/cu":
                return self._send(200, cu_post(data))
            if path == "/api/pause":
                AGENT.pause(str(data.get("id", "")), data.get("paused") is True)
                return self._send(200, {"ok": True})
            if path == "/api/plan":
                AGENT.edit_plan(str(data.get("id", "")), list(data.get("steps") or []))
                return self._send(200, {"ok": True})
            if path == "/api/stop":
                AGENT.stop("pulsante")
                return self._send(200, {"ok": True})
            if path == "/api/confirm":
                AGENT.answer(data.get("id", ""), data.get("approved") is True)
                return self._send(200, {"ok": True})
            if path == "/api/rollback":
                if AGENT.running:
                    raise ValueError("Ferma l'attività prima di annullare le modifiche.")
                task_id = str(data.get("id", ""))
                report = rollback.rollback(task_id)
                audit.record(task_id, "", "rollback", {}, "richiesto dall'utente", "\n".join(report))
                return self._send(200, {"report": report})
            if path == "/api/settings":
                if AGENT.running:
                    raise ValueError("Ferma l'attività prima di cambiare le impostazioni.")
                return self._send(200, change_settings(data))
            if path == "/api/test_provider":
                if AGENT.running:
                    raise ValueError("Attendi la fine dell'attività.")
                return self._send(200, {"message": test_provider()})
            if path == "/api/quit":
                AGENT.stop("chiusura")
                self._send(200, {"ok": True})
                threading.Timer(0.5, lambda: os._exit(0)).start()
                return
            self._send(404, {"error": "non trovato"})
        except Exception as e:
            self._send(400, {"error": friendly(e)})


def hotkey_loop():
    user32 = ctypes.windll.user32
    HOTKEY["ok"] = bool(user32.RegisterHotKey(None, 1, 0x0002 | 0x0001 | 0x4000, ord("Q")))
    if not HOTKEY["ok"]:
        log.error("Ctrl+Alt+Q già usata da un altro programma")
        return
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == 0x0312:
            AGENT.stop("Ctrl+Alt+Q")
            ctypes.windll.user32.MessageBeep(0x30)


def ui_window():
    return next((w for w in wintools.windows() if w["title"] == "AI Workstation" and w["process"].lower() == "msedge"), None)


def show_ui():
    w = ui_window()
    if w:
        wintools.bring_to_front(w["id"])
    else:
        subprocess.Popen([edge_path(), f"--app=http://127.0.0.1:{PORT}/#{TOKEN}", f"--user-data-dir={DATA / 'edge-ui'}",
                          "--no-first-run", "--no-default-browser-check", "--disable-sync", "--window-size=1100,820",
                          "--disable-component-update", "--disable-extensions", "--disk-cache-size=1048576",
                          "--disable-features=msImplicitSignin,msEdgeImplicitSignin"], env=sandbox.clean_env())


class Server(ThreadingHTTPServer):
    # Su Windows il riuso dell'indirizzo permetterebbe a due istanze di ascoltare sulla stessa porta
    allow_reuse_address = False
    daemon_threads = True


def main():
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            opener.open(urllib.request.Request(f"http://127.0.0.1:{PORT}/api/state", headers={"X-Token": TOKEN}), timeout=5)
            show_ui()
        except Exception:
            ctypes.windll.user32.MessageBoxW(None, f"La porta {PORT} è occupata da un altro programma.", "AI Workstation", 0x10)
        return
    log.info("avvio AI Workstation %s", __version__)
    agent.recover()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=hotkey_loop, daemon=True).start()
    prewarm()
    wintools.prewarm_apps()
    threading.Thread(target=REMOTE.loop, daemon=True).start()
    threading.Thread(target=QUEUE.loop, daemon=True).start()
    headless = "--no-window" in sys.argv

    root = tkinter.Tk()
    root.withdraw()
    stop_window = tkinter.Toplevel(root)
    stop_window.title("AI Workstation STOP")
    stop_window.overrideredirect(True)
    stop_window.attributes("-topmost", True)
    stop_window.geometry(f"220x56+{root.winfo_screenwidth() - 240}+16")
    tkinter.Button(stop_window, text="■  STOP  (Ctrl+Alt+Q)", bg="#c62828", fg="white", activebackground="#8e0000",
                   font=("Segoe UI", 11, "bold"), bd=0, command=lambda: AGENT.stop("pulsante flottante")
                   ).pack(fill="both", expand=True)
    stop_window.withdraw()
    state = {"shown": False, "missing": time.time() + 30}

    def tick():
        running = AGENT.running
        if running != state["shown"]:
            stop_window.deiconify() if running else stop_window.withdraw()
            state["shown"] = running
        while UI_EVENTS:
            kind = UI_EVENTS.pop(0)
            from_phone = AGENT.task and AGENT.task.get("remote")  # le conferme arrivano sul telefono
            if kind in ("attende autorizzazione", "completata", "errore") and not headless and not from_phone:
                show_ui()
        if not headless:
            window = ui_window()
            if running or window or REMOTE.enabled or QUEUE.items:
                state["missing"] = time.time() + 8
            elif time.time() > state["missing"]:
                log.info("finestra chiusa: esco")
                os._exit(0)
        root.after(300, tick)

    if not headless:
        show_ui()
    root.after(300, tick)
    root.mainloop()
