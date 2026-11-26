"""Stress ed errori sull'app installata, con un finto modello locale: nessuna quota consumata. App aperta."""
import json
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collaudo4 import BOX, api  # noqa: E402

MODE = {"name": "ok", "calls": 0}


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(200, {"data": [{"id": "qwen3.5-9b", "state": "loaded"}]})

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        MODE["calls"] += 1
        name = MODE["name"]
        choice = lambda message, why="stop": self.reply(200, {"choices": [{"message": message, "finish_reason": why}]})
        if name == "429":
            return self.reply(429, {"error": "quota"})
        if name == "500":
            return self.reply(500, {"error": "boom"})
        if name == "spazzatura":
            return self.reply(200, b"<html>non json</html>")
        if name == "muto":
            time.sleep(25)
            return
        if name == "troncata":
            return choice({"role": "assistant", "content": "prima metà della risposta"}, "length")
        if name == "enorme" and MODE["calls"] <= 18:
            return choice({"role": "assistant", "content": "", "tool_calls": [{"id": f"c{MODE['calls']}", "type": "function",
                           "function": {"name": "read_file", "arguments": json.dumps({"path": str(BOX / "enorme.txt"), "start_line": MODE["calls"]})}}]})
        choice({"role": "assistant", "content": "finito"})


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    BOX.mkdir(exist_ok=True)
    (BOX / "enorme.txt").write_text("riga molto lunga di dati " * 20 + "\n" * 1 + ("dato\n" * 200000))
    settings = api("/api/settings")
    created = []
    try:
        api("/api/settings", {"provider": "lmstudio", "lmstudio_url": f"http://127.0.0.1:{server.server_port}/v1"})
        for name in ("429", "500", "spazzatura", "muto", "troncata", "enorme", "ok"):
            MODE.update(name=name, calls=0)
            started, slowest = time.time(), 0.0
            created.append(api("/api/start", {"module": "documents", "request": f"prova {name}"})["id"])
            while True:
                t0 = time.time()
                state = api("/api/state")
                slowest = max(slowest, time.time() - t0)
                if not state["running"]:
                    break
                if name == "muto" and time.time() - started > 3:
                    t1 = time.time()
                    api("/api/stop", {})
                    while api("/api/state")["running"]:
                        time.sleep(0.1)
                    print(f"   STOP con server muto: {time.time() - t1:.1f}s")
                if time.time() - started > 120:
                    api("/api/stop", {})
                time.sleep(0.3)
            task = api("/api/state")["task"]
            clean = "Traceback" not in task["result"] and 'File "' not in task["result"]
            print(f"{name:11} stato={task['status']:11} chiamate={MODE['calls']:2} durata={time.time() - started:4.1f}s "
                  f"risposta app max={slowest:.2f}s leggibile={clean} | {' '.join(task['result'].split())[:110]}")
    finally:
        api("/api/stop", {})
        time.sleep(1)
        api("/api/settings", {"provider": settings["provider"], "lmstudio_url": settings["lmstudio_url"]})
        shutil.rmtree(BOX, ignore_errors=True)
        data = Path.home() / "AppData" / "Local" / "AI Workstation"
        for task_id in created:
            (data / "tasks" / f"{task_id}.json").unlink(missing_ok=True)
            shutil.rmtree(data / "artifacts" / task_id, ignore_errors=True)


main()
