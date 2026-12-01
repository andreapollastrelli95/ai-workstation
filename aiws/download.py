"""Scaricamento controllato di un file: solo web pubblico, solo cartelle autorizzate, mai sovrascrivere, mai programmi."""
import hashlib
import ipaddress
import socket
import urllib.request
from urllib.parse import urlsplit

from . import files, safety
from .core import STOP, rollback

MAX_BYTES = 200_000_000
# programmi, installer e script: per ora non si scaricano (l'installazione controllata è una fase successiva)
RISKY = files.EXECUTABLE | {".js", ".jse", ".vbe", ".jar", ".appx", ".msix", ".appxbundle", ".msixbundle", ".dll",
                            ".sys", ".cpl", ".pif", ".gadget", ".iso", ".img", ".vhd", ".vhdx", ".psm1", ".sh"}


def _public(url: str) -> str:
    """Rifiuta indirizzi vietati, o che portano a questo PC e alla rete di casa."""
    url = safety.check_url(url)
    host = urlsplit(url).hostname or ""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError as e:
        raise ValueError(f"Indirizzo non raggiungibile: {host} ({e})")
    if any(not ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        raise safety.Blocked("Non scarico da indirizzi del PC o della rete locale.")
    return url


class _Checked(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _public(newurl)  # ogni passaggio viene ricontrollato
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _target(path: str):
    target = files.resolve(path)
    if target.suffix.lower() in RISKY or not target.suffix:
        raise safety.Blocked("Non scarico programmi, installer, script o file senza estensione.")
    if target.exists():
        raise ValueError(f"Esiste già, non sovrascrivo: {target}")
    if not target.parent.is_dir():
        raise ValueError(f"La cartella di destinazione non esiste: {target.parent}")
    return target


def download(url: str, path: str) -> str:
    target = _target(path)
    url = _public(url)
    partial = target.with_name(target.name + ".parziale")
    if partial.exists():
        raise ValueError(f"C'è già uno scaricamento lasciato a metà: {partial}")
    opener = urllib.request.build_opener(_Checked)
    digest, size = hashlib.sha256(), 0
    try:
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "AIWorkstation"}), timeout=30) as response, \
                open(partial, "xb") as out:
            while chunk := response.read(65536):
                STOP.check()
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("File troppo grande (oltre 200 MB).")
                if size == len(chunk) and chunk[:2] == b"MZ":
                    raise safety.Blocked("Il contenuto è un programma Windows, qualunque sia il nome: non lo salvo.")
                digest.update(chunk)
                out.write(chunk)
        if not size:
            raise ValueError("Il sito ha restituito un file vuoto.")
        entry = rollback.snapshot("write", target)
        partial.rename(target)
        rollback.commit(entry)
    finally:
        partial.unlink(missing_ok=True)
    try:  # come il browser: Windows saprà che viene da Internet
        with open(f"{target}:Zone.Identifier", "w", encoding="ascii", errors="replace") as mark:
            mark.write(f"[ZoneTransfer]\r\nZoneId=3\r\nHostUrl={url.split('?')[0]}\r\n")
    except OSError:
        pass
    return f"Scaricato: {target} ({size} byte, SHA-256 {digest.hexdigest()[:16]}…). Annullabile con Rollback."
