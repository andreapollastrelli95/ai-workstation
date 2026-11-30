"""UI Automation dentro il processo (comtypes): millisecondi invece dei secondi di un nuovo PowerShell.

Se comtypes non c'è, `available()` è False e si usa il percorso PowerShell."""
import threading

from .core import STOP, log

_local = threading.local()
_state = {"ok": None}

TYPES = ("Button Calendar CheckBox ComboBox Edit Hyperlink Image ListItem List Menu MenuBar MenuItem ProgressBar "
         "RadioButton ScrollBar Slider Spinner StatusBar Tab TabItem Text ToolBar ToolTip Tree TreeItem Custom Group "
         "Thumb DataGrid DataItem Document SplitButton Window Pane Header HeaderItem Table TitleBar Separator "
         "SemanticZoom AppBar").split()
NAME, CONTROL_TYPE, PASSWORD, OFFSCREEN = 30005, 30003, 30019, 30022
EDITABLE = {"Edit", "Document", "ComboBox", "Slider", "Spinner"}


def _api():
    if not hasattr(_local, "uia"):
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        _local.module = U
        _local.uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
    return _local.module, _local.uia


def available() -> bool:
    if _state["ok"] is None:
        try:
            _api()
            _state["ok"] = True
        except Exception as e:
            log.warning("UI Automation interna non disponibile, uso PowerShell: %r", e)
            _state["ok"] = False
    return _state["ok"]


def _all(hwnd: int) -> list:
    """Tutti i controlli della finestra, con nome e tipo già in memoria."""
    U, uia = _api()
    request = uia.CreateCacheRequest()
    for prop in (NAME, CONTROL_TYPE, PASSWORD, OFFSCREEN):
        request.AddProperty(prop)
    found = uia.ElementFromHandle(hwnd).FindAllBuildCache(U.TreeScope_Descendants, uia.CreateTrueCondition(), request)
    return [found.GetElement(i) for i in range(min(found.Length, 4000))]


def _type(element) -> str:
    index = element.CachedControlType - 50000
    return TYPES[index] if 0 <= index < len(TYPES) else "Custom"


def _pattern(element, number: int, interface: str):
    U, _ = _api()
    raw = element.GetCurrentPattern(number)
    return raw.QueryInterface(getattr(U, interface)) if raw else None


def _value(element) -> str:
    try:
        text = _pattern(element, 10014, "IUIAutomationTextPattern")
        if text:
            return text.DocumentRange.GetText(3000)
        value = _pattern(element, 10002, "IUIAutomationValuePattern")
        return value.CurrentValue or "" if value else ""
    except Exception:
        return ""


def read(hwnd: int, limit: int = 120) -> str:
    elements = _all(hwnd)
    elements.sort(key=lambda e: 0 if _type(e) in ("Document", "Edit") else 1)
    lines = []
    for element in elements:
        if len(lines) >= limit:
            break
        STOP.check()
        try:
            if element.CachedIsOffscreen:
                continue
            kind = _type(element)
            if element.CachedIsPassword:
                lines.append(f"{kind} | (campo password: non letto)")
                continue
            name = element.CachedName or ""
            value = _value(element) if kind in EDITABLE else ""
            if name or value:
                lines.append(f"{kind} | {name}" + (f" = {value}" if value else ""))
        except Exception:
            continue
    return "\n".join(lines)


def names(hwnd: int, limit: int = 60) -> list:
    """Nomi dei controlli azionabili, da suggerire quando quello richiesto non esiste."""
    found = []
    for element in _all(hwnd):
        if _type(element) in ("Button", "MenuItem", "TabItem", "ListItem", "CheckBox", "RadioButton", "Hyperlink") \
                and element.CachedName and element.CachedName not in found:
            found.append(element.CachedName)
    return found[:limit]


def activate(hwnd: int, wanted: str) -> str | None:
    """Preme/seleziona il controllo con quel nome (esatto, altrimenti che lo contiene). None se non c'è."""
    elements = _all(hwnd)
    low = wanted.lower()
    hit = next((e for e in elements if (e.CachedName or "") == wanted), None) or \
        next((e for e in elements if (e.CachedName or "").lower() == low), None) or \
        next((e for e in elements if low in (e.CachedName or "").lower()), None)
    if hit is None:
        return None
    STOP.check()
    for number, interface, method in ((10000, "IUIAutomationInvokePattern", "Invoke"),
                                      (10010, "IUIAutomationSelectionItemPattern", "Select"),
                                      (10015, "IUIAutomationTogglePattern", "Toggle"),
                                      (10005, "IUIAutomationExpandCollapsePattern", "Expand")):
        pattern = _pattern(hit, number, interface)
        if pattern:
            getattr(pattern, method)()
            return f"ATTIVATO: {hit.CachedName}"
    hit.SetFocus()
    return f"SOLO FOCUS: {hit.CachedName}"
