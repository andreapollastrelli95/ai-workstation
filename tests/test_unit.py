"""Test senza AI: sicurezza, file, motore (provider finto), STOP, errore provider."""
import atexit
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

os.environ["AIWS_DATA"] = tempfile.mkdtemp(prefix="aiws-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiws import agent, core, files, providers, safety, tools, wintools  # noqa: E402

# fuori da AppData, che il perimetro vieta sempre
BOX = Path(tempfile.mkdtemp(prefix=".aiws-test-", dir=Path.home())).resolve()
atexit.register(shutil.rmtree, BOX, True)
atexit.register(shutil.rmtree, os.environ["AIWS_DATA"], True)
atexit.register(lambda: [h.close() for h in core.log.handlers])
core.save_config({"folders": [str(BOX)]})


def call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{time.time_ns()}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


class Fake:
    script = []

    def __init__(self, cfg):
        self.name, self.label = "finto", "Finto"

    def prepare(self):
        pass

    def chat(self, messages, schemas):
        core.STOP.check()
        return self.script.pop(0)


class Safety(unittest.TestCase):
    def setUp(self):
        core.STOP.reset()

    def test_sensitive_sites(self):
        for url in ("https://www.paypal.com", "intesasanpaolo.com", "https://banking.example.it", "http://127.0.0.1:47615",
                    "file:///c:/x", "https://shop.example.com/checkout"):
            with self.assertRaises(safety.Blocked, msg=url):
                safety.check_url(url)
        self.assertTrue(safety.check_url("ilmeteo.it").startswith("https://"))

    def test_powershell(self):
        self.assertEqual(safety.classify_powershell("Get-Service | Where-Object Status -eq Running"), safety.READ)
        for code in ("Remove-Item x", "Get-Process | % { $_.Kill() }", "Get-Date > a.txt", "Restart-Service Spooler",
                     "Get-Process | Where-Object { Stop-Process $_ }", "ipconfig /release"):
            self.assertEqual(safety.classify_powershell(code), safety.DANGER, code)
        for code in ("Set-MpPreference -DisableRealtimeMonitoring $true", "iex 'x'", "Get-ChildItem env:", "cmdkey /list"):
            with self.assertRaises(safety.Blocked, msg=code):
                safety.classify_powershell(code)

    def test_windows_apps_keys(self):
        for title, proc in (("x", "cmd"), ("x", "WindowsTerminal"), ("PayPal - Edge", "msedge"), ("AI Workstation", "msedge")):
            with self.assertRaises(safety.Blocked):
                safety.check_window(title, proc)
        with self.assertRaises(safety.Blocked):
            wintools.open_app("Windows PowerShell")
        with self.assertRaises(safety.Blocked):
            wintools.parse_keys("win+r")

    def test_modes(self):
        self.assertTrue(safety.needs_confirmation(safety.DANGER, "autonomo"))
        self.assertTrue(safety.needs_confirmation(safety.WRITE, "prudente"))
        self.assertFalse(safety.needs_confirmation(safety.WRITE, "normale"))

    def test_files(self):
        target = str(BOX / "nota.txt")
        self.assertEqual(tools.TOOLS["write_file"]["risk"]({"path": target}), safety.WRITE)
        self.assertIn("verificato", files.write_file(target, "ciao\nmondo"))
        self.assertEqual(tools.TOOLS["write_file"]["risk"]({"path": target}), safety.DANGER)
        self.assertIn("annullabile", files.write_file(target, "nuovo"))
        self.assertIn("ok", files.move_file(target, str(BOX / "rinominata.txt")))
        self.assertIn("Cestino", files.delete_file(str(BOX / "rinominata.txt")))
        for bad in (str(BOX / ".." / "x.txt"), str(BOX / ".env"), r"C:\Windows\win.ini"):
            with self.assertRaises(safety.Blocked, msg=bad):
                files.resolve(bad)
        with self.assertRaises(safety.Blocked):
            files.write_file(str(BOX / "x.ps1"), "x")

    def test_encryption(self):
        self.assertEqual(core.decrypt(core.encrypt("chiave-prova")), "chiave-prova")


class Engine(unittest.TestCase):
    def setUp(self):
        agent.Provider = Fake
        self.a = agent.Agent()

    def wait(self, condition, seconds=20):
        end = time.time() + seconds
        while not condition():
            self.assertLess(time.time(), end, "tempo scaduto")
            time.sleep(0.05)

    def test_stop_interrupts_wait_and_resume(self):
        Fake.script = [call("wait", seconds=100), call("write_file", path=str(BOX / "mai.txt"), content="x")]
        task = self.a.start("attesa lunga")
        self.wait(lambda: any(e["kind"] == "azione" for e in self.a.task["events"]))
        started = time.time()
        self.a.stop("test")
        self.wait(lambda: not self.a.running)
        self.assertLess(time.time() - started, 2)
        self.assertEqual(self.a.task["status"], "interrotta")
        self.assertFalse((BOX / "mai.txt").exists())
        Fake.script = [{"role": "assistant", "content": "finito"}]
        self.a.start(resume_id=task)
        self.wait(lambda: not self.a.running)
        self.assertEqual(self.a.task["status"], "completata")

    def test_stop_kills_powershell(self):
        core.STOP.reset()
        threading.Timer(2, core.STOP.trigger).start()
        started = time.time()
        with self.assertRaises(core.Stopped):
            core.powershell("Start-Sleep 60; 'fine'")
        self.assertLess(time.time() - started, 10)

    def test_confirmation_denied(self):
        victim = BOX / "resta.txt"
        victim.write_text("x")
        Fake.script = [call("delete_file", path=str(victim)), {"role": "assistant", "content": "ok"}]
        self.a.start("elimina")
        self.wait(lambda: self.a.pending)
        self.a.answer(self.a.pending["id"], False)
        self.wait(lambda: not self.a.running)
        self.assertTrue(victim.exists())

    def test_provider_error_no_infinite_retry(self):
        count = []

        class Broken(providers.Provider):
            def prepare(self):
                self.models = [self.model] if self.model else ["x"]

            def _once(self, m, t):
                count.append(1)
                raise providers.ProviderError("Connessione al provider non riuscita", True)

        agent.Provider = Broken
        self.a.start("prova errore")
        self.wait(lambda: not self.a.running, 30)
        self.assertEqual((self.a.task["status"], len(count)), ("errore", 3))
        self.assertIn("Riprendi", self.a.task["result"])


if __name__ == "__main__":
    unittest.main()
