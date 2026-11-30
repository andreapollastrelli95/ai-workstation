"""Provider AI con formato OpenAI: LM Studio (locale) e Gemini (endpoint compatibile). Nessun passaggio automatico tra provider."""
import hashlib
import http.client
import io
import json
import os
import queue
import re
import threading
import time
from collections import deque
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .core import DATA, STOP, decrypt, load_config, log
from .security import sandbox

GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai"
# Solo modelli del piano gratuito. I "lite" (veloci e con più richieste al giorno) fanno il lavoro normale;
# i Flash pieni intervengono quando qualcosa va storto.
GEMINI_FAST = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest"]
GEMINI_STRONG = ["gemini-3.5-flash", "gemini-2.5-flash"]
PER_MINUTE = 14  # margine sotto il limite gratuito dei lite
RECENT = {}      # modello -> istanti delle ultime richieste
HEDGE = 7.0      # secondi senza risposta da un modello veloce prima di interpellare anche il successivo
_IDLE = []       # [(connessione, ultimo uso)] riutilizzate: niente nuova stretta di mano TLS a ogni richiesta
_IDLE_LOCK = threading.Lock()


def _persistent(req, timeout: float) -> bytes:
    """Come urlopen, ma tenendo aperta la connessione verso Gemini."""
    url = urllib.parse.urlsplit(req.full_url)
    while True:
        with _IDLE_LOCK:
            conn, used = _IDLE.pop() if _IDLE else (None, 0)
        if conn and time.time() - used > 45:
            conn.close()
            continue
        reused = conn is not None
        conn = conn or http.client.HTTPSConnection(url.netloc, timeout=timeout)
        try:
            if conn.sock:
                conn.sock.settimeout(timeout)
            conn.request(req.get_method(), url.path, req.data, dict(req.header_items()))
            response = conn.getresponse()
            body = response.read()
        except (http.client.HTTPException, OSError) as e:
            conn.close()
            if reused and not isinstance(e, TimeoutError):
                continue  # il server aveva chiuso la connessione inattiva
            raise e if isinstance(e, OSError) else ConnectionError(repr(e))
        if response.will_close:
            conn.close()
        else:
            with _IDLE_LOCK:
                _IDLE.append((conn, time.time()))
        if response.status >= 300:
            raise urllib.error.HTTPError(req.full_url, response.status, response.reason, response.headers, io.BytesIO(body))
        return body


def _load_cooldown() -> dict:
    try:
        saved = json.loads((DATA / "cooldown.json").read_text(encoding="utf-8"))
        return {m: t for m, t in saved.items() if t > time.time()}
    except Exception:
        return {}


COOLDOWN = _load_cooldown()  # modello -> istante fino a cui non usarlo (vale anche dopo il riavvio)


def _pause(model: str, seconds: float):
    COOLDOWN[model] = time.time() + seconds
    try:
        (DATA / "cooldown.json").write_text(json.dumps(COOLDOWN), encoding="utf-8")
    except OSError:
        pass


def _busy(model: str) -> float:
    """Secondi da attendere per non superare il limite al minuto."""
    calls = RECENT.setdefault(model, deque())
    while calls and time.time() - calls[0] > 60:
        calls.popleft()
    return max(0.0, 60 - (time.time() - calls[0])) if len(calls) >= PER_MINUTE else 0.0


class ProviderError(Exception):
    def __init__(self, message: str, retry: bool = False, kind: str = "", wait: float = 0):
        super().__init__(message)
        self.retry = retry
        self.kind = kind  # quota | sovraccarico | tempo
        self.wait = wait


