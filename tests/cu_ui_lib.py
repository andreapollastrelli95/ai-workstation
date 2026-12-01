"""Finto modello locale e controlli comuni alle prove dell'interfaccia di CU Avanzato."""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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


def summary():
    print(f"{sum(results)}/{len(results)} controlli superati")
