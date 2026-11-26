"""Verifiche dal vivo con app aperta, senza consumare quota AI: STOP col mouse, moduli web, istanza unica."""
import ctypes
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
from aiws import browser, core, wintools  # noqa: E402

TOKEN = (core.DATA / "token").read_text().strip()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request("http://127.0.0.1:47615" + path, data, {"X-Token": TOKEN})
    return json.loads(opener.open(req, timeout=30).read())


def wait_for(condition, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        value = condition()
        if value:
            return value
        time.sleep(0.3)
    return None


def long_task():
    # il provider punta a una porta muta: l'attività resta in attesa senza usare quota
    api("/api/start", {"request": "Attendi 100 secondi (prova STOP)"})
    time.sleep(1.5)


def floating_stop():
    long_task()
    window = wait_for(lambda: next((w for w in wintools.windows() if w["title"] == "AI Workstation STOP"), None), 5)
    if not window:
        return "finestra STOP non visibile (attività già finita?)"
    rect = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(wintypes.HWND(window["id"]), ctypes.byref(rect))
    ctypes.windll.user32.SetCursorPos((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
    ctypes.windll.user32.mouse_event(2, 0, 0, 0, 0)
    ctypes.windll.user32.mouse_event(4, 0, 0, 0, 0)
    wait_for(lambda: not api("/api/state")["running"], 5)
    events = api("/api/state")["task"]["events"]
    return "OK" if any("pulsante flottante" in e["text"] for e in events) else "FALLITO"


def page_stop():
    profile = tempfile.mkdtemp()
    proc = subprocess.Popen([browser.edge_path(), "--headless=new", f"--user-data-dir={profile}",
                             "--remote-debugging-port=0", "--no-first-run", f"http://127.0.0.1:47615/#{TOKEN}"])
    try:
        port_file = Path(profile) / "DevToolsActivePort"
        wait_for(port_file.exists)
        time.sleep(3)
        port = int(port_file.read_text().split()[0])
        page = browser._Socket(next(t for t in browser._http(port, "/json/list") if "47615" in t["url"])["webSocketDebuggerUrl"])
        long_task()
        time.sleep(1.5)
        browser._eval(page, "document.getElementById('stopBtn').click()")
        wait_for(lambda: not api("/api/state")["running"], 5)
        return "OK" if api("/api/state")["task"]["status"] == "interrotta" else "FALLITO"
    finally:
        core.kill_tree(proc)
        time.sleep(1)
        shutil.rmtree(profile, ignore_errors=True)


def web_form():
    text = browser.open_url("https://it.wikipedia.org/w/index.php?title=Speciale:Ricerca")
    line = next((x for x in text.splitlines() if x.startswith("[") and "input:search" in x), None)
    if not line:
        return "campo di ricerca non trovato"
    result = browser.fill(int(line[1:line.index("]")]), "Bolsena", press_enter=True)
    return "OK" if "search=Bolsena" in result else "FALLITO: " + result[:200]


def single_instance():
    def count():
        return int(core.powershell("@(Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | "
                                   "? CommandLine -like '*Programs\\AI Workstation*').Count") or 0)
    before = count()
    installed = Path(core.os.environ["LOCALAPPDATA"]) / "Programs" / "AI Workstation" / "run.pyw"
    subprocess.Popen([str(Path(sys.executable).with_name("pythonw.exe")), str(installed)])
    time.sleep(6)
    after = count()
    return f"OK ({after} processo)" if after == before else f"FALLITO: {before} -> {after} processi"


settings = api("/api/settings")
silent = __import__("socket").socket()
silent.bind(("127.0.0.1", 0))
silent.listen(20)
try:
    api("/api/settings", {"provider": "lmstudio", "lmstudio_url": f"http://127.0.0.1:{silent.getsockname()[1]}/v1"})
    print("STOP flottante col mouse:", floating_stop())
    time.sleep(1)
    print("STOP nella pagina:", page_stop())
finally:
    wait_for(lambda: not api("/api/state")["running"], 40)
    api("/api/settings", {"provider": settings["provider"], "lmstudio_url": settings["lmstudio_url"]})
core.STOP.reset()
for name, fn in (("Modulo web (compila e invia ricerca)", web_form), ("Istanza unica", single_instance)):
    try:
        print(f"{name}:", fn())
    except Exception as e:
        print(f"{name}: ERRORE {e!r}")
