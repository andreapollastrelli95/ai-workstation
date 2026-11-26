"""PDF (lettura con renderer e OCR di Windows; creazione con Edge) e DOCX senza dipendenze. Più run_code."""
import html
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

from . import safety
from .browser import edge_path
from .core import DATA, STOP, powershell, rollback
from .security import sandbox

_PDF_OCR = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Data.Pdf.PdfDocument,Windows.Data.Pdf,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$ext=[System.WindowsRuntimeSystemExtensions].GetMethods()
$op=$ext | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | select -First 1
$act=$ext | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | select -First 1
function Wait-Op($o,$type){ $t=$op.MakeGenericMethod($type).Invoke($null,@($o)); $t.Wait(-1)|Out-Null; $t.Result }
$file=Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($a.path)) ([Windows.Storage.StorageFile])
$pdf=Wait-Op ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
"PDF di $($pdf.PageCount) pagine (testo ricavato con OCR: possibili piccoli errori)"
for($i=0; $i -lt [math]::Min([int]$pdf.PageCount,15); $i++){
  $page=$pdf.GetPage($i)
  $stream=New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
  $o=New-Object Windows.Data.Pdf.PdfPageRenderOptions; $o.DestinationWidth=1800
  $act.Invoke($null,@($page.RenderToStreamAsync($stream,$o))).Wait()
  $d=Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bmp=Wait-Op ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $r=Wait-Op ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
  "--- pagina $($i+1) ---"
  $r.Lines | % Text
  $stream.Dispose(); $page.Dispose()
}
"""


def read_pdf(path: Path) -> str:
    return powershell(_PDF_OCR, {"path": str(path)}, timeout=120)


def _blocks(markdown: str):
    """(tipo, testo): titoli, elenchi, righe di tabella, paragrafi."""
    for line in markdown.replace("\r\n", "\n").split("\n"):
        heading = re.match(r"^(#{1,3})\s+(.*)", line)
        if heading:
            yield f"h{len(heading.group(1))}", heading.group(2)
        elif re.match(r"^\s*[-*]\s+", line):
            yield "li", re.sub(r"^\s*[-*]\s+", "", line)
        elif line.strip().startswith("|"):
            if not re.match(r"^[\s|:-]+$", line):
                yield "tr", line.strip().strip("|")
        else:
            yield "p", line


def _runs(text: str):
    for part in re.split(r"(\*\*[^*]+\*\*)", text):
        if part:
            bold = part.startswith("**") and part.endswith("**")
            yield (part[2:-2] if bold else part), bold


def _clean(text: str) -> str:
    return html.escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text), quote=False)


def _docx(markdown: str, path: Path):
    sizes = {"h1": 32, "h2": 28, "h3": 24}
    body = []
    for kind, text in _blocks(markdown):
        if kind == "li":
            text = "• " + text
        if kind == "tr":
            text = "    ".join(c.strip() for c in text.split("|"))
        runs = ""
        for chunk, bold in _runs(text):
            props = ("<w:b/>" if bold or kind in sizes else "") + (f'<w:sz w:val="{sizes[kind]}"/>' if kind in sizes else "")
            runs += f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{_clean(chunk)}</w:t></w:r>'
        body.append(f"<w:p>{runs}</w:p>")
    ns = "http://schemas.openxmlformats.org/"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", f'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="{ns}package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{ns}package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="{ns}officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{ns}wordprocessingml/2006/main">'
                   f'<w:body>{"".join(body)}</w:body></w:document>')


def _pdf(markdown: str, path: Path):
    parts = []
    for kind, text in _blocks(markdown):
        inner = "".join(f"<b>{_clean(c)}</b>" if bold else _clean(c) for c, bold in _runs(text))
        if kind == "tr":
            parts.append("<table><tr>" + "".join(f"<td>{_clean(c.strip())}</td>" for c in text.split("|")) + "</tr></table>")
        elif kind == "li":
            parts.append(f"<div style='margin-left:1.5em'>• {inner}</div>")
        else:
            parts.append(f"<{kind}>{inner}</{kind}>" if inner else "<br>")
    page = ("<!doctype html><meta charset='utf-8'><meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'\">"
            "<style>body{font:11pt 'Segoe UI';margin:0}p{margin:.2em 0}table{width:100%;table-layout:fixed;border-collapse:collapse}td{border:1px solid #999;padding:3px}</style>"
            + "".join(parts))
    work = Path(tempfile.mkdtemp(prefix="aiws-pdf-"))
    try:
        (work / "doc.html").write_text(page, encoding="utf-8")
        sandbox.run_process([edge_path(), "--headless=new", "--disable-gpu", f"--user-data-dir={work / 'profile'}",
                             "--no-pdf-header-footer", f"--print-to-pdf={work / 'doc.pdf'}", (work / "doc.html").as_uri()],
                            timeout=60, memory_mb=4096)
        # Edge può uscire subito e finire di scrivere dopo: si attende che il file sia completo
        out = work / "doc.pdf"
        for _ in range(60):
            if out.exists() and out.read_bytes().rstrip().endswith(b"%%EOF"):
                break
            STOP.sleep(0.5)
        else:
            raise RuntimeError("Edge non ha creato il PDF.")
        shutil.copyfile(out, path)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def write_document(path: str, content: str) -> str:
    p = sandbox.resolve_path(path)
    suffix = p.suffix.lower()
    if suffix not in (".docx", ".pdf"):
        raise ValueError("write_document crea solo .docx o .pdf (per altri formati usa write_file).")
    p.parent.mkdir(parents=True, exist_ok=True)
    existed = p.exists()
    entry = rollback.snapshot("write", p)
    (_docx if suffix == ".docx" else _pdf)(content, p)
    rollback.commit(entry)
    return f"Documento creato: {p} ({p.stat().st_size} byte)." + (" Copia precedente salvata (annullabile)." if existed else "")


def export_result(title: str, content: str, kind: str) -> Path:
    """Salva in Documenti/AI Workstation con un nome libero; snapshot e perimetro come per l'agente."""
    if kind not in ("docx", "pdf", "md"):
        raise ValueError("Formato non valido.")
    if not content.strip():
        raise ValueError("Non c'è nulla da salvare.")
    roots = sandbox.allowed_roots()
    base = next((r for r in roots if r.name.lower() in ("documents", "documenti")), roots[0])
    name = " ".join(re.sub(r"[^\w -]", " ", title).split())[:60].strip() or "Risultato"
    for n in range(1, 1000):
        target = base / "AI Workstation" / f"{name}{'' if n == 1 else f' ({n})'}.{kind}"
        if not target.exists():
            break
    target = sandbox.resolve_path(str(target))
    if kind == "md":
        from . import files
        files.write_file(str(target), content)
    else:
        write_document(str(target), content)
    return target


