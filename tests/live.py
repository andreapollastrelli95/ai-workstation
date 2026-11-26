"""Scenari reali contro l'app in esecuzione. Uso: python tests/live.py "richiesta" [--approve] [--stop-after N] [--hotkey N]
Le autorizzazioni richieste vengono NEGATE, salvo --approve."""
import ctypes
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DATA = Path(os.environ["LOCALAPPDATA"]) / "AI Workstation"
BASE = "http://127.0.0.1:47615"
HEAD = {"X-Token": (DATA / "token").read_text().strip(), "Content-Type": "application/json"}
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    try:
        with opener.open(urllib.request.Request(BASE + path, data, HEAD), timeout=400) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def option(name):
    return float(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else None


def press_hotkey():
    k = ctypes.windll.user32.keybd_event
    for vk in (0x11, 0x12, 0x51):
        k(vk, 0, 0, 0)
    for vk in (0x51, 0x12, 0x11):
        k(vk, 0, 2, 0)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    print(api("/api/start", {"request": sys.argv[1]}))
    start, seen, stopped = time.time(), 0, 0
    stop_after, hotkey = option("--stop-after"), option("--hotkey")
    while True:
        time.sleep(0.4)
        s = api("/api/state")
        for e in s["task"]["events"][seen:]:
            print(f"  {e['time']} [{e['kind']}] {e['text']} {e['detail'][:int(os.environ.get('LIVE_DETAIL', '0'))]}", flush=True)
        seen = len(s["task"]["events"])
        if s["pending"]:
            ok = "--approve" in sys.argv
            print("  -> autorizzazione:", s["pending"]["title"], "=>", ok)
            api("/api/confirm", {"id": s["pending"]["id"], "approved": ok})
        for limit, action, label in ((stop_after, lambda: api("/api/stop", {}), "STOP"), (hotkey, press_hotkey, "CTRL+ALT+Q")):
            if limit is not None and not stopped and time.time() - start > limit:
                stopped = time.time()
                print("  >>> invio", label)
                action()
        if not s["running"]:
            break
        if time.time() - start > 600:
            api("/api/stop", {})
    if stopped:
        print(f"fermato in {time.time() - stopped:.1f}s")
    t = s["task"]
    print(f"STATO={t['status']} azioni={t['actions']} modello={t['model']} durata={time.time() - start:.0f}s\n{t['result']}")


main()
