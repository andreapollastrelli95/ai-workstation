"""Regole di sicurezza: siti sensibili, finestre vietate, comandi PowerShell, conferme."""
import re
from urllib.parse import urlsplit

from .core import powershell

READ, WRITE, DANGER = "lettura", "modifica", "importante"


class Blocked(Exception):
    """Azione vietata: nessuna conferma può autorizzarla."""


# domini sensibili: corrispondenza sul dominio o sottodominio, mai su una parte di parola
SENSITIVE_DOMAINS = (
    "paypal.com", "paypal.it", "paypal.me", "unicredit.it", "unicredit.eu", "intesasanpaolo.com", "bper.it", "bnl.it",
    "mps.it", "credem.it", "fineco.it", "finecobank.com", "sella.it", "ing.it", "widiba.it", "illimity.com", "hype.it",
    "bancobpm.it", "bancosardegna.it", "credit-agricole.it", "chebanca.it", "mediobancapremier.com", "inbank.it",
    "relaxbanking.it", "deutsche-bank.it", "revolut.com", "n26.com", "wise.com", "poste.it", "postepay.it",
    "bancoposta.it", "nexi.it", "satispay.com", "stripe.com", "klarna.com", "scalapay.com", "americanexpress.com",
    "cartasi.it", "binance.com", "coinbase.com", "kraken.com", "directa.it", "traderepublic.com", "scalable.capital",
    "etoro.com", "pagopa.gov.it", "1password.com", "lastpass.com", "bitwarden.com", "dashlane.com",
    "keepersecurity.com", "nordpass.com", "passwords.google.com", "accounts.google.com", "myaccount.google.com",
    "login.live.com", "login.microsoftonline.com", "account.microsoft.com", "appleid.apple.com",
)
SENSITIVE_LABEL = re.compile(r"(^|-)(paypal|banking|homebanking|ibank|bank|banca)($|-)|bank$|^banca(?!r|l)")
BROWSERS = ("msedge", "chrome", "firefox", "brave", "opera")


def sensitive_host(host: str) -> bool:
    if any(host == d or host.endswith("." + d) for d in SENSITIVE_DOMAINS):
        return True
    return any(SENSITIVE_LABEL.search(label) for label in host.split(".")[:-1])


SENSITIVE_PATH = re.compile(r"(checkout|/payment|/pagamento|/pay/|home-?banking)", re.I)
# titoli sensibili in qualunque programma
SENSITIVE_TITLE = re.compile(
    r"(home ?banking|internet banking|paypal|unicredit|intesa sanpaolo|fineco|postepay|bancoposta|revolut|1password|"
    r"lastpass|bitwarden|keepass|dashlane|nordpass|gestione password|password manager|credential manager|"
    r"gestione credenziali|sicurezza di windows|windows security)", re.I)
# parole generiche: contano solo nelle finestre di un browser (non in "pagamento affitto.txt - Blocco note")
SENSITIVE_WEB_TITLE = re.compile(r"(\bbanca\b(?! dati)|\bbanco\b(?! alimentare)|\bbank\b|\bcheckout\b|\bpagamento\b)", re.I)


def sensitive_window(title: str, process: str) -> bool:
    web = process.lower().removesuffix(".exe") in BROWSERS
    return bool(SENSITIVE_TITLE.search(title) or web and SENSITIVE_WEB_TITLE.search(title))


FORBIDDEN_PROCESSES = {
    "cmd", "powershell", "pwsh", "windowsterminal", "openconsole", "conhost", "wsl", "bash", "mintty", "regedit",
    "mmc", "keepass", "keepassxc", "1password", "bitwarden", "credentialuibroker", "consent", "sechealthui",
}
FORBIDDEN_APPS = re.compile(
    r"(prompt dei comandi|command prompt|powershell|terminal|regedit|registro|git bash|ubuntu|wsl|keepass|bitwarden|"
    r"1password|^cmd$|esegui$|sicurezza di windows|windows security)", re.I)
MESSAGING = re.compile(r"(outlook|thunderbird|\bmail\b|posta|teams|whatsapp|telegram|discord|slack|signal|gmail|"
                       r"messenger|instagram|facebook|linkedin|\bx\.com|twitter|reddit)", re.I)
RISKY_LABEL = re.compile(
    r"\b(invia|send|elimina|delete|rimuovi|remove|svuota|formatta|installa|install|disinstalla|uninstall|paga|pay|"
    r"acquista|compra|buy|ordina|pubblica|publish|post|condividi|share|conferma|confirm|sostituisci|replace|"
    r"sovrascrivi|disattiva|disable|ripristina|reset|accetta|accept|iscriviti|subscribe|registrati|submit|salva|save)\b",
    re.I)
SENSITIVE_FILE = re.compile(
    r"(\.ssh\b|\.aws\b|\.gnupg|\.env(\.|$|\b)|id_rsa|id_ed25519|\.pem\b|\.pfx\b|\.p12\b|\.kdbx\b|login data|"
    r"password|passwd|credential|credenziali|\bsecrets?\b|api[_ -]?key|\\vault\\|ai workstation\\config)", re.I)
# in più, per i comandi: archivi di sistema che i percorsi dei file già escludono
SENSITIVE_COMMAND = re.compile(r"(cookies|local state|web data|\bsam\b|ntds)", re.I)


