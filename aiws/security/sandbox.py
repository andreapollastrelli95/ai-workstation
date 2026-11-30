"""Perimetro del file system e processi figli isolati (ambiente ripulito, Job Object, timeout).

Non è una sandbox di sistema operativo: i processi figli hanno i permessi dell'utente."""
import ctypes
import os
import re
import subprocess
from ctypes import wintypes
from pathlib import Path

from .. import safety
from ..core import DATA, NO_WINDOW, STOP, kill_tree, load_config

SECRET_ENV = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|COOKIE|CONNECTION_?STRING|DATABASE_URL|_PAT$)", re.I)
WORKDIR = DATA / "sandbox"
ALIASES = {"desktop": 0, "documenti": 1, "documents": 1, "download": 2, "downloads": 2, "immagini": 3, "pictures": 3}


def _system_roots() -> list:
    names = ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "APPDATA", "LOCALAPPDATA")
    roots = [os.environ.get(n) for n in names] + [str(Path.home() / "AppData")]
    return [Path(r).resolve() for r in roots if r]


def _inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def allowed_roots() -> list:
    return [Path(f).resolve() for f in load_config()["folders"]]


def resolve_path(path: str) -> Path:
    """Percorso reale (traversal e collegamenti risolti) dentro il perimetro, altrimenti Blocked."""
    raw = os.path.expanduser(str(path).strip().strip('"'))
    if not raw or "\0" in raw:
        raise ValueError("Percorso mancante o non valido.")
    if raw.replace("/", "\\").startswith("\\\\"):
        raise safety.Blocked("Percorsi di rete o di dispositivo non consentiti.")
    folders = allowed_roots()
    parts = Path(raw).parts
    first = parts[0].lower() if parts else ""
    if not Path(raw).is_absolute() and first in ALIASES and ALIASES[first] < len(folders):
        candidate = folders[ALIASES[first]].joinpath(*parts[1:])
    else:
        candidate = Path(raw)
    if not candidate.is_absolute():
        raise ValueError("Usa un percorso completo oppure che inizi con Desktop, Documenti, Download o Immagini.")
    if ":" in str(candidate)[2:]:
        raise safety.Blocked("Flussi alternativi (':') non consentiti.")
    p = candidate.resolve()
    root = next((f for f in folders if _inside(p, f)), None)
    if root is None:
        raise safety.Blocked(f"'{p}' è fuori dalle cartelle autorizzate: {', '.join(map(str, folders))}")
    for system in _system_roots():
        # vietate le cartelle di sistema anche se qualcuno le aggiunge al perimetro
        if _inside(p, system):
            raise safety.Blocked(f"Cartella di sistema o dati applicazioni: accesso vietato ({system}).")
    if safety.SENSITIVE_FILE.search(str(p)):
        raise safety.Blocked("File con possibili credenziali o segreti: accesso vietato.")
    return p


def clean_env(extra: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if not SECRET_ENV.search(k)}
    env.pop("PSModulePath", None)
    env.update(extra or {})
    return env


# --- Job Object: il processo e i suoi discendenti muoiono insieme --------------------------------
class _Basic(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]


class _Extended(ctypes.Structure):
    _fields_ = [("Basic", _Basic), ("Io", ctypes.c_ulonglong * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateJobObjectW.restype = wintypes.HANDLE
_k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
_k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]


def _job(proc, memory_mb: int):
    handle = _k32.CreateJobObjectW(None, None)
    info = _Extended()
    info.Basic.LimitFlags = 0x2000 | 0x100  # chiudi tutto alla chiusura del job | limite memoria per processo
    info.ProcessMemoryLimit = memory_mb * 1024 * 1024
    ok = handle and _k32.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)) \
        and _k32.AssignProcessToJobObject(handle, int(proc._handle))
    if not ok and handle:
        _k32.CloseHandle(handle)
        return None
    return handle


def start_process(args: list, cwd: str | None = None, env: dict | None = None, memory_mb: int = 2048,
                  pipe_input: bool = False) -> tuple:
    """Avvia il processo isolato senza attenderlo. Restituisce (processo, job)."""
    WORKDIR.mkdir(exist_ok=True)
    folder = resolve_path(cwd) if cwd else WORKDIR
    proc = subprocess.Popen(args, cwd=folder, stdin=subprocess.PIPE if pipe_input else subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean_env(env), creationflags=NO_WINDOW)
    return proc, _job(proc, memory_mb)


def run_process(args: list, cwd: str | None = None, timeout: float = 60, env: dict | None = None,
                stoppable: bool = True, memory_mb: int = 2048, started: tuple | None = None,
                data: bytes | None = None) -> tuple:
    """Restituisce (codice, stdout, stderr). `cwd` deve stare nel perimetro; di default una cartella dedicata."""
    if stoppable:
        STOP.check()
    proc, job = started or start_process(args, cwd, env, memory_mb, data is not None)
    if stoppable:
        STOP.track(proc)
    try:
        out, err = proc.communicate(input=data, timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        proc.communicate()
        raise RuntimeError(f"Operazione oltre il tempo massimo di {int(timeout)} secondi")
    finally:
        STOP.untrack(proc)
        if job:
            # nessun KILL alla chiusura per le app avviate di proposito (Start-Process): si rimuove il limite
            _k32.SetInformationJobObject(job, 9, ctypes.byref(_Extended()), ctypes.sizeof(_Extended))
            _k32.CloseHandle(job)
    if stoppable:
        STOP.check()
    return proc.returncode, out.decode("utf-8", "replace").strip(), err.decode("utf-8", "replace").strip()
