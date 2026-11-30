"""Finestre, tastiera, mouse, UI Automation, screenshot/OCR e informazioni di sistema."""
import ctypes
import os
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path

from . import safety, uia
from .core import DATA, STOP, Stopped, log, powershell
from .security import sandbox

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
user32.GetForegroundWindow.restype = wintypes.HWND
kernel32.OpenProcess.restype = wintypes.HANDLE


def _process_name(pid: int) -> str:
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return "?"
    buf = ctypes.create_unicode_buffer(520)
    size = wintypes.DWORD(520)
    ok = kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, buf, ctypes.byref(size))
    kernel32.CloseHandle(wintypes.HANDLE(handle))
    return Path(buf.value).stem if ok else "?"


def _info(hwnd) -> dict:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return {"id": int(hwnd or 0), "title": buf.value, "process": _process_name(pid.value), "pid": pid.value}


def windows() -> list:
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd):
            cloaked = wintypes.DWORD()
            ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(cloaked), 4)
            info = _info(hwnd)
            if not cloaked.value and info["title"] != "Program Manager":
                found.append(info)
        return True

    user32.EnumWindows(visit, 0)
    return found


def foreground() -> dict:
    return _info(user32.GetForegroundWindow())


def find_window(window: str) -> dict:
    """Trova per id numerico o parte del titolo/nome processo."""
    items = windows()
    text = str(window).strip().lower()
    match = [w for w in items if str(w["id"]) == text] or \
            [w for w in items if text in w["title"].lower()] or \
            [w for w in items if text == w["process"].lower()]
    if not match or not text:
        raise ValueError(f"Nessuna finestra corrisponde a '{window}'. Aperte: "
                         + "; ".join(f"{w['title']} [{w['process']}]" for w in items[:15]))
    return match[0]


def focus(window: str) -> dict:
    target = find_window(window)
    safety.check_window(target["title"], target["process"])
    for _ in range(5):
        STOP.check()
        if foreground()["id"] == target["id"]:
            return target
        bring_to_front(target["id"])
        STOP.sleep(0.12)
    if foreground()["id"] == target["id"]:
        return target
    raise RuntimeError(f"Windows non consente di portare in primo piano '{target['title']}'.")


def bring_to_front(window_id: int):
    """Porta avanti una finestra senza premere Alt (che aprirebbe i menu e farebbe perdere i tasti)."""
    hwnd = wintypes.HWND(window_id)
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    empty = _Input(0)  # evento mouse nullo: concede il diritto di cambiare finestra attiva
    user32.SendInput(1, ctypes.byref(empty), ctypes.sizeof(empty))
    mine = kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    user32.AttachThreadInput(mine, other, True)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    user32.AttachThreadInput(mine, other, False)


# --- tastiera e mouse ----------------------------------------------------------------------------
class _KeyInput(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _MouseInput(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _Union(ctypes.Union):
    _fields_ = [("ki", _KeyInput), ("mi", _MouseInput)]


class _Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _Union)]


def _send(vk=0, scan=0, flags=0):
    item = _Input(1, _Union(ki=_KeyInput(vk, scan, flags, 0, 0)))
    if user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(item)) != 1:
        raise RuntimeError("Windows ha rifiutato l'input (finestra con privilegi elevati o schermo bloccato).")


VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "enter": 0x0D, "tab": 0x09, "esc": 0x1B,
      "backspace": 0x08, "delete": 0x2E, "space": 0x20, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
      "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, **{f"f{i}": 0x6F + i for i in range(1, 13)}}


def parse_keys(keys: str) -> list:
    parts = [p.strip().lower() for p in keys.split("+") if p.strip()]
    if not parts:
        raise ValueError("Nessun tasto indicato")
    if "win" in parts:
        raise safety.Blocked("Le scorciatoie con il tasto Windows sono vietate; usa open_app.")
    if {"ctrl", "alt"} <= set(parts):
        raise safety.Blocked("Le combinazioni Ctrl+Alt sono riservate.")
    codes = []
    for p in parts:
        if p in VK:
            codes.append(VK[p])
        elif len(p) == 1 and p.isalnum():
            codes.append(ord(p.upper()))
        else:
            raise ValueError(f"Tasto sconosciuto: {p}")
    return codes


def press_keys(window: str, keys: str) -> str:
    codes = parse_keys(keys)
    target = focus(window)
    for c in codes:
        _send(vk=c)
    for c in reversed(codes):
        _send(vk=c, flags=2)
    STOP.sleep(0.2)
    return f"Premuto {keys} in '{target['title']}'. Finestra attiva ora: '{foreground()['title']}'"


