"""Registro degli strumenti: schema per il modello, rischio e descrizione in italiano semplice."""
import base64

from .. import browser, documents, download, files, safety, wintools
from . import code_tools
from ..core import STOP, powershell
from ..safety import DANGER, READ, WRITE

TOOLS = {}


def tool(name, desc, params, run, risk, say):
    """params: {nome: (tipo, descrizione)}; un nome che finisce con '?' è facoltativo."""
    props = {k.rstrip("?"): {"type": t, "description": d} for k, (t, d) in params.items()}
    TOOLS[name] = {
        "run": run, "say": say, "risk": risk if callable(risk) else (lambda a, r=risk: r),
        "schema": {"type": "function", "function": {"name": name, "description": desc, "parameters": {
            "type": "object", "properties": props, "required": [k for k in params if not k.endswith("?")]}}}}


def _name(a) -> str:
    try:
        return "«" + wintools.find_window(a["window"])["title"][:60] + "»"
    except Exception:
        return str(a["window"])


def _window_text(a) -> str:
    w = wintools.find_window(a["window"])
    safety.check_window(w["title"], w["process"])
    return f"{w['title']} {w['process']}"


def _type_risk(a):
    ctx = _window_text(a)
    if safety.MESSAGING.search(ctx):
        return DANGER
    return DANGER if "\n" in a.get("text", "") and "code" in ctx.lower() else WRITE


def _keys_risk(a):
    wintools.parse_keys(a["keys"])
    ctx = _window_text(a)
    keys = a["keys"].lower().replace(" ", "")
    # ctrl+a / backspace / ctrl+x possono distruggere testo esistente: sempre confermati
    if "delete" in keys or "backspace" in keys or keys in ("alt+f4", "ctrl+s", "ctrl+w", "ctrl+a", "ctrl+x", "ctrl+v") \
            or "code" in ctx.lower():
        return DANGER
    if "enter" in keys and (safety.MESSAGING.search(ctx) or "notepad" not in ctx.lower()):
        return DANGER
    return WRITE


def _element_risk(a):
    _window_text(a)
    return DANGER if safety.RISKY_LABEL.search(a["name"]) else WRITE


def _web_label(index) -> str:
    try:
        info = browser.element_info(index)
        return f"«{(info['label'] or info['name'] or info['id'] or info['tag'])[:60]}»"
    except Exception:
        return f"l'elemento {index}"


def _select_risk(a):
    info = browser.element_info(a["index"])
    risky = safety.RISKY_LABEL.search(a["option"] + " " + info["label"]) or safety.MESSAGING.search(info["url"])
    return DANGER if risky else WRITE


def _web_click_risk(a):
    info = browser.element_info(a["index"])
    if info["submit"] or safety.RISKY_LABEL.search(info["label"]):
        return DANGER
    return DANGER if safety.MESSAGING.search(info["url"]) else WRITE


def _fill_risk(a):
    info = browser.element_info(a["index"])
    if a.get("press_enter") and (info["submit"] or info["post"] or safety.MESSAGING.search(info["url"]) or info["tag"] == "textarea" and "bing" not in info["url"]):
        return DANGER
    return WRITE


def _write_risk(a):
    p = files.resolve(a["path"])
    # uno script .js può avviarsi con un doppio clic: crearlo richiede sempre conferma
    return DANGER if p.exists() or p.suffix.lower() == ".js" else WRITE


def _windows(_a):
    return "\n".join(f"id={w['id']} '{w['title']}' [{w['process']}]" for w in wintools.windows()) \
        + f"\nAttiva: {wintools.foreground()['title']}"


S, I, B = "string", "integer", "boolean"
WIN = (S, "id numerico o parte del titolo della finestra")

tool("system_info", "Dati reali del PC. Categorie: panoramica (CPU, RAM, dischi, hardware), processi, rete (connessione Internet), stampanti, errori_recenti, applicazioni (installate).",
     {"category": (S, "panoramica|processi|rete|stampanti|errori_recenti|applicazioni")},
     lambda a: wintools.system_info(a["category"]), READ, lambda a: f"Controllo: {a['category']}")
