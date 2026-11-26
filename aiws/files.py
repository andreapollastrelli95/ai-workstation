"""Operazioni sui file: perimetro (sandbox), snapshot (rollback) e verifica."""
import ctypes
import os
import re
import shutil
import time
import zipfile
from ctypes import wintypes
from pathlib import Path

from . import safety
from .core import STOP, rollback
from .security import sandbox
from .tools.code_tools import check_syntax

EXECUTABLE = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".msi", ".scr", ".reg", ".lnk", ".com", ".hta", ".wsf"}
resolve = sandbox.resolve_path


def list_dir(path: str) -> str:
    p = resolve(path)
    items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    lines = []
    for x in items[:150]:
        if x.is_dir():
            lines.append(f"[cartella] {x.name}")
        else:
            st = x.stat()
            lines.append(f"{x.name} ({st.st_size} byte, {time.strftime('%d/%m/%Y', time.localtime(st.st_mtime))})")
    return f"{p} — {len(items)} elementi\n" + "\n".join(lines)


def search_files(path: str, pattern: str) -> str:
    root = resolve(path)
    needle = pattern.lower().strip("*")
    found, start = [], time.time()
    for base, dirs, names in os.walk(root):
        STOP.check()
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "AppData")]
        for n in names + dirs:
            if needle in n.lower() or (needle.startswith(".") and n.lower().endswith(needle)):
                found.append(os.path.join(base, n))
        if len(found) >= 60 or time.time() - start > 30:
            break
    return "\n".join(found[:60]) or "Nessun file trovato."


def read_file(path: str, start_line: int = 1, contains: str = "") -> str:
    p = resolve(path)
    suffix = p.suffix.lower()
    if p.stat().st_size > (20_000_000 if suffix == ".pdf" else 5_000_000):
        raise ValueError("File troppo grande.")
    if suffix == ".pdf":
        from . import documents
        text = documents.read_pdf(p)
    elif suffix in (".docx", ".xlsx", ".pptx", ".odt"):
        with zipfile.ZipFile(p) as z:
            wanted = [n for n in z.namelist() if re.search(r"(word/document|sharedStrings|slides/slide\d+|^content)\.?\w*\.xml$", n)]
            if sum(z.getinfo(n).file_size for n in wanted) > 20_000_000:
                raise ValueError("Documento troppo grande.")
            xml = " ".join(z.read(n).decode("utf-8", "replace") for n in wanted)
        text = re.sub(r"<[^>]+>", "", re.sub(r"</(w:p|a:p|si|text:p)>", "\n", xml))
    else:
        data = p.read_bytes()
        if b"\x00" in data[:4000] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
            raise ValueError("Formato binario non supportato (leggibili: testo, csv, json, docx, xlsx, pptx, odt).")
        encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        text = data.decode(encoding, "replace")
    lines = text.splitlines()
    if contains:
        picked = [f"{n}: {x}" for n, x in enumerate(lines, 1) if contains.lower() in x.lower()]
        return "\n".join(picked[:100]) or "Nessuna riga contiene il testo cercato."
    if start_line > 1:
        return f"(dalla riga {start_line} di {len(lines)})\n" + "\n".join(lines[start_line - 1:start_line + 199])
    return text


def write_file(path: str, content: str, append: bool = False) -> str:
    p = resolve(path)
    if p.suffix.lower() in EXECUTABLE:
        raise safety.Blocked("Non creo file eseguibili o script.")
    existed = p.exists()
    missing = [d for d in reversed(p.parents) if not d.exists()]
    for folder in missing:
        make_dir(str(folder))
    entry = rollback.snapshot("write", p)
    with open(p, "a" if append else "w", encoding="utf-8", newline="\r\n") as f:
        f.write(content)
    rollback.commit(entry)
    ok = content.replace("\r\n", "\n") in p.read_text(encoding="utf-8")
    note = check_syntax(p)
    return (f"{'Scritto e verificato' if ok else 'ATTENZIONE: verifica fallita'}: {p} ({p.stat().st_size} byte)."
            + (" Copia precedente salvata (annullabile)." if existed else "") + (f"\n{note}" if note else ""))


def make_dir(path: str) -> str:
    p = resolve(path)
    if p.is_dir():
        return f"Cartella pronta: {p}"
    if not p.parent.exists():
        make_dir(str(p.parent))
    entry = rollback.snapshot("mkdir", p)
    p.mkdir()
    rollback.commit(entry)
    return f"Cartella pronta: {p}"


def move_file(source: str, destination: str) -> str:
    src, dst = resolve(source), resolve(destination)
    if not src.exists():
        raise ValueError(f"Non esiste: {src}")
    if src in sandbox.allowed_roots():
        raise safety.Blocked("Non sposto una cartella principale.")
    if dst.is_dir():
        dst = resolve(str(dst / src.name))
    if dst.exists():
        raise ValueError(f"La destinazione esiste già, non sovrascrivo: {dst}")
    if dst.suffix.lower() in EXECUTABLE and src.suffix.lower() != dst.suffix.lower():
        raise safety.Blocked("Non trasformo file in eseguibili.")
    if not dst.parent.exists():
        make_dir(str(dst.parent))
    entry = rollback.snapshot("move", src, dst)
    shutil.move(str(src), str(dst))
    rollback.commit(entry)
    return f"Spostato: {src} -> {dst} (verifica: {'ok' if dst.exists() and not src.exists() else 'FALLITA'})"


class _FileOp(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR), ("fFlags", wintypes.WORD), ("fAbort", wintypes.BOOL),
                ("map", ctypes.c_void_p), ("title", wintypes.LPCWSTR)]


def delete_file(path: str) -> str:
    """Salva uno snapshot e sposta nel Cestino."""
    p = resolve(path)
    if p in sandbox.allowed_roots():
        raise safety.Blocked("Non elimino una cartella principale.")
    if not p.exists():
        raise ValueError(f"Non esiste: {p}")
    entry = rollback.snapshot("delete", p)
    op = _FileOp(None, 3, str(p) + "\0\0", None, 0x40 | 0x10 | 0x400 | 0x4000, False, None, None)
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if code or p.exists():
        raise RuntimeError(f"Eliminazione non riuscita (codice {code}).")
    rollback.commit(entry)
    return f"Spostato nel Cestino: {p} (annullabile anche con Rollback)"
