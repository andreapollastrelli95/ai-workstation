"""Flusso end-to-end dall'interfaccia (usa quota AI): progetto -> ricerca -> PDF -> documenti -> codice ->
matrice -> automazione con Ctrl+Alt+Q -> riavvio. Rimuove progetto, automazione e file di prova alla fine."""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collaudo import hotkey  # noqa: E402
from collaudo4 import Page, api  # noqa: E402
import collaudo4  # noqa: E402
from aiws import core  # noqa: E402
from aiws.core import db  # noqa: E402

DOCS = Path(core.default_folders()[1])
BOX = collaudo4.BOX  # la conferma automatica vale solo per questa cartella
q = json.dumps
made = []


def main():
    project_dir = BOX / "progetto"
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "sconto.py").write_text("def scontato(prezzo, percento):\n    return prezzo - percento\n")
    (project_dir / "test_sconto.py").write_text("import unittest\nfrom sconto import scontato\n\n\nclass T(unittest.TestCase):\n"
                                                "    def test(self):\n        self.assertEqual(scontato(200, 10), 180)\n")
    pid = aid = None
    try:
        with Page() as p:
            p.js("go('projects')")
            time.sleep(1.5)
            p.js("document.getElementById('pName').value='Prova integrata';document.getElementById('pDesc').value='Gita a Orvieto';createProject()")
            time.sleep(2.5)
            pid = int(p.js("document.getElementById('active').value"))
            api("/api/projects", {"action": "file", "id": pid, "path": str(project_dir)})
            print("1 progetto creato e attivo:", pid > 0)

            task = p.run("research", "In breve: cosa visitare a Orvieto? Bastano due fonti.")
            p.js("document.getElementById('format').value='pdf';saveDoc()")
            time.sleep(8)
            linked = [f["path"] for f in api(f"/api/project?id={pid}")["files"] if f["path"].endswith(".pdf")]
            made.extend(linked)
            pdf = Path(linked[0]) if linked else None
            print("2 PDF salvato e collegato al progetto:", bool(pdf and pdf.exists()), "|", p.text("msg")[:90])

            if pdf:
                copy = BOX / "ricerca.pdf"
                shutil.copy(pdf, copy)
                summary = p.run("documents", "Leggi il PDF e riassumilo in tre punti. Non creare file.", {"files": str(copy)})
                print("3 il PDF e' stato letto:", "Orvieto" in summary["result"])

            p.js("go('code')")
            time.sleep(2.5)
            p.js("document.querySelector('[data-f=folder]').value=''")
            p.js("go('home');go('code')")
            time.sleep(2.5)
            prefilled = p.js("document.querySelector('[data-f=folder]').value")
            print("4 cartella del progetto precompilata:", prefilled.endswith("progetto"))
            p.run("code", "I test falliscono: correggi sconto.py (lo sconto e' in percentuale) e verifica con i test.")
            check = subprocess.run([sys.executable, "-B", "-m", "unittest"], cwd=project_dir, capture_output=True)
            print("  verifica esterna test:", "superati" if check.returncode == 0 else "FALLITI")

            task = p.run("decisions", "Per la gita meglio auto o treno?", {"options": "auto; treno", "criteria": "costo 4; comodità 3"})
            p.js("keep('matrice-modificata.csv',matrixCsv())")
            time.sleep(2.5)
            names = [a["name"] for a in api("/api/artifacts?id=" + task["id"])]
            print("5 matrice salvata negli artefatti:", "matrice-modificata.csv" in names)

            aid = api("/api/automations", {"title": "Attesa di prova", "steps": ["Usa lo strumento wait per 100 secondi", "Riferisci"]})["id"]
            api("/api/start", {"module": "automations", "request": "", "fields": {"automation": aid}})
            end = time.time() + 60
            while time.time() < end:
                state = api("/api/state")
                if any(e["text"].startswith("Attendo") for e in state["task"]["events"]):
                    break
                time.sleep(0.5)
            time.sleep(1)
            started = time.time()
            hotkey()
            while api("/api/state")["running"] and time.time() - started < 10:
                time.sleep(0.1)
            print(f"6 automazione fermata con Ctrl+Alt+Q: {api('/api/state')['task']['status']} in {time.time() - started:.1f}s")

            p.js("go('learn');renderQuiz({domande:[{domanda:'a',scelte:['x','y'],corretta:0}]})")
            print("  errori JavaScript:", p.js("__err.join(';')") or "nessuno")

        before = (len(api(f"/api/project?id={pid}")["tasks"]), len(api("/api/artifacts_all")))
        api("/api/quit", {})
        time.sleep(3)
        subprocess.run(["explorer.exe", str(Path(core.default_folders()[0]) / "AI Workstation.lnk")])
        time.sleep(7)
        project = api(f"/api/project?id={pid}")
        after = (len(project["tasks"]), len(api("/api/artifacts_all")))
        print("7 dopo il riavvio: progetto", project["name"], "| attivo", api("/api/settings")["active_project"] == pid,
              "| attività e artefatti conservati", before == after, before, "| PDF ancora collegato",
              any(f["path"].endswith(".pdf") for f in project["files"]))
    finally:
        if pid:
            for table, column in (("notes", "project_id"), ("project_files", "project_id"), ("projects", "id")):
                db.execute(f"DELETE FROM {table} WHERE {column}=?", pid)
            core.save_config({"active_project": 0})
        if aid:
            db.delete_item(aid)
        for path in made:
            Path(path).unlink(missing_ok=True)
        shutil.rmtree(BOX, ignore_errors=True)
        folder = DOCS / "AI Workstation"
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()


main()
