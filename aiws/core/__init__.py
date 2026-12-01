"""Percorsi, configurazione, chiavi cifrate, log, STOP ed esecuzione PowerShell."""
import base64
import ctypes
import json
import logging
import os
import subprocess
import threading
from ctypes import wintypes
from logging.handlers import RotatingFileHandler
from pathlib import Path

DATA = Path(os.environ.get("AIWS_DATA") or Path(os.environ["LOCALAPPDATA"]) / "AI Workstation")
for _d in ("tasks", "logs", "backups", "screens"):
    (DATA / _d).mkdir(parents=True, exist_ok=True)

log = logging.getLogger("aiws")
log.setLevel(logging.INFO)
if not log.handlers:
    _h = RotatingFileHandler(DATA / "logs" / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(_h)


def _known_folder(guid: str, fallback: str) -> str:
    class GUID(ctypes.Structure):
        _fields_ = [("d", ctypes.c_byte * 16)]
    import uuid
    g = GUID()
    ctypes.memmove(ctypes.byref(g), uuid.UUID(guid).bytes_le, 16)
    out = ctypes.c_wchar_p()
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0:
        value = out.value
        ctypes.windll.ole32.CoTaskMemFree(out)
        return value
    return str(Path.home() / fallback)


def default_folders() -> list:
    return [
        _known_folder("B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "Desktop"),
        _known_folder("FDD39AD0-238F-46AF-ADB4-6C85480369C7", "Documents"),
        _known_folder("374DE290-123F-4565-9164-39C4925E467B", "Downloads"),
        _known_folder("33E28130-4E1E-4676-835A-98395C3BC3BB", "Pictures"),
    ]


DEFAULTS = {
    "provider": "lmstudio",
    "lmstudio_url": "http://127.0.0.1:1234/v1",
    "lmstudio_model": "qwen3.5-9b",
    "gemini_model": "auto",
    "gemini_key_enc": "",
    "mode": "normale",
    "max_actions": 25,
    "max_seconds": 600,
    "folders": [],
    "compact_turns": 15,
    "vision": False,
    "macros": True,
    "fallback_local": False,
    "active_project": 0,
    "memory_on": True,
    # collegamento al telefono (la chiave "anon" e' pubblica per natura: i dati sono protetti da RLS)
    "supabase_url": "https://wfzrajatbmwprdynkpck.supabase.co",
    "supabase_key": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6IndmenJhamF0Ym13cHJkeW5rcGNrIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTU1Mjg1MzksImV4cCI6MjExMTEwNDUzOX0.uRPCySGhBzJ1FS7Y-LS-OEhx3JKB1qep2zvUbkvKjpc",
    "remote_refresh_enc": "",
    "remote_secret_enc": "",
    "remote_device": "",
    "remote_email": "",
}
_cfg_lock = threading.Lock()


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads((DATA / "config.json").read_text(encoding="utf-8")))
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("config illeggibile, uso i valori predefiniti")
    if not cfg["folders"]:
        cfg["folders"] = default_folders()
    return cfg


def save_config(changes: dict) -> dict:
    with _cfg_lock:
        cfg = load_config()
        cfg.update({k: v for k, v in changes.items() if k in DEFAULTS})
        target = DATA / "config.json"
        if target.exists():
            (DATA / "backups" / "config.json.bak").write_bytes(target.read_bytes())
        target.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        return cfg


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, decrypt: bool) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    src = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    fn = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("Cifratura Windows (DPAPI) non riuscita")
    result = ctypes.string_at(out.data, out.size)
    ctypes.windll.kernel32.LocalFree(out.data)
    return result


def encrypt(text: str) -> str:
    return base64.b64encode(_dpapi(text.encode(), False)).decode() if text else ""


def decrypt(token: str) -> str:
    return _dpapi(base64.b64decode(token), True).decode() if token else ""


class Stopped(Exception):
    pass


class Stop:
    """Interruttore globale: ogni strumento lo controlla; i processi figli vengono terminati."""

    def __init__(self):
        self.event = threading.Event()
        self._procs = set()
        self._lock = threading.Lock()

    def reset(self):
        self.event.clear()

    def trigger(self):
        self.event.set()
        with self._lock:
            procs = list(self._procs)
        for p in procs:
            kill_tree(p)

    def check(self):
        if self.event.is_set():
            raise Stopped()

    def sleep(self, seconds: float):
        if self.event.wait(seconds):
            raise Stopped()

    def track(self, proc):
        with self._lock:
            self._procs.add(proc)

    def untrack(self, proc):
        with self._lock:
            self._procs.discard(proc)


STOP = Stop()
NO_WINDOW = 0x08000000


def kill_tree(proc):
    try:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    except Exception:
        log.exception("taskkill fallito")


# PowerShell impiega 2-3 secondi solo ad avviarsi: se ne tiene uno già pronto, in attesa dello script.
# Ogni processo esegue un solo script e poi muore, quindi nulla passa da un comando all'altro.
_BOOT = "[Console]::InputEncoding=[Text.Encoding]::UTF8;. ([ScriptBlock]::Create([Console]::In.ReadToEnd()))"
_spare = []
_spare_lock = threading.Lock()


def _start_powershell():
    from ..security import sandbox
    return sandbox.start_process(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                                  base64.b64encode(_BOOT.encode("utf-16-le")).decode()], pipe_input=True)


def _refill():
    try:
        with _spare_lock:
            if not _spare:
                _spare.append(_start_powershell())
    except Exception:
        log.exception("PowerShell di scorta non avviato")


def prewarm():
    threading.Thread(target=_refill, daemon=True).start()


def powershell(script: str, args: dict | None = None, timeout: float = 60, stoppable: bool = True) -> str:
    """Esegue PowerShell. `args` arriva nello script come $a (JSON in base64, niente iniezioni)."""
    if stoppable:
        STOP.check()
    packed = base64.b64encode(json.dumps(args or {}).encode()).decode()
    full = ("$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
            f"$a = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{packed}')) | ConvertFrom-Json;\n"
            + script + "\nexit 0\n")
    from ..security import sandbox
    with _spare_lock:
        started = _spare.pop() if _spare else None
    if started and started[0].poll() is not None:
        started = None
    started = started or _start_powershell()
    prewarm()
    code, out, errors = sandbox.run_process([], timeout=timeout, stoppable=stoppable, started=started,
                                            data=full.encode("utf-8"))
    if errors.startswith("#< CLIXML"):
        import re
        errors = " ".join(re.findall(r'<S S="Error">(.*?)</S>', errors)).replace("_x000D__x000A_", " ").strip()
    if code != 0 and not out:
        raise RuntimeError(errors[:800] or f"PowerShell terminato con codice {code}")
    if errors:
        out += "\n[errori] " + errors[:600]
    return out
