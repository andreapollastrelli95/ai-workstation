"""Prova dal vero: PWA ONLINE + servizio vero + motore del PC (con modello finto: nessuna quota AI).
Richiede un PC già collegato e AI Workstation CHIUSA (usa la sua sessione). Elimina i dati che crea."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
from aiws import agent, browser, core, remote  # noqa: E402

PWA = "https://andreapollastrelli95.github.io/ai-workstation/"


class FakeModel:
    script = []

    def __init__(self, cfg):
        self.name, self.label = "finto", "Modello di prova"

    def prepare(self):
        pass

    def chat(self, messages, schemas):
        return self.script.pop(0)


def call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{time.time_ns()}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def main():
    try:
        urllib.request.urlopen("http://127.0.0.1:47615/", timeout=2)
        sys.exit("Chiudi prima AI Workstation.")
    except OSError:
        pass
    agent.Provider = FakeModel
    pc = agent.Agent()
    link = remote.Remote(pc)
    assert link.enabled, "PC non collegato"
    cfg, code = core.load_config(), link.code()
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 5))
    token = link._token()
    before = {p.name for p in (core.DATA / "tasks").glob("*.json")}
    victim = Path(core.default_folders()[0]) / "aiws-prova-telefono.txt"
    victim.write_text("prova")
    stop_serving = threading.Event()

    def serve():
        while not stop_serving.is_set():
            try:
                link.step()
            except Exception as e:
                print("   errore:", str(e)[:150])
            time.sleep(1.5)

    threading.Thread(target=serve, daemon=True).start()
    profile = tempfile.mkdtemp(prefix="aiws-real-")
    proc = subprocess.Popen([browser.edge_path(), "--headless=new", f"--user-data-dir={profile}", "--remote-debugging-port=0",
                             "--no-first-run", "--disable-background-timer-throttling", "--disable-features=CalculateNativeWinOcclusion",
                             "--window-size=390,700", PWA])
    try:
        port_file = Path(profile) / "DevToolsActivePort"
        while not port_file.exists():
            time.sleep(0.3)
        time.sleep(5)
        port = int(port_file.read_text().split()[0])
        ws = browser._Socket(next(t for t in browser._http(port, "/json/list") if "ai-workstation" in t["url"])["webSocketDebuggerUrl"])
        ws.call("Emulation.setFocusEmulationEnabled", enabled=True)  # come un telefono con l'app in primo piano
        js = lambda c: browser._eval(ws, c)
        q = json.dumps
        session = {"access": token, "refresh": "", "expires": int(time.time() * 1000) + 3000000, "email": cfg["remote_email"]}
        js(f"localStorage.clear();localStorage.setItem('aiws.session',{q(q(session))});localStorage.setItem('aiws.device',{q(q(cfg['remote_device']))});"
           f"localStorage.setItem('aiws.code',{q(q(code))});location.reload()")
        time.sleep(6)
        js("window.__err=[];addEventListener('error',e=>__err.push(e.message));addEventListener('unhandledrejection',e=>__err.push(String(e.reason)))")
        text = lambda i: js(f"document.getElementById('{i}').textContent")
        shown = lambda i: js(f"!document.getElementById('{i}').classList.contains('hide')")

        def until(check, seconds=40):
            end = time.time() + seconds
            while time.time() < end:
                if check():
                    return True
                time.sleep(0.5)
            return False

        send = lambda v: js(f"document.getElementById('text').value={q(v)};document.getElementById('send').click()")
        print("1 PC visto dal telefono:", until(lambda: "acceso" in text("pcState")))
        FakeModel.script = [call("delete_file", path=str(victim)), {"role": "assistant", "content": "**Eliminato**. Altro?"}]
        t0 = time.time()
        send("sul PC elimina il file di prova")
        ok = until(lambda: shown("confirm"))
        print(f"2 autorizzazione arrivata sul telefono: {ok} dopo {time.time() - t0:.0f}s | file ancora presente: {victim.exists()}")
        time.sleep(1)
        print("  stato pagina in primo piano:", js("!document.hidden"))
        print("  visibile senza scorrere:", js("(()=>{const r=document.getElementById('yes').getBoundingClientRect();return r.top>0&&r.bottom<innerHeight-70})()"))
        js("document.getElementById('yes').click()")
        print("3 autorizzata dal telefono -> eseguita:", until(lambda: not victim.exists()), "| risposta:", until(lambda: "Eliminato" in text("thread")))
        FakeModel.script = [{"role": "assistant", "content": "Risposta al seguito."}]
        send("e adesso?")
        print("4 chat:", until(lambda: "Risposta al seguito." in text("thread")))
        js("document.getElementById('newBtn').click()")
        FakeModel.script = [call("wait", seconds=90)]
        send("sul PC aspetta")
        until(lambda: shown("stop"))
        time.sleep(2)
        t0 = time.time()
        js("document.getElementById('stop').click()")
        print(f"5 STOP dal telefono: {until(lambda: not pc.running)} in {time.time() - t0:.0f}s ({pc.task['status']})")
        core.STOP.reset()  # lo STOP appena provato fermerebbe anche il browser di prova
        time.sleep(3)
        js("document.getElementById('newBtn').click();const m=document.getElementById('module');m.value='research';m.onchange()")
        FakeModel.script = [{"role": "assistant", "content": "Sintesi di prova."}]
        send("sul PC una ricerca")
        got = until(lambda: "Sintesi di prova." in text("thread"))
        print("6 modulo scelto dal telefono:", got and pc.task["module"] == "research", "|", pc.task["module"])
        print("errori JavaScript:", js("__err.join(' ; ')") or "nessuno")
    finally:
        pc.stop("fine prova")
        stop_serving.set()
        time.sleep(3)
        core.kill_tree(proc)
        time.sleep(1)
        shutil.rmtree(profile, ignore_errors=True)
        victim.unlink(missing_ok=True)
        for p in (core.DATA / "tasks").glob("*.json"):
            if p.name not in before:
                p.unlink()
                shutil.rmtree(core.DATA / "artifacts" / p.stem, ignore_errors=True)
        link._call("DELETE", f"/rest/v1/aiws_commands?device_id=eq.{cfg['remote_device']}&created=gte.{started}", token=link._token())
        link._call("PATCH", f"/rest/v1/aiws_devices?id=eq.{cfg['remote_device']}", {"state": "", "state_signature": ""}, link._token())
        print("pulizia fatta")


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)