tool("services", "Stato dei servizi Windows. Senza filtro elenca quelli automatici fermi.", {"filter?": (S, "nome o parte")},
     lambda a: wintools.services(a.get("filter", "")), READ, lambda a: f"Controllo i servizi {a.get('filter', '')}")
tool("service_control", "Avvia, ferma o riavvia un servizio.", {"name": (S, "nome servizio"), "action": (S, "Start|Stop|Restart")},
     lambda a: wintools.service_control(a["name"], a["action"]), DANGER, lambda a: f"{a['action']} del servizio {a['name']}")
tool("run_powershell", "Comando PowerShell per ciò che gli altri strumenti non coprono. Preferisci cmdlet Get-*/Test-*; ogni comando che modifica richiede conferma.",
     {"code": (S, "comando")}, lambda a: powershell(a["code"], timeout=600 if a["code"].lstrip().lower().startswith("winget install") else 90) or "(nessun output)",
     lambda a: safety.classify_powershell(a["code"]), lambda a: "Eseguo un comando di sistema")
tool("open_app", "Apre un'applicazione installata (es. 'Blocco note', 'Calcolatrice').", {"name": (S, "nome")},
     lambda a: wintools.open_app(a["name"]), WRITE, lambda a: f"Apro {a['name']}")
tool("list_windows", "Elenca le finestre aperte e quella attiva.", {}, _windows, READ, lambda a: "Guardo le finestre aperte")
tool("read_window", "Legge gli elementi e il testo di una finestra (UI Automation).", {"window": WIN},
     lambda a: wintools.read_window(a["window"]), READ, lambda a: f"Leggo la finestra {_name(a)}")
tool("read_screen", "Screenshot e OCR di tutto lo schermo, con coordinate. Usalo se read_window non basta.", {},
     lambda a: wintools.read_screen(), READ, lambda a: "Guardo lo schermo")
IMAGES = []  # immagini da allegare alla prossima richiesta al modello


def _look(a):
    path, size, rect = wintools.capture_window(a["window"])
    IMAGES.append(base64.b64encode(path.read_bytes()).decode())
    path.unlink(missing_ok=True)
    return (f"Immagine {size} della finestra allegata. La finestra occupa sullo schermo x {rect[0]}-{rect[2]}, "
            f"y {rect[1]}-{rect[3]}.")


tool("look_at_screen", "Guarda l'immagine di una finestra. Usalo solo se read_window e read_screen non bastano.", {"window": WIN},
     _look, READ, lambda a: f"Guardo l'immagine della finestra {_name(a)}")
tool("click_element", "Attiva un pulsante/voce di una finestra tramite il suo nome.", {"window": WIN, "name": (S, "nome dell'elemento")},
     lambda a: wintools.click_element(a["window"], a["name"]), _element_risk, lambda a: f"Seleziono «{a['name']}» in {_name(a)}")
tool("type_text", "Scrive testo nel punto attivo di una finestra e verifica che compaia. Non preme Invio se il testo non contiene a capo.",
     {"window": WIN, "text": (S, "testo da scrivere")}, lambda a: wintools.type_text(a["window"], a["text"]),
     _type_risk, lambda a: f"Scrivo in {_name(a)}: «{a['text'][:80]}»")
tool("press_keys", "Premi tasti in una finestra, es. 'ctrl+n', 'enter', 'tab'.", {"window": WIN, "keys": (S, "combinazione")},
     lambda a: wintools.press_keys(a["window"], a["keys"]), _keys_risk, lambda a: f"Premo {a['keys']} in {_name(a)}")
tool("click_at", "Clic del mouse a coordinate dello schermo: ultima risorsa, dopo read_screen.", {"window": WIN, "x": (I, "x"), "y": (I, "y")},
     lambda a: wintools.click_at(a["window"], int(a["x"]), int(a["y"])), DANGER, lambda a: f"Clic nel punto ({a['x']},{a['y']}) di {_name(a)}")
tool("close_window", "Chiude una finestra normale (l'app può chiedere di salvare).", {"window": WIN},
     lambda a: wintools.close_window(a["window"]), DANGER, lambda a: f"Chiudo la finestra {_name(a)}")
