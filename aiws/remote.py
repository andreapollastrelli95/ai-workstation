"""Controllo dal telefono tramite Supabase. Il PC interroga la coda (nessuna porta aperta) ed esegue solo
comandi firmati con il codice di abbinamento, che non viene mai inviato al servizio."""
import hashlib
import hmac
import json
import platform
import secrets
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote

from . import modules
from .core import decrypt, encrypt, load_config, log, save_config

MAX_AGE = 300  # secondi: un comando più vecchio viene rifiutato
REMOTE_MODULES = ("computer", "research", "prompt", "documents", "decisions", "learn", "artifacts", "team")
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(20))
    return "-".join(raw[i:i + 4] for i in range(0, 20, 4))


def normalize(code: str) -> str:
    return "".join(c for c in code.upper() if c in ALPHABET)


def sign(code: str, *parts: str) -> str:
    return hmac.new(normalize(code).encode(), "\n".join(parts).encode(), hashlib.sha256).hexdigest()


class Remote:
    def __init__(self, agent):
        self.agent = agent
        self.status = "spento"
        self._access = ("", 0.0)
        self._seen = {}
        self._lock = threading.Lock()
        self._last_state = None
        self._last_beat = 0.0

    # --- rete ------------------------------------------------------------------------------------
    def _call(self, method: str, path: str, body=None, token: str = "", prefer: str = ""):
        cfg = load_config()
        headers = {"apikey": cfg["supabase_key"], "Content-Type": "application/json",
                   "Authorization": "Bearer " + (token or cfg["supabase_key"])}
        if prefer:
            headers["Prefer"] = prefer
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(cfg["supabase_url"].rstrip("/") + path, data, headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            if "aiws_" in detail and e.code == 404:
                raise ValueError("Le tabelle non esistono ancora: esegui supabase/schema.sql nel SQL Editor.")
            if e.code in (400, 401, 403) and "auth" in path:
                raise ValueError("Accesso rifiutato: controlla e-mail, password e che l'e-mail sia confermata.")
            raise RuntimeError(f"Servizio remoto: errore {e.code} {detail}")
        except OSError as e:
            raise RuntimeError(f"Servizio remoto non raggiungibile ({getattr(e, 'reason', e)}).")

    def _token(self) -> str:
        with self._lock:
            token, expires = self._access
            if token and time.time() < expires - 60:
                return token
            refresh = decrypt(load_config()["remote_refresh_enc"])
            session = self._call("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": refresh})
            save_config({"remote_refresh_enc": encrypt(session["refresh_token"])})
            self._access = (session["access_token"], time.time() + session.get("expires_in", 3600))
            return self._access[0]

    # --- collegamento ----------------------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        cfg = load_config()
        return bool(cfg["remote_refresh_enc"] and cfg["remote_device"] and cfg["remote_secret_enc"])

    def connect(self, email: str, password: str) -> str:
        """Accede, registra questo PC e restituisce il codice di abbinamento. La password non viene salvata."""
        session = self._call("POST", "/auth/v1/token?grant_type=password", {"email": email.strip(), "password": password})
        token = session["access_token"]
        row = self._call("POST", "/rest/v1/aiws_devices", {"name": platform.node()[:80] or "PC"}, token, "return=representation")
        code = new_code()
        save_config({"remote_refresh_enc": encrypt(session["refresh_token"]), "remote_device": row[0]["id"],
                     "remote_secret_enc": encrypt(code), "remote_email": email.strip()})
        self._access = (token, time.time() + session.get("expires_in", 3600))
        self._last_state = None
        return code

    def disconnect(self):
        device = load_config()["remote_device"]
        try:
            if self.enabled:
                self._call("DELETE", f"/rest/v1/aiws_devices?id=eq.{quote(device)}", token=self._token())
        except Exception:
            log.warning("dispositivo remoto non eliminato dal servizio")
        save_config({"remote_refresh_enc": "", "remote_device": "", "remote_secret_enc": "", "remote_email": ""})
        self._access, self.status = ("", 0.0), "spento"

    def code(self) -> str:
        return decrypt(load_config()["remote_secret_enc"])

    # --- comandi ----------------------------------------------------------------------------------
    def handle(self, command: dict, code: str, device: str) -> str:
        """Verifica firma, età e unicità, poi esegue. Restituisce l'esito."""
        payload = str(command.get("payload", ""))
        expected = sign(code, device, str(command.get("kind")), payload)
        if not hmac.compare_digest(expected, str(command.get("signature", ""))):
            return "firma non valida: codice di abbinamento errato"
        data = json.loads(payload)
        now = time.time()
        if abs(now - float(data.get("ts", 0))) > MAX_AGE:
            return "comando scaduto (controlla l'orologio del telefono)"
        nonce = str(data.get("n", ""))
        self._seen = {k: v for k, v in self._seen.items() if now - v < MAX_AGE * 2}
        if not nonce or nonce in self._seen:
            return "comando già eseguito"
        self._seen[nonce] = now
        kind = command["kind"]
        task = self.agent.task
        mine = bool(task and task.get("remote"))
        if kind == "stop":
            self.agent.stop("telefono")
        elif kind == "confirm":
            if not mine:
                return "non c'è un'autorizzazione del telefono in attesa"
            self.agent.answer(str(data.get("id", "")), data.get("approved") is True)
        elif kind == "reply":
            if not mine or task["id"] != data.get("task"):
                return "la conversazione non è più attiva sul PC: invia una nuova richiesta"
            self.agent.say(task["id"], str(data.get("text", "")))
        elif kind == "prompt":
            module = data.get("module", "computer")
            if module not in REMOTE_MODULES:
                return "modulo non disponibile dal telefono"
            request = str(data.get("text", ""))[:8000]
            if module != "computer":
                request = modules.compose(module, request, {})
            self.agent.start(request, module=module, project=load_config()["active_project"] or None, remote=True)
        else:
            return "comando sconosciuto"
        return "ok"

    def snapshot(self) -> str:
        """Solo le attività nate dal telefono vengono pubblicate."""
        task = self.agent.task
        if not task or not task.get("remote"):
            return json.dumps({"task": None, "running": self.agent.running}, ensure_ascii=False)
        pending = self.agent.pending
        return json.dumps({"running": self.agent.running, "pending": pending and {
            "id": pending["id"], "title": pending["title"][:300], "detail": pending["detail"][:3000]}, "task": {
            "id": task["id"], "module": task.get("module", "computer"), "request": task["request"][:2000], "status": task["status"], "model": task["model"],
            "result": task["result"][:12000], "steps": [e["text"][:200] for e in task["events"] if e["kind"] != "esito"][-8:],
            "chat": [{"who": m["who"], "text": m["text"][:2000]} for m in task.get("chat", [])[-10:]]}}, ensure_ascii=False)

    def step(self):
        cfg = load_config()
        device, code, token = cfg["remote_device"], self.code(), self._token()
        queue = self._call("GET", f"/rest/v1/aiws_commands?device_id=eq.{quote(device)}&done=is.false&order=created.asc&limit=10", token=token)
        for command in queue or []:
            # segnato come fatto PRIMA di eseguire: un errore non lo fa ripetere
            self._call("PATCH", f"/rest/v1/aiws_commands?id=eq.{quote(command['id'])}", {"done": True}, token)
            try:
                outcome = self.handle(command, code, device)
            except Exception as e:
                outcome = str(e)[:300]
            log.info("comando remoto %s: %s", command.get("kind"), outcome)
            self._call("PATCH", f"/rest/v1/aiws_commands?id=eq.{quote(command['id'])}", {"outcome": outcome}, token)
        state = self.snapshot()
        if state != self._last_state or time.time() - self._last_beat > 20:
            self._call("PATCH", f"/rest/v1/aiws_devices?id=eq.{quote(device)}", {
                "state": state, "state_signature": sign(code, device, "state", state),
                "last_seen": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, token)
            self._last_state, self._last_beat = state, time.time()

    def loop(self):
        while True:
            delay = 5
            if self.enabled:
                try:
                    self.step()
                    self.status = "collegato"
                    delay = 2 if self.agent.running else 4
                except Exception as e:
                    self.status = str(e)[:200]
                    delay = 15
            else:
                self.status = "spento"
            time.sleep(delay)
