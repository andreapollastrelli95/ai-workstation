"""Dal vivo (usa quota AI): modifica + compattazione + registro + rollback dal pulsante vero. L'app deve essere aperta."""
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
from aiws import browser, core  # noqa: E402

TOKEN = (core.DATA / "token").read_text().strip()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    return json.loads(opener.open(urllib.request.Request("http://127.0.0.1:47615" + path, data, {"X-Token": TOKEN}), timeout=30).read())


box = Path(core.default_folders()[0]) / "aiws-prova-fase2"
box.mkdir(exist_ok=True)
original = b"def doppio(x):\r\n    return x * 3\r\n"
(box / "calcolo.py").write_bytes(original)
turns = api("/api/settings")["compact_turns"]
api("/api/settings", {"compact_turns": 5})
profile = tempfile.mkdtemp()
proc = subprocess.Popen([browser.edge_path(), "--headless=new", f"--user-data-dir={profile}",
                         "--remote-debugging-port=0", "--no-first-run", f"http://127.0.0.1:47615/#{TOKEN}"])
try:
    port_file = Path(profile) / "DevToolsActivePort"
    while not port_file.exists():
        time.sleep(0.3)
    time.sleep(3)
    port = int(port_file.read_text().split()[0])
    page = browser._Socket(next(t for t in browser._http(port, "/json/list") if "47615" in t["url"])["webSocketDebuggerUrl"])
    js = lambda code: browser._eval(page, code)
    js("window.confirm=()=>true;go('computer')")
    request = (f"Nella cartella {box}, fai un passo alla volta, una sola chiamata a strumento per risposta: "
               "1) elenca la cartella; 2) leggi calcolo.py; 3) la funzione doppio è sbagliata, correggila con apply_diff; "
               "4) rileggi il file; 5) crea note.txt con scritto 'corretto'; 6) rileggi note.txt; 7) elenca di nuovo la cartella. "
               "Alla fine riporta il codice corretto in un blocco di codice con nome=calcolo_corretto.py")
    js(f"document.getElementById('req').value={json.dumps(request)};document.getElementById('go').click()")
    end = time.time() + 240
    while time.time() < end:
        time.sleep(1)
        if js("!document.getElementById('confirm').classList.contains('hide')"):
            print("conferma:", js("document.getElementById('ctitle').textContent"))
            js("document.querySelector('#confirm button.primary').click()")
        if js("document.getElementById('status').textContent") in ("completata", "errore", "interrotta"):
            break
    time.sleep(2)
    state = api("/api/state")
    task = state["task"]
    print("stato:", task["status"], "| modello:", task["model"])
    print("compattazione:", any("compattato" in e["text"] for e in task["events"]))
    print("file corretto:", b"x * 2" in (box / "calcolo.py").read_bytes(), "| note:", (box / "note.txt").exists())
    log = api("/api/audit?id=" + task["id"])
    print("audit:", len(log["steps"]), "righe, integro", log["intact"])
    js("document.getElementById('tech').open=true")
    time.sleep(2)
    print("registro in pagina:", js("document.getElementById('auditText').textContent.split('\\n')[0]"))
    print("artefatti in pagina:", js("[...document.querySelectorAll('#arts button')].map(b=>b.textContent).join(', ')"))
    js("document.querySelector('#arts button')?.click()")
    time.sleep(4)
    print("anteprima:", js("!!document.querySelector('#preview pre')"))
    print("pulsante rollback visibile:", js("!document.getElementById('undoCard').classList.contains('hide')"))
    js("document.getElementById('undo').click()")
    time.sleep(3)
    print("dopo rollback -> originale:", (box / "calcolo.py").read_bytes() == original, "| note presente:", (box / "note.txt").exists())
    if task["status"] != "completata":
        print(task["result"])
finally:
    api("/api/settings", {"compact_turns": turns})
    core.kill_tree(proc)
    time.sleep(1)
    shutil.rmtree(profile, ignore_errors=True)
    shutil.rmtree(box, ignore_errors=True)