tool("wait", "Attende alcuni secondi.", {"seconds": (I, "1-120")},
     lambda a: (STOP.sleep(max(1, min(120, int(a["seconds"])))), "Attesa completata")[1], READ, lambda a: f"Attendo {a['seconds']} secondi")

tool("browser_search", "Cerca sul web con Microsoft Edge e legge i risultati.", {"query": (S, "testo da cercare")},
     lambda a: browser.search(a["query"]), READ, lambda a: f"Cerco su Edge: {a['query']}")
tool("browser_open", "Apre un indirizzo in Edge e legge la pagina.", {"url": (S, "indirizzo")},
     lambda a: browser.open_url(a["url"]), lambda a: (safety.check_url(a["url"]), READ)[1], lambda a: f"Apro in Edge: {a['url']}")
tool("browser_read", "Rilegge la pagina corrente di Edge. contains cerca in tutta la pagina testo ed elementi che lo contengono.", {"contains?": (S, "filtro")},
     lambda a: browser.read_page(a.get("contains", "")), READ, lambda a: "Leggo la pagina web")
tool("browser_click", "Clic su un elemento numerato della pagina.", {"index": (I, "numero [n]")},
     lambda a: browser.click(a["index"]), _web_click_risk, lambda a: f"Clic su {_web_label(a['index'])} nella pagina")
tool("browser_type", "Scrive in un campo numerato della pagina.", {"index": (I, "numero [n]"), "text": (S, "testo"), "press_enter?": (B, "premi Invio dopo")},
     lambda a: browser.fill(a["index"], a["text"], bool(a.get("press_enter"))), _fill_risk, lambda a: f"Scrivo «{a['text'][:80]}» in {_web_label(a['index'])}")
tool("browser_select", "Sceglie una voce in un menu a tendina (elementi select). Per pallini e caselle usa browser_click.", {"index": (I, "numero [n]"), "option": (S, "testo della voce")},
     lambda a: browser.select(a["index"], a["option"]), _select_risk,
     lambda a: f"Scelgo «{a['option'][:60]}» in {_web_label(a['index'])}")
tool("download_file", "Scarica un file dal web in una cartella autorizzata (non programmi o installer).",
     {"url": (S, "indirizzo del file"), "path": (S, "percorso completo del file da creare")},
     lambda a: download.download(a["url"], a["path"]), lambda a: (download._target(a["path"]), DANGER)[1],
     lambda a: f"Scarico un file da {a['url'][:90]}")
tool("browser_scroll", "Scorre la pagina e la rilegge.", {"direction": (S, "giu, su, fine o inizio")},
     lambda a: browser.scroll(a["direction"]), READ, lambda a: "Scorro la pagina web")

PATH = (S, "percorso completo, oppure Desktop/..., Documenti/..., Download/..., Immagini/...")
tool("list_dir", "Elenca una cartella autorizzata.", {"path": PATH}, lambda a: files.list_dir(a["path"]), READ, lambda a: f"Guardo la cartella {a['path']}")
tool("search_files", "Cerca file per nome o estensione.", {"path": PATH, "pattern": (S, "parte del nome o .estensione")},
     lambda a: files.search_files(a["path"], a["pattern"]), READ, lambda a: f"Cerco «{a['pattern']}» in {a['path']}")
tool("read_file", "Legge testo, csv, json, docx, xlsx, pptx, odt, pdf (OCR). start_line o contains per leggere solo una parte.", {"path": PATH, "start_line?": (I, "riga iniziale"), "contains?": (S, "solo le righe che contengono")},
     lambda a: files.read_file(a["path"], int(a.get("start_line", 1)), a.get("contains", "")), READ, lambda a: f"Leggo {a['path']}")
tool("apply_diff", "Modifica chirurgica di un file esistente: sostituisce il blocco esatto e univoco 'search' con 'replace', poi controlla la sintassi.",
     {"path": PATH, "search": (S, "testo esatto da trovare"), "replace": (S, "nuovo testo")},
     lambda a: code_tools.apply_diff(a["path"], a["search"], a["replace"]), DANGER, lambda a: f"Modifico un blocco in {a['path']}")
