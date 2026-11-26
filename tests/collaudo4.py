"""Collaudo dei moduli dall'interfaccia vera (Edge headless). App aperta; usa quota AI.
Uso: python tests/collaudo4.py [nomi...]. Autorizza solo azioni che riguardano la cartella di prova."""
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
BOX = Path(core.default_folders()[1]) / "aiws-collaudo4"
q = json.dumps


def api(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    return json.loads(opener.open(urllib.request.Request("http://127.0.0.1:47615" + path, data, {"X-Token": TOKEN}), timeout=60).read())


class Page:
    def __enter__(self):
        self.profile = tempfile.mkdtemp()
        self.proc = subprocess.Popen([browser.edge_path(), "--headless=new", f"--user-data-dir={self.profile}",
                                      "--remote-debugging-port=0", "--no-first-run", "--disable-background-timer-throttling", f"http://127.0.0.1:47615/#{TOKEN}"])
        port_file = Path(self.profile) / "DevToolsActivePort"
        while not port_file.exists():
            time.sleep(0.3)
        time.sleep(3)
        port = int(port_file.read_text().split()[0])
        self.ws = browser._Socket(next(t for t in browser._http(port, "/json/list") if "47615" in t["url"])["webSocketDebuggerUrl"])
        self.js("window.__err=[];addEventListener('error',e=>__err.push(e.message));"
                "addEventListener('unhandledrejection',e=>__err.push(String(e.reason)));window.confirm=()=>true;")
        return self

    def js(self, code):
        return browser._eval(self.ws, code)

    def __exit__(self, *exc):
        core.kill_tree(self.proc)
        time.sleep(1)
        shutil.rmtree(self.profile, ignore_errors=True)

    def text(self, element):
        return self.js(f"document.getElementById({q(element)}).textContent")

    def visible(self, element):
        return self.js(f"!document.getElementById({q(element)}).classList.contains('hide')")

    def run(self, module, request, fields=None, click="document.getElementById('go').click()", seconds=240):
        self.js(f"go({q(module)})")
        time.sleep(1.5)
        for key, value in (fields or {}).items():
            self.js(f"document.querySelector('[data-f={key}]').value={q(value)}")
        before = (api("/api/state")["task"] or {}).get("id")
        self.js(f"document.getElementById('req').value={q(request)};{click}")
        end, confirms = time.time() + seconds, []
        while time.time() < end:
            time.sleep(1)
            state = api("/api/state")
            pending, task = state["pending"], state["task"]
            if pending:
                ok = BOX.name in pending["detail"]
                confirms.append((pending["title"][:80], ok))
                time.sleep(1)
                self.js(f"document.querySelectorAll('#confirm .row button')[{0 if ok else 1}].click()")
                time.sleep(1)
                continue
            if task and task["id"] != before and not state["running"]:
                break
        else:
            api("/api/stop", {})
        time.sleep(2.5)
        task = api("/api/state")["task"]
        if not task or task["id"] == before:
            print("  NON AVVIATO:", self.text("msg"))
            return {"status": "non avviato", "result": ""}
        tools = [s["tool"] for s in api("/api/audit?id=" + task["id"])["steps"]]
        print(f"  stato={task['status']} modello={task['model']} strumenti={tools}")
        for title, ok in confirms:
            print(f"  conferma [{'sì' if ok else 'no'}] {title}")
        if task["status"] != "completata":
            print("  ", task["result"][:400])
        print("   risultato:", " ".join(task["result"].split())[:260])
        return task


def pagine(p):
    for module in ("computer", "prompt", "artifacts", "documents", "code", "research", "team", "decisions", "automations", "learn", "projects"):
        p.js(f"go({q(module)})")
        time.sleep(0.8)
    print("  riquadri attivi:", p.js("[...document.querySelectorAll('.tile')].filter(b=>!b.disabled).length"),
          "| 'In arrivo' presente:", p.js("document.body.textContent.includes('In arrivo</')||[...document.querySelectorAll('.tile')].some(t=>t.textContent.includes('In arrivo'))"))


def progetti(p):
    p.js("go('projects')")
    time.sleep(1.5)
    p.js("document.getElementById('pName').value='Collaudo';document.getElementById('pDesc').value='Progetto di prova: il codice colore è VERDE-42.';createProject()")
    time.sleep(2.5)
    p.js("document.getElementById('memText').value='Chiudi ogni risposta con la parola FINE';addMemory()")
    time.sleep(1.5)
    task = p.run("prompt", "Prepara un prompt per scrivere un volantino. Nel contesto riporta il codice colore del progetto.")
    print("  contesto del progetto usato:", "VERDE-42" in task["result"], "| memoria usata:", "FINE" in task["result"])
    print("  artefatti prompt:", p.js("[...document.querySelectorAll('#arts button')].map(b=>b.textContent).join(', ')"))
    p.js("document.getElementById('sendTo').value='research';sendResult()")
    time.sleep(1)
    print("  invio ad altro modulo:", p.js("mod"), len(p.js("document.getElementById('req').value")), "caratteri")


def artefatti(p):
    p.run("artifacts", "Crea una tabella CSV con tre spese mensili di casa: voce, euro. Nome file spese.csv.")
    p.js("[...document.querySelectorAll('#arts button')].find(b=>b.textContent.startsWith('spese.csv'))?.click()")
    time.sleep(2)
    print("  tabella in anteprima, righe:", p.js("document.querySelectorAll('#preview tr').length"))
    p.js("document.getElementById('editor').value+='\\nAltro,10';saveArt()")
    time.sleep(2.5)
    print("  dopo modifica:", p.text("editorName"), "| in galleria:", p.js("document.querySelectorAll('#gallery button').length"), "pulsanti")


def documenti(p):
    (BOX / "verbale.txt").write_text("Verbale condominio 3 novembre. Approvata la riparazione del tetto per 4800 euro, "
                                     "lavori da gennaio. Amministratore: sig.ra Neri.\n", encoding="utf-8")
    p.run("documents", "Leggi il file e crea nella stessa cartella riassunto.docx con un riassunto in tre punti.", {"files": str(BOX / "verbale.txt")})
    target = BOX / "riassunto.docx"
    if target.exists():
        import zipfile
        xml = zipfile.ZipFile(target).read("word/document.xml").decode()
        print("  DOCX creato; contiene 4800:", "4800" in xml.replace(".", ""))
    else:
        print("  DOCX NON creato")
    print("  rollback offerto:", p.visible("undoCard"))


def software(p):
    project = BOX / "progetto"
    project.mkdir(exist_ok=True)
    (project / "calcolo.py").write_text("def media(valori):\n    return sum(valori) / (len(valori) - 1)\n")
    (project / "test_calcolo.py").write_text("import unittest\nfrom calcolo import media\n\n\nclass T(unittest.TestCase):\n"
                                             "    def test_media(self):\n        self.assertEqual(media([2, 4, 6]), 4)\n")
    p.run("code", "I test falliscono: eseguili, trova l'errore, correggi calcolo.py e riesegui i test.", {"folder": str(project)})
    check = subprocess.run([sys.executable, "-B", "-m", "unittest"], cwd=project, capture_output=True, text=True)
    print("  VERIFICA ESTERNA test:", "superati" if check.returncode == 0 else "FALLITI")


def ricerca(p):
    task = p.run("research", "Quali sono le principali attrazioni da vedere a Civita di Bagnoregio e come si raggiunge il borgo?")
    print("  fonti aggiunte dal codice:", task["result"].split("**Pagine")[-1].strip()[:300])


def analisi(p):
    p.run("decisions", "Quale computer comprare per studiare?", {"options": "portatile; fisso", "criteria": "costo 3; portabilità 5; potenza 2"})
    print("  matrice visibile:", p.visible("matrixCard"), "|", p.js("document.querySelector('#matrix p')?.textContent"))
    p.js("const i=document.querySelectorAll('#matrix tr')[2].querySelector('input');i.value=0;i.dispatchEvent(new Event('input'))")
    print("  dopo aver azzerato un peso:", p.js("document.querySelector('#matrix p')?.textContent"))


def automazioni(p):
    p.js("go('automations')")
    time.sleep(1.5)
    p.js(f"document.getElementById('autoTitle').value='Indice cartella';document.getElementById('autoSteps').value="
         f"{q(f'Elenca i file della cartella {BOX}')}+'\\n'+{q(f'Scrivi il file {BOX}\\\\indice.txt con quei nomi')};saveAuto()")
    time.sleep(2)
    print("  passi in anteprima:", p.js("[...document.querySelectorAll('#autoList li')].map(l=>l.textContent.slice(0,40)).join(' | ')"))
    p.run("automations", "", click="document.querySelector('#autoList button.run').click()")
    print("  indice.txt creato:", (BOX / "indice.txt").exists())


def impara(p):
    p.run("learn", "Le basi della fotografia: tempo di scatto", {"level": "principiante", "mode": "Quiz di 5 domande"})
    print("  domande interattive:", p.js("document.querySelectorAll('#quiz .q').length"))
    p.js("document.querySelectorAll('#quiz .q').forEach(b=>b.querySelector('input').click());document.querySelector('#quiz button').click()")
    print("  correzione:", p.js("document.querySelector('#quiz b:last-of-type')?.textContent") or p.js("[...document.querySelectorAll('#quiz b')].at(-1).textContent"))


def team(p):
    task = p.run("team", "Organizza una cena per 6 persone con un budget di 60 euro.")
    print("  ruoli presenti:", [r for r in ("## Analista", "## Esecutore", "## Revisore") if r in task["result"]])


def main():
    BOX.mkdir(exist_ok=True)
    ALL = [pagine, progetti, artefatti, documenti, software, ricerca, analisi, automazioni, impara, team]
    try:
        with Page() as page:
            for test in ALL:
                if len(sys.argv) == 1 or test.__name__ in sys.argv:
                    print(f"\n=== {test.__name__}", flush=True)
                    try:
                        test(page)
                    except Exception as e:
                        print("  ERRORE DELLA PROVA:", repr(e)[:300])
                    errors = page.js("__err.splice(0).join(' ; ')")
                    if errors:
                        print("  ERRORI JAVASCRIPT:", errors[:300])
    finally:
        shutil.rmtree(BOX, ignore_errors=True)


if __name__ == "__main__":
    main()
