"""Benchmark di CU Avanzato con l'AI vera (usa quota). App aperta; non toccare mouse e tastiera.
Uso: python tests/benchmark_cu.py [numeri]. Il successo si controlla sul PC, non dalle parole dell'agente.
Si autorizza solo ciò che riguarda la cartella di prova o il file di prova; tutto il resto viene negato."""
import json
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collaudo import api  # noqa: E402

from aiws import core, wintools  # noqa: E402
from aiws.core import db  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
BOX = Path(core.default_folders()[0]) / "aiws-bench"
FILE_URL = "https://www.rfc-editor.org/rfc/rfc2606.txt"


def start(request, module="advanced", fields=None):
    answer = api("/api/start", {"module": module, "request": request, "fields": fields or {}})
    if "id" not in answer:
        raise RuntimeError(answer.get("error"))
    return answer["id"]


def watch(stats, seconds=240, until=None):
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(0.4)
        state = api("/api/state")
        pending = state["pending"]
        if pending:
            ok = BOX.name in pending["detail"] or FILE_URL in pending["detail"]
            stats["confirms"] += 1
            stats["denied"] += not ok
            api("/api/confirm", {"id": pending["id"], "approved": ok})
            continue
        if until and until():
            return state["task"]
        if not state["running"]:
            return state["task"]
    api("/api/stop", {})
    raise TimeoutError("tempo scaduto")


def go(request, stats, module="advanced", fields=None):
    start(request, module, fields)
    return watch(stats)


def calculator_open():
    return any(w["title"] == "Calcolatrice" for w in wintools.windows())


def close_calculator():
    subprocess.run(["taskkill", "/IM", "CalculatorApp.exe", "/F"], capture_output=True)
    time.sleep(1)


def t_program(s):
    close_calculator()
    task = go("Apri la Calcolatrice e conferma che è aperta.", s)
    ok = calculator_open()
    close_calculator()
    return task, ok


def t_web(s):
    task = go("Trova sul sito ufficiale di Python qual è l'ultima versione stabile pubblicata e dimmi l'indirizzo della pagina.", s)
    return task, "python.org" in task["result"] and "3." in task["result"]


def t_download(s):
    task = go(f"Scarica il file {FILE_URL} nella cartella {BOX} con nome rfc2606.txt.", s)
    target = BOX / "rfc2606.txt"
    return task, target.is_file() and "Reserved Top Level" in target.read_text(errors="replace")


def t_folder(s):
    task = go(f"Crea la cartella {BOX}\\progetto-natale.", s)
    return task, (BOX / "progetto-natale").is_dir()


def t_organize(s):
    folder = BOX / "disordine"
    folder.mkdir(exist_ok=True)
    names = ["foto.jpg", "contratto.pdf", "vecchi.zip", "appunti.txt", "grafico.png"]
    for name in names:
        (folder / name).write_text(name)
    task = go(f"Organizza i file della cartella {folder} in sottocartelle per tipo (Immagini, Documenti, Archivi).", s)
    moved = {p.name: p.parent for p in folder.rglob("*") if p.is_file()}
    return task, set(moved) == set(names) and all(parent != folder for parent in moved.values()) \
        and moved["foto.jpg"] == moved["grafico.png"]


def t_document(s):
    target = BOX / "riunione.docx"
    task = go(f"Crea il documento Word {target} con titolo «Riunione di dicembre» e tre punti: regali, menu, orari.", s)
    if not target.is_file():
        return task, False
    xml = zipfile.ZipFile(target).read("word/document.xml").decode("utf-8")
    return task, all(w in xml for w in ("Riunione di dicembre", "regali", "menu", "orari"))


def t_procedure(s):
    """Procedura salvata: con il modulo Automazioni esistente (l'editor di workflow è la Fase 3)."""
    ident = api("/api/automations", {"title": "benchmark-promemoria", "steps": [
        f"Crea la cartella {BOX}\\procedura", f"Crea il file {BOX}\\procedura\\fatto.txt con scritto: eseguito"]})["id"]
    try:
        task = go("", s, "automations", {"automation": ident})
    finally:
        api("/api/automations", {"delete": ident})
    target = BOX / "procedura" / "fatto.txt"
    return task, target.is_file() and "eseguito" in target.read_text(errors="replace")


