"""Fasi 2-7 senza AI: procedure, coda, orari, memoria, PC Doctor, ricerca programmi, project builder."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_unit as base  # noqa: E402

from aiws import agent, app, core, doctor, modules, planner, software  # noqa: E402
from aiws.core import db  # noqa: E402
from aiws.security import policy_engine as policy  # noqa: E402

DONE = {"role": "assistant", "content": "Fatto."}


class Tools(unittest.TestCase):
    def setUp(self):
        core.STOP.reset()
        agent.Provider = base.Fake
        db.execute("DELETE FROM items WHERE kind='workflow'")
        db.execute("DELETE FROM memory")
        core.save_config({"memory_on": True})

    def test_workflow_save_edit_duplicate_delete(self):
        first = planner.save_workflow({"title": "Ordina", "goal": "Ordina i file", "steps": ["Guarda", "Sposta"]})
        planner.save_workflow({"id": first, "title": "Ordina bene", "goal": "Ordina i file", "steps": ["Guarda"]})
        copy = planner.duplicate(first)
        self.assertEqual([w["title"] for w in planner.workflows()], ["Ordina bene", "Ordina bene (copia)"])
        self.assertIn("1. Guarda", planner.request_of(first))
        planner.delete(copy)
        self.assertEqual(len(planner.workflows()), 1)
        for bad in ({"title": "x", "goal": "la password: abc123"}, {"title": "x", "goal": "y", "at": "25:00"}):
            self.assertRaises(ValueError, planner.save_workflow, bad)

    def test_queue_runs_in_order_and_stop_empties_it(self):
        a = agent.Agent()
        queue = planner.Queue(a)
        base.Fake.script = [DONE, DONE]
        queue.add("primo obiettivo")
        queue.add("secondo obiettivo")
        queue.step()
        self.assertEqual((a.task["request"], a.task["careful"], queue.titles()),
                         ("primo obiettivo", True, ["secondo obiettivo"]))
        a.thread.join(20)
        queue.add("terzo")
        a.stop("prova")
        self.assertEqual(queue.titles(), [])

    def test_schedule_fires_once_a_day_and_not_late(self):
        queue = planner.Queue(agent.Agent())
        planner.save_workflow({"title": "Sera", "goal": "controlla", "at": "18:30"})
        day = lambda hour, minute: time.struct_time((2026, 12, 1, hour, minute, 0, 1, 335, 0))
        queue.due(day(18, 29))
        queue.due(day(19, 0))
        self.assertEqual(queue.titles(), [])
        queue.due(day(18, 31))
        queue.due(day(18, 32))
        self.assertEqual(queue.titles(), ["controlla"])

    def test_memory_can_be_disabled(self):
        planner.memory_action({"action": "add", "text": "Rispondi breve"})
        planner.memory_action({"action": "pc"})
        planner.memory_action({"action": "pc"})
        self.assertEqual(len(db.memory()), 2)
        self.assertIn("Rispondi breve", modules.context(None))
        planner.memory_action({"action": "toggle", "on": False})
        self.assertNotIn("Rispondi breve", modules.context(None))
        self.assertIn("Rispondi breve", planner.export()["memoria"])

    def test_doctor_separates_evidence_from_guesses(self):
        report = doctor.analyse({"disks": [{"name": "C:", "size": 100e9, "free": 5e9}], "no_defender": True,
                                 "firewall": [{"name": "Public", "on": False}], "network": ["Wi-Fi"], "dns": [True]})
        self.assertEqual([p["gravita"] for p in report["problemi"]], ["alta", "alta"])
        self.assertIn("5.0 GB liberi", report["problemi"][0]["prove"])
        self.assertIn("antivirus Microsoft", report["non_letti"])

    def test_software_parsing_and_install_needs_permission(self):
        text = ("Nome       Id                 Versione\n" + "-" * 40 + "\n"
                "PDF Over   A-SIT.PDF-Over     4.4.9\nriga rotta senza identificativo\n")
        self.assertEqual(software.parse(text), [{"nome": "PDF Over", "id": "A-SIT.PDF-Over", "versione": "4.4.9"}])
        for bad in ("x; Remove-Item C:\\", "--all", ""):
            self.assertRaises(ValueError, software.install_request, bad)
        command = "winget install --id 7zip.7zip --exact --source winget"
        self.assertEqual(policy.evaluate("run_powershell", {"code": command}, "autonomo").verdict, policy.CONFIRM)

    def test_project_builder_refuses_unsafe_or_used_folders(self):
        for bad in ("..\\fuori", "a/b", ""):
            self.assertRaises(ValueError, app.new_project, {"name": bad, "goal": "x"}, None)


if __name__ == "__main__":
    unittest.main()