def _request(url: str, key: str = "", body: dict | None = None, timeout: float = 30) -> dict:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if "127.0.0.1" in url or "localhost" in url \
        else urllib.request.build_opener()
    try:
        if url.startswith(GEMINI) and not urllib.request.getproxies().get("https"):
            return json.loads(_persistent(req, timeout))
        with opener.open(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        full = e.read().decode("utf-8", "replace")
        detail = full[:300]
        log.warning("provider HTTP %s %s", e.code, detail)
        if e.code in (401, 403) or e.code == 400 and "api key" in detail.lower() or e.code == 400 and "API_KEY" in detail:
            raise ProviderError("Chiave API non valida o non autorizzata. Controlla le Impostazioni.")
        if e.code == 429:
            # quota giornaliera: inutile riprovare presto; limite al minuto: basta poco
            hint = re.search(r'"retryDelay":\s*"(\d+)', full)
            wait = 3600 if "PerDay" in full else min(600, int(hint.group(1)) + 1) if hint else 65
            raise ProviderError("Quota o limite di richieste del provider raggiunto. Riprova più tardi o cambia provider.", True, "quota", wait)
        if e.code in (500, 502, 503, 504):
            raise ProviderError(f"Il provider è momentaneamente non disponibile (errore {e.code}).", True, "sovraccarico", 300)
        raise ProviderError(f"Il provider ha rifiutato la richiesta (errore {e.code}): {detail}", e.code == 404)
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, TimeoutError) or "timed out" in str(reason):
            raise ProviderError("Il provider non ha risposto in tempo.", True, "tempo", 180)
        local = "127.0.0.1" in url or "localhost" in url
        raise ProviderError(("LM Studio non risponde: controlla che il server locale sia attivo." if local
                             else "Nessuna connessione al provider: controlla Internet.") + f" ({reason})", True)
    except ValueError:
        raise ProviderError("Risposta del provider non leggibile.", True)


def _lms() -> Path:
    return Path(os.environ["USERPROFILE"]) / ".lmstudio" / "bin" / "lms.exe"


def _prepare_lmstudio(cfg: dict):
    """Avvia il server locale e carica il modello con contesto sufficiente, se serve."""
    url = cfg["lmstudio_url"].rstrip("/")
    native = url.removesuffix("/v1") + "/api/v0/models"
    try:
        models = _request(native, timeout=5)["data"]
    except ProviderError:
        if not _lms().exists() or "127.0.0.1" not in url:
            raise ProviderError("LM Studio non risponde. Aprilo e avvia il server locale.", True)
        sandbox.run_process([str(_lms()), "server", "start"], timeout=90)
        models = _request(native, timeout=10)["data"]
    wanted = cfg["lmstudio_model"]
    found = next((m for m in models if m["id"] == wanted), None)
    if not found:
        raise ProviderError(f"Il modello '{wanted}' non è presente in LM Studio.")
    if found.get("state") != "loaded" and _lms().exists():
        sandbox.run_process([str(_lms()), "load", wanted, "--context-length", "16384", "--ttl", "1800", "-y"],
                            timeout=300, memory_mb=12000)


def gemini_models(key: str) -> list:
    data = _request(GEMINI + "/models", key)
    return [m["id"].removeprefix("models/") for m in data.get("data", [])]


def _cached_models(key: str, owner: str) -> list:
    """L'elenco dei modelli cambia di rado: si richiede al massimo ogni 12 ore."""
    path = DATA / "models.json"
    mark = hashlib.sha256(owner.encode()).hexdigest()[:12]
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved["for"] == mark and time.time() - saved["time"] < 43200:
            return saved["models"]
    except Exception:
        pass
    models = gemini_models(key)
    try:
        path.write_text(json.dumps({"for": mark, "time": time.time(), "models": models}), encoding="utf-8")
    except OSError:
        pass
    return models


def _abandonable(fn):
    """Esegue fn in un thread; con STOP si smette subito di aspettare."""
    box = {}
    done = threading.Event()

    def work():
        try:
            box["ok"] = fn()
        except BaseException as e:
            box["err"] = e
        finally:
            done.set()

    threading.Thread(target=work, daemon=True).start()
    while not done.wait(0.15):
        STOP.check()
    STOP.check()
    if "err" in box:
        raise box["err"]
    return box["ok"]


