"""Ricerca di programmi nel catalogo ufficiale di Windows (winget). Qui si legge soltanto: l'installazione
passa dall'agente, quindi da policy e conferma."""
import re
import subprocess

from .core import NO_WINDOW

ID = re.compile(r"[A-Za-z0-9][\w+-]*(\.[\w+-]+)+")


def _winget(*args) -> str:
    try:
        done = subprocess.run(["winget", *args, "--source", "winget", "--disable-interactivity"], capture_output=True,
                              timeout=60, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise RuntimeError("winget non è disponibile su questo PC.")
    except subprocess.TimeoutExpired:
        raise RuntimeError("Il catalogo non ha risposto in tempo.")
    # le righe di avanzamento si riscrivono con \r: conta solo l'ultima versione di ogni riga
    return "\n".join(line.rstrip("\r ").split("\r")[-1] for line in done.stdout.decode("utf-8", "replace").split("\n"))


def parse(text: str) -> list:
    lines = text.split("\n")
    rule = next((i for i, line in enumerate(lines) if re.fullmatch(r"-{10,}", line.strip())), 0)
    if not rule:
        return []
    starts = [m.start() for m in re.finditer(r"\S+", lines[rule - 1])]
    if len(starts) < 3:
        return []
    out = []
    for line in lines[rule + 1:]:
        name = line[:starts[1]].strip()
        rest = line[starts[1]:].split()
        if name and rest and ID.fullmatch(rest[0]):
            out.append({"nome": name, "id": rest[0], "versione": rest[1] if len(rest) > 1 else ""})
    return out


def search(query: str) -> list:
    query = str(query or "").strip()[:60]
    if not query or query.startswith("-"):
        raise ValueError("Scrivi il nome o il tipo di programma, per esempio «pdf».")
    return parse(_winget("search", "--query", query, "--count", "15"))


def check_id(package: str) -> str:
    if not ID.fullmatch(str(package or "")):
        raise ValueError("Identificativo del programma non valido.")
    return package


def details(package: str) -> str:
    text = _winget("show", "--id", check_id(package), "--exact")
    start = max(text.find("["), 0)
    return text[start:].strip()[:3000] or "Nessun dettaglio disponibile."


def install_request(package: str) -> str:
    package = check_id(package)
    return (f"Installa il programma con identificativo winget {package}. Usa run_powershell con il comando "
            f"`winget install --id {package} --exact --source winget`, poi verifica con "
            f"`winget list --id {package} --exact`. Se winget chiede di accettare condizioni o servono privilegi, "
            f"fermati e dimmelo: non accettare nulla al posto mio.")
