"""Conversazione: risposta dopo il risultato, messaggio mentre lavora, ripresa dopo STOP ed errore."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_unit as base  # noqa: E402

from aiws import agent, core, providers  # noqa: E402


def answer(text):
    return {"role": "assistant", "content": text}


class Recorder(base.Fake):
    seen = []

    def chat(self, messages, schemas):
        Recorder.seen.append([m.get("content") for m in messages if m["role"] == "user"])
        return super().chat(messages, schemas)


class Chat(unittest.TestCase):
    def setUp(self):
        core.STOP.reset()
        providers.COOLDOWN.clear()
        agent.Provider = Recorder
        Recorder.seen = []
        self.a = agent.Agent()

    def wait(self):
        end = time.time() + 30
        while self.a.running:
            self.assertLess(time.time(), end)
            time.sleep(0.05)

    def test_reply_continues_with_context(self):
        base.Fake.script = [answer("Vuoi che apra Reddit?"), answer("Aperto."), answer("Fatto anche questo.")]
        task = self.a.start("apri reddit")
        self.wait()
        self.assertEqual(self.a.say(task, "sì"), task)
        self.wait()
        self.assertIn("apri reddit", Recorder.seen[-1][0])
        self.assertEqual(Recorder.seen[-1][-1], "sì")
        self.a.say(task, "ancora")
        self.wait()
        self.assertEqual([m["who"] for m in self.a.task["chat"]], ["ai", "tu", "ai", "tu"])
        self.assertEqual((self.a.task["result"], self.a.task["status"]), ("Fatto anche questo.", "completata"))
        self.assertEqual(agent.load_task(task)["chat"], self.a.task["chat"])
        with self.assertRaises(ValueError):
            self.a.say(task, "  ")

    def test_message_while_working(self):
        base.Fake.script = [base.call("wait", seconds=2), answer("visto il messaggio")]
        task = self.a.start("lavora")
        end = time.time() + 10
        while not any(e["kind"] == "azione" for e in self.a.task["events"]):
            self.assertLess(time.time(), end)
            time.sleep(0.05)
        self.a.say(task, "usa il file blu")
        self.wait()
        self.assertEqual(Recorder.seen[-1][-1], "usa il file blu")
        self.assertEqual(self.a.task["chat"], [{"who": "tu", "text": "usa il file blu"}])

    def test_reply_after_stop_and_error(self):
        base.Fake.script = [base.call("wait", seconds=100)]
        task = self.a.start("blocco")
        time.sleep(0.5)
        self.a.stop("test")
        self.wait()
        self.assertEqual(self.a.task["status"], "interrotta")
        base.Fake.script = [answer("ripreso")]
        self.a.say(task, "salta quel passo")
        self.wait()
        self.assertEqual((self.a.task["status"], Recorder.seen[-1][-1]), ("completata", "salta quel passo"))

        class Broken(Recorder):
            def prepare(self):
                raise providers.ProviderError("rete assente")

        agent.Provider = Broken
        other = self.a.start("prima richiesta")
        self.wait()
        agent.Provider = Recorder
        base.Fake.script = [answer("ora va")]
        self.a.say(other, "riprova")
        self.wait()
        self.assertIn("prima richiesta", Recorder.seen[-1][0])  # la richiesta originale non si perde
        self.assertEqual(Recorder.seen[-1][-1], "riprova")


if __name__ == "__main__":
    unittest.main()