def _clipboard(new: str | None = None):
    """Senza argomento legge: testo, '' se vuoti, None se contengono altro (immagini, file). Con argomento scrive."""
    k = kernel32
    k.GlobalAlloc.restype = k.GlobalLock.restype = user32.GetClipboardData.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    for _ in range(20):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("Appunti occupati da un altro programma.")
    try:
        if new is None:
            handle = user32.GetClipboardData(13)
            if not handle:
                return None if user32.CountClipboardFormats() else ""
            value = ctypes.wstring_at(k.GlobalLock(handle))
            k.GlobalUnlock(handle)
            return value
        data = (new + "\0").encode("utf-16-le")
        handle = k.GlobalAlloc(2, len(data))
        ctypes.memmove(k.GlobalLock(handle), data, len(data))
        k.GlobalUnlock(handle)
        user32.EmptyClipboard()
        if new:
            user32.SetClipboardData(13, handle)
    finally:
        user32.CloseClipboard()


def _type_slowly(target: dict, text: str):
    for i, ch in enumerate(text):
        STOP.check()
        if i % 20 == 0 and foreground()["id"] != target["id"]:
            raise RuntimeError("La finestra attiva è cambiata: scrittura interrotta per sicurezza.")
        if ch == "\n":
            _send(vk=0x0D)
            _send(vk=0x0D, flags=2)
        else:
            data = ch.encode("utf-16-le")
            for j in range(0, len(data), 2):
                unit = int.from_bytes(data[j:j + 2], "little")
                _send(scan=unit, flags=4)
                _send(scan=unit, flags=6)
        time.sleep(0.04)


def type_text(window: str, text: str) -> str:
    target = focus(window)
    text = text.replace("\r\n", "\n")
    STOP.sleep(0.25)  # le app appena aperte perdono i primi tasti
    previous = _clipboard()
    if previous is None:  # non distruggo immagini o file negli appunti
        _type_slowly(target, text)
    else:
        _clipboard(text.replace("\n", "\r\n"))
        try:
            STOP.check()
            if foreground()["id"] != target["id"]:
                raise RuntimeError("La finestra attiva è cambiata: scrittura annullata per sicurezza.")
            for vk, flags in ((0x11, 0), (0x56, 0), (0x56, 2), (0x11, 2)):
                _send(vk=vk, flags=flags)
            time.sleep(0.3)  # l'app legge gli appunti prima che li ripristini
        finally:
            _clipboard(previous)
    wanted = " ".join(text.split())[:300]
    for _ in range(8):  # si controlla subito e si riprova: niente attese inutili
        STOP.sleep(0.15)
        content = read_window(str(target["id"]))
        verified = wanted in " ".join(content.split())
        if verified:
            break
    return (f"VERIFICA: testo {'PRESENTE' if verified else 'NON trovato'} nella finestra '{foreground()['title']}'.\n"
            f"Contenuto letto:\n{content[:1500]}")


def click_at(window: str, x: int, y: int) -> str:
    target = focus(window)
    rect = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(target["id"]), ctypes.byref(rect))
    if not (rect.left <= x < rect.right and rect.top <= y < rect.bottom):
        raise ValueError(f"Il punto è fuori dalla finestra ({rect.left},{rect.top})-({rect.right},{rect.bottom})")
    STOP.check()
    user32.SetCursorPos(int(x), int(y))
    user32.mouse_event(2, 0, 0, 0, 0)
    user32.mouse_event(4, 0, 0, 0, 0)
    STOP.sleep(0.6)
    return f"Clic eseguito. Finestra attiva: '{foreground()['title']}'. Verifica il risultato."


def close_window(window: str) -> str:
    target = find_window(window)
    safety.check_window(target["title"], target["process"])
    if target["process"].lower() in ("explorer", "dwm", "winlogon") and "esplora" not in target["title"].lower():
        raise safety.Blocked("Processo di sistema critico.")
    user32.PostMessageW(wintypes.HWND(target["id"]), 0x0010, 0, 0)
    STOP.sleep(1.5)
    still = any(w["id"] == target["id"] for w in windows())
    return "La finestra è ancora aperta (forse chiede di salvare)." if still else "Finestra chiusa."


# --- UI Automation -------------------------------------------------------------------------------
_UIA = r"""
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root=[System.Windows.Automation.AutomationElement]::FromHandle([IntPtr][long]$a.id)
$all=$root.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
"""


