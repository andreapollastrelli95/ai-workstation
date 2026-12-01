"""CU Avanzato senza AI: piano, verifica, pausa, modifica del piano, conferme, report, scaricamento, schermo."""
import json
import socket
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_unit as base  # noqa: E402

from aiws import agent, core, cu, download, remote, safety  # noqa: E402
from aiws.core import artifacts  # noqa: E402
from aiws.security import policy_engine as policy  # noqa: E402

BOX = base.BOX
DONE = {"role": "assistant", "content": "## Risultato\nFatto."}


class Files(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/segreto.txt")
            return self.end_headers()
        body = b"MZ\x90\x00programma" if self.path == "/finto.txt" else b"contenuto di prova\n"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Cu(unittest.TestCase):
    def setUp(self):
        core.STOP.reset()
        agent.Provider = base.Fake

    def start(self, script, request="obiettivo di prova", module="advanced"):
        base.Fake.script = list(script)
        a = agent.Agent()
        a.start(request, module=module)
        return a

    def finish(self, a, approve=False, on_pending=None):
        asked, end = [], time.time() + 60
        while a.running:
            self.assertLess(time.time(), end)
            if a.pending:
                asked.append(a.pending["title"])
                a.answer(a.pending["id"], approve)
            time.sleep(0.05)
        return asked

    def test_plan_progress_and_report(self):
        target = BOX / "cu-report.txt"
        a = self.start([base.call("update_plan", steps=["Scrivere il file", "Controllare"], current=1),
                        base.call("write_file", path=str(target), content="ciao"),
                        base.call("update_plan", steps=["Scrivere il file", "Controllare"], done=[1], current=2),
                        base.call("read_file", path=str(target)),
                        base.call("update_plan", steps=["Scrivere il file", "Controllare"], done=[1, 2]), DONE])
        self.finish(a)
        t = a.task
        self.assertEqual((t["status"], [s["status"] for s in t["steps"]], cu.progress(t)), ("completata", ["fatto"] * 2, 100))
        self.assertEqual(t["actions"], 2)  # il piano non conta come azione
        self.assertTrue(any("Verificato sul disco" in c for c in t["checks"]))
        for words in ("[✓] Scrivere il file", "write_file", "Verificato sul disco", "## Risultato"):
            self.assertIn(words, t["report"])
        self.assertIn("report.md", [x["name"] for x in artifacts.listing(t["id"])])

    def test_unfinished_steps_stay_unfinished(self):
        a = self.start([base.call("update_plan", steps=["Uno", "Due"], current=1), DONE])
        self.finish(a)
        self.assertEqual(cu.progress(a.task), 0)  # nessun passo segnato fatto d'ufficio

    def test_interface_action_must_be_checked(self):
        old = cu.BLIND, cu.LOOKS
        cu.BLIND, cu.LOOKS = {"wait"}, {"list_windows"}  # "wait" fa le veci di un clic, senza toccare il PC
        try:
            a = self.start([base.call("wait", seconds=1), DONE, base.call("list_windows"), DONE])
            self.finish(a)
            said = json.dumps(a.task["messages"], ensure_ascii=False)
            self.assertEqual(said.count("Prima di concludere verifica"), 1)
            self.assertFalse(a.task["unverified"])
            a = self.start([base.call("wait", seconds=1), DONE, DONE])  # non rilegge: lo dice il report
            self.finish(a)
            self.assertIn("non è stata ricontrollata", a.task["report"])
        finally:
            cu.BLIND, cu.LOOKS = old

    def test_originals_and_many_moves_ask_permission(self):
        for i in range(5):
            (BOX / f"m{i}.txt").write_text("x")
        (BOX / "originale.txt").write_text("vecchio\n")
        moves = [base.call("move_file", source=str(BOX / f"m{i}.txt"), destination=str(BOX / "spostati" / f"m{i}.txt"))
                 for i in range(5)]
        a = self.start(moves + [base.call("apply_diff", path=str(BOX / "originale.txt"), search="vecchio", replace="nuovo"), DONE])
        asked = self.finish(a, approve=False)
        self.assertEqual(len(asked), 3)  # 4° e 5° spostamento, modifica dell'originale
        self.assertEqual((BOX / "originale.txt").read_text(), "vecchio\n")
        self.assertTrue((BOX / "m3.txt").exists())
        self.assertEqual(len(list((BOX / "spostati").glob("*.txt"))), 3)
        self.assertEqual(a.task["interventions"], 3)

    def test_pause_edit_plan_and_stop(self):
        a = self.start([base.call("update_plan", steps=["Primo"], current=1), base.call("wait", seconds=2),
                        base.call("wait", seconds=1), DONE])
        while not a.task.get("steps"):
            time.sleep(0.02)
        a.pause(a.task["id"], True)
        for _ in range(100):
            if a.task["status"] == "in pausa":
                break
            time.sleep(0.05)
        self.assertEqual(a.task["status"], "in pausa")
        left = len(base.Fake.script)
        time.sleep(0.6)
        self.assertEqual(len(base.Fake.script), left)  # in pausa non chiede nulla all'AI
        a.edit_plan(a.task["id"], ["Nuovo primo", "Nuovo secondo"])
        a.pause(a.task["id"], False)
        self.finish(a)
        self.assertIn("modificato il piano", json.dumps(a.task["messages"], ensure_ascii=False))
        self.assertEqual(a.task["plan"], ["Nuovo primo", "Nuovo secondo"])
        a = self.start([base.call("wait", seconds=1), DONE])
        a.pause(a.task["id"], True)
        a.stop()
        self.finish(a)
        self.assertEqual((a.task["status"], a.paused), ("interrotta", False))
        self.assertIn("**Esito:** interrotta", a.task["report"])

    def test_resume_interrupted_task(self):
        a = self.start([base.call("wait", seconds=20), DONE])
        time.sleep(0.5)
        a.stop()
        self.finish(a)
        base.Fake.script = [DONE]
        a.start(resume_id=a.task["id"])
        self.finish(a)
        self.assertEqual(a.task["status"], "completata")

    def test_other_modules_unchanged_and_phone_excluded(self):
        a = self.start([DONE], module="computer")
        self.finish(a)
        self.assertNotIn("report", a.task)
        self.assertNotIn("advanced", remote.REMOTE_MODULES)

    def test_download_rules(self):
        for url in ("http://127.0.0.1/x.txt", "http://192.168.1.1/x.txt", "https://www.paypal.com/x.txt"):
            with self.assertRaises(safety.Blocked, msg=url):
                download._public(url)
        for name in ("setup.exe", "a.ps1", "b.msi", "senza"):
            self.assertEqual(policy.evaluate("download_file", {"url": "https://example.com/a", "path": str(BOX / name)},
                                             "autonomo").verdict, policy.DENY, name)
        decision = policy.evaluate("download_file", {"url": "https://example.com/a.txt", "path": str(BOX / "a.txt")}, "autonomo")
        self.assertEqual(decision.verdict, policy.CONFIRM)  # sempre con permesso
        self.assertEqual(policy.evaluate("download_file", {"url": "https://example.com/a.txt", "path": "C:\\Windows\\a.txt"},
                                         "autonomo").verdict, policy.DENY)

    def test_download_real_file(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Files)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        site = f"http://127.0.0.1:{server.server_port}"
        old = download._public
        download._public = lambda u: u if u.startswith(site) else old(u)  # solo nei test: sito sul PC stesso
        try:
            target = BOX / "scaricato.txt"
            self.assertIn("SHA-256", download.download(site + "/ok.txt", str(target)))
            self.assertEqual(target.read_bytes(), b"contenuto di prova\n")
            with open(f"{target}:Zone.Identifier") as mark:
                self.assertIn("ZoneId=3", mark.read())
            with self.assertRaisesRegex(ValueError, "Esiste già"):
                download.download(site + "/ok.txt", str(target))
            with self.assertRaisesRegex(safety.Blocked, "programma"):
                download.download(site + "/finto.txt", str(BOX / "finto.txt"))
            with self.assertRaises(safety.Blocked):  # il reindirizzamento viene ricontrollato
                download.download(site + "/redirect", str(BOX / "red.txt"))
            self.assertEqual([p.name for p in BOX.glob("*.parziale")] + [p.name for p in BOX.glob("finto*")], [])
        finally:
            download._public = old
            server.shutdown()

    def test_screen_is_a_png(self):
        data = cu.screen_png(320)
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(int.from_bytes(data[16:20], "big"), 320)


if __name__ == "__main__":
    unittest.main()
