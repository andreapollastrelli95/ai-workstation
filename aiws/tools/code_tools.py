"""Strumenti per il codice: modifica chirurgica, ricerca e controllo di sintassi dopo la modifica."""
import json
import os
import shutil
import time
from html.parser import HTMLParser
from pathlib import Path

from .. import safety
from ..core import STOP, rollback
from ..security import sandbox

IGNORE = {".git", "venv", ".venv", "node_modules", "__pycache__", "dist", "build", "AppData"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
OPTIONAL = {"p", "li", "td", "th", "tr", "thead", "tbody", "option", "dt", "dd", "html", "head", "body"}


def _walk(root: Path):
    start = time.time()
    for base, dirs, names in os.walk(root):
        STOP.check()
        dirs[:] = [d for d in dirs if d not in IGNORE]
        for n in names:
            yield Path(base) / n
        if time.time() - start > 30:
            return


def find_files(path: str, pattern: str) -> str:
    root = sandbox.resolve_path(path)
    needle = pattern.lower()
    glob = any(c in needle for c in "*?[")
    found = []
    for f in _walk(root):
        if (f.match(pattern) if glob else needle in f.name.lower()):
            found.append(str(f))
            if len(found) >= 100:
                break
    return "\n".join(found) or "Nessun file trovato."


def search_code(path: str, query: str) -> str:
    root = sandbox.resolve_path(path)
    hits = []
    for f in ([root] if root.is_file() else _walk(root)):
        try:
            sandbox.resolve_path(str(f))
            if f.stat().st_size > 1_000_000:
                continue
            data = f.read_bytes()
        except Exception:
            continue
        if b"\0" in data[:2000]:
            continue
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if query.lower() in line.lower():
                hits.append(f"{f}:{n}: {line.strip()[:200]}")
        if len(hits) >= 80:
            break
    return "\n".join(hits[:80]) or "Nessuna corrispondenza."


class _Html(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.problems = [], []

    def handle_starttag(self, tag, attrs):
        if tag not in VOID:
            self.stack.append((tag, self.getpos()[0]))

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        names = [t for t, _ in self.stack]
        if tag not in names:
            self.problems.append(f"riga {self.getpos()[0]}: </{tag}> senza apertura")
            return
        while self.stack:
            top, line = self.stack.pop()
            if top == tag:
                break
            if top not in OPTIONAL:
                self.problems.append(f"riga {line}: <{top}> non chiuso")


def check_syntax(p: Path) -> str:
    """'' se il tipo non è controllato; altrimenti esito. Non esegue mai il codice."""
    suffix = p.suffix.lower()
    if suffix not in (".py", ".pyw", ".json", ".js", ".mjs", ".html", ".htm"):
        return ""
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    try:
        if suffix in (".py", ".pyw"):
            compile(text, str(p), "exec")
        elif suffix == ".json":
            json.loads(text)
        elif suffix in (".js", ".mjs"):
            node = shutil.which("node")
            if not node:
                return "SINTASSI: non controllata (Node.js non trovato)."
            code, _, err = sandbox.run_process([node, "--check", str(p)], timeout=20)
            if code:
                return "SINTASSI: ERRORE\n" + err[:600]
        else:
            parser = _Html()
            parser.feed(text)
            parser.close()
            problems = parser.problems + [f"riga {n}: <{t}> non chiuso" for t, n in parser.stack if t not in OPTIONAL]
            if problems:
                return "SINTASSI: ERRORE\n" + "\n".join(problems[:8])
    except SyntaxError as e:
        return f"SINTASSI: ERRORE riga {e.lineno}: {e.msg}"
    except ValueError as e:
        return f"SINTASSI: ERRORE {e}"
    return "SINTASSI: ok"


def apply_diff(path: str, search: str, replace: str) -> str:
    """Sostituisce un unico blocco esatto; se manca o è ambiguo non modifica nulla."""
    p = sandbox.resolve_path(path)
    if p.suffix.lower() in (".exe", ".bat", ".cmd", ".ps1", ".vbs", ".msi", ".scr", ".reg", ".lnk", ".com", ".hta", ".wsf"):
        raise safety.Blocked("Non modifico script di sistema o eseguibili.")
    raw = p.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")  # un file non UTF-8 dà errore invece di essere rovinato
    crlf = "\r\n" in text
    text = text.replace("\r\n", "\n")
    search, replace = search.replace("\r\n", "\n"), replace.replace("\r\n", "\n")
    if not search:
        raise ValueError("Il blocco da cercare è vuoto.")
    count = text.count(search)
    if count != 1:
        lines = text.split("\n")
        first = search.strip().split("\n")[0].strip()
        import difflib
        if count:
            at = [text[:i].count("\n") + 1 for i in range(len(text)) if text.startswith(search, i)][:5]
        else:
            close = difflib.get_close_matches(first, [x.strip() for x in lines], n=3, cutoff=0.4)
            at = [n for n, x in enumerate(lines, 1) if x.strip() in close][:3]
        context = "\n---\n".join("\n".join(f"{i + 1}: {lines[i]}" for i in range(max(0, n - 3), min(len(lines), n + 2)))
                                 for n in at)
        raise ValueError((f"Blocco trovato {count} volte: aggiungi righe per renderlo univoco." if count else
                          "Blocco non trovato: copia il testo esatto, spazi compresi.") + ("\nRighe vicine:\n" + context if context else ""))
    updated = text.replace(search, replace, 1)
    entry = rollback.snapshot("write", p)
    data = (updated.replace("\n", "\r\n") if crlf else updated).encode("utf-8-sig" if bom else "utf-8")
    p.write_bytes(data)
    rollback.commit(entry)
    note = check_syntax(p)
    return f"Modifica applicata e verificata: {p}" + (f"\n{note}" if note else "") + \
        ("\nCorreggi l'errore con un nuovo apply_diff." if "ERRORE" in note else "")
