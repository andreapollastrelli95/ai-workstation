# AI Workstation

Istruzioni per l’assistente di programmazione. Rispondi sempre in italiano. Prima di modificare: fai una copia della cartella.
Dopo ogni modifica: prova che l’app si apra e funzioni da PC e da iPhone (versione web). Mai chiavi, password o dati personali nei commit.
Tutto deve restare gratuito: nessuna soluzione che richieda una carta o un piano a pagamento. Non cancellare file o servizi senza chiedere: spostali in `_da_eliminare/`.

## 1. A cosa serve
Programma per Windows che esegue compiti sul PC con l’AI, anche comandato dal telefono.
Il telefono usa la pagina web; il PC deve essere acceso.
Solo strumenti gratuiti.

## 2. Struttura
- aiws/ – programma Python (providers.py = modelli, remote.py = comandi dal telefono, security/ = regole)
- web/ – interfaccia sul PC (cu.js e cu_tools.js = CU Avanzato; vedi CU_AVANZATO_ROADMAP.md)
- docs/ – app web per il telefono (GitHub Pages)
- install.ps1 – installa e aggiorna
- supabase/ – schema del database

## 3. Avvio e pubblicazione
```
Installare/aggiornare: powershell -ExecutionPolicy Bypass -File install.ps1  (conserva dati e chiave)
Test:                 python -m unittest tests.test_unit
Pubblicare l’app telefono: git push su main (GitHub Pages legge docs/)
Porta locale: 47615
```

## 4. Dati e backup
Dati in %LOCALAPPDATA%\AI Workstation (con copie del programma in backups\). Comandi remoti sul database Supabase "dog-app". Backup: copiare quella cartella.

## 5. Variabili d’ambiente e chiavi (solo i nomi)
- La chiave Gemini si inserisce nell’app ed è cifrata con Windows (nessun file .env)

## 6. Cosa NON va toccato
- Il repository è PUBBLICO: mai dati personali o segreti
- Non permettere modalità autonoma o esecuzione di codice da remoto
- Non cambiare il protocollo in remote.py senza cambiare docs/app.js

## 7. Problemi più probabili
1. **Quota Gemini esaurita (errore 429)** – Si ricarica da sola ogni giorno (verso le 9 italiane). Controlla su aistudio.google.com/usage. Non attivare la fatturazione. La stessa chiave è usata da più app: conviene una chiave diversa per progetto.
2. **Deploy o avvio fallito** – Non si installa: chiudi il programma e rilancia l’installazione; Smart App Control blocca gli .exe non firmati (non disattivarlo).
3. **PC e iPhone non si sincronizzano** – Questa app non sincronizza: i dati stanno solo sul PC.
4. **Servizio gratuito in sospensione** – Nessun servizio online coinvolto.
5. **Chiave scaduta, revocata o non valida** – Crea una nuova chiave su aistudio.google.com/apikey, mettila dove indicato nella sezione 5, riprova, poi elimina la vecchia.

## 8. Aggiornare il modello Gemini
Dove sono scritti i modelli:
- aiws/providers.py: GEMINI_FAST e GEMINI_STRONG
- docs/phone.js: elenco models

Come aggiornare:
1. Pagina ufficiale delle dismissioni: https://ai.google.dev/gemini-api/docs/deprecations
2. Pagina dei modelli gratuiti: https://ai.google.dev/gemini-api/docs/pricing (colonna Free Tier)
3. Elenco dei modelli disponibili per la tua chiave (PowerShell):
   (Invoke-RestMethod "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200" -Headers @{"x-goog-api-key"=$env:GEMINI_API_KEY}).models.name
4. Preferisci gli alias gemini-flash-latest e gemini-flash-lite-latest come riserva: seguono da soli le novità.
5. Voce (a dicembre 2026): gemini-3.8-flash-lite-tts e gemini-3.8-flash-tts; con due voci ogni battuta va in una "part" con speechMetadata.speaker.
6. Dopo la modifica: avvia i test, prova l’app, pubblica.
