"""CU Avanzato nell'interfaccia vera (app aperta), con un finto modello locale: nessuna quota consumata."""
import json
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collaudo4 import BOX, Page, api  # noqa: E402

script, results = [], []


def call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{time.time_ns()}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}]}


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
        time.sleep(1.5)
        message = script.pop(0) if script else {"role": "assistant", "content": "## Risultato\nFinito."}
        self.reply({"choices": [{"message": message, "finish_reason": "stop"}]})


def check(label, ok):
    results.append(ok)
    print("OK " if ok else "NO ", label)


def wait(page, expression, seconds=25):
    for _ in range(int(seconds / 0.25)):
        if page.js(expression):
            return True
        time.sleep(0.25)
    return False


server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
BOX.mkdir(exist_ok=True)
victim = BOX / "da-eliminare.txt"
victim.write_text("x")
plan = ["Preparare la cartella", "Eliminare il file di prova"]
script += [call("update_plan", steps=plan, current=1), call("make_dir", path=str(BOX / "nuova")),
           call("wait", seconds=3), call("update_plan", steps=plan, done=[1], current=2),
           call("delete_file", path=str(victim)), call("update_plan", steps=plan, done=[1, 2])]
before = {t["id"] for t in api("/api/history?module=advanced")}
settings = api("/api/settings")
text = "document.getElementById('cu').textContent"
button = lambda words: f"[...document.querySelectorAll('#cu button')].find(b=>b.textContent.includes('{words}')).click()"
try:
    api("/api/settings", {"provider": "lmstudio", "lmstudio_url": f"http://127.0.0.1:{server.server_port}/v1"})
    with Page() as page:
        check("pulsante a stella in home", page.js("document.getElementById('cuStar').textContent.includes('CU AVANZATO')"))
        check("le altre funzioni restano", page.js("document.querySelectorAll('#tiles .tile').length") == 11)
        page.js("document.getElementById('cuStar').click()")
        check("si apre la dashboard", wait(page, "!!document.getElementById('cuGoal') && !document.getElementById('cu').classList.contains('hide')"))
        page.js(button("Organizza i miei file"))
        check("gli esempi compilano il campo", page.js("document.getElementById('cuGoal').value.includes('Download')"))
        page.js("document.getElementById('cuGoal').value='obiettivo di prova interfaccia';document.getElementById('cuStart').click()")
        check("compare il piano", wait(page, "document.querySelectorAll('#cuPlan .custep').length===2"))
        page.js(button("Pausa"))
        check("pausa", wait(page, f"{text}.includes('in pausa')"))
        time.sleep(2)
        check("in pausa non procede", api("/api/state")["task"]["status"] == "in pausa")
        page.js(button("Continua"))
        check("chiede il permesso nella dashboard", wait(page, "!document.getElementById('cuConfirm').classList.contains('hide')", 30))
        check("il passo in attesa è segnato [!]", wait(page, "document.getElementById('cuPlan').textContent.includes('[!]')", 5))
        check("resta nella dashboard", page.js("!document.getElementById('cu').classList.contains('hide')"))
        time.sleep(1)
        page.js("document.querySelector('#cuConfirm button.primary').click()")
        check("report a fine lavoro", wait(page, "document.getElementById('cuReport').textContent.includes('Report CU Avanzato')", 30))
        check("file eliminato dopo il permesso", not victim.exists())
        check("passi segnati fatti", page.js("document.querySelectorAll('#cuPlan .custep.fatto').length") == 2)
        page.js("const l=document.getElementById('cuLive');l.checked=true;l.onchange()")
        check("schermo dal vivo", wait(page, "document.getElementById('cuShot').naturalWidth>500", 10))
        check("cronologia dei task", page.js(f"{text}.includes('obiettivo di prova interfaccia')"))
        page.js("go('home');go('computer')")
        check("Computer Use classico ancora disponibile", wait(page, "!document.getElementById('work').classList.contains('hide')", 5))
        check("nessun errore JavaScript", not page.js("__err.join(';')"))
finally:
    api("/api/stop", {})
    time.sleep(1)
    api("/api/settings", {"provider": settings["provider"], "lmstudio_url": settings["lmstudio_url"]})
    from aiws import core
    for task in api("/api/history?module=advanced"):
        if task["id"] not in before:
            (core.DATA / "tasks" / f"{task['id']}.json").unlink()
    shutil.rmtree(BOX, ignore_errors=True)
print(f"{sum(results)}/{len(results)} controlli superati")
