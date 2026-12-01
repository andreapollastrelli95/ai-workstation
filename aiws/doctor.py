"""PC Doctor: raccolta di sola lettura (script fisso) e regole scritte qui. Senza AI: i dati restano sul PC."""
import json

from .core import powershell

SCRIPT = r"""
$ErrorActionPreference='Stop'
$r=@{}
function Grab($name,[scriptblock]$block){ try { $r[$name]=@(& $block) } catch { $r["no_$name"]=$true } }
Grab 'disks' { Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ? Size | % { @{name=$_.DeviceID; size=[double]$_.Size; free=[double]$_.FreeSpace} } }
Grab 'memory' { $o=Get-CimInstance Win32_OperatingSystem; @{total=[double]$o.TotalVisibleMemorySize; free=[double]$o.FreePhysicalMemory; days=((Get-Date)-$o.LastBootUpTime).TotalDays} }
Grab 'processes' { Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 5 | % { @{name=$_.ProcessName; mb=[int]($_.WorkingSet64/1MB)} } }
Grab 'startup' { Get-CimInstance Win32_StartupCommand | % { [string]$_.Name } }
Grab 'errors' {
  try { Get-WinEvent -FilterHashtable @{LogName='System'; Level=1,2; StartTime=(Get-Date).AddDays(-1)} -MaxEvents 200 |
    Group-Object ProviderName | Sort-Object Count -Descending | Select-Object -First 6 | % { @{source=$_.Name; count=$_.Count; sample=[string]($_.Group[0].Message -split "`n")[0]} } }
  catch { if ($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*') { throw } } }
Grab 'defender' { $d=Get-MpComputerStatus; @{realtime=[bool]$d.RealTimeProtectionEnabled; age=[int]$d.AntivirusSignatureAge} }
Grab 'firewall' { Get-NetFirewallProfile | % { @{name=[string]$_.Name; on=([string]$_.Enabled -eq 'True')} } }
Grab 'printers' { Get-Printer | ? { $_.Name -notmatch 'PDF|OneNote|XPS|Fax' } | % { @{name=$_.Name; status=[string]$_.PrinterStatus} } }
Grab 'network' { Get-NetAdapter -Physical | ? Status -eq 'Up' | % { [string]$_.Name } }
Grab 'dns' { try { $null=Resolve-DnsName www.microsoft.com -QuickTimeout; $true } catch { $false } }
Grab 'reboot' { (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired') -or (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') }
$r | ConvertTo-Json -Depth 4 -Compress
"""

AREAS = {"disks": "spazio sui dischi", "memory": "memoria", "processes": "processi", "startup": "programmi all'avvio",
         "errors": "errori di sistema", "defender": "antivirus Microsoft", "firewall": "firewall",
         "printers": "stampanti", "network": "rete", "dns": "nomi dei siti (DNS)", "reboot": "riavvio in attesa"}
ORDER = {"alta": 0, "media": 1, "bassa": 2}


