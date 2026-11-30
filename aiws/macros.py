"""Procedure riuscite salvate e rieseguite senza AI. Ogni passo ripassa da policy e conferme."""
import json
import re
from urllib.parse import urlsplit

from .core import db, log

# solo azioni ripetibili in modo affidabile: niente clic per coordinate o per numero, niente modifiche ai file
REPLAYABLE = {"open_app", "press_keys", "click_element", "type_text", "read_window", "list_windows", "system_info",
              "services", "browser_search", "browser_open", "browser_read", "browser_scroll", "browser_click",
              "browser_type", "browser_select", "wait"}
ELEMENT = {"browser_click", "browser_type", "browser_select"}  # il numero cambia: si ricorda quale elemento era
TYPED = {"type_text": "text", "browser_type": "text", "browser_select": "option"}  # ciò che viene scritto o scelto
MAX_STEPS = 14
# passi che raccolgono informazioni: dopo la ripetizione serve una risposta dell'AI (una sola richiesta)
READS = {"read_window", "list_windows", "system_info", "services", "browser_search", "browser_open", "browser_read",
         "browser_scroll", "browser_click", "browser_type", "browser_select"}


def needs_answer(steps: list) -> bool:
    return any(name in READS for name, _ in steps)


DIRECT = re.compile(r"^\s*(?:apri|avvia)\s+(?:(?:il|lo|la|le|gli|i)\s+|l['’]\s*)?([^,;:\n]{2,40}?)\s*[.!]*\s*$", re.I)


def direct(request: str) -> list:
    """«Apri la calcolatrice»: se è esattamente il nome di un'app installata, non serve l'AI."""
    from . import wintools
    match = DIRECT.match(request)
    try:
        if match and wintools.known_app(match.group(1)):
            return [["open_app", {"name": match.group(1).strip()}]]
    except Exception as e:
        log.warning("comando diretto non disponibile: %r", e)
    return []


def key(request: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", request.lower()).split())[:300]


def _identity(info: dict) -> dict:
    page = urlsplit(info["url"])
    return dict({k: info.get(k, "") for k in ("tag", "type", "label", "name", "id", "value")}, page=page.netloc + page.path)


def resolve(name: str, args: dict) -> dict:
    """Ritrova nella pagina attuale l'elemento ricordato: dev'essere uno solo e identico, altrimenti errore."""
    if name not in ELEMENT:
        return args
    from . import browser
    wanted = args["element"]
    found = [index for index, info in browser.elements(wanted["tag"]) if _identity(info) == wanted]
    if len(found) != 1:
        raise ValueError(f"elemento «{wanted['label'] or wanted['name'] or wanted.get('id')}» non ritrovato in modo univoco")
    return dict({k: v for k, v in args.items() if k != "element"}, index=found[0])


def stable_args(args: dict, name: str = "") -> dict:
    """Sostituisce ciò che cambia ogni volta (id di finestra, numero dell'elemento) con ciò che resta."""
    if name in ELEMENT:
        from . import browser
        identity = _identity(browser.element_info(args["index"]))
        return dict({k: v for k, v in args.items() if k != "index"}, element=identity)
    if "window" not in args:
        return dict(args)
    from . import wintools
    window = wintools.find_window(args["window"])
    name = window["title"] if window["process"].lower() == "applicationframehost" else window["process"]
    return dict(args, window=name)


def find(request: str) -> list:
    rows = db.rows("SELECT data FROM items WHERE kind='macro' AND title=?", key(request))
    return json.loads(rows[0]["data"])["steps"] if rows else []


def forget(request: str):
    db.execute("DELETE FROM items WHERE kind='macro' AND title=?", key(request))


def save(request: str, steps: list) -> bool:
    """steps: [(nome, argomenti)] tutti riusciti."""
    if not steps or len(steps) > MAX_STEPS or any(name not in REPLAYABLE or args is None for name, args in steps):
        return False
    if any(name in ELEMENT and not any(args.get("element", {}).get(k) for k in ("label", "name", "id"))
           for name, args in steps):
        return False  # un elemento senza nome non si riconosce con certezza
    # un testo composto dall'AI (una data, un riassunto) non va riscritto identico un altro giorno
    if any(name in TYPED and key(str(args.get(TYPED[name], ""))) not in key(request) for name, args in steps):
        return False
    forget(request)
    body = json.dumps({"steps": [[n, a] for n, a in steps]}, ensure_ascii=False)
    db.execute("INSERT INTO items(kind,title,data,updated) VALUES('macro',?,?,datetime('now'))", key(request), body)
    log.info("procedura salvata (%d passi)", len(steps))
    return True


def count() -> int:
    return db.rows("SELECT COUNT(*) AS n FROM items WHERE kind='macro'")[0]["n"]


def clear():
    db.execute("DELETE FROM items WHERE kind='macro'")
