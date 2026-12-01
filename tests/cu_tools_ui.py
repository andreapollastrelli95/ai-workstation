"""Strumenti di CU Avanzato nell'interfaccia vera (app aperta), con finto modello. Non installa nulla."""
import shutil
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import cu_ui_lib as lib
from collaudo4 import BOX, Page, api

from aiws import core

check, wait, call, script = lib.check, lib.wait, lib.call, lib.script
server = ThreadingHTTPServer(("127.0.0.1", 0), lib.Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
BOX.mkdir(exist_ok=True)
settings = api("/api/settings")
tasks = {p.name for p in (core.DATA / "tasks").glob("*.json")}
memory_before = {m["id"] for m in api("/api/memory")}
flows_before = {w["id"] for w in api("/api/cu?what=workflows")}
documents = Path(core.default_folders()[1])
project = documents / "aiws prova progetto"
project_existed = project.exists()
panel = "document.getElementById('cuPanel')"
press = lambda words, where="#cu": f"[...document.querySelectorAll('{where} button')].find(b=>b.textContent.includes('{words}')).click()"
goal = lambda text: f"document.getElementById('cuGoal').value='{text}'"
done = {"role": "assistant", "content": "## Risultato\nFinito."}
try:
    api("/api/settings", {"provider": "lmstudio", "lmstudio_url": f"http://127.0.0.1:{server.server_port}/v1"})
    with Page() as page:
        page.js("window.confirm=()=>true;go('advanced')")
        check("dashboard", wait(page, "!!document.getElementById('cuGoal')"))

        # coda e proposta di salvataggio
        script += [call("update_plan", steps=["Creare le cartelle"], current=1), call("make_dir", path=str(BOX / "a")),
                   call("wait", seconds=4), call("make_dir", path=str(BOX / "b")),
                   call("update_plan", steps=["Creare le cartelle"], done=[1]), done]
        page.js(goal("obiettivo uno di prova") + ";document.getElementById('cuStart').click()")
        wait(page, "!document.querySelector('#cuPlan .custep')===false")
        page.js(goal("obiettivo due di prova") + ";" + press("Metti in coda"))
        check("obiettivo in coda visibile", wait(page, "document.getElementById('cuQueue').textContent.includes('obiettivo due')", 8))
        check("il secondo parte da solo", wait(page, "document.getElementById('cuGoal').value.includes('obiettivo due') && !document.getElementById('cuQueue').textContent", 40))
        page.js("go('advanced')")
        script += [call("make_dir", path=str(BOX / "c")), call("make_dir", path=str(BOX / "d")), done]
        wait(page, "document.getElementById('cuStart').disabled===false", 20)
        page.js(goal("obiettivo tre di prova") + ";document.getElementById('cuStart').click()")
        check("chiede di salvare la procedura", wait(page, "!document.getElementById('cuOffer').classList.contains('hide') && document.getElementById('cuOffer').textContent.includes('salvare')", 30))
        page.js("document.querySelector('#cuOffer input').value='procedura di prova';document.querySelector('#cuOffer button.primary').click()")
        time.sleep(1)

        # procedure
        page.js(press("Procedure"))
        check("procedura salvata in elenco", wait(page, f"{panel}.textContent.includes('procedura di prova')", 8))
        page.js(press("Duplica", "#cuPanel .cuflow"))
        check("duplica", wait(page, "document.querySelectorAll('#cuPanel .cuflow').length>=2 && document.getElementById('cuPanel').textContent.includes('(copia)')", 8))
        page.js(press("Modifica", "#cuPanel .cuflow"))
        check("modifica", wait(page, f"!!{panel}.querySelector('textarea')", 5))
        page.js(press("Indietro", "#cuPanel"))
        wait(page, "!!document.querySelector('#cuPanel .cuflow')", 5)
        for _ in range(2):
            page.js("[...document.querySelectorAll('#cuPanel .cuflow')].find(c=>c.textContent.includes('procedura di prova'))"
                    "?.querySelectorAll('button')[4].click()")
            time.sleep(1.5)
        check("elimina", not page.js(f"{panel}.textContent.includes('procedura di prova')"))

        # memoria
        page.js(press("Memoria"))
        wait(page, f"{panel}.textContent.includes('Usa la memoria')", 8)
        page.js(f"const i=[...{panel}.querySelectorAll('input[type=text]')].at(-1);i.value='voce di prova interfaccia';" + press("Ricorda", "#cuPanel"))
        check("memoria: aggiunta e visibile", wait(page, f"[...{panel}.querySelectorAll('.cumemory input')].some(i=>i.value==='voce di prova interfaccia')", 8))
        page.js(f"[...{panel}.querySelectorAll('.cumemory')].find(r=>r.querySelector('input').value==='voce di prova interfaccia').querySelectorAll('button')[1].click()")
        check("memoria: dimenticata", wait(page, f"![...{panel}.querySelectorAll('.cumemory input')].some(i=>i.value==='voce di prova interfaccia')", 8))

        # PC Doctor vero
        page.js(press("PC Doctor"))
        check("PC Doctor con dati veri", wait(page, f"{panel}.textContent.includes('Controllato:')", 90))

        # programmi: catalogo vero, installazione negata
        page.js(press("Programmi"))
        page.js(f"{panel}.querySelector('input').value='7zip';" + press("Cerca", "#cuPanel"))
        check("ricerca nel catalogo", wait(page, f"{panel}.textContent.includes('7zip.7zip')", 60))
        page.js(press("Dettagli", "#cuPanel"))
        check("dettagli con licenza", wait(page, f"{panel}.textContent.includes('Licenza')", 60))
        script += [call("run_powershell", code="winget install --id 7zip.7zip --exact --source winget"), done]
        page.js(press("Installa", "#cuPanel"))
        check("installare chiede il permesso", wait(page, "!document.getElementById('cuConfirm').classList.contains('hide') && document.getElementById('cuConfirm').textContent.includes('winget install')", 40))
        page.js("document.querySelectorAll('#cuConfirm button')[1].click()")
        check("negato: attività conclusa", wait(page, "document.getElementById('cuReport').textContent.includes('negate 1')", 30))

        # Project Builder
        if not project_existed:
            page.js("go('advanced');" + press("Project Builder"))
            script += [done]
            page.js(f"{panel}.querySelector('input').value='aiws prova progetto';{panel}.querySelector('textarea').value='pagina di prova';" + press("Crea il progetto", "#cuPanel"))
            check("progetto creato e Crea Software aperto", wait(page, "!document.getElementById('work').classList.contains('hide') && document.getElementById('title').textContent==='Crea Software'", 20) and project.is_dir())
        check("nessun errore JavaScript", not page.js("__err.join(';')"))
finally:
    api("/api/stop", {})
    time.sleep(1)
    api("/api/settings", {"provider": settings["provider"], "lmstudio_url": settings["lmstudio_url"]})
    for w in api("/api/cu?what=workflows"):
        if w["id"] not in flows_before:
            api("/api/cu", {"action": "delete_workflow", "id": w["id"]})
    for m in api("/api/memory"):
        if m["id"] not in memory_before:
            api("/api/memory", {"action": "delete", "id": m["id"]})
    for p in (core.DATA / "tasks").glob("*.json"):
        if p.name not in tasks:
            p.unlink()
    shutil.rmtree(BOX, ignore_errors=True)
    if not project_existed and project.is_dir() and not any(project.iterdir()):
        project.rmdir()
lib.summary()
