"""CU Avanzato: piano visivo, verifica dei risultati, report finale e vista dello schermo.

Non è un secondo motore: gli strumenti passano sempre da agent -> policy_engine."""
import ctypes
import struct
import time
import zlib
from ctypes import wintypes

from .core import audit

PROMPT = """

MODALITÀ CU AVANZATO: ricevi un OBIETTIVO, non i singoli clic. Portalo a termine.
1. Se manca un'informazione indispensabile che non puoi scoprire con gli strumenti (quale file, quale scelta), chiedila subito e fermati. Altrimenti scegli tu in modo prudente e dillo.
2. Chiama update_plan nella stessa risposta della prima azione: 3-8 passi brevi in italiano semplice, anche con sotto-obiettivi. Richiamalo (insieme alle azioni) quando completi o fallisci un passo e quando cambi piano.
3. Dopo un errore cambia metodo: strumento dedicato, UI Automation, tasti, lettura dello schermo.
4. Per scaricare un file usa download_file. Per un programma preferisci open source o gratuito dal sito ufficiale; installa solo se richiesto, con winget tramite run_powershell. Mai aggirare licenze.
5. Nelle diagnosi raccogli prove prima di concludere e distingui «rilevato» (con la prova) da «probabile» (ipotesi).
6. Risposta finale con tre titoli: ## Risultato, ## Verifiche fatte, ## Cosa resta (se non resta nulla scrivi «Niente»)."""

PLAN_TOOL = {"type": "function", "function": {
    "name": "update_plan", "description": "Mostra o aggiorna il piano visibile all'utente.",
    "parameters": {"type": "object", "properties": {
        "steps": {"type": "array", "items": {"type": "string"}, "description": "tutti i passi, in ordine"},
        "done": {"type": "array", "items": {"type": "integer"}, "description": "numeri (da 1) dei passi completati e verificati"},
        "current": {"type": "integer", "description": "numero del passo in corso"},
        "failed": {"type": "array", "items": {"type": "integer"}, "description": "numeri dei passi non riusciti"}},
        "required": ["steps"]}}}

# azioni sull'interfaccia: l'esito si conosce solo rileggendo
BLIND = {"press_keys", "type_text", "click_element", "click_at", "close_window", "service_control"}
LOOKS = {"read_window", "read_screen", "look_at_screen", "list_windows", "system_info", "services", "list_dir",
         "search_files", "find_files", "read_file", "search_code", "browser_read", "run_powershell"}
FILES = {"write_file", "write_document", "move_file", "delete_file", "make_dir", "download_file"}
FREE_MOVES = 3  # oltre, ogni spostamento chiede conferma
YES, NO = "autorizzato dall'utente", "negato dall'utente"


def apply_plan(task: dict, args: dict) -> str:
    texts = [str(s).strip()[:160] for s in args.get("steps", []) if str(s).strip()][:10]
    if not texts:
        return "Piano vuoto: ignorato."
    numbers = lambda key: {int(n) for n in args.get(key, []) or [] if str(n).isdigit()}
    done, failed = numbers("done"), numbers("failed")
    current = args.get("current")
    previous = {s["text"]: s["status"] for s in task.get("steps", [])}
    steps = []
    for number, text in enumerate(texts, 1):
        status = previous.get(text, "attesa")
        if number in done:
            status = "fatto"
        elif number in failed:
            status = "errore"
        elif number == current:
            status = "in corso"
        elif status == "in corso":
            status = "attesa"
        steps.append({"text": text, "status": status})
    if steps and not any(s["status"] == "in corso" for s in steps) and current is None:
        first = next((s for s in steps if s["status"] == "attesa"), None)
        if first:
            first["status"] = "in corso"
    task["steps"] = steps
    task["plan"] = texts
    return "Piano aggiornato. Procedi."


def progress(task: dict) -> int:
    steps = task.get("steps") or []
    return round(100 * sum(s["status"] == "fatto" for s in steps) / len(steps)) if steps else 0


def check_files(name: str, args: dict) -> str:
    """Controllo indipendente sul disco di ciò che lo strumento dice di aver fatto. '' se non si applica."""
    if name not in FILES:
        return ""
    from . import files
    try:
        if name == "move_file":
            source, target = files.resolve(args["source"]), files.resolve(args["destination"])
            ok, what = not source.exists() and target.exists(), f"{source.name} spostato"
        else:
            path = files.resolve(args["path"])
            if name == "delete_file":
                ok, what = not path.exists(), f"{path.name} non è più al suo posto"
            elif name == "make_dir":
                ok, what = path.is_dir(), f"la cartella {path.name} esiste"
            else:
                ok = path.is_file() and (name != "download_file" or path.stat().st_size > 0)
                what = f"il file {path.name} esiste"
    except Exception as e:
        return f"NON verificato ({name}): {e}"
    return f"Verificato sul disco: {what}" if ok else f"VERIFICA FALLITA: {what}"