def check_url(url: str) -> str:
    """Restituisce l'URL normalizzato oppure solleva Blocked."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme not in ("http", "https"):
        raise Blocked("Sono consentiti solo indirizzi web http/https.")
    if host in ("localhost", "0.0.0.0", "::1") or host.startswith("127."):
        raise Blocked("L'accesso automatico agli indirizzi locali del PC è vietato.")
    if parts.username or parts.password:
        raise Blocked("Indirizzi con credenziali non consentiti.")
    if sensitive_host(host) or SENSITIVE_PATH.search(parts.path):
        raise Blocked(f"Sito sensibile bloccato ({host}): banche, pagamenti, password e accessi account "
                      "non possono essere usati in automatico. Aprilo tu manualmente.")
    return url


def check_window(title: str, process: str):
    p = process.lower().removesuffix(".exe")
    if p in FORBIDDEN_PROCESSES:
        raise Blocked(f"Non posso controllare la finestra '{title}' ({p}): terminali, registro, "
                      "strumenti di sicurezza e gestori di password sono vietati.")
    if title.strip() in ("AI Workstation", "AI Workstation STOP"):
        raise Blocked("Non posso controllare la finestra di AI Workstation.")
    if sensitive_window(title, process):
        raise Blocked(f"La finestra '{title}' sembra sensibile (banca, pagamenti o password): operazione bloccata.")


# --- PowerShell libero ---------------------------------------------------------------------------
HARD_BLOCK = re.compile(
    r"(set-mppreference|add-mppreference|disablerealtime|netsh\s+(adv)?firewall.*(off|disable)|"
    r"set-netfirewallprofile.*false|cmdkey|vaultcmd|get-credential|get-storedcredential|mimikatz|"
    r"-encodedcommand|\s-enc\s|invoke-expression|\biex\b|downloadstring|downloadfile|frombase64string|"
    r"vssadmin|bcdedit|format-volume|clear-disk|\bformat\s+[a-z]:|cipher\s+/w|"
    r"\$env:\w*(key|token|secret|passw)|(get-childitem|gci|\bls|\bdir)\s+env:|"
    r"enablelua|executionpolicy\s+(bypass|unrestricted))", re.I)
SAFE_CMDLETS = {c.lower() for c in (
    "Get-Process Get-Service Get-CimInstance Get-ComputerInfo Get-Printer Get-PrintJob Get-PrinterPort "
    "Get-PrinterDriver Get-NetAdapter Get-NetIPConfiguration Get-NetIPAddress Get-DnsClientServerAddress "
    "Get-NetConnectionProfile Get-NetTCPConnection Get-NetRoute Get-Volume Get-Disk Get-PhysicalDisk Get-PSDrive "
    "Get-Date Get-HotFix Get-WinEvent Get-EventLog Get-PnpDevice Get-ScheduledTask Get-StartApps Get-TimeZone "
    "Get-Culture Get-Counter Get-AppxPackage Get-MpComputerStatus Get-NetFirewallProfile Get-WindowsOptionalFeature "
    "Test-Connection Test-NetConnection Test-Path Resolve-DnsName Select-Object Where-Object Sort-Object "
    "Measure-Object Group-Object Format-Table Format-List Out-String ConvertTo-Json "
    "select where sort measure group ft fl ping ping.exe ipconfig ipconfig.exe whoami hostname systeminfo"
).split()}

_AST = r"""
$e=$null;$t=$null
$ast=[System.Management.Automation.Language.Parser]::ParseInput($a.code,[ref]$t,[ref]$e)
$cmds=@($ast.FindAll({param($n) $n -is [System.Management.Automation.Language.CommandAst]},$true) | % { [string]$_.GetCommandName() })
$other=@($ast.FindAll({param($n)
  $n -is [System.Management.Automation.Language.InvokeMemberExpressionAst] -or
  $n -is [System.Management.Automation.Language.AssignmentStatementAst] -or
  $n -is [System.Management.Automation.Language.FileRedirectionAst] -or
  $n -is [System.Management.Automation.Language.FunctionDefinitionAst]},$true)).Count
"$($e.Count)|$other|$($cmds -join ',')"
"""


def classify_powershell(code: str) -> str:
    """READ solo se ogni comando è in elenco; altrimenti DANGER (conferma). Solleva Blocked se vietato."""
    if HARD_BLOCK.search(code) or SENSITIVE_FILE.search(code) or SENSITIVE_COMMAND.search(code):
        raise Blocked("Comando vietato dalle regole di sicurezza (protezioni, credenziali o dati riservati).")
    errors, other, names = powershell(_AST, {"code": code}, timeout=30).split("|", 2)
    if errors != "0":
        raise ValueError("Il comando PowerShell contiene errori di sintassi.")
    if "ipconfig" in code.lower() and re.search(r"/(release|renew|flushdns|registerdns)", code, re.I):
        return DANGER
    commands = [n.lower() for n in names.split(",")]
    if other == "0" and commands and all(n in SAFE_CMDLETS for n in commands):
        return READ
    return DANGER


def needs_confirmation(risk: str, mode: str) -> bool:
    if risk == DANGER:
        return True
    return risk == WRITE and mode == "prudente"
