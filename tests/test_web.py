"""Browser: pagine lunghe, menu a tendina, riquadri, shadow DOM, nuove schede, procedure web. Usa Edge nascosto."""
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_unit as base  # noqa: E402

from aiws import agent, browser, core, macros, safety  # noqa: E402
from aiws.security import policy_engine as policy  # noqa: E402

LINKS = "".join(f"<a href='#v{i}'>Voce numero {i}</a><br>" for i in range(150))
PAGES = {
    "/": f"""<title>Prova</title><nav>{LINKS}</nav>
<form method=post action=/inviato>
<label for=n>Nome cliente</label><input id=n name=cliente>
<label for=c>Città</label><select id=c name=citta><option value="">scegli</option><option value=rm>Roma</option><option value=mi>Milano</option></select>
<label><input type=checkbox name=extra value=pane>Pane</label>
<input type=password name=segreta aria-label="Parola segreta" value=nonleggere>
<button>Invia ordine</button></form>
<iframe srcdoc="<p>Testo nel riquadro</p><button onclick=&quot;this.textContent='Premuto'&quot;>Bottone interno</button>" width=400 height=120></iframe>
<iframe src="http://altro.invalid/x?token=1" width=300 height=100></iframe>
<div id=ombra></div><script>ombra.attachShadow({{mode:'open'}}).innerHTML='<button>Nascosto nello shadow</button>'</script>
<a href=/seconda target=_blank>Apri scheda nuova</a>
<input type=radio name=taglia id=media><label for=media>Media</label>
<a href="#copertina"><img alt="Elimina tutto" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" width=30 height=30></a>
<select id=senzanome><option>uno</option><option>due</option></select>
<p style="margin-top:3000px">fondo pagina</p>""",
    "/seconda": "<title>Seconda</title><main><p>Sei nella seconda scheda.</p><button>Avanti</button></main>",
    "/elenco": "<title>Elenco</title>" + "".join(f"<article>Libro {i} - prezzo {i} euro, descrizione abbastanza lunga</article>" for i in range(6)),
}


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = ("<meta charset=utf-8>" + PAGES.get(self.path.split("#")[0], "nulla")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def index_of(snapshot: str, words: str) -> int:
    line = next(x for x in snapshot.split("\n") if x.startswith("[") and words in x)
    return int(line[1:line.index("]")])


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.old = browser.PROFILE, browser.HEADLESS, safety.check_url
        browser.PROFILE = Path(tempfile.mkdtemp(prefix="aiws-edge-"))
        browser.HEADLESS = True
        # solo nei test: il sito di prova è sul PC stesso
        safety.check_url = lambda u: u if u.startswith(cls.url) else cls.old[2](u)

    @classmethod
    def tearDownClass(cls):
        try:
            browser._with_page(lambda p: p.call("Browser.close"))
        except Exception:
            pass
        browser.PROFILE, browser.HEADLESS, safety.check_url = cls.old
        cls.server.shutdown()

    def setUp(self):
        core.STOP.reset()
        browser._target = ""

    def open(self, path="/"):
        return browser.open_url(self.url + path)

    def test_long_page_shows_fields_and_finds_the_rest(self):
        s = self.open()
        self.assertIn("Nome cliente", s)  # i campi dopo 150 link restano raggiungibili
        self.assertIn("elementi non elencati", s)
        self.assertIn("Voce numero 140", browser.read_page("numero 140"))
        self.assertIn("Testo nel riquadro", s + browser.read_page("riquadro"))
        self.assertIn("Nascosto nello shadow", browser.read_page("shadow"))
        self.assertIn("http://altro.invalid/x", s)
        self.assertNotIn("token=1", s)
        self.assertNotIn("nonleggere", s + browser.read_page("segreta"))
        self.assertLess(len(s), 8500)

    def test_list_page_reads_every_item(self):
        self.assertIn("Libro 5", self.open("/elenco"))

    def test_select_check_and_stable_numbers(self):
        s = self.open()
        city, name = index_of(s, "Città"), index_of(s, "Nome cliente")
        browser.fill(name, "Mario")
        after = browser.select(city, "Milano")
        self.assertIn("scelto: Milano", after)
        self.assertEqual((index_of(after, "Città"), index_of(after, "Nome cliente")), (city, name))
        self.assertIn('= "Mario"', after)
        with self.assertRaisesRegex(ValueError, "Roma"):
            browser.select(city, "Napoli")
        self.assertIn("(selezionato)", browser.click(index_of(after, "Pane")))

    def test_frame_click_and_new_tab(self):
        s = self.open()
        self.assertIn("Premuto", browser.click(index_of(browser.read_page("interno"), "Bottone interno")) + browser.read_page("Premuto"))
        second = browser.click(index_of(browser.read_page("scheda nuova"), "scheda nuova"))
        self.assertIn("nuova scheda", second)
        self.assertIn("Sei nella seconda scheda", second)
        self.assertIn("Sei nella seconda scheda", browser.read_page())
        self.assertTrue(s)

    def test_radio_image_link_and_nameless_menu(self):
        self.open()
        self.assertIn("(selezionato)", browser.select(index_of(browser.read_page("Media"), "Media"), "Media"))
        image = index_of(browser.read_page("Elimina tutto"), "Elimina tutto")
        self.assertEqual(policy.evaluate("browser_click", {"index": image}, "autonomo").verdict, policy.CONFIRM)
        menu = next(i for i, info in browser.elements("select") if info["id"] == "senzanome")
        stable = macros.stable_args({"index": menu, "option": "due"}, "browser_select")
        self.assertEqual(macros.resolve("browser_select", stable)["index"], menu)
        self.assertTrue(macros.save("scegli due", [("browser_select", stable)]))
        macros.clear()

    def test_scroll(self):
        self.open()
        self.assertIn("fondo pagina", browser.scroll("fine"))
        with self.assertRaises(ValueError):
            browser.scroll("di lato")

    def test_policy_still_protects(self):
        self.open()
        submit = index_of(browser.read_page("Invia ordine"), "Invia ordine")
        decision = policy.evaluate("browser_click", {"index": submit}, "autonomo")
        self.assertEqual(decision.verdict, policy.CONFIRM)
        self.assertIn("«Invia ordine»", decision.say)
        secret = index_of(browser.read_page("segreta"), "segreta")
        for name, args in (("browser_type", {"index": secret, "text": "x"}), ("browser_click", {"index": secret})):
            self.assertEqual(policy.evaluate(name, args, "autonomo").verdict, policy.DENY, name)

    def run_task(self, request, script=()):
        base.Fake.script = list(script)
        a = agent.Agent()
        a.start(request)
        asked, end = [], time.time() + 90
        while a.running:
            self.assertLess(time.time(), end)
            if a.pending:
                asked.append(a.pending["title"])
                a.answer(a.pending["id"], False)
            time.sleep(0.05)
        return a, asked

    def test_web_procedure_replays_by_element_name(self):
        macros.clear()
        old, agent.Provider = agent.Provider, base.Fake
        try:
            s = self.open()
            city = index_of(s, "Città")
            request = f"vai su {self.url} e scegli Milano"
            script = [base.call("browser_open", url=self.url + "/"), base.call("browser_select", index=city, option="Milano"),
                      {"role": "assistant", "content": "Fatto."}]
            self.run_task(request, script)
            self.assertEqual(macros.count(), 1)
            saved = macros.find(request)
            self.assertEqual(saved[1][1]["element"]["label"], "Città")
            self.assertNotIn("index", saved[1][1])
            browser._with_page(lambda p: p.call("Page.navigate", url="about:blank"))
            a, _ = self.run_task(request, [{"role": "assistant", "content": "Milano scelta."}])
            self.assertEqual((a.task["status"], a.task["result"], a.task["replayed"]), ("completata", "Milano scelta.", True))
            self.assertIn("scelto: Milano", browser.read_page("Città"))
            # elemento cambiato: la procedura non indovina, passa all'AI
            saved[1][1]["element"]["label"] = "Provincia"
            macros.save(request, saved)
            a, _ = self.run_task(request, [{"role": "assistant", "content": "Controllo io."}])
            self.assertEqual(a.task["result"], "Controllo io.")
            self.assertTrue(any("non più valida" in e["text"] for e in a.task["events"]))
            self.assertEqual(macros.count(), 0)
        finally:
            agent.Provider = old

    def test_web_procedure_asks_again_before_sending(self):
        macros.clear()
        old, agent.Provider = agent.Provider, base.Fake
        try:
            self.open()
            info = next(i for _, i in browser.elements("button") if i["label"] == "Invia ordine")
            request = "invia l'ordine di prova"
            macros.save(request, [("browser_open", {"url": self.url + "/"}), ("browser_click", {"element": macros._identity(info)})])
            _, asked = self.run_task(request, [{"role": "assistant", "content": "Non inviato."}])
            self.assertTrue(asked and "Invia ordine" in asked[0])
        finally:
            agent.Provider = old

    def test_procedure_does_not_keep_generated_text_or_nameless_elements(self):
        element = {"element": {"tag": "input", "label": "Data", "name": ""}}
        self.assertFalse(macros.save("scrivi la data", [("browser_type", dict(element, text="30 novembre"))]))
        self.assertFalse(macros.save("premi", [("browser_click", {"element": {"label": "", "name": ""}})]))


if __name__ == "__main__":
    unittest.main()