def analyse(data: dict) -> dict:
    """Distingue ciò che è stato letto (rilevato, prova) da ciò che è solo un'ipotesi (probabile)."""
    found = []

    def add(severity, detected, evidence, probable, proposal, risk):
        found.append({"gravita": severity, "rilevato": detected, "prove": evidence, "probabile": probable,
                      "proposta": proposal, "rischio": risk})

    def rows(name):
        value = data.get(name)
        return value if isinstance(value, list) else [value] if value not in (None, "") else []

    for d in rows("disks"):
        share = d["free"] / d["size"] if d.get("size") else 1
        if share < 0.2:
            add("alta" if share < 0.1 else "media", f"Poco spazio sul disco {d['name']}",
                f"{d['free'] / 1e9:.1f} GB liberi su {d['size'] / 1e9:.0f} GB ({share:.0%})",
                "Il PC può rallentare e gli aggiornamenti possono non riuscire.",
                "Trova i file più grandi in Download e proponi cosa spostare o eliminare.",
                "Basso se controlli l'elenco prima di eliminare.")
    for m in rows("memory"):
        share = m["free"] / m["total"] if m.get("total") else 1
        if share < 0.12:
            top = ", ".join(f"{p['name']} {p['mb']} MB" for p in rows("processes")[:3])
            add("media", "Memoria quasi piena", f"{share:.0%} libera. Più pesanti: {top}",
                "Troppi programmi aperti, o uno che consuma più del solito.",
                "Chiudi i programmi che non ti servono.", "Salva il lavoro prima di chiudere.")
        if m.get("days", 0) > 7:
            add("bassa", "PC non riavviato da molti giorni", f"Acceso da {m['days']:.0f} giorni",
                "Un riavvio può risolvere rallentamenti.", "Riavvia quando ti è comodo.", "Salva prima il lavoro.")
    startup = rows("startup")
    if len(startup) > 12:
        add("bassa", "Molti programmi partono con Windows", f"{len(startup)}: " + ", ".join(startup[:8]) + "…",
            "L'avvio può essere più lento.", "Disattiva quelli inutili da Gestione attività > App di avvio.",
            "Basso: si possono riattivare.")
    for e in rows("errors"):
        if e["count"] >= 5:
            add("media", f"Errori ripetuti nel registro: {e['source']}",
                f"{e['count']} in 24 ore. Esempio: {str(e['sample']).strip()[:160]}",
                "Può essere un problema ricorrente; alcuni errori di Windows sono innocui.",
                "Approfondisci questo errore prima di cambiare qualcosa.", "La lettura non modifica nulla.")
    for d in rows("defender"):
        if not d.get("realtime"):
            add("alta", "Protezione in tempo reale di Microsoft Defender spenta", "RealTimeProtectionEnabled = False",
                "Normale solo se usi un altro antivirus.", "Controlla in Sicurezza di Windows (da te).",
                "Senza antivirus il PC è esposto.")
        elif d.get("age", 0) > 7:
            add("media", "Definizioni antivirus vecchie", f"Aggiornate {d['age']} giorni fa",
                "Aggiornamenti non scaricati.", "Avvia Windows Update.", "Basso.")
    for f in rows("firewall"):
        if not f.get("on"):
            add("alta", f"Firewall spento per il profilo {f['name']}", "Enabled = False",
                "Disattivato a mano o da un altro programma.", "Riattivalo in Sicurezza di Windows (da te).",
                "Rete meno protetta.")
    for p in rows("printers"):
        if p.get("status") not in ("Normal", "0", "Idle", "3"):
            add("media", f"Stampante «{p['name']}» non pronta", f"Stato: {p['status']}",
                "Spenta, scollegata o con lavori bloccati.", "Controlla cavo o rete e la coda di stampa.", "Basso.")
    if "network" in data and not rows("network"):
        add("alta", "Nessuna scheda di rete collegata", "Nessun adattatore fisico attivo",
            "Wi-Fi spento o cavo staccato.", "Controlla Wi-Fi o cavo.", "Nessuno.")
    elif data.get("dns") in (False, [False]):
        add("alta", "I nomi dei siti non vengono risolti", "Risoluzione di www.microsoft.com non riuscita",
            "Problema di DNS o connessione senza Internet.", "Riavvia il router; poi ricontrolla.", "Nessuno.")
    if data.get("reboot") in (True, [True]):
        add("media", "Windows aspetta un riavvio", "Chiave di riavvio in sospeso presente",
            "Un aggiornamento non è completo.", "Riavvia quando ti è comodo.", "Salva prima il lavoro.")
    return {"problemi": sorted(found, key=lambda f: ORDER[f["gravita"]]),
            "controllati": [label for key, label in AREAS.items() if not data.get("no_" + key)],
            "non_letti": [label for key, label in AREAS.items() if data.get("no_" + key)]}


def run() -> dict:
    return analyse(json.loads(powershell(SCRIPT, timeout=120, stoppable=False)))