def read_window(window: str) -> str:
    target = find_window(window)
    safety.check_window(target["title"], target["process"])
    if uia.available():
        try:
            return uia.read(target["id"]) or "Nessun elemento leggibile: prova read_screen (OCR)."
        except Stopped:
            raise
        except Exception as e:
            log.warning("lettura interna non riuscita, uso PowerShell: %r", e)
    script = _UIA + r"""
$n=0
$all=@($all) | sort { try{ if($_.Current.ControlType.ProgrammaticName -match 'Document|Edit'){0}else{1} }catch{1} }
foreach($el in $all){
  if($n -ge 120){break}
  try{
    $c=$el.Current; if($c.IsOffscreen){continue}
    $type=$c.ControlType.ProgrammaticName -replace 'ControlType\.',''
    if($c.IsPassword){ "$type | (campo password: non letto)"; continue }
    $v='';$p=$null
    if($el.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern,[ref]$p)){ $v=$p.DocumentRange.GetText(3000) }
    elseif($el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern,[ref]$p)){ $v=$p.Current.Value }
    if($c.Name -or $v){ $n++; "$type | $($c.Name)" + $(if($v){" = $v"}) }
  }catch{}
}
"""
    out = powershell(script, {"id": target["id"]}, timeout=45)
    return out or "Nessun elemento leggibile: prova read_screen (OCR)."


def click_element(window: str, name: str) -> str:
    target = focus(window)
    if uia.available():
        for attempt in range(12):  # le app appena aperte popolano i controlli con ritardo
            try:
                done = uia.activate(target["id"], name)
            except Stopped:
                raise
            except Exception as e:
                log.warning("clic interno non riuscito: %r", e)
                done = None
            if done:
                STOP.sleep(0.12)
                return done + f". Finestra attiva: '{foreground()['title']}'"
            STOP.sleep(0.25)
        try:
            available = "; ".join(uia.names(target["id"]))
        except Exception:
            available = "(usa read_window)"
        raise ValueError(f"Elemento '{name}' non trovato. Nomi disponibili: {available}")
    script = _UIA + r"""
$hits=@($all | ? { try{ $_.Current.Name -eq $a.name }catch{$false} })
if(!$hits){ $hits=@($all | ? { try{ $_.Current.Name -and $_.Current.Name.ToLower().Contains($a.name.ToLower()) }catch{$false} }) }
if(!$hits){ "NON TROVATO"; exit }
$el=$hits[0];$p=$null
if($el.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern,[ref]$p)){$p.Invoke()}
elseif($el.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern,[ref]$p)){$p.Select()}
elseif($el.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern,[ref]$p)){$p.Toggle()}
elseif($el.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern,[ref]$p)){$p.Expand()}
else{ $el.SetFocus(); "SOLO FOCUS: $($el.Current.Name)"; exit }
"ATTIVATO: $($el.Current.Name)"
"""
    for attempt in range(3):  # le app appena aperte popolano i controlli con ritardo
        out = powershell(script, {"id": target["id"], "name": name}, timeout=45)
        if not out.startswith("NON TROVATO"):
            break
        STOP.sleep(1.5)
    if out.startswith("NON TROVATO"):
        raise ValueError(f"Elemento '{name}' non trovato. Usa read_window per vedere i nomi.")
    STOP.sleep(0.7)
    return out + f". Finestra attiva: '{foreground()['title']}'"


# --- schermo -------------------------------------------------------------------------------------
_SHOT = r"""
Add-Type -AssemblyName System.Drawing,System.Windows.Forms
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$b=[System.Windows.Forms.SystemInformation]::VirtualScreen
$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height
$g=[System.Drawing.Graphics]::FromImage($bmp); $g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size)
$bmp.Save($a.path,[System.Drawing.Imaging.ImageFormat]::Png); $g.Dispose(); $bmp.Dispose()
"""
_OCR = r"""
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$m=[System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | select -First 1
function Wait-Op($op,$type){ $t=$m.MakeGenericMethod($type).Invoke($null,@($op)); $t.Wait(-1)|Out-Null; $t.Result }
$f=Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($a.path)) ([Windows.Storage.StorageFile])
$s=Wait-Op ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$d=Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
$sb=Wait-Op ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$r=Wait-Op ([Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages().RecognizeAsync($sb)) ([Windows.Media.Ocr.OcrResult])
foreach($l in $r.Lines){ $w=$l.Words[0].BoundingRect; "[$([int]$w.X),$([int]$w.Y)] $($l.Text)" }
$s.Dispose()
"""


