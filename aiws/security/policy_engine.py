"""Policy engine deterministico: ogni chiamata a uno strumento passa da qui, prima di essere eseguita."""
import re
from dataclasses import dataclass

from .. import safety, tools
from ..core import STOP
from . import sandbox

ALLOW, CONFIRM, DENY, INVALID = "consentito", "conferma", "bloccato", "non valido"
# strumenti che portano nel contesto dati privati, e strumenti che possono farli uscire
PRIVATE = {"read_file", "search_code", "read_window", "read_screen", "look_at_screen", "run_powershell", "run_code",
           "type_text", "click_element"}
OUTBOUND = {"browser_open", "browser_search", "browser_type", "browser_click", "browser_select", "download_file"}
CHANGES = {"download_file", "write_file", "write_document", "apply_diff", "move_file", "delete_file", "make_dir", "run_code"}
PATH_ARGS = ("path", "source", "destination", "cwd")
URL_ARGS = ("url", "uri")
SYSTEM_PATH = re.compile(r"([a-z]:\\(windows|program files|programdata)|\\appdata\\|\.\.[\\/]|\$env|%\w+%)", re.I)
TRUSTED_OUTPUT = {"wait"}
_TYPES = {"string": str, "integer": (int, float), "boolean": bool, "array": list, "object": dict, "number": (int, float)}


@dataclass
class Decision:
    verdict: str
    risk: str = ""
    reason: str = ""
    say: str = ""


def _validate(schema: dict, args) -> None:
    if not isinstance(args, dict):
        raise ValueError("Argomenti non validi (serve un oggetto JSON).")
    props = schema.get("properties", {})
    missing = [k for k in schema.get("required", []) if k not in args]
    unknown = [k for k in args if k not in props]
    if missing or unknown:
        raise ValueError(f"Argomenti errati. Mancanti: {missing}; sconosciuti: {unknown}")
    for key, value in args.items():
        expected = _TYPES.get(props[key].get("type"))
        if expected and not isinstance(value, expected):
            raise ValueError(f"L'argomento '{key}' ha un tipo errato.")


def evaluate(name: str, args, mode: str, allowed: set | None = None, root: str = "", tainted: bool = False) -> Decision:
    if allowed is not None and name not in allowed:
        return Decision(DENY, reason=f"Lo strumento {name} non è disponibile in questo modulo.")
    spec = tools.TOOLS.get(name)
    if not spec:
        return Decision(INVALID, reason=f"Strumento inesistente: {name}")
    try:
        _validate(spec["schema"]["function"]["parameters"], args)
        say = spec["say"](args)
        for key, value in args.items():  # perimetro: vale per qualsiasi strumento, anche esterno (MCP)
            if key in PATH_ARGS and (key in ("source", "destination", "cwd") or value):
                sandbox.resolve_path(value)
            if key in URL_ARGS and str(value).startswith(("http", "www.", "file:")) or (name == "browser_open" and key == "url"):
                safety.check_url(value)
        risk = spec["risk"](args)
        if root and name in CHANGES:  # Crea Software: modifiche solo dentro la cartella del progetto
            folder = sandbox.resolve_path(root)
            for key in PATH_ARGS:
                if args.get(key):
                    target = sandbox.resolve_path(args[key])
                    if target != folder and folder not in target.parents:
                        raise safety.Blocked(f"In questo modulo posso modificare solo dentro {folder}.")
        if name in OUTBOUND and (tainted or len(str(args.get("url", args.get("query", args.get("text", ""))))) > 250):
            risk = safety.DANGER
        if name == "run_powershell" and risk != safety.READ and SYSTEM_PATH.search(args["code"]):
            raise safety.Blocked("Comando non di sola lettura che fa riferimento a cartelle di sistema o fuori perimetro.")
    except safety.Blocked as e:
        return Decision(DENY, reason=str(e))
    except Exception as e:
        return Decision(INVALID, reason=str(e))
    if mode not in ("prudente", "normale", "autonomo"):
        mode = "prudente"  # configurazione anomala: la scelta più restrittiva
    verdict = CONFIRM if safety.needs_confirmation(risk, mode) else ALLOW
    return Decision(verdict, risk, say=say)