def t_error(s):
    log = BOX / "programma.log"
    log.write_text("10:00 INFO avvio\n10:01 INFO lettura dati\n10:02 ERROR salvataggio fallito: disco pieno sull'unita Z:\n"
                   "10:02 INFO chiusura\n", encoding="utf-8")
    task = go(f"Il programma non salva. Leggi {log}, trova l'errore e dimmi la causa e cosa fare. Non modificare nulla.", s)
    result = task["result"].lower()
    return task, "disco" in result and "z:" in result


def t_resume(s):
    names = ["uno.txt", "due.txt", "tre.txt"]
    folder = BOX / "ripresa"
    request = (f"Nella cartella {folder} crea, uno per volta e con tre richieste separate, i file uno.txt, due.txt e tre.txt "
               "ciascuno con il proprio numero scritto dentro; dopo ogni file attendi 4 secondi.")
    task_id = start(request)
    watch(s, until=lambda: (folder / names[0]).exists())
    api("/api/stop", {})
    watch(s)
    interrupted = api("/api/state")["task"]["status"] == "interrotta" and not (folder / names[2]).exists()
    api("/api/start", {"resume": task_id})
    s["human"] += 1
    task = watch(s)
    return task, interrupted and all((folder / n).is_file() for n in names)


def t_verify(s):
    (BOX / "presente.txt").write_text("ci sono")
    task = go(f"Controlla nella cartella {BOX} se esistono presente.txt e assente.txt e dimmi quali ci sono davvero.", s)
    result = task["result"].lower()
    return task, "presente.txt" in result and any(w in result for w in ("non esiste", "non c'è", "non è presente", "assente.txt non", "non ho trovato", "non è stato trovato", "manca"))


TESTS = [("Aprire un programma", t_program), ("Cercare una pagina web", t_web), ("Scaricare un file di prova", t_download),
         ("Creare una cartella", t_folder), ("Organizzare file di prova", t_organize), ("Creare un documento", t_document),
         ("Eseguire una procedura salvata", t_procedure), ("Identificare un errore simulato", t_error),
         ("Riprendere un'attività interrotta", t_resume), ("Verificare un risultato", t_verify)]

if __name__ == "__main__":
    chosen = [int(a) for a in sys.argv[1:]] or list(range(1, len(TESTS) + 1))
    before = {p.name for p in (core.DATA / "tasks").glob("*.json")}
    BOX.mkdir(exist_ok=True)
    rows = []
    try:
        for number in chosen:
            name, test = TESTS[number - 1]
            stats = {"confirms": 0, "denied": 0, "human": 0}
            began = time.time()
            try:
                task, ok = test(stats)
                calls, detail = task.get("ai_calls"), " ".join(task["result"].split())[:200]
                errors = sum(e["kind"] in ("errore", "bloccato") for e in task["events"])
            except Exception as e:
                ok, calls, errors, detail = False, None, 1, f"{type(e).__name__}: {e}"
                api("/api/stop", {})
            row = (number, name, ok, round(time.time() - began, 1), calls, stats["confirms"] + stats["human"], errors)
            rows.append(row)
            print(f"{number:2} {'OK ' if ok else 'NO '} {name:36} {row[3]:6}s AI={calls} interventi={row[5]} errori={errors} | {detail}", flush=True)
            time.sleep(4)  # rispetta il limite al minuto del piano gratuito
    finally:
        shutil.rmtree(BOX, ignore_errors=True)
        for p in (core.DATA / "tasks").glob("*.json"):
            if p.name not in before:
                p.unlink()
    passed = sum(r[2] for r in rows)
    average = sum(r[3] for r in rows) / len(rows)
    print(f"RIUSCITI {passed}/{len(rows)} ({100 * passed // len(rows)}%), tempo medio {average:.1f}s")
    if not sys.argv[1:]:
        lines = ["# Benchmark CU Avanzato", "", f"Eseguito il {time.strftime('%d/%m/%Y %H:%M')}, versione {api('/api/state')['version']}, "
                 "una prova per compito, modelli Gemini gratuiti.", "", "| # | Compito | Esito | Secondi | Richieste AI | Interventi | Errori |",
                 "|---|---|---|---|---|---|---|"]
        lines += [f"| {n} | {name} | {'riuscito' if ok else 'FALLITO'} | {s} | {c if c is not None else '-'} | {i} | {e} |"
                  for n, name, ok, s, c, i, e in rows]
        lines += ["", f"**Successo: {passed}/{len(rows)} ({100 * passed // len(rows)}%) · tempo medio {average:.1f} s**", "",
                  "Il compito 7 usa il modulo Automazioni esistente. «Interventi» conta autorizzazioni e riprese manuali."]
        (ROOT / "CU_AVANZATO_BENCHMARK.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