def report(task: dict) -> str:
    """Ricavato dal registro di controllo e dallo stato, non dalle parole del modello."""
    steps = audit.steps(task["id"])
    mark = {"fatto": "[✓]", "in corso": "[…]", "errore": "[✗]", "attesa": "[ ]"}
    verdicts = [s["verdict"] for s in steps]
    done = [s for s in steps if s["verdict"] in ("consentito", "autorizzato dall'utente")]
    lines = ["# Report CU Avanzato", "", f"**Obiettivo:** {task['request']}", f"**Esito:** {task['status']}",
             f"**Quando:** {task['created']} · durata {task.get('seconds', 0)} s · {task.get('ai_calls', 0)} richieste AI · "
             f"{task.get('model', '')}",
             f"**Interventi tuoi:** {task.get('interventions', 0)} · autorizzate {verdicts.count(YES)} · "
             f"negate {verdicts.count(NO)} · bloccate per sicurezza {verdicts.count('bloccato')} · "
             f"errori {verdicts.count('errore')}"]
    if task.get("steps"):
        lines += ["", "## Piano"] + [f"- {mark.get(s['status'], '[ ]')} {s['text']}" for s in task["steps"]]
    lines += ["", "## Azioni eseguite"]
    lines += [f"- {s['ts'][11:]} `{s['tool']}` {s['params'][:110]}" for s in done[-40:]] or ["- Nessuna azione sul computer."]
    lines += ["", "## Controlli dell'applicazione"]
    lines += [f"- {c}" for c in task.get("checks", [])[-30:]] or ["- Nessun file creato o modificato da controllare."]
    if task.get("unverified"):
        lines.append("- Attenzione: l'ultima azione sull'interfaccia non è stata ricontrollata.")
    lines += ["", "## Risposta dell'agente", "", task.get("result", "") or "(nessuna)"]
    return "\n".join(lines)


# --- vista dello schermo (solo mostrata all'utente: non salvata e non inviata all'AI) ---------------
_user32 = ctypes.WinDLL("user32")
_gdi32 = ctypes.WinDLL("gdi32")
_user32.GetDC.restype = wintypes.HDC
_user32.GetDC.argtypes = [wintypes.HWND]
_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
_gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
_gdi32.StretchBlt.argtypes = [wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.DWORD]
_gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                             ctypes.c_void_p, wintypes.UINT]
_gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_gdi32.DeleteDC.argtypes = [wintypes.HDC]


def _png(width: int, height: int, bgra: bytes) -> bytes:
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    row = width * 3
    raw = b"".join(b"\x00" + bytes(rgb[y * row:(y + 1) * row]) for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b""))


def screen_png(width: int = 960) -> bytes:
    """Schermo principale ridotto, in PNG."""
    full_w, full_h = _user32.GetSystemMetrics(0), _user32.GetSystemMetrics(1)
    width = min(width, full_w)
    height = max(1, round(full_h * width / full_w))
    screen = _user32.GetDC(None)
    memory = _gdi32.CreateCompatibleDC(screen)
    bitmap = _gdi32.CreateCompatibleBitmap(screen, width, height)
    try:
        previous = _gdi32.SelectObject(memory, bitmap)
        _gdi32.SetStretchBltMode(memory, 4)
        if not _gdi32.StretchBlt(memory, 0, 0, width, height, screen, 0, 0, full_w, full_h, 0x00CC0020):
            raise RuntimeError("Schermo non disponibile (bloccato o in pausa).")
        _gdi32.SelectObject(memory, previous)
        header = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0))
        pixels = ctypes.create_string_buffer(width * height * 4)
        if not _gdi32.GetDIBits(screen, bitmap, 0, height, pixels, header, 0):
            raise RuntimeError("Schermo non leggibile.")
        return _png(width, height, pixels.raw)
    finally:
        _gdi32.DeleteObject(bitmap)
        _gdi32.DeleteDC(memory)
        _user32.ReleaseDC(None, screen)


def elapsed(task: dict, running: bool) -> int:
    if running and task.get("started_at"):
        return int(time.time() - task["started_at"])
    return int(task.get("seconds") or 0)
