"""Ottimizzazioni: azioni in blocco, procedure salvate, scelta del modello, PowerShell di scorta."""
import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_unit as base  # noqa: E402

from aiws import agent, core, macros, providers, wintools  # noqa: E402

BOX = base.BOX


def steps(*items):
    return base.call("do_steps", steps=[{"tool": t, "args": json.dumps(a)} for t, a in items])


class NoAI:
    def __init__(self, cfg):
        raise AssertionError("non doveva usare l'AI")


class Veloce(unittest.TestCase):
    def setUp(self):
        core.STOP.reset()
        macros.clear()
        providers.COOLDOWN.clear()
        providers.RECENT.clear()
        agent.Provider = base.Fake

    def run_task(self, request, script=(), approve=False, **kwargs):
        base.Fake.script = list(script)
        a = agent.Agent()
        a.start(request, **kwargs)
        asked = []
        end = time.time() + 60
        while a.running:
            self.assertLess(time.time(), end)
            if a.pending:
                asked.append(a.pending["title"])
                a.answer(a.pending["id"], approve)
            time.sleep(0.05)
        return a, asked

    def test_batch_runs_all_and_stops_at_denied_confirmation(self):
        victim = BOX / "blocco.txt"
        victim.write_text("x")
        a, asked = self.run_task("blocco", [steps(("wait", {"seconds": 1}), ("delete_file", {"path": str(victim)}),
                                                  ("wait", {"seconds": 1})), {"role": "assistant", "content": "fine"}])
        self.assertEqual(len(asked), 1)  # la conferma resta anche dentro un blocco
        self.assertTrue(victim.exists())
        output = [m for m in a.task["messages"] if m["role"] == "tool"][0]["content"]
        self.assertIn("Non eseguiti: 1", output)
        self.assertEqual(output.count("<untrusted_external_data>"), 1)

    def test_batch_cannot_nest_or_bypass_profile(self):
        a, _ = self.run_task("x", [steps(("do_steps", {"steps": []})), {"role": "assistant", "content": "fine"}])
        self.assertIn("non è ammesso", [m for m in a.task["messages"] if m["role"] == "tool"][0]["content"])
        a, _ = self.run_task("y", [steps(("wait", {"seconds": 1})), {"role": "assistant", "content": "fine"}], module="prompt")
        self.assertIn("non disponibile", [m for m in a.task["messages"] if m["role"] == "tool"][0]["content"])

    def test_macro_replays_without_ai(self):
        script = [steps(("open_app", {"name": "Calcolatrice"}), ("wait", {"seconds": 1})), {"role": "assistant", "content": "Fatto."}]
        first, _ = self.run_task("Apri la Calcolatrice e aspetta!", script)
        self.assertEqual(macros.count(), 1)
        agent.Provider = NoAI
        second, _ = self.run_task("apri la calcolatrice e aspetta")
        self.assertEqual(second.task["status"], "completata")
        self.assertIn("senza usare l'AI", second.task["result"])
        self.assertEqual(second.task["actions"], 1)
        agent.Provider = base.Fake
        base.Fake.script = [{"role": "assistant", "content": "Ci ragiono."}]
        second.say(second.task["id"], "non ha funzionato")
        while second.running:
            time.sleep(0.05)
        self.assertEqual(macros.count(), 0)  # la risposta dell'utente fa dimenticare la procedura

    def test_macro_with_reading_uses_one_answer_without_tools(self):
        macros.save("quante finestre", [("list_windows", {})])
        seen = []

        class Answer(base.Fake):
            def chat(self, messages, schemas):
                seen.append((messages[-1]["content"], schemas))
                return {"role": "assistant", "content": "Sono tre."}

        agent.Provider = Answer
        a = agent.Agent()
        a.start("quante finestre")
        while a.running:
            time.sleep(0.05)
        self.assertEqual((a.task["result"], len(seen), seen[0][1]), ("Sono tre.", 1, []))
        self.assertIn("già state eseguite", seen[0][0])
        self.assertEqual(macros.count(), 1)

    def test_macro_does_not_replay_generated_text(self):
        self.assertFalse(macros.save("scrivi la data di oggi", [("type_text", {"window": "Notepad", "text": "30 novembre"})]))
        self.assertTrue(macros.save("scrivi ciao a tutti nel blocco note", [("type_text", {"window": "Notepad", "text": "Ciao a tutti"})]))

    def test_macro_still_asks_confirmation(self):
        core.save_config({"mode": "prudente"})
        try:
            macros.save("apri la cosa", [("open_app", {"name": "Calcolatrice"})])
            base.Fake.script = [{"role": "assistant", "content": "ok, non apro"}]
            a, asked = self.run_task("apri la cosa", base.Fake.script, approve=False)
            self.assertTrue(asked and "Apro" in asked[0])
            self.assertEqual(macros.count(), 0)  # fallita: si passa all'AI e si dimentica
            self.assertEqual(a.task["result"], "ok, non apro")
        finally:
            core.save_config({"mode": "normale"})

    def test_macro_never_saves_risky_or_failed(self):
        self.assertFalse(macros.save("a", [("delete_file", {"path": "x"})]))
        self.assertFalse(macros.save("b", [("click_at", {"window": "x", "x": 1, "y": 1})]))
        self.assertFalse(macros.save("c", [("list_windows", None)]))
        self.run_task("domanda", [base.call("list_windows"), {"role": "assistant", "content": "Quale intendi?"}])
        self.run_task("errore", [base.call("system_info", category="inesistente"), {"role": "assistant", "content": "no"}])
        self.run_task("altro modulo", [{"role": "assistant", "content": "x"}], module="prompt")
        self.assertEqual(macros.count(), 0)

    def test_model_choice(self):
        tried = []

        class P(providers.Provider):
            def __init__(self):
                self.name, self.models, self.model, self.strong, self.calls = "gemini", \
                    ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"], "", False, 0

            def _once(self, m, t, model=""):
                tried.append(model or self.model)
                if (model or self.model) == "gemini-3.5-flash-lite" and len(tried) == 1:
                    raise providers.ProviderError("occupato", True, "sovraccarico", 300)
                return {"role": "assistant", "content": "ok"}

        started = time.time()
        p = P()
        p.chat([], [])
        self.assertEqual(tried, ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])
        self.assertLess(time.time() - started, 1)  # nessuna attesa: si passa subito oltre
        p.chat([], [])
        self.assertEqual(tried[-1], "gemini-3.1-flash-lite")  # il modello occupato resta in pausa
        p.strong = True
        p.chat([], [])
        self.assertEqual(tried[-1], "gemini-3.5-flash")
        self.assertIn("gemini-3.5-flash-lite", json.loads((core.DATA / "cooldown.json").read_text()))
        self.assertFalse([m for m in providers.GEMINI_FAST + providers.GEMINI_STRONG if "pro" in m])
        providers.RECENT["m"] = providers.deque([time.time()] * providers.PER_MINUTE)
        self.assertGreater(providers._busy("m"), 50)

    def test_direct_command_needs_no_ai(self):
        self.assertEqual(macros.direct("Apri la Calcolatrice!"), [["open_app", {"name": "Calcolatrice"}]])
        for request in ("apri la calcolatrice e fai 2+2", "apri reddit", "apri PowerShell", "apri il file nota.txt",
                        "non aprire paint", "apri blocco note, scrivi ciao"):
            self.assertEqual(macros.direct(request), [], request)
        agent.Provider = NoAI
        a, _ = self.run_task("apri la calcolatrice")
        self.assertEqual((a.task["status"], a.task["ai_calls"], a.task["actions"]), ("completata", 0, 1))
        self.assertIn("comando diretto", a.task["result"])
        self.assertEqual(macros.count(), 0)

    def test_slow_model_gets_a_backup(self):
        def make(behaviour):
            class P(providers.Provider):
                def __init__(self):
                    self.name, self.models, self.model, self.strong, self.calls = "gemini",                         ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"], "", False, 0

                def _once(self, m, t, model=""):
                    return behaviour(model or self.model)
            return P()

        def slow_first(model):
            if model == "gemini-3.5-flash-lite":
                time.sleep(3)
            return {"role": "assistant", "content": model}

        old, providers.HEDGE = providers.HEDGE, 0.3
        try:
            p = make(slow_first)
            started = time.time()
            self.assertEqual(p.chat([], [1])["content"], "gemini-3.1-flash-lite")
            self.assertLess(time.time() - started, 2)
            self.assertEqual((p.model, p.calls), ("gemini-3.1-flash-lite", 2))
            self.assertIn("gemini-3.5-flash-lite", providers.COOLDOWN)
            providers.COOLDOWN.clear()
            p = make(lambda model: {"role": "assistant", "content": "subito"})
            p.chat([], [1])
            self.assertEqual(p.calls, 1)  # se risponde in tempo non si spreca quota

            def backup_fails(model):
                if model == "gemini-3.1-flash-lite":
                    raise providers.ProviderError("occupato", True, "sovraccarico", 300)
                time.sleep(0.8)
                return {"role": "assistant", "content": "primo"}

            self.assertEqual(make(backup_fails).chat([], [1])["content"], "primo")
            self.assertIn("gemini-3.1-flash-lite", providers.COOLDOWN)
        finally:
            providers.HEDGE = old
            providers.COOLDOWN.clear()

    def test_model_list_is_cached(self):
        asked = []
        old, providers.gemini_models = providers.gemini_models, lambda key: asked.append(key) or ["gemini-3.5-flash-lite"]
        try:
            (core.DATA / "models.json").unlink(missing_ok=True)
            providers._cached_models("k", "enc1")
            self.assertEqual(providers._cached_models("k", "enc1"), ["gemini-3.5-flash-lite"])
            providers._cached_models("k", "enc2")  # chiave cambiata: si richiede
            self.assertEqual(len(asked), 2)
        finally:
            providers.gemini_models = old
            (core.DATA / "models.json").unlink(missing_ok=True)

    def test_save_survives_a_reader_and_stop_window_is_ignored(self):
        a, _ = self.run_task("salva", [{"role": "assistant", "content": "ok"}])
        path = core.DATA / "tasks" / f"{a.task['id']}.json"
        reader = path.open("rb")
        agent.threading.Timer(0.3, reader.close).start()
        a._save()
        self.assertTrue(reader.closed)
        old, wintools.windows = wintools.windows, lambda: [{"id": 1, "title": "AI Workstation STOP"}, {"id": 2, "title": "Paint"}]
        try:
            self.assertEqual([w["id"] for w in wintools._opened(set())], [2])
        finally:
            wintools.windows = old

    def test_spare_powershell(self):
        core.powershell("$lasciato='si'; 'primo'")
        self.assertEqual(core.powershell('"[$lasciato] città $($a.n)"', {"n": "è'\"; exit"}), "[] città è'\"; exit")
        time.sleep(4)  # la scorta è pronta
        started = time.time()
        self.assertEqual(core.powershell("'veloce'"), "veloce")
        self.assertLess(time.time() - started, 2)
        with self.assertRaises(RuntimeError):
            core.powershell("throw 'guasto'")


if __name__ == "__main__":
    unittest.main()