def screenshot() -> Path:
    secrets = ("keepass", "keepassxc", "1password", "bitwarden", "credentialuibroker")
    for w in windows():
        if (safety.sensitive_window(w["title"], w["process"]) or w["process"].lower() in secrets) \
                and not user32.IsIconic(wintypes.HWND(w["id"])):
            raise safety.Blocked(f"È visibile una finestra sensibile ('{w['title']}'): niente screenshot.")
    path = DATA / "screens" / "ultimo.png"
    powershell(_SHOT, {"path": str(path)}, timeout=30)
    return path


_SHRINK = r"""
Add-Type -AssemblyName System.Drawing
$bmp=New-Object System.Drawing.Bitmap $a.w,$a.h
$g=[System.Drawing.Graphics]::FromImage($bmp); $g.CopyFromScreen($a.x,$a.y,0,0,$bmp.Size); $g.Dispose()
$k=[math]::Min(1.0, 1280.0/[math]::Max($a.w,$a.h))
$small=New-Object System.Drawing.Bitmap ([int]($a.w*$k)),([int]($a.h*$k))
$g=[System.Drawing.Graphics]::FromImage($small); $g.InterpolationMode='HighQualityBicubic'; $g.DrawImage($bmp,0,0,$small.Width,$small.Height); $g.Dispose()
$codec=[System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | ? MimeType -eq 'image/jpeg'
$p=New-Object System.Drawing.Imaging.EncoderParameters 1
$p.Param[0]=New-Object System.Drawing.Imaging.EncoderParameter ([System.Drawing.Imaging.Encoder]::Quality),([long]75)
$small.Save($a.path,$codec,$p); "$($small.Width)x$($small.Height)"
$bmp.Dispose(); $small.Dispose()
"""


def capture_window(window: str) -> tuple:
    """Solo la finestra richiesta, ridotta a 1280 px (JPEG). Restituisce (percorso, 'LxA', rettangolo)."""
    target = focus(window)
    STOP.sleep(0.4)
    safety.check_window(target["title"], target["process"])
    rect = wintypes.RECT()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(target["id"]), 9, ctypes.byref(rect), ctypes.sizeof(rect))
    path = DATA / "screens" / "finestra.jpg"
    size = powershell(_SHRINK, {"x": rect.left, "y": rect.top, "w": max(1, rect.right - rect.left),
                                "h": max(1, rect.bottom - rect.top), "path": str(path)}, timeout=30)
    return path, size, (rect.left, rect.top, rect.right, rect.bottom)


def read_screen() -> str:
    path = screenshot()
    lines = powershell(_SHOT.split("$b=")[0] + _OCR, {"path": str(path)}, timeout=60)
    active = foreground()
    return (f"Finestra attiva: {active['title']} [{active['process']}]\nTesto sullo schermo (coordinate x,y):\n"
            + (lines or "(nessun testo riconosciuto)"))


