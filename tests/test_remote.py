"""Controllo remoto con un finto Supabase: firme, scadenza, replay, e compatibilità della firma con la PWA."""
import json
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_unit as base  # noqa: E402

from aiws import agent, core, remote  # noqa: E402

DEVICE, CODE = "11111111-1111-1111-1111-111111111111", "ABCD-EFGH-JKLM-NPQR-STUV"
DOCS = Path(__file__).resolve().parent.parent / "docs"


def command(kind, data, code=CODE, ts=None, nonce=None):
    payload = json.dumps(dict(data, ts=ts or time.time(), n=nonce or str(time.time_ns())))
    return {"id": str(time.time_ns()), "kind": kind, "payload": payload, "signature": remote.sign(code, DEVICE, kind, payload)}


class Cloud(remote.Remote):
    """Risponde come il servizio, in memoria."""

    def __init__(self, a):
        super().__init__(a)
        self.queue, self.state, self.outcomes = [], None, []

    def _token(self):
        return "t"

    def _call(self, method, path, body=None, token="", prefer=""):
        if method == "GET":
            out, self.queue = self.queue, []
            return out
        if "aiws_devices" in path:
            self.state = body
        elif "outcome" in (body or {}):
            self.outcomes.append(body["outcome"])


class RemoteTest(unittest.TestCase):
    def setUp(self):
        core.STOP.reset()
        agent.Provider = base.Fake
        core.save_config({"remote_device": DEVICE, "remote_secret_enc": core.encrypt(CODE), "remote_refresh_enc": core.encrypt("r"),
                          "mode": "autonomo"})
        self.a = agent.Agent()
        self.r = Cloud(self.a)

    def tearDown(self):
        self.a.stop("test")
        core.save_config({"remote_device": "", "remote_secret_enc": "", "remote_refresh_enc": "", "mode": "normale"})

    def wait(self, condition):
        end = time.time() + 20
        while not condition():
            self.assertLess(time.time(), end)
            time.sleep(0.05)

    def test_rejects_unsigned_old_and_repeated(self):
        good = command("prompt", {"text": "x"}, nonce="uno")
        for bad, why in ((command("prompt", {"text": "x"}, code="ZZZZ-ZZZZ-ZZZZ-ZZZZ-ZZZZ"), "firma"),
                         (dict(good, kind="stop"), "firma"), (dict(good, payload=good["payload"].replace('"x"', '"y"')), "firma"),
                         (command("prompt", {"text": "x"}, ts=time.time() - 3600), "scaduto")):
            self.assertIn(why, self.r.handle(bad, CODE, DEVICE))
        self.assertIn("firma", self.r.handle(good, CODE, "altro-dispositivo"))
        self.assertIsNone(self.a.task)
        base.Fake.script = [{"role": "assistant", "content": "fatto"}]
        self.assertEqual(self.r.handle(good, CODE, DEVICE), "ok")
        self.wait(lambda: not self.a.running)
        self.assertEqual(self.r.handle(good, CODE, DEVICE), "comando già eseguito")
        self.assertIn("non disponibile", self.r.handle(command("prompt", {"module": "code", "text": "x"}), CODE, DEVICE))

    def test_flow_confirmation_and_private_tasks(self):
        victim = base.BOX / "remoto.txt"
        victim.write_text("x")
        base.Fake.script = [base.call("delete_file", path=str(victim)), {"role": "assistant", "content": "ok, non eliminato"}]
        self.r.queue = [command("prompt", {"text": "elimina il file"})]
        self.r.step()
        self.wait(lambda: self.a.pending)
        self.r.step()
        state = json.loads(self.r.state["state"])
        self.assertEqual(self.r.state["state_signature"], remote.sign(CODE, DEVICE, "state", self.r.state["state"]))
        self.assertIn("Elimino", state["pending"]["title"])  # anche in modalità autonoma serve il permesso
        self.r.queue = [command("confirm", {"id": state["pending"]["id"], "approved": False})]
        self.r.step()
        self.wait(lambda: not self.a.running)
        self.assertTrue(victim.exists())
        base.Fake.script = [{"role": "assistant", "content": "continuo"}]
        self.r.queue = [command("reply", {"task": self.a.task["id"], "text": "va bene"})]
        self.r.step()
        self.wait(lambda: not self.a.running)
        self.assertEqual(self.r.outcomes, ["ok", "ok", "ok"])
        # un'attività avviata sul PC non viene pubblicata né è comandabile dal telefono
        base.Fake.script = [{"role": "assistant", "content": "segreto locale"}]
        self.a.start("cosa privata")
        self.wait(lambda: not self.a.running)
        self.assertNotIn("segreto", self.r.snapshot())
        self.assertIn("non è più attiva", self.r.handle(command("reply", {"task": self.a.task["id"], "text": "y"}), CODE, DEVICE))

    @unittest.skipUnless(shutil.which("node"), "serve Node")
    def test_pwa_signature_and_phone_actions(self):
        script = r"""
const fs=require('fs'),{webcrypto}=require('crypto');
const src=fs.readFileSync(process.argv[1]+'/app.js','utf8');
const piece=src.slice(src.indexOf('const clean ='),src.indexOf('async function command'));
const sign=new Function('crypto','TextEncoder',piece+';return sign;')(webcrypto,TextEncoder);
const P=require(process.argv[1]+'/phone.js');
sign(process.argv[2],process.argv[3],'prompt','{"a":"è"}').then(s=>console.log(JSON.stringify({s,
 bad:[P.build({type:'web',url:'javascript:alert(1)'}),P.build({type:'web',url:'http://x.it'}),P.build({type:'altro'})],
 call:P.build({type:'call',number:'333 12-34'}).url,ev:P.build({type:'event',start:'2026-12-01T09:30',title:'a;b'}).ics,
 rule:P.rules('chiama 333 1234567').actions[0].type})));
"""
        out = subprocess.run(["node", "-e", script, str(DOCS), CODE, DEVICE], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertEqual(data["s"], remote.sign(CODE, DEVICE, "prompt", '{"a":"è"}'))
        self.assertEqual((data["bad"], data["call"], data["rule"]), ([None, None, None], "tel:3331234", "call"))
        self.assertIn("DTSTART:20261201T093000", data["ev"])
        self.assertIn("SUMMARY:a\\;b", data["ev"])


if __name__ == "__main__":
    unittest.main()
