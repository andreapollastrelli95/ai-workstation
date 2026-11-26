"""Chat dall'interfaccia vera. Senza argomenti usa un finto modello (nessuna quota); con 'reddit' usa il provider reale.
Elimina solo le attività che ha creato."""
import json
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collaudo4 import Page, api  # noqa: E402
from aiws import core  # noqa: E402

REPLIES = ["Vuoi che apra la pagina?", "Va bene, **aperta**.", "Fatto anche l'ultimo passo."]


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply({"data": [{"id": "qwen3.5-9b", "state": "loaded"}]})

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.reply({"choices": [{"message": {"role": "assistant", "content": REPLIES.pop(0)}, "finish_reason": "stop"}]})


def finished(previous_turns):
    end = time.time() + 150
    while time.time() < end:
        state = api("/api/state")
        if state["pending"]:
            print("  conferma richiesta (nego):", state["pending"]["title"])
            api("/api/confirm", {"id": state["pending"]["id"], "approved": False})
        task = state["task"]
        if task and not state["running"] and len(task["chat"]) >= previous_turns:
            time.sleep(2)
            return task
        time.sleep(0.5)
    api("/api/stop", {})
    return api("/api/state")["task"]


def main():
    real = "reddit" in sys.argv
    settings = api("/api/settings")
    task_id = None
    if not real:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        api("/api/settings", {"provider": "lmstudio", "lmstudio_url": f"http://127.0.0.1:{server.server_port}/v1"})
    try:
        with Page() as p:
            first = "apri reddit e fai login" if real else "apri una pagina"
            p.js(f"go('computer');document.getElementById('req').value={json.dumps(first)};document.getElementById('go').click()")
            time.sleep(1.5)
            task = finished(0)
            task_id = task["id"]
            print("1 risposta:", " ".join(task["result"].split())[:400])
            print("  riquadro per rispondere visibile:", p.visible("replyCard"))
            second = "Non voglio accedere adesso: leggi la pagina pubblica e dimmi due titoli." if real else "sì"
            p.js(f"document.getElementById('reply').value={json.dumps(second)};"
                 "document.getElementById('reply').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}))")
            time.sleep(1.5)
            task = finished(2)
            print("2 stessa attività:", task["id"] == task_id, "| turni:", [m["who"] for m in task["chat"]])
            print("  risposta:", " ".join(task["result"].split())[:400])
            if not real:
                p.js("quick('Fatto, continua.')")
                time.sleep(1.5)
                task = finished(4)
                print("3 conversazione a schermo:", p.js("[...document.querySelectorAll('#chat .turn')].map(d=>d.className.split(' ')[1]).join(',')"),
                      "| ultima:", p.text("result"))
            print("  errori JavaScript:", p.js("__err.join(';')") or "nessuno")
    finally:
        if not real:
            api("/api/settings", {"provider": settings["provider"], "lmstudio_url": settings["lmstudio_url"]})
        if task_id:
            (core.DATA / "tasks" / f"{task_id}.json").unlink(missing_ok=True)
            shutil.rmtree(core.DATA / "artifacts" / task_id, ignore_errors=True)


main()