# --- sistema -------------------------------------------------------------------------------------
_SYSTEM = {
    "panoramica": r"""
$os=Get-CimInstance Win32_OperatingSystem; $cpu=Get-CimInstance Win32_Processor | select -First 1; $cs=Get-CimInstance Win32_ComputerSystem
"PC: $($cs.Manufacturer) $($cs.Model)"; "Windows: $($os.Caption) $($os.Version) $($os.OSArchitecture)"
"CPU: $($cpu.Name), $($cpu.NumberOfLogicalProcessors) thread, carico attuale $($cpu.LoadPercentage)%"
"RAM: totale $([math]::Round($os.TotalVisibleMemorySize/1MB,1)) GB, libera $([math]::Round($os.FreePhysicalMemory/1MB,1)) GB"
"Acceso da: $([int]((Get-Date)-$os.LastBootUpTime).TotalHours) ore"
Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | % { "Disco $($_.DeviceID) totale $([math]::Round($_.Size/1GB)) GB, libero $([math]::Round($_.FreeSpace/1GB)) GB" }
Get-PhysicalDisk | % { "Unita fisica: $($_.FriendlyName) $($_.MediaType) salute=$($_.HealthStatus)" }
$bat=Get-CimInstance Win32_Battery; if($bat){"Batteria: $($bat.EstimatedChargeRemaining)%"}
$bad=@(Get-CimInstance Win32_PnPEntity -Filter 'ConfigManagerErrorCode <> 0'); "Dispositivi con errori: $($bad.Count) $(($bad | select -First 5 -Expand Name) -join ', ')"
""",
    "processi": r"""
$c=(Get-CimInstance Win32_ComputerSystem).NumberOfLogicalProcessors
"Primi processi per CPU (percentuale istantanea):"
Get-CimInstance Win32_PerfFormattedData_PerfProc_Process | ? { $_.Name -notin '_Total','Idle' } | sort PercentProcessorTime -desc | select -first 8 | % { "  $($_.Name): $([math]::Round($_.PercentProcessorTime/$c))%" }
"Primi processi per memoria (sommati per nome):"
Get-Process | group ProcessName | % { [pscustomobject]@{n=$_.Name;mb=[math]::Round(($_.Group|measure WorkingSet64 -sum).Sum/1MB)} } | sort mb -desc | select -first 8 | % { "  $($_.n): $($_.mb) MB" }
""",
    "rete": r"""
Get-NetAdapter | ? Status -eq 'Up' | % { "Scheda attiva: $($_.Name) ($($_.InterfaceDescription)) $($_.LinkSpeed)" }
Get-NetConnectionProfile | % { "Profilo: $($_.Name) connettivita IPv4=$($_.IPv4Connectivity)" }
foreach($t in '1.1.1.1','8.8.8.8'){ $r=Test-Connection $t -Count 2 -EA SilentlyContinue; if($r){"Ping ${t}: $([int]($r|measure ResponseTime -average).Average) ms"}else{"Ping ${t}: nessuna risposta"} }
try{ $null=Resolve-DnsName www.microsoft.com -EA Stop; "DNS: funziona" }catch{ "DNS: ERRORE $($_.Exception.Message)" }
""",
    "stampanti": r"""
$err=@{0='sconosciuto';1='altro';2='nessun errore';3='carta in esaurimento';4='carta esaurita';5='toner basso';6='toner esaurito';7='sportello aperto';8='inceppamento';9='non in linea';10='richiede assistenza';11='vassoio pieno'}
"Servizio spooler: $((Get-Service Spooler).Status)"
Get-CimInstance Win32_Printer | % {
 $virt = $_.Name -match 'PDF|OneNote|XPS|Fax'
 "Stampante: $($_.Name) | predefinita=$($_.Default) | virtuale=$virt | fisicaNonRaggiungibile=$($_.WorkOffline) | stato=$((Get-Printer -Name $_.Name).PrinterStatus) | errore rilevato=$($err[[int]$_.DetectedErrorState]) | porta=$($_.PortName)"
 $j=@(Get-PrintJob -PrinterName $_.Name -EA SilentlyContinue); if($j.Count){ "  documenti in coda: $($j.Count) -> $(($j|select -first 3 | % {"$($_.DocumentName) [$($_.JobStatus)]"}) -join '; ')" }
 $port=Get-PrinterPort -Name $_.PortName -EA SilentlyContinue
 if($port.PrinterHostAddress){ "  indirizzo $($port.PrinterHostAddress): raggiungibile=$(Test-Connection $port.PrinterHostAddress -Count 1 -Quiet)" }
}
""",
    "errori_recenti": r"""
$e=Get-WinEvent -FilterHashtable @{LogName='System','Application';Level=1,2;StartTime=(Get-Date).AddDays(-1)} -MaxEvents 200 -EA SilentlyContinue
"Errori nelle ultime 24 ore: $(@($e).Count)"
$e | group ProviderName,Id | sort Count -desc | select -first 8 | % { $m=("$($_.Group[0].Message)" -split "`n")[0]; "  $($_.Count)x $($_.Group[0].ProviderName) (id $($_.Group[0].Id)): $($m.Substring(0,[math]::Min(160,$m.Length)))" }
""",
    "applicazioni": r"""
Get-StartApps | sort Name | % Name
""",
}


def system_info(category: str) -> str:
    if category not in _SYSTEM:
        raise ValueError("Categorie valide: " + ", ".join(_SYSTEM))
    return powershell(_SYSTEM[category], timeout=90)


def services(filter: str = "") -> str:
    return powershell(
        "$s=Get-Service | ? { !$a.f -or $_.Name -like \"*$($a.f)*\" -or $_.DisplayName -like \"*$($a.f)*\" };"
        "if(!$a.f){ $s=Get-CimInstance Win32_Service | ? { $_.StartMode -eq 'Auto' -and $_.State -ne 'Running' } | % { \"Automatico ma fermo: $($_.Name) ($($_.DisplayName))\" }; $s } "
        "else { $s | select -first 25 | % { \"$($_.Name) ($($_.DisplayName)): $($_.Status), avvio $($_.StartType)\" } }",
        {"f": filter}) or "Nessun servizio trovato."