class Provider:
    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or load_config()
        self.name = self.cfg["provider"]
        self.models = []
        if self.name == "gemini":
            self.key = decrypt(self.cfg["gemini_key_enc"])
            if not self.key:
                raise ProviderError("Manca la chiave Gemini: inseriscila nelle Impostazioni.")
            self.url = GEMINI
        else:
            self.key, self.url = "", self.cfg["lmstudio_url"].rstrip("/")
        self.model = ""
        self.strong = False  # True: prova prima i modelli pieni
        self.calls = 0

    def prepare(self):
        try:
            _abandonable(self._prepare)
        except ProviderError as e:
            if not e.retry:
                raise
            STOP.sleep(3)
            _abandonable(self._prepare)  # un solo nuovo tentativo
        except (RuntimeError, OSError, KeyError) as e:
            raise ProviderError(f"Preparazione del modello non riuscita: {e}")

    def _prepare(self):
        if self.name == "gemini":
            chosen = self.cfg["gemini_model"]
            if chosen and chosen != "auto":
                self.models = [chosen]
            else:
                available = _cached_models(self.key, self.cfg["gemini_key_enc"])
                self.models = [m for m in GEMINI_FAST if m in available][:3] + [m for m in GEMINI_STRONG if m in available][:2]
                if not self.models:
                    raise ProviderError("Nessun modello Gemini Flash disponibile per questa chiave.")
        else:
            _prepare_lmstudio(self.cfg)
            self.models = [self.cfg["lmstudio_model"]]
        self.model = self._order()[0]

    def _order(self) -> list:
        """Prima i modelli disponibili ora; tra quelli, i veloci (o i pieni se serve aiuto)."""
        return sorted(self.models, key=lambda m: (COOLDOWN.get(m, 0) > time.time(), _busy(m) > 0,
                                                 (m in GEMINI_STRONG) != self.strong))

    @property
    def label(self) -> str:
        return ("Gemini · " if self.name == "gemini" else "LM Studio (locale) · ") + self.model

    def _once(self, messages, tools, model: str = "") -> dict:
        body = {"model": model or self.model, "messages": messages, "temperature": 0.2}
        if tools:
            body["tools"] = tools
        if self.name == "lmstudio":
            body.update(max_tokens=3000, reasoning_effort="none")
            timeout = 300
        else:
            body.update(max_tokens=12000)
            timeout = 60
        data = _request(self.url + "/chat/completions", self.key, body, timeout)
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError):
            raise ProviderError("Risposta del provider vuota o inattesa.", True)
        if choice.get("finish_reason") in ("length", "MAX_TOKENS"):
            if message.get("tool_calls") or not (message.get("content") or "").strip():
                raise ProviderError("Risposta troncata dal modello.", True)
            message["truncated"] = True
        if not message.get("tool_calls") and not (message.get("content") or "").strip():
            raise ProviderError("Il modello ha risposto senza contenuto.", True)
        return message

    def _count(self, model: str):
        self.calls += 1
        if self.name == "gemini":
            RECENT.setdefault(model, deque()).append(time.time())

    def _race(self, model: str, backup: str, messages, tools) -> dict:
        """Se il modello tarda, parte anche il secondo: vale la prima risposta buona. Nessuna azione è doppia."""
        results = queue.Queue()
        snapshot = list(messages)

        def go(name):
            try:
                results.put((name, self._once(snapshot, tools, name), None))
            except Exception as e:
                results.put((name, None, e))

        def give_up(name, error):
            if getattr(error, "kind", ""):
                _pause(name, error.wait)

        threading.Thread(target=go, args=(model,), daemon=True).start()
        try:
            name, message, error = results.get(timeout=HEDGE if tools else HEDGE * 2)
        except queue.Empty:
            log.info("%s tarda: interpello anche %s", model, backup)
            self._count(backup)
            threading.Thread(target=go, args=(backup,), daemon=True).start()
            name, message, error = results.get()
            if error:
                give_up(name, error)
                name, message, error = results.get()
            elif name == backup:
                _pause(model, 120)  # lento: per un po' si parte dall'altro
        self.model = name
        if error:
            raise error  # la pausa la applica chi ha chiamato
        return message

    def _attempts(self, messages, tools) -> dict:
        """Tentativi limitati. Se un modello è occupato si passa subito al successivo, senza attendere."""
        last, previous = None, None
        tries = max(3, len(self.models))
        for attempt in range(tries):
            order = self._order()
            model = order[0]
            if model == previous:  # nessuna alternativa libera: piccola attesa prima di insistere
                STOP.sleep(min(6, 2 * attempt))
            if self.name == "gemini":
                wait = _busy(model)
                if wait:
                    STOP.sleep(min(wait, 30))
            self.model = previous = model
            self._count(model)
            backup = next((m for m in order[1:] if COOLDOWN.get(m, 0) <= time.time() and not _busy(m)), "")
            try:
                if self.name == "gemini" and backup and model in GEMINI_FAST:
                    return self._race(model, backup, messages, tools)
                return self._once(messages, tools)
            except ProviderError as e:
                last = e
                if e.kind and len(self.models) > 1:
                    _pause(self.model, e.wait)
                if "404" in str(e):
                    (DATA / "models.json").unlink(missing_ok=True)  # un modello è stato ritirato
                if not e.retry:
                    break
        raise last

    def chat(self, messages, tools) -> dict:
        """La chiamata gira in un thread: STOP la abbandona subito."""
        message = _abandonable(lambda: self._attempts(messages, tools))
        message.pop("reasoning_content", None)
        return message