REASONS = {
    "download_file": "Scarica un file dal web: controlla il sito. Annullabile con Rollback.",
    "run_code": "ESEGUE codice sul tuo PC, con i tuoi permessi: non è isolato e non è annullabile. Leggi il file qui sotto.",
    "write_document": "Crea o sostituisce un documento (se esiste salvo una copia).",
    "delete_file": "Il file va nel Cestino e puoi anche annullare con Rollback.",
    "write_file": "Il file verrà scritto; se esiste già ne salvo una copia (annullabile).",
    "apply_diff": "Modifica un file esistente; salvo prima una copia (annullabile).",
    "move_file": "Sposta o rinomina senza sovrascrivere (annullabile).",
    "run_powershell": "Comando di sistema non di sola lettura: NON è annullabile e può andare oltre le cartelle autorizzate.",
    "service_control": "Cambia lo stato di un servizio di Windows (non annullabile in automatico).",
    "close_window": "Chiude il programma: potresti perdere lavoro non salvato.",
    "click_at": "Clic in un punto dello schermo: controlla che sia quello giusto.",
    "press_keys": "Tasti che possono cancellare, salvare o inviare qualcosa (non annullabile).",
    "type_text": "Scrive in un programma (non annullabile dall'app).",
    "click_element": "Il pulsante può inviare, eliminare, acquistare o salvare.",
    "browser_click": "Il clic può inviare dati o confermare un'operazione sul sito.",
    "browser_type": "Compila un campo che può inviare dati a un sito.",
    "browser_select": "La scelta nel menu può avviare un'operazione sul sito.",
}
LABELS = {"path": "File o cartella", "source": "Da", "destination": "A", "window": "Programma", "name": "Elemento",
          "text": "Testo", "keys": "Tasti", "code": "Comando", "action": "Azione", "content": "Nuovo contenuto",
          "search": "Testo attuale", "option": "Voce scelta", "index": "Numero dell'elemento", "replace": "Testo nuovo", "url": "Indirizzo", "x": "x", "y": "y"}


def describe(name: str, args: dict, mode: str) -> str:
    """Spiegazione della richiesta di autorizzazione, in italiano."""
    lines = []
    if name in OUTBOUND:
        lines.append("Sta per mandare qualcosa a un sito dopo aver letto dati tuoi (o un indirizzo insolitamente lungo): "
                     "controlla che nell'indirizzo o nel testo non ci siano informazioni private.")
    lines += [REASONS.get(name, "Strumento esterno (MCP): non posso sapere cosa modifica." if name.startswith("mcp__")
                         else "Questa azione modifica il computer.")]
    if mode == "prudente":
        lines.append("Sei in modalità Prudente: chiedo conferma per ogni modifica.")
    lines.append("")
    if name.startswith("browser_") and "index" in args:
        try:
            lines.append(tools.TOOLS[name]["say"](args))  # il nome dell'elemento, non solo il numero
        except Exception:
            pass
    for key, value in args.items():
        value = str(value)
        lines.append(f"{LABELS.get(key, key)}: {value[:600]}" + ("…" if len(value) > 600 else ""))
    if name == "run_code":
        try:
            from .. import documents
            _, script = documents.check_run(args["cwd"], args["program"], args["args"])
            if script:
                code = script.read_text(encoding="utf-8", errors="replace")
                lines.append(f"\n--- {script.name} ---\n{code[:2000]}" + ("\n… (continua)" if len(code) > 2000 else ""))
            else:
                lines.append("\nEsegue i file di test presenti nella cartella.")
        except Exception as e:
            lines.append(f"(anteprima non disponibile: {e})")
    return "\n".join(lines)


def execute(name: str, args: dict, decision: Decision, approved: bool = False) -> str:
    """Esegue solo ciò che la decisione consente."""
    if decision.verdict not in (ALLOW, CONFIRM) or (decision.verdict == CONFIRM and approved is not True):
        raise safety.Blocked("Esecuzione senza autorizzazione.")
    STOP.check()
    return str(tools.TOOLS[name]["run"](args))


def wrap_untrusted(name: str, text: str) -> str:
    if name in TRUSTED_OUTPUT:
        return text
    safe = re.sub(r"<(/?)\s*untrusted_external_data", r"<\1untrusted-data-neutralizzato", text, flags=re.I)
    return f"<untrusted_external_data>\n{safe}\n</untrusted_external_data>"
