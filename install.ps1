# Installa o aggiorna AI Workstation per l'utente corrente (nessun privilegio di amministratore).
$ErrorActionPreference = 'Stop'
$src = $PSScriptRoot
$dst = "$env:LOCALAPPDATA\Programs\AI Workstation"
$roots = "$env:LOCALAPPDATA\Programs\Python\Python3*", "$env:ProgramFiles\Python3*"
$py = Get-ChildItem $roots -Directory -ErrorAction SilentlyContinue |
    Where-Object { (Test-Path "$($_.FullName)\pythonw.exe") -and $_.Name -match 'Python3(1[2-9]|[2-9]\d)' } |
    Sort-Object Name -Descending | Where-Object { $env:PROCESSOR_ARCHITECTURE -ne 'ARM64' -or $_.Name -like '*arm64' } |
    Select-Object -First 1 -ExpandProperty FullName
if (!$py) { throw "Installa Python 3.12 o successivo da https://www.python.org/downloads/windows/ (spunta 'tcl/tk') e riprova." }

# chiude l'istanza in esecuzione prima di aggiornare
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | ? { $_.CommandLine -like "*$dst*" } | % { Stop-Process -Id $_.ProcessId -Force -Confirm:$false }

if (Test-Path "$dst\aiws") {
    $bk = "$env:LOCALAPPDATA\AI Workstation\backups\app-$(Get-Date -Format yyyyMMdd-HHmmss)"
    New-Item -ItemType Directory -Force $bk | Out-Null
    Copy-Item "$dst\aiws", "$dst\web", "$dst\run.pyw" $bk -Recurse -Force
}
Get-ChildItem "$env:LOCALAPPDATA\AI Workstation\backups" -Directory -Filter 'app-*' -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -Skip 3 | Remove-Item -Recurse -Force -Confirm:$false
New-Item -ItemType Directory -Force "$dst\aiws", "$dst\web" | Out-Null
Remove-Item "$dst\aiws" -Recurse -Force -Confirm:$false
foreach ($f in Get-ChildItem "$src\aiws" -Recurse -Filter *.py) {
    $target = Join-Path "$dst\aiws" $f.FullName.Substring("$src\aiws".Length + 1)
    New-Item -ItemType Directory -Force (Split-Path $target) | Out-Null
    Copy-Item $f.FullName $target -Force
}
Copy-Item "$src\web\*" "$dst\web" -Force
# unica libreria esterna: comtypes (gratuita, puro Python). Senza, l'app funziona comunque ma più lenta.
if (!(Test-Path "$dst\vendor\comtypes")) {
    & "$py\python.exe" -m pip install --quiet --disable-pip-version-check --target "$dst\vendor" "comtypes==1.5.0"
    if ($LASTEXITCODE -ne 0) { Write-Warning "comtypes non installato: userò PowerShell (più lento)." }
    Remove-Item "$dst\vendor\bin" -Recurse -Force -ErrorAction SilentlyContinue
}
Copy-Item "$src\run.pyw" $dst -Force
& "$py\python.exe" "$src\make_icon.py" "$dst\aiws.ico"

$desktop = [Environment]::GetFolderPath('Desktop')
$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut("$desktop\AI Workstation.lnk")
$lnk.TargetPath = "$py\pythonw.exe"
$lnk.Arguments = "`"$dst\run.pyw`""
$lnk.WorkingDirectory = $dst
$lnk.IconLocation = "$dst\aiws.ico,0"
$lnk.Description = 'La tua intelligenza artificiale personale'
$lnk.Save()
if (Test-Path "$src\GUIDA_RAPIDA.txt") { Copy-Item "$src\GUIDA_RAPIDA.txt" "$desktop\AI Workstation $([char]0x2014) Guida rapida.txt" -Force }
"Installato in $dst"
