"""Senza quota AI: un finto modello locale chiede conferme; si misura il pulsante Autorizza dell'interfaccia vera."""
import json
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collaudo4 import BOX, Page, api  # noqa: E402

steps = []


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
        if steps:
            message = {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{len(steps)}", "type": "function",
                       "function": {"name": "delete_file", "arguments": json.dumps({"path": steps.pop()})}}]}
        else:
            message = {"role": "assistant", "content": "finito"}
        self.reply({"choices": [{"message": message, "finish_reason": "stop"}]})


server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
BOX.mkdir(exist_ok=True)
for i in range(3):
    (BOX / f"x{i}.txt").write_text("x")
    steps.append(str(BOX / f"x{i}.txt"))
settings = api("/api/settings")
try:
    api("/api/settings", {"provider": "lmstudio", "lmstudio_url": f"http://127.0.0.1:{server.server_port}/v1"})
    with Page() as page:
        page.js("go('documents');document.getElementById('req').value='elimina i tre file';document.getElementById('go').click()")
        done, clicked = [], {}
        end = time.time() + 60
        while time.time() < end and len(done) < 3:
            time.sleep(0.5)
            pending = api("/api/state")["pending"]
            if pending and page.visible("confirm") and pending["id"] not in clicked:
                time.sleep(1.5)
                page.js("document.querySelector('#confirm .row button.primary').click()")
                clicked[pending["id"]] = time.time()
                time.sleep(1.5)
                after = api("/api/state")["pending"]
                ok = not after or after["id"] != pending["id"]
                done.append(ok)
                print("conferma", len(done), "accettata al primo clic:", ok, "| messaggio:", page.text("msg")[:120])
                if not ok:
                    clicked.pop(pending["id"])
        time.sleep(2)
        print("stato:", api("/api/state")["task"]["status"], "| errori JS:", page.js("__err.join(';')") or "nessuno")
    print("file rimasti:", len(list(BOX.glob("x*.txt"))))
finally:
    api("/api/stop", {})
    time.sleep(1)
    api("/api/settings", {"provider": settings["provider"], "lmstudio_url": settings["lmstudio_url"]})
    shutil.rmtree(BOX, ignore_errors=True)
