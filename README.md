# AI Workstation

La tua intelligenza artificiale personale: un'app per **Windows** che usa davvero il PC (con le tue conferme) e una
**PWA** per iPhone e Android da cui comandarlo.

- PWA: https://andreapollastrelli95.github.io/ai-workstation/
- Programma Windows: questo repository.

## Cosa fa dove
| Dove | Cosa può fare |
|---|---|
| PC Windows | App, finestre, file nelle cartelle autorizzate, Edge, diagnostica, documenti, ricerca web |
| Telefono (PWA) | Comandare il tuo PC; preparare chiamate, messaggi, e-mail, mappe, eventi, ricerche; avviare Comandi Rapidi su iPhone |

Nessuna app web può controllare un telefono: sul telefono le azioni si eseguono con il tuo tocco.

## Installare la PWA
1. Apri il link della PWA (Safari su iPhone, Chrome su Android).
2. iPhone: Condividi › **Aggiungi alla schermata Home**. Android: ⋮ › **Installa app**.
3. Crea il tuo account e conferma l'e-mail.

## Installare il programma su un PC Windows 10/11
1. Installa [Python](https://www.python.org/downloads/windows/) 3.12 o successivo (con *tcl/tk*). Servono Edge e PowerShell, già presenti.
2. Scarica questo repository (**Code › Download ZIP**) ed estrailo.
3. Apri PowerShell nella cartella ed esegui `powershell -ExecutionPolicy Bypass -File install.ps1`
4. Sul Desktop compare **AI Workstation**. In *Impostazioni* inserisci la tua chiave Gemini gratuita
   ([aistudio.google.com/apikey](https://aistudio.google.com/apikey)) oppure usa LM Studio.

## Collegare telefono e PC
1. Sul PC: *Impostazioni › Telefono* › accedi con il tuo account › **Mostra il codice di abbinamento**.
2. Sul telefono: ⚙ › scegli il PC e scrivi il codice.
3. Scrivi «sul PC controlla la stampante» oppure «sul telefono chiama …».

Il PC deve essere acceso con AI Workstation in esecuzione (anche a finestra chiusa).

## Sicurezza
- Il PC non apre porte: interroga lui la coda dei comandi.
- Ogni comando è firmato (HMAC-SHA256) con il codice di abbinamento, che non viene mai inviato al servizio.
  Chi avesse solo il tuo account non può comandare il PC.
- Dal telefono valgono le stesse conferme del PC; l'autonomia estesa e l'esecuzione di codice sono escluse.
- Banche, pagamenti, password e terminali sono bloccati. STOP dal telefono, e Ctrl+Alt+Q sul PC.
- **Privacy:** richieste e risultati delle attività avviate dal telefono passano da Supabase e sono leggibili da chi
  amministra il progetto Supabase; ciò che l'AI legge va al provider scelto (con Gemini: a Google).
- Non è una sandbox di sistema operativo: ciò che autorizzi ha i tuoi permessi.

## Usare un tuo servizio
Crea un progetto Supabase, esegui `supabase/schema.sql` nel *SQL Editor*, aggiungi l'indirizzo della PWA in
*Authentication › URL Configuration › Redirect URLs*, poi sostituisci URL e chiave pubblica in `docs/config.js`
e in `aiws/core/__init__.py`.

## Sviluppo
Solo libreria standard di Python, nessuna dipendenza. Test: `python -m unittest discover -s tests`.
