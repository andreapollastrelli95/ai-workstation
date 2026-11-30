"""PWA vera in Edge headless + finto Supabase + motore vero con modello finto. Nessuna quota, nessun dato reale."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_unit as base  # noqa: E402  (dati in cartella temporanea)

from aiws import agent, browser, core, remote  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
DOCS = Path(__file__).resolve().parent.parent / "docs"
TABLES = {"aiws_devices": [], "aiws_commands": []}
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".webmanifest": "application/manifest+json"}


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")

    def rows(self):
        u = urlsplit(self.path)
        table = TABLES[u.path.rsplit("/", 1)[1]]
        rows = list(table)
        for key, values in parse_qs(u.query).items():
            if values[0].startswith("eq."):
                rows = [r for r in rows if str(r.get(key)) == values[0][3:]]
            elif values[0] == "is.false":
                rows = [r for r in rows if not r.get(key)]
        return table, rows

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith("/rest/v1/"):
            return self.send(self.rows()[1])
        if path == "/config.js":
            return self.send(f"const AIWS={{url:location.origin,key:'pubblica'}};".encode(), "text/javascript")
        name = path.strip("/") or "index.html"
        self.send((DOCS / name).read_bytes(), TYPES.get(Path(name).suffix, "text/plain"))

    def do_POST(self):
        body = self.body()
        if self.path.startswith("/auth/v1/"):
            return self.send({"access_token": "a", "refresh_token": "r", "expires_in": 3600, "user": {"email": "prova@example.com"}})
        table = TABLES[urlsplit(self.path).path.rsplit("/", 1)[1]]
        row = {"id": str(uuid.uuid4()), "done": False, "outcome": "", "state": "", "state_signature": "",
               "last_seen": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **body}
        table.append(row)
        self.send([row])

    def do_PATCH(self):
        body = self.body()
        for row in self.rows()[1]:
            row.update(body)
        self.send([])

    def do_DELETE(self):
        table, rows = self.rows()
        table[:] = [r for r in table if r not in rows]
        self.send([])


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    core.save_config({"supabase_url": url, "mode": "normale"})
    agent.Provider = base.Fake
    pc = agent.Agent()
    link = remote.Remote(pc)
    code = link.connect("prova@example.com", "password-di-prova")

    def serve():
        while True:
            try:
                link.step()
            except Exception as e:
                print("   errore remoto:", e)
            time.sleep(0.5)

    threading.Thread(target=serve, daemon=True).start()
    victim = base.BOX / "dal-telefono.txt"
    victim.write_text("x")
    base.Fake.script = [base.call("delete_file", path=str(victim)), {"role": "assistant", "content": "Eliminato. Altro?"},
                        {"role": "assistant", "content": "Risposta al seguito."}]
    profile = tempfile.mkdtemp(prefix="aiws-pwa-")
    proc = subprocess.Popen([browser.edge_path(), "--headless=new", f"--user-data-dir={profile}", "--remote-debugging-port=0",
                             "--no-first-run", "--disable-background-timer-throttling", "--window-size=420,860", url])
    try:
        port_file = Path(profile) / "DevToolsActivePort"
        while not port_file.exists():
            time.sleep(0.3)
        time.sleep(3)
        port = int(port_file.read_text().split()[0])
        ws = browser._Socket(next(t for t in browser._http(port, "/json/list") if str(server.server_port) in t["url"])["webSocketDebuggerUrl"])
        js = lambda c: browser._eval(ws, c)
        ws.call("Runtime.enable")
        ws.call("Emulation.setFocusEmulationEnabled", enabled=True)  # come un telefono con l'app in primo piano
        js("window.__err=[];addEventListener('error',e=>__err.push(e.message));addEventListener('unhandledrejection',e=>__err.push(String(e.reason)))")
        text = lambda i: js(f"document.getElementById('{i}').textContent")
        shown = lambda i: js(f"!document.getElementById('{i}').classList.contains('hide')")

        def until(check, seconds=20):
            end = time.time() + seconds
            while time.time() < end:
                if check():
                    return True
                time.sleep(0.4)
            return False

        def send(value):
            js(f"document.getElementById('text').value={json.dumps(value)};document.getElementById('send').click()")

        js("email.value='prova@example.com';password.value='password-di-prova';login.click()")
        print("1 accesso:", until(lambda: shown("chatPage")))
        js(f"setBtn.click();document.getElementById('code').value={json.dumps(code.lower())};save.click()")
        print("2 PC visto come acceso:", until(lambda: "acceso" in text("pcState")))
        send("agisci sul PC e elimina il file di prova")
        print("3 conferma sul telefono:", until(lambda: shown("confirm")), "|", text("ctitle")[:60], "| file ancora presente:", victim.exists())
        js("document.getElementById('yes').click()")
        print("4 approvato -> eseguito:", until(lambda: not victim.exists()), "| risposta:", until(lambda: "Altro?" in text("thread")))
        send("sì, continua sul pc")
        print("5 chat col PC:", until(lambda: "Risposta al seguito." in text("thread")), "| messaggi:", js("document.querySelectorAll('#thread .turn').length"))
        js("newBtn.click()")
        time.sleep(4)
        print("6 nuova richiesta svuota:", js("document.querySelectorAll('#thread .turn').length") == 0)
        send("sul mio iphone chiama 333 1234567")
        print("7 azione telefono:", until(lambda: "Chiama" in text("actions")), "|", text("actions"))
        send("sul telefono esegui il comando rapido Luci")
        print("8 comando rapido:", until(lambda: "Luci" in text("actions")))
        js("setBtn.click();document.getElementById('code').value='AAAA-AAAA-AAAA-AAAA-AAAA';save.click()")
        print("9 codice errato segnalato:", until(lambda: "errato" in text("pcState")))
        print("errori JavaScript/CSP:", js("__err.join(' ; ')") or "nessuno")
        js(f"document.getElementById('settings').classList.add('hide');document.getElementById('chatPage').classList.remove('hide')")
        if len(sys.argv) > 1:
            import base64
            Path(sys.argv[1]).write_bytes(base64.b64decode(ws.call("Page.captureScreenshot")["data"]))
    finally:
        core.kill_tree(proc)
        time.sleep(1)
        shutil.rmtree(profile, ignore_errors=True)
        sys.stdout.flush()


main()
sys.stdout.flush()
os._exit(0)