# --- esecuzione di codice del progetto -------------------------------------------------------------
MODULES_ALLOWED = ("unittest", "pytest", "py_compile")
TEST_FLAGS = ("-v", "-q", "-s", "-p", "-t", "-f", "-k")


def check_run(cwd: str, program: str, args: list) -> tuple:
    """Valida il comando senza eseguirlo. Restituisce (riga di comando, file principale o None)."""
    folder = sandbox.resolve_path(cwd)
    if not folder.is_dir():
        raise ValueError("La cartella di lavoro non esiste.")
    args = [str(a) for a in args]
    if program not in ("python", "node"):
        raise safety.Blocked("Si possono eseguire solo python e node.")
    if not args:
        raise ValueError("Indica il file da eseguire o '-m unittest'.")
    script = None
    if program == "python" and args[0] == "-m":
        if len(args) < 2 or args[1] not in MODULES_ALLOWED:
            raise safety.Blocked("Con -m sono consentiti solo " + ", ".join(MODULES_ALLOWED) + " (nessuna installazione).")
    elif program == "node" and args[0] in ("--test", "--check"):
        pass
    elif args[0].startswith("-"):
        raise safety.Blocked("Codice in linea e opzioni dell'interprete non sono consentiti: scrivi un file ed eseguilo.")
    else:
        script = sandbox.resolve_path(str(folder / args[0]))
        if folder not in script.parents or not script.is_file():
            raise ValueError("Il file da eseguire deve esistere dentro la cartella del progetto.")
    if script is None and any(x.startswith("-") and x not in TEST_FLAGS for x in args[2 if args[0] == "-m" else 1:]):
        raise safety.Blocked("Opzione non consentita per l'esecuzione dei test.")
    if program == "node" and script is None and any(x.startswith("-") for x in args[1:]):
        raise safety.Blocked("Opzione di node non consentita.")
    for extra in args[1:]:  # nessun argomento può puntare fuori dal progetto
        if ".." in extra or re.search(r"[a-zA-Z]:[\\/]|^[\\/]|=.*[\\/]|^-\w[\\/]", extra):
            raise safety.Blocked("Gli argomenti non possono indicare percorsi fuori dal progetto.")
    if program == "python":
        exe = str(Path(sys.executable).with_name("python.exe"))
        line = [exe, "-E", "-s", "-B", *args]
    else:
        exe = shutil.which("node")
        if not exe:
            raise ValueError("Node.js non è installato.")
        line = [exe, *args]
    return line, script


def run_code(cwd: str, program: str, args: list) -> str:
    line, _ = check_run(cwd, program, args)
    code, out, err = sandbox.run_process(line, cwd=cwd, timeout=60, env={"PYTHONIOENCODING": "utf-8"}, memory_mb=1024)
    return f"Codice di uscita: {code}\n--- output ---\n{out[-4000:]}\n--- errori ---\n{err[-4000:]}"
