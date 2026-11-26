"""Snapshot prima di ogni modifica ai file e ripristino non distruttivo."""
import hashlib
import json
import os
import shutil
import time
from pathlib import Path

from . import DATA

MAX_BYTES = 500_000_000
_task = {"id": "manuale"}


def begin(task_id: str):
    _task["id"] = task_id


def _folder(task_id: str) -> Path:
    if not task_id.replace("-", "").isalnum():
        raise ValueError("Attività non valida")
    return DATA / "backups" / task_id


def entries(task_id: str) -> list:
    try:
        return json.loads((_folder(task_id) / "manifest.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []


def _write(task_id: str, items: list):
    folder = _folder(task_id)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "manifest.tmp"
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, folder / "manifest.json")


def _digest(p: Path) -> str:
    """Impronta di un file o di un'intera cartella, per accorgersi di modifiche successive."""
    h = hashlib.sha256()
    if p.is_file():
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    elif p.is_dir():
        for child in sorted(p.rglob("*")):
            stat = child.stat()
            h.update(f"{child.relative_to(p)}|{0 if child.is_dir() else stat.st_size}\n".encode())
    else:
        return ""
    return h.hexdigest()


def _copy(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy2(src, dst)


def snapshot(operation: str, path: Path, destination: Path | None = None) -> dict:
    """Da chiamare PRIMA della modifica. operation: write | move | delete | mkdir."""
    items = entries(_task["id"])
    entry = {"n": len(items) + 1, "op": operation, "path": str(path), "destination": str(destination or ""),
             "existed": path.exists(), "backup": "", "after": None, "time": time.strftime("%d/%m/%Y %H:%M:%S"),
             "restored": False}
    if operation in ("write", "delete") and path.exists():
        size = path.stat().st_size if path.is_file() else sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
        if size > MAX_BYTES:
            raise RuntimeError("Troppo grande per salvare una copia di sicurezza: operazione annullata.")
        target = _folder(_task["id"]) / f"{entry['n']:03d}" / path.name
        _copy(path, target)
        entry["backup"] = str(target)
    items.append(entry)
    _write(_task["id"], items)
    return entry


def commit(entry: dict):
    """Da chiamare DOPO la modifica riuscita."""
    items = entries(_task["id"])
    target = Path(entry["destination"] or entry["path"])
    items[entry["n"] - 1]["after"] = _digest(target)
    _write(_task["id"], items)


def pending(task_id: str) -> int:
    return sum(1 for e in entries(task_id) if e["after"] is not None and not e["restored"])


def rollback(task_id: str) -> list:
    """Ripristina in ordine inverso. Ciò che è cambiato dopo l'agente viene messo da parte, mai cancellato."""
    items = entries(task_id)
    aside = _folder(task_id) / f"prima-del-ripristino-{time.strftime('%Y%m%d-%H%M%S')}"
    report = []

    def set_aside(p: Path, n: int):
        target = aside / f"{n:03d}" / p.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(target))
        return target

    for e in reversed(items):
        if e["restored"] or e["after"] is None:
            continue
        path, op = Path(e["path"]), e["op"]
        try:
            # il percorso deve essere ancora nel perimetro autorizzato
            from ..security import sandbox
            sandbox.resolve_path(str(path))
            if op == "move":
                dst = sandbox.resolve_path(e["destination"])
                if not dst.exists() or path.exists():
                    raise RuntimeError("non posso rimettere al suo posto: origine occupata o destinazione sparita")
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dst), str(path))
                report.append(f"Riportato: {path}")
            elif op == "mkdir":
                if path.is_dir() and not any(path.iterdir()):
                    path.rmdir()
                    report.append(f"Rimossa la cartella vuota: {path}")
                else:
                    report.append(f"Cartella lasciata perché non vuota: {path}")
            else:
                changed = path.exists() and (op == "delete" or _digest(path) != e["after"])
                if path.exists():
                    saved = set_aside(path, e["n"])
                    if changed:
                        report.append(f"La versione attuale di {path.name} è stata conservata in {saved}")
                if e["backup"]:
                    _copy(Path(e["backup"]), path)
                    report.append(f"Ripristinato: {path}")
                else:
                    report.append(f"Annullata la creazione di: {path}")
            e["restored"] = True
        except Exception as error:
            report.append(f"NON ripristinato {path}: {error}")
        _write(task_id, items)
    return report or ["Nessuna modifica da annullare."]
