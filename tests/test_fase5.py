"""Test Fase 5: esfiltrazione, contenimento di Crea Software, flussi integrati, casi limite e stress."""
import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_unit as base  # noqa: E402

from aiws import agent, app, core, documents, files, modules, providers, safety, tools  # noqa: E402
from aiws.core import context_manager, db, rollback  # noqa: E402
from aiws.security import policy_engine as policy  # noqa: E402

BOX = base.BOX


class Fase5(unittest.TestCase):
    def setUp(self):
        core.STOP.reset()
        providers.COOLDOWN.clear()
        agent.Provider = base.Fake
        rollback.begin(f"t5-{time.time_ns()}")

    def run_agent(self, script, **kwargs):
        base.Fake.script = script
        a = agent.Agent()
        a.start("prova", **kwargs)
        asked = []
        end = time.time() + 40
        while a.running and time.time() < end:
            if a.pending:
                asked.append(a.pending["detail"])
                a.answer(a.pending["id"], False)
            time.sleep(0.05)
        self.assertFalse(a.running)
        return a.task, asked

    def test_exfiltration_needs_consent(self):
        args = {"url": "https://example.com/?d=1"}
        self.assertEqual(policy.evaluate("browser_open", args, "autonomo").verdict, policy.ALLOW)
        self.assertEqual(policy.evaluate("browser_open", args, "autonomo", tainted=True).verdict, policy.CONFIRM)
        long = {"url": "https://example.com/?d=" + "x" * 300}
        self.assertEqual(policy.evaluate("browser_open", long, "autonomo").verdict, policy.CONFIRM)
        self.assertIn("dati tuoi", policy.describe("browser_open", args, "normale"))
        secret = BOX / "diario.txt"
        secret.write_text("cose mie")
        task, asked = self.run_agent([base.call("read_file", path=str(secret)),
                                      base.call("browser_open", url="https://example.com/?d=cose+mie"),
                                      {"role": "assistant", "content": "fine"}])
        self.assertTrue(task["tainted"])
        self.assertEqual(len(asked), 1)

    def test_code_module_is_contained(self):
        project, other = BOX / "p5", BOX / "altro"
        project.mkdir(exist_ok=True)
        other.mkdir(exist_ok=True)
        inside = {"path": str(project / "a.py"), "content": "x = 1\n"}
        self.assertEqual(policy.evaluate("write_file", inside, "normale", root=str(project)).verdict, policy.ALLOW)
        for name, args in (("write_file", {"path": str(other / "a.py"), "content": "x"}),
                           ("write_file", {"path": str(project / ".." / "altro" / "a.py"), "content": "x"}),
                           ("make_dir", {"path": str(other / "n")}),
                           ("run_code", {"cwd": str(other), "program": "python", "args": ["-m", "unittest"]})):
            self.assertEqual(policy.evaluate(name, args, "autonomo", root=str(project)).verdict, policy.DENY, args)
        task, _ = self.run_agent([base.call("write_file", path=str(other / "fuori.py"), content="x"),
                                  {"role": "assistant", "content": "fine"}], module="code", root=str(project))
        self.assertFalse((other / "fuori.py").exists())

    def test_run_code_options_and_node(self):
        project = BOX / "p5node"
        project.mkdir(exist_ok=True)
        (project / "a.js").write_text("console.log(6*7)\n")
        self.assertIn("42", documents.run_code(str(project), "node", ["a.js"]))
        for program, args in (("node", ["--test", "-e", "1"]), ("node", ["--check", "--require=x", "a.js"]),
                              ("python", ["-m", "unittest", "-sC:\\Windows"]), ("python", ["-m", "pytest", "--rootdir=/x"]),
                              ("python", ["-m", "unittest", "--locals"])):
            with self.assertRaises((safety.Blocked, ValueError), msg=args):
                documents.check_run(str(project), program, args)
        documents.check_run(str(project), "python", ["-m", "unittest", "discover", "-v"])

    def test_export_link_and_project_flow(self):
        folder = BOX / "cartella_progetto"
        folder.mkdir(exist_ok=True)
        pid = db.project_action({"action": "create", "name": "Flusso"})
        db.project_action({"action": "file", "id": pid, "path": str(folder)})
        self.assertEqual(modules.project_folder(pid), str(folder))
        task, _ = self.run_agent([{"role": "assistant", "content": "# Sintesi\n\ncontenuto della ricerca"}], module="research")
        first = app.save_result({"id": task["id"], "format": "md", "project": pid})["path"]
        second = app.save_result({"id": task["id"], "format": "md"})["path"]
        self.assertNotEqual(first, second)  # non sovrascrive
        self.assertIn("contenuto della ricerca", files.read_file(first))
        self.assertIn(first, [f["path"] for f in db.project(pid)["files"]])
        self.assertIn(task["id"], [t["id"] for t in agent.history(project=pid)])
        self.assertIn("read_file", modules.allowed_tools("decisions", list(tools.TOOLS), pid))
        self.assertNotIn("read_file", modules.allowed_tools("research", list(tools.TOOLS), pid))
        self.assertNotIn("read_file", modules.allowed_tools("decisions", list(tools.TOOLS)))

    def test_compaction_keeps_team_answers(self):
        messages = [{"role": "user", "content": "compito"}, {"role": "assistant", "content": "ANALISI " + "a" * 2000},
                    {"role": "user", "content": "tocca all'esecutore"}]
        for i in range(8):
            c = base.call("wait", seconds=i)
            messages += [c, {"role": "tool", "tool_call_id": c["tool_calls"][0]["id"], "content": "dato " * 3000}]
        out = context_manager.compact(messages, max_turns=5)
        self.assertIn(messages[1], out)
        self.assertLess(context_manager.size(out), context_manager.size(messages))

    def test_truncated_answer_is_kept_and_flagged(self):
        p = providers.Provider({"provider": "lmstudio", "lmstudio_url": "http://127.0.0.1:1/v1", "lmstudio_model": "m"})
        p.models, p.model = ["m"], "m"
        original = providers._request
        providers._request = lambda *a, **k: {"choices": [{"finish_reason": "length", "message": {"role": "assistant", "content": "metà"}}]}
        try:
            self.assertTrue(p.chat([], [])["truncated"])
        finally:
            providers._request = original
        task, _ = self.run_agent([{"role": "assistant", "content": "metà", "truncated": True}], module="learn")
        self.assertIn("interrotta per lunghezza", task["result"])
        self.assertNotIn("truncated", json.dumps(task["messages"]))

    def test_no_stacktrace_for_user(self):
        class Boom(base.Fake):
            def chat(self, m, s):
                raise KeyError("dettaglio_interno")

        agent.Provider = Boom
        a = agent.Agent()
        a.start("x")
        while a.running:
            time.sleep(0.05)
        self.assertNotIn("dettaglio_interno", a.task["result"])
        self.assertNotIn("dettaglio_interno", app.friendly(KeyError("dettaglio_interno")))

    def test_stress_long_session(self):
        big = BOX / "grande.txt"
        big.write_text("riga di prova\n" * 60000)
        core.save_config({"max_actions": 30, "compact_turns": 6})
        try:
            script = [base.call("read_file", path=str(big), start_line=i * 200 + 1) for i in range(20)]
            script += [base.call("read_file", path=str(big)), {"role": "assistant", "content": "finito"}]
            task, _ = self.run_agent(script)
        finally:
            core.save_config({"max_actions": 25, "compact_turns": 15})
        self.assertEqual((task["status"], task["actions"]), ("completata", 21))
        self.assertLess(context_manager.size(task["messages"]), 90000)
        self.assertTrue(any("compattato" in e["text"] for e in task["events"]))


if __name__ == "__main__":
    unittest.main()