def service_control(name: str, action: str) -> str:
    if action not in ("Start", "Stop", "Restart"):
        raise ValueError("action: Start, Stop o Restart")
    if name.lower() in ("windefend", "mpssvc", "wscsvc", "securityhealthservice", "bfe", "wdnissvc", "sense") and action != "Start":
        raise safety.Blocked("Non posso fermare servizi di protezione.")
    return powershell(f"try{{ {action}-Service -Name $a.n -EA Stop; \"Stato: $((Get-Service -Name $a.n).Status)\" }}"
                      "catch{ \"NON RIUSCITO (possono servire privilegi di amministratore): $($_.Exception.Message)\" }",
                      {"n": name})


ALIASES = {"blocco note": "notepad.exe", "notepad": "notepad.exe", "calcolatrice": "calc.exe",
           "esplora file": "explorer.exe", "paint": "mspaint.exe", "impostazioni": "ms-settings:",
           "task manager": "taskmgr.exe", "gestione attività": "taskmgr.exe"}


def open_app(name: str) -> str:
    if safety.FORBIDDEN_APPS.search(name):
        raise safety.Blocked(f"Aprire '{name}' non è consentito (terminali, registro, gestori password).")
    if safety.SENSITIVE_TITLE.search(name):
        raise safety.Blocked("Applicazione sensibile: aprila manualmente.")
    before = {w["id"] for w in windows()}
    target = ALIASES.get(name.strip().lower())
    if target:  # avvio diretto, senza PowerShell
        if target.endswith(":"):
            os.startfile(target)
        else:
            subprocess.Popen([target], env=sandbox.clean_env())
    else:
        low = name.strip().lower()
        hit = _find_app(low)
        if not hit:
            _APPS.clear()  # forse installata dopo l'avvio
            hit = _find_app(low)
        if not hit:
            raise ValueError(f"Applicazione '{name}' non trovata. Usa system_info categoria applicazioni.")
        if safety.FORBIDDEN_APPS.search(hit[0]):
            raise safety.Blocked("Applicazione vietata.")
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + hit[1]], env=sandbox.clean_env())
    for _ in range(80):
        STOP.sleep(0.1)
        new = _opened(before)
        if new:
            _settle(new[0]["id"])
            new = _opened(before) or new
            return "Aperta. Nuova finestra: " + "; ".join(f"id={w['id']} '{w['title']}' [{w['process']}]" for w in new[:3])
    return "Avviata, ma non vedo una nuova finestra (forse era già aperta). Usa list_windows."


_APPS = []


def _find_app(low: str):
    apps = _start_apps()
    return next((x for x in apps if x[0].lower() == low), None) or next((x for x in apps if low in x[0].lower()), None)


def known_app(name: str) -> bool:
    """Nome esatto di un'applicazione apribile (per i comandi diretti, senza AI)."""
    low = name.strip().lower()
    if safety.FORBIDDEN_APPS.search(low) or safety.SENSITIVE_TITLE.search(low):
        return False
    return low in ALIASES or any(x[0].lower() == low for x in _start_apps())


def prewarm_apps():
    """Legge l'elenco delle app in anticipo (qualche secondo), senza far aspettare la prima richiesta."""
    def load():
        try:
            _start_apps()
        except Exception as e:
            log.warning("elenco applicazioni non letto: %r", e)
    threading.Thread(target=load, daemon=True).start()


def _start_apps() -> list:
    """[(nome, id)] delle applicazioni installate, letto una volta sola."""
    if not _APPS:
        out = powershell('Get-StartApps | % { "$($_.Name)`t$($_.AppID)" }', timeout=60, stoppable=False)
        _APPS[:] = (tuple(line.split("\t", 1)) for line in out.splitlines() if "\t" in line)
    return _APPS


def _opened(before: set) -> list:
    """Finestre comparse dopo l'avvio, esclusa quella di STOP di AI Workstation."""
    return [w for w in windows() if w["id"] not in before and w["title"] != "AI Workstation STOP"]


def _settle(window_id: int):
    """Attende che i controlli della nuova finestra smettano di cambiare (al massimo 2,5 s)."""
    if not uia.available():
        STOP.sleep(1)
        return
    previous = -1
    for _ in range(16):
        STOP.sleep(0.15)
        try:
            size = len(uia.read(window_id, 40))
        except Exception:
            size = -1
        if size > 20 and size == previous:
            return
        previous = size
