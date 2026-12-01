# CU Avanzato — roadmap

Aggiornata il 1 dicembre 2026. Versione 7.0.0: fasi 1-7 in forma essenziale; ciò che manca è nella tabella.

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
| Memoria, procedure, coda, orari | `aiws/planner.py`, `aiws/core/db.py`, `aiws/macros.py` |
| PC Doctor | `aiws/doctor.py` |
| Ricerca programmi | `aiws/software.py` |
| Provider AI | `aiws/providers.py` |
| Logging | `aiws/core/audit.py` |
| Interfaccia | `web/index.html`, `web/cu.js`, `web/cu_tools.js` |

## 4. Fasi e stato

| Fase | Fatto | Non fatto |
|---|---|---|
| 1 | Stella, dashboard, piano dinamico, pausa/annulla/modifica, verifica, permessi, report, schermo, scaricamento | |
| 2 Memoria | Voci visibili, modificabili, cancellabili; interruttore; informazioni del PC solo su richiesta; esportazione; «Vuoi salvare questa procedura?» | Apprendimento automatico (scelta voluta), importazione |
| 3 Procedure | Crea, modifica, duplica, elimina, esegui, in coda, orario giornaliero | Condizioni e rami; esecuzione con l'app chiusa |
| 4 PC Doctor | Diagnosi senza AI di 11 aree: rilevato, prove, probabile, proposta, rischio, gravità | Correzioni automatiche; temperature, driver, aggiornamenti mancanti |
| 5 Programmi | Ricerca e dettagli dal catalogo winget; installazione tramite agente con conferma | Installazione completata mai provata; tabelle e grafici nella ricerca |
| 6 Project Builder | Cartella nuova in Documenti e avvio di Crea Software | Modelli di progetto |
| 7 Più lavori | Coda (massimo 10), STOP la svuota; Team AI raggiungibile | Esecuzioni in parallelo; la coda non sopravvive alla chiusura dell'app |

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
- Un'attività alla volta; le altre aspettano in coda.
- Gli orari delle procedure valgono solo con l'app aperta (nessun avvio automatico con Windows); un orario passato da più di 10 minuti non viene recuperato.
- Con una conferma senza risposta, l'agente in coda aspetta 5 minuti e poi la nega.
- In `download_file` l'indirizzo è controllato prima della connessione: un DNS malevolo che cambia risposta tra i due momenti non è coperto.
- Riquadri web di altri siti non letti.
- Nel Blocco Note, un file con «code» nel nome fa chiedere conferma anche per tasti innocui (regola preesistente).

## 7. Test

- `python -m unittest discover -s tests` — motore e sicurezza, senza AI (`tests/test_cu.py` per CU Avanzato).
- `python tests/cu_ui.py` e `python tests/cu_tools_ui.py` — dashboard e strumenti nell'interfaccia vera, con AI finta.
- `python tests/benchmark_cu.py` — dieci compiti con l'AI vera: risultati in `CU_AVANZATO_BENCHMARK.md`.
- `tests/stress.py`, `tests/conferma_ui.py`, `tests/pwa_e2e.py` — regressioni.