tool("search_code", "Cerca un testo dentro i file di un progetto (ignora .git, venv, node_modules).", {"path": PATH, "query": (S, "testo")},
     lambda a: code_tools.search_code(a["path"], a["query"]), READ, lambda a: f"Cerco nel codice: {a['query']}")
tool("find_files", "Trova file in un progetto per nome o modello (es. *.py).", {"path": PATH, "pattern": (S, "nome o modello")},
     lambda a: code_tools.find_files(a["path"], a["pattern"]), READ, lambda a: f"Trovo file: {a['pattern']}")
tool("write_file", "Crea o modifica un file di testo (con backup se esiste).", {"path": PATH, "content": (S, "testo"), "append?": (B, "aggiungi in fondo")},
     lambda a: files.write_file(a["path"], a["content"], bool(a.get("append"))), _write_risk, lambda a: f"Scrivo il file {a['path']}")
tool("make_dir", "Crea una cartella.", {"path": PATH}, lambda a: files.make_dir(a["path"]), WRITE, lambda a: f"Creo la cartella {a['path']}")
tool("move_file", "Sposta o rinomina un file o cartella, senza sovrascrivere.", {"source": PATH, "destination": PATH},
     lambda a: files.move_file(a["source"], a["destination"]), WRITE, lambda a: f"Sposto {a['source']} → {a['destination']}")
tool("delete_file", "Sposta un file o cartella nel Cestino.", {"path": PATH}, lambda a: files.delete_file(a["path"]), DANGER, lambda a: f"Elimino (Cestino) {a['path']}")


tool("write_document", "Crea un documento .docx o .pdf a partire da testo Markdown (titoli, elenchi, grassetto, tabelle).",
     {"path": PATH, "content": (S, "testo Markdown")}, lambda a: documents.write_document(a["path"], a["content"]),
     _write_risk, lambda a: f"Creo il documento {a['path']}")


def _run_risk(a):
    documents.check_run(a["cwd"], a["program"], a["args"])
    return DANGER  # eseguire codice richiede sempre il consenso


tool("run_code", "Esegue codice del progetto: program 'python' o 'node', args come lista (es. ['test_x.py'] o ['-m','unittest']).",
     {"cwd": (S, "cartella del progetto"), "program": (S, "python|node"), "args": ("array", "argomenti")},
     lambda a: documents.run_code(a["cwd"], a["program"], a["args"]), _run_risk,
     lambda a: f"Eseguo {a['program']} {' '.join(map(str, a['args']))} in {a['cwd']}")
TOOLS["run_code"]["schema"]["function"]["parameters"]["properties"]["args"]["items"] = {"type": "string"}


def _only_agent(a):
    raise RuntimeError("do_steps viene eseguito dall'agente, un passo alla volta.")


tool("do_steps", "Esegue in sequenza più azioni già note (massimo 8) con una sola risposta: es. aprire un'app, premere diversi pulsanti, poi leggere la finestra. Si ferma al primo errore. Metti per ultima la lettura di verifica.",
     {"steps": ("array", "elenco di azioni")}, _only_agent, READ, lambda a: "Eseguo più azioni di seguito")
TOOLS["do_steps"]["schema"]["function"]["parameters"]["properties"]["steps"]["items"] = {
    "type": "object", "properties": {"tool": {"type": "string", "description": "nome dello strumento"},
                                     "args": {"type": "string", "description": "argomenti in JSON, es. {\"window\":\"Calcolatrice\",\"name\":\"Sette\"}"}},
    "required": ["tool", "args"]}


def schemas(vision: bool = False, allowed: set | None = None) -> list:
    extra = [{"type": "function", "function": {"name": "set_plan", "description": "Comunica all'utente il piano in 2-6 passi brevi. Chiamalo per primo.",
              "parameters": {"type": "object", "properties": {"steps": {"type": "array", "items": {"type": "string"}}}, "required": ["steps"]}}}]
    chosen = [t["schema"] for name, t in TOOLS.items()
              if (vision or name != "look_at_screen") and (allowed is None or name in allowed)]
    return extra + chosen if chosen else []
