"""Test Fase 3: falsi blocchi (nei due sensi), errori del provider, ripiego, immagini, conferme, STOP nel browser."""
import socket
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_unit as base  # noqa: E402

from aiws import agent, browser, core, providers, safety  # noqa: E402
from aiws.core import context_manager  # noqa: E402
from aiws.security import policy_engine as policy, sandbox  # noqa: E402


class Fase3(unittest.TestCase):
    def setUp(self):
        core.STOP.reset()
        providers.COOLDOWN.clear()

    def test_legitimate_sites_not_blocked(self):
        for url in ("meeting.it", "marketing.it", "trading.it", "ombrella.it", "composte.it", "databanks.org",
                    "bancarella.it", "bancali.com", "bancoalimentare.it", "https://www.ilmeteo.it/meteo/Roma",
                    "https://www.bing.com/search?q=paypal+commissioni", "wiseman.com", "shipping.it"):
            safety.check_url(url)

    def test_sensitive_sites_still_blocked(self):
        for url in ("www.paypal.com", "ing.it", "https://web.ing.it/x", "poste.it", "intesasanpaolo.com", "bancamediolanum.it",
                    "banca-esempio.it", "deutschebank.it", "my-bank.com", "banking.example.org", "accounts.google.com",
                    "https://www.stripe.com", "https://negozio.it/checkout/1"):
            with self.assertRaises(safety.Blocked, msg=url):
                safety.check_url(url)

    def test_window_titles(self):
        for title, proc in (("pagamento affitto.txt - Blocco note", "Notepad"), ("banca dati clienti.xlsx", "EXCEL"),
                            ("Banca dati meteo - Edge", "msedge"), ("git checkout - Visual Studio Code", "Code"),
                            ("Previsioni Roma - Edge", "msedge")):
            safety.check_window(title, proc)
        for title, proc in (("La mia banca - Edge", "msedge"), ("Checkout - Negozio", "chrome"), ("PayPal", "Notepad"),
                            ("Home banking", "firefox")):
            with self.assertRaises(safety.Blocked, msg=title):
                safety.check_window(title, proc)

    def test_file_names_and_commands(self):
        for name in ("segreteria.docx", "ricetta segreta.txt", "Sam.docx", "biscotti cookies.txt", "secretary.txt"):
            sandbox.resolve_path(str(base.BOX / name))
        for name in ("password.txt", "credenziali banca.xlsx", "secrets.json", ".env", "id_rsa", "chiavi.kdbx"):
            with self.assertRaises(safety.Blocked, msg=name):
                sandbox.resolve_path(str(base.BOX / name))
        self.assertEqual(safety.classify_powershell('Test-Path "$env:USERPROFILE"'), safety.READ)
        for code in ("Get-ChildItem env:", "Test-Path $env:GEMINI_API_KEY", 'Test-Path "x\\Cookies"'):
            with self.assertRaises(safety.Blocked, msg=code):
                safety.classify_powershell(code)

    def test_confirmation_text(self):
        text = policy.describe("delete_file", {"path": "C:/x.txt"}, "prudente")
        for part in ("Cestino", "Prudente", "File o cartella: C:/x.txt"):
            self.assertIn(part, text)
        self.assertIn("MCP", policy.describe("mcp__a__b", {}, "normale"))

    def test_images_sent_once(self):
        messages = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:x"}}]}]
        context_manager.drop_images(messages)
        self.assertIsInstance(messages[0]["content"], str)

    def test_invalid_key_message(self):
        import io
        import urllib.error

        def fail(*args, **kwargs):
            raise urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(b'{"error":{"message":"API key not valid."}}'))

        original = providers.urllib.request.build_opener
        providers.urllib.request.build_opener = lambda *h: type("O", (), {"open": staticmethod(fail)})()
        try:
            with self.assertRaises(providers.ProviderError) as ctx:
                providers._request("https://example.invalid")
            self.assertIn("Chiave API non valida", str(ctx.exception))
            self.assertFalse(ctx.exception.retry)
        finally:
            providers.urllib.request.build_opener = original

    def _run_with_failing_gemini(self, allow):
        used = []

        class Fake:
            def __init__(self, cfg):
                self.name = cfg["provider"]
                self.label = self.name

            def prepare(self):
                pass

            def chat(self, messages, schemas):
                used.append(self.name)
                if self.name == "gemini":
                    raise providers.ProviderError("Quota raggiunta.", True)
                return {"role": "assistant", "content": "fatto in locale"}

        agent.Provider = Fake
        core.save_config({"provider": "gemini", "fallback_local": allow})
        try:
            a = agent.Agent()
            a.start("prova")
            end = time.time() + 20
            while a.running and time.time() < end:
                time.sleep(0.05)
            return used, a.task
        finally:
            core.save_config({"provider": "lmstudio", "fallback_local": False})
            agent.Provider = base.Fake

    def test_fallback_only_if_authorized(self):
        used, task = self._run_with_failing_gemini(False)
        self.assertEqual((used, task["status"]), (["gemini"], "errore"))
        used, task = self._run_with_failing_gemini(True)
        self.assertEqual((used, task["status"], task["model"]), (["gemini", "lmstudio"], "completata", "lmstudio"))
        self.assertTrue(any("autorizzato" in e["text"] for e in task["events"]))

    def test_stop_while_browser_waits(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        held = []

        def serve():
            conn, _ = server.accept()
            conn.recv(4096)
            conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\n\r\n")
            held.append(conn)  # poi tace, come una pagina bloccata

        threading.Thread(target=serve, daemon=True).start()
        page = browser._Socket(f"ws://127.0.0.1:{server.getsockname()[1]}/x")
        threading.Timer(1, core.STOP.trigger).start()
        started = time.time()
        with self.assertRaises(core.Stopped):
            page.call("Page.navigate", url="about:blank")
        self.assertLess(time.time() - started, 2.5)
        page.close()
        for s in held + [server]:
            s.close()


if __name__ == "__main__":
    unittest.main()
