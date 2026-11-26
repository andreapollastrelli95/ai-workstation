"""Artefatti: blocchi prodotti dall'AI salvati con versioni (v1, v2, ...)."""
import json
import re
from pathlib import Path

from . import DATA

EXT = {"python": "py", "py": "py", "javascript": "js", "js": "js", "typescript": "ts", "html": "html", "css": "css",
       "json": "json", "csv": "csv", "markdown": "md", "md": "md", "sql": "sql", "powershell": "ps1.txt",
       "bash": "sh.txt", "xml": "xml", "yaml": "yaml"}
FENCE = re.compile(r'^```([\w+-]*)[^\n]*?(?:(?:nome|name|file)="?([^"\n]+?)"?)?[ \t]*\n(.*?)^```[ \t]*$', re.M | re.S)
ROOT = DATA / "artifacts"


def parse(text: str) -> list:
    """Restituisce [(nome, contenuto)] da blocchi di codice e da un eventuale report Markdown."""
    found, counters = [], {}
    for lang, name, body in FENCE.findall(text):
        ext = EXT.get(lang.lower(), "txt")
        inner = re.match(r'(?:nome|name|file)="?([^"\n]+?)"?[ \t]*\n', body)  # alcuni modelli lo scrivono nel blocco
        if inner and not name:
            name, body = inner.group(1), body[inner.end():]
        if len(body.strip()) < 40 and not name:
            continue
        if not name:
            counters[ext] = counters.get(ext, 0) + 1
            name = f"blocco-{counters[ext]}.{ext}"
        name = re.sub(r"[^\w .-]", "_", Path(name).name).strip(". ")[:80] or f"blocco.{ext}"
        if "." not in name:
            name += "." + ext
        # gli script di sistema non vengono mai salvati con estensione eseguibile con doppio clic
        if name.lower().rsplit(".", 1)[-1] in ("exe", "bat", "cmd", "ps1", "vbs", "js", "msi", "reg", "hta", "lnk", "scr"):
            name += ".txt"
        found.append((name, body))
    prose = FENCE.sub("", text)
    if len(prose) > 800 and (re.search(r"^#{1,3} ", prose, re.M) or re.search(r"^\|.+\|$", prose, re.M)):
        found.append(("report.md", text))
    return found


def _folder(task_id: str) -> Path:
    if not task_id.replace("-", "").isalnum():
        raise ValueError("Attività non valida")
    return ROOT / task_id


def listing(task_id: str) -> list:
    folder = _folder(task_id)
    if not folder.is_dir():
        return []
    out = []
    for item in sorted(folder.iterdir()):
        versions = sorted((int(p.name[1:p.name.index("_")]) for p in item.iterdir()), reverse=True)
        out.append({"name": item.name, "versions": versions})
    return out


def read(task_id: str, name: str, version: int) -> str:
    name = Path(name).name
    if name in ("", ".", ".."):
        raise ValueError("Artefatto non valido")
    return (_folder(task_id) / name / f"v{int(version)}_{name}").read_text(encoding="utf-8")


def save(task_id: str, name: str, content: str) -> int:
    name = re.sub(r"[^\w .-]", "_", Path(str(name)).name).strip(". ")[:80]
    if not name or len(content) > 2_000_000:
        raise ValueError("Nome mancante o contenuto troppo grande.")
    folder = _folder(task_id) / name
    folder.mkdir(parents=True, exist_ok=True)
    versions = [int(p.name[1:p.name.index("_")]) for p in folder.iterdir()]
    last = max(versions, default=0)
    if last and read(task_id, name, last) == content:
        return last
    (folder / f"v{last + 1}_{name}").write_text(content, encoding="utf-8", newline="")
    return last + 1


def everything() -> list:
    """Tutti gli artefatti, dal gruppo più recente."""
    if not ROOT.is_dir():
        return []
    return [{"id": d.name, **item} for d in sorted(ROOT.iterdir(), reverse=True) if d.is_dir() for item in listing(d.name)]


def from_result(task_id: str, text: str) -> list:
    return [f"{name} v{save(task_id, name, body)}" for name, body in parse(text)]
