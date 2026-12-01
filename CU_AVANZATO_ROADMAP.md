# CU Avanzato — roadmap

Aggiornata il 1 dicembre 2026. Fase 1 realizzata (versione 6.0.0).

## 1. Analisi iniziale

- **Linguaggi**: Python 3.12 (libreria standard + `comtypes`), HTML/JavaScript senza librerie. Windows 11 ARM64 con Smart App Control attivo.
- **Architettura**: server locale protetto da chiave di sessione, interfaccia in una finestra di Edge, un solo motore agentico (`agent.py`), tutte le azioni passano da `security/policy_engine.py`.
- **AI**: formato OpenAI; Gemini gratuito oppure LM Studio locale, scelti nelle Impostazioni.
- **Computer Use**: UI Automation per le finestre, Edge controllato via DevTools per il web, tastiera e mouse con ctypes, OCR di Windows. Gli screenshot vanno all'AI solo se abilitati.
- **Già presenti**: log, registro di controllo in sola aggiunta, cronologia, ripresa delle attività, conferme, Rollback dei file, STOP e Ctrl+Alt+Q, memoria scritta dall'utente, progetti, automazioni, procedure salvate, comando dal telefono.

## 2. Funzionalità da preservare

Computer Use e gli altri moduli, Impostazioni, telefono (PWA), comandi diretti e procedure salvate, regole di sicurezza. La Fase 1 non le sostituisce: CU Avanzato è un profilo in più dello stesso motore.

## 3. Architettura

| Modulo richiesto | Dove sta oggi |
|---|---|
| Agent Planner, Verification, Report | `aiws/cu.py` |
| Task Manager (pausa, modifica piano, ripresa) | `aiws/agent.py` |
| Computer Vision, Mouse e tastiera | `aiws/wintools.py`, `aiws/uia.py` |
| Browser Agent | `aiws/browser.py` |
| Tool Manager | `aiws/tools/`, `aiws/download.py` |
| Safety e permessi | `aiws/security/`, `aiws/safety.py` |
| Memoria | `aiws/core/db.py`, `aiws/macros.py` |
| Provider AI | `aiws/providers.py` |
| Logging | `aiws/core/audit.py` |
| Interfaccia | `web/index.html`, `web/cu.js` |

## 4. Piano per fasi

| Fase | Contenuto | Stato |
|---|---|---|
| 1 | Stella, dashboard, obiettivi, piano dinamico, pausa/annulla/modifica, verifica, permessi, report, schermo dal vivo, scaricamento file, benchmark | **fatta** |
| 2 | Memoria del PC e dell'utente, procedure da salvare su proposta, esportazione, disattivazione | da fare (oggi: memoria manuale) |
| 3 | Editor di workflow, duplicazione, pianificazione | da fare (oggi: Automazioni) |
| 4 | PC Doctor: diagnosi strutturata (rilevato, probabile, prove, gravità, rischio) | da fare (oggi: versione base come obiettivo guidato) |
| 5 | Ricerca software e installazione controllata, ricerca con tabelle e grafici | da fare (oggi: confronto, e `winget` con conferma non provato) |
| 6 | Project Builder dentro CU Avanzato | da fare (oggi: modulo Crea Software) |
| 7 | Coda di attività, notifiche, più agenti | da fare (oggi: un'attività alla volta, Team AI) |

**Prossimo passo: Fase 2.** Memoria raccolta solo con il tuo consenso, visibile e cancellabile, e la domanda «Vuoi salvare questa procedura?» dopo un successo.

## 5. Cosa fa la Fase 1

- Piano visibile con passi fatti, in corso, in attesa di permesso, falliti; avanzamento e tempo.
- Pausa (prima della prossima azione), Annulla, Riprendi, modifica del piano mentre lavora.
- Verifica: i file creati, spostati, eliminati o scaricati vengono ricontrollati sul disco; dopo un clic o un tasto l'agente deve rileggere prima di concludere, altrimenti il report lo segnala.
- Report ricavato dal registro di controllo (non dalle parole dell'AI), salvabile in Word.
- Permessi: quelli di sempre, più conferma per modificare un file originale e dal quarto spostamento di file in poi.
- `download_file`: solo web pubblico e cartelle autorizzate, sempre con conferma, mai programmi o installer, mai sovrascrivere.
- «Schermo dal vivo»: solo mostrato a te; non salvato, non inviato.
- Dal telefono CU Avanzato non è disponibile.

## 6. Problemi e limiti rilevati

- Il piano e i segni di spunta li dichiara l'AI; solo i controlli sui file sono indipendenti.
- La verifica dopo un clic controlla che ci sia stata una rilettura, non che il risultato sia quello voluto.
- Le modifiche fatte con comandi PowerShell o in finestre di altre app non hanno Rollback.
- La quota gratuita (errori 429 e 503) può rallentare molto singole attività.
- Un'attività alla volta.
- In `download_file` l'indirizzo è controllato prima della connessione: un DNS malevolo che cambia risposta tra i due momenti non è coperto.
- Riquadri web di altri siti non letti.
- Nel Blocco Note, un file con «code» nel nome fa chiedere conferma anche per tasti innocui (regola preesistente).

## 7. Test

- `python -m unittest discover -s tests` — motore e sicurezza, senza AI (`tests/test_cu.py` per CU Avanzato).
- `python tests/cu_ui.py` — dashboard nell'interfaccia vera, con AI finta.
- `python tests/benchmark_cu.py` — dieci compiti con l'AI vera: risultati in `CU_AVANZATO_BENCHMARK.md`.
- `tests/stress.py`, `tests/conferma_ui.py`, `tests/pwa_e2e.py` — regressioni.
