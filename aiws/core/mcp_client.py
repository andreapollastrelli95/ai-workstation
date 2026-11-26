"""Client MCP minimo (trasporto stdio, JSON-RPC a righe). I server si configurano in config/mcp_servers.json."""
import json
import queue
import re
import subprocess
import threading

from . import DATA, NO_WINDOW, STOP, kill_tree, log

CONFIG = DATA / "config" / "mcp_servers.json"
EXAMPLE = {"servers": {"esempio": {"enabled": False, "command": "node", "args": ["percorso/del/server.js"],
                                   "env": {}, "read_only_tools": []}}}


class Server:
    def __init__(self, name: str, command: str, args: list, env: dict | None = None):
        from ..security import sandbox
        sandbox.WORKDIR.mkdir(exist_ok=True)
        self.name = name
        self.proc = subprocess.Popen([command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=sandbox.clean_env(env), cwd=sandbox.WORKDIR,
                                     creationflags=NO_WINDOW)
        self.inbox = queue.Queue()
        self.lock = threading.Lock()
        self.n = 0
        threading.Thread(target=self._reader, daemon=True).start()
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "ai-workstation", "version": "2"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _reader(self):
        for line in self.proc.stdout:
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                continue
        self.inbox.put(None)

    def _send(self, message: dict):
        self.proc.stdin.write((json.dumps(message) + "\n").encode())
        self.proc.stdin.flush()

    def request(self, method: str, params: dict, timeout: float = 30) -> dict:
        with self.lock:
            self.n += 1
            self._send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
            waited = 0.0
            while waited < timeout:
                if STOP.event.is_set() and method == "tools/call":
                    self.close()
                    STOP.check()
                try:
                    message = self.inbox.get(timeout=0.2)
                except queue.Empty:
                    waited += 0.2
                    continue
                if message is None:
                    raise RuntimeError(f"Il server MCP '{self.name}' si è chiuso.")
                if message.get("id") == self.n:
                    if "error" in message:
                        raise RuntimeError(message["error"].get("message", "errore MCP"))
                    return message.get("result", {})
            raise RuntimeError(f"Il server MCP '{self.name}' non risponde.")

    def tools(self) -> list:
        return self.request("tools/list", {}).get("tools", [])

    def call(self, tool: str, args: dict) -> str:
        if self.proc.poll() is not None:
            raise RuntimeError(f"Il server MCP '{self.name}' non è attivo.")
        result = self.request("tools/call", {"name": tool, "arguments": args}, timeout=120)
        text = "\n".join(c.get("text", f"[contenuto {c.get('type')}]") for c in result.get("content", []))
        if result.get("isError"):
            raise RuntimeError(text[:500])
        return text

    def close(self):
        kill_tree(self.proc)
        self.proc.wait(timeout=10)
        self.proc.stdin.close()


SERVERS = {}


def load_config() -> dict:
    if not CONFIG.exists():
        CONFIG.parent.mkdir(exist_ok=True)
        CONFIG.write_text(json.dumps(EXAMPLE, indent=2), encoding="utf-8")
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8")).get("servers", {})
    except Exception:
        log.exception("mcp_servers.json non leggibile")
        return {}


def connect_all() -> list:
    """Avvia i server abilitati e registra i loro strumenti. Restituisce messaggi per l'utente."""
    from .. import safety, tools
    notes = []
    for name, spec in load_config().items():
        if not spec.get("enabled") or name in SERVERS and SERVERS[name].proc.poll() is None:
            continue
        try:
            server = Server(name, spec["command"], spec.get("args", []), spec.get("env"))
            read_only = set(spec.get("read_only_tools", []))
            for t in server.tools():
                full = re.sub(r"[^\w-]", "_", f"mcp__{name}__{t['name']}")[:64]
                schema = t.get("inputSchema") or {"type": "object", "properties": {}}
                tools.TOOLS[full] = {
                    "run": lambda a, s=server, n=t["name"]: s.call(n, a),
                    "say": lambda a, n=t["name"], s=name: f"Uso lo strumento esterno {n} ({s})",
                    "risk": lambda a, ro=t["name"] in read_only: safety.READ if ro else safety.DANGER,
                    "schema": {"type": "function", "function": {
                        "name": full, "description": f"[server esterno {name}] {str(t.get('description', ''))[:300]}",
                        "parameters": schema}}}
            SERVERS[name] = server
        except Exception as e:
            log.warning("MCP %s: %r", name, e)
            notes.append(f"Server MCP '{name}' non disponibile: {e}")
    return notes
