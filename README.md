# Toscana CUP Checker – anticipo di una visita già prenotata

Controlla periodicamente il portale CUP della Toscana (`prenota.sanita.toscana.it`) e ti avvisa
appena compare un posto **in anticipo** rispetto alla visita che hai già prenotato, cioè quando si
libererebbe uno slot utilizzabile con **"I tuoi appuntamenti → Spostamento prenotazione"** (la
pagina `#/prenotazione/dettaglio`).

Non prenota e non sposta nulla da solo: quando arriva l'avviso apri il portale e confermi tu lo
spostamento (il portale mostra i posti liberi e fa partire il timer di riserva).

## Limiti e avvertenze da sapere

- **Non tocca la tua prenotazione**: fa solo chiamate di lettura/ricerca. Non chiama `setPrenota`,
  `setSpostaAppuntamento`, `setRiserva`, `setRilascia` né disdette.
- **Lo spostamento online è consentito dal portale solo se mancano più di 24 ore** alla visita
  attuale (la disdetta entro 48 ore). Oltre quei termini l'avviso può comunque arrivare ma lo
  spostamento va fatto tramite CUP/struttura.
- **Cerca nella tua area e poi estende automaticamente l'area di ricerca** (come se cliccassi
  "Estendi Area di ricerca" sul calendario: di solito 2 richieste in più portano fino a tutta la
  regione). Numero di estensioni configurabile con `EXTEND_AREA_LEVELS` (default `2`).
- **Niente captcha**: il reCAPTCHA del sito serve solo al modulo web per abilitare i pulsanti
  (chiamata `validateCaptcha`), mentre le chiamate usate per leggere appuntamenti e disponibilità
  non lo richiedono.
- Il calendario del portale ha anche la ricerca per **data specifica** (`ricercaDate`/`ricercaOrari`
  con `vincolo` DATA_DA/DATA_A): non serve per questo checker, perché l'estensione automatica
  restituisce già tutte le date disponibili nei livelli di area.
- **La ricerca stessa può marcare lo slot trovato come `RISERVATO` per qualche tempo** (comportamento
  osservato sul portale). Per questo l'intervallo predefinito è 30 minuti con jitter ±20%: non
  scendere sotto i 5–10 minuti e non tenere più istanze contemporaneamente.
- **Se il PC è spento o in sospensione, i controlli non girano.** Per un controllo continuo serve
  un PC sempre accesso (o rieseguire `run.bat` all'avvio, vedi sotto).
- Il portale pubblica di solito nuove date intorno a mezzanotte: lo script aggiunge due controlli
  extra verso le 00:10 e le 00:45 (con ±10 minuti di casualità).
- Se sulla stessa ricetta ci sono più appuntamenti attivi, viene controllato il primo in ordine di
  data (lo segnala nel log).
- Progetto personale, non affiliato alla Regione Toscana. Usa le stesse chiamate del portale ad
  una frequenza bassa; usalo solo per le tue prenotazioni.

## Requisiti

- Windows 10/11 (o macOS/Linux), Python 3.10+ (testato con Python 3.13; solo libreria standard).
- `brotli` è opzionale (`pip install -r requirements.txt`): senza, lo script annuncia solo
  gzip/deflate e funziona lo stesso.

## Configurazione (5 minuti)

1. Copia `.env.example` in `.env` e aprilo con Blocco note:

   ```bat
   cd /d C:\Users\Alessio\Documents\progetti\toscana-cup-checker
   copy .env.example .env
   notepad .env
   ```

2. Compila i campi. Sono gli stessi dati che il portale chiede in **"I tuoi appuntamenti"**:

   | Chiave | Cosa mettere |
   | --- | --- |
   | `FISCAL_CODE` | Codice fiscale dell'assistito (16 caratteri) |
   | `HEALTH_CARD_NUMBER` | Numero della tessera sanitaria (i 20 numeri sul fronte) |
   | `ELECTRONIC_PRESCRIPTION_NUMBER` | **Oppure** il NRE della ricetta elettronica (sul promemoria/ricetta) |
   | `CUP_BOOKING_NUMBER` | **Oppure** il "Numero Prenotazione CUP" che trovi sul promemoria dell'appuntamento |

   Basta una delle due opzioni (`ELECTRONIC_PRESCRIPTION_NUMBER` o `CUP_BOOKING_NUMBER`): lascia
   vuota l'altra. Se il portale ti fa entrare in "I tuoi appuntamenti" con quel codice, funziona
   anche qui.

   Opzionali:
   - `CHECK_INTERVAL_SECONDS`: secondi tra i controlli (default `1800` = 30 minuti, minimo 60).
   - `EXTEND_AREA_LEVELS`: quante volte replicare "Estendi Area di ricerca" (default `2` = di solito
     tutta la regione; `0` = solo la tua area).
   - `EARLIEST_DATE`: data `YYYYMMDD`; ignora i posti precedenti a questa data.
   - `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`: notifica su Telegram (servono entrambi).
   - `NOTIFY_EVERY_CHECK`: `1` manda un breve messaggio Telegram ad ogni controllo, anche senza
     novità (default `0`, anche su GitHub Actions).
   - `CREATE_GITHUB_ISSUES`: `0` per non aprire issue GitHub quando si libera un posto (default
     `1`; utile se il repo è pubblico e vuoi i dettagli solo su Telegram).
   - `NOTIFY_DESKTOP`: `1`/`0` per il toast di Windows (default `1` su Windows).
   - `EVENTS_FILE`: file JSONL dove annotare solo i posti comparsi/spariti (default `events.jsonl`).

3. Salva il file. **Non condividere `.env`** e non committarlo: è già in `.gitignore`. Lo script
   non stampa mai codice fiscale, tessera, NRE o token (li oscura con `***` anche nei messaggi
   d'errore).

### Notifica Telegram (opzionale ma consigliata)

1. Su Telegram scrivi a `@BotFather`, crea un bot con `/newbot` e copia il token in
   `TELEGRAM_BOT_TOKEN`.
2. Manda un messaggio qualsiasi al tuo bot, poi apri nel browser
   `https://api.telegram.org/bot<TOKEN>/getUpdates`, cerca `"chat":{"id":...}` e copia quel numero
   in `TELEGRAM_CHAT_ID`.
3. Metti lo script in pausa mentre leggi `getUpdates`, poi riavvialo.

## Uso

Dalla cartella del progetto:

| Comando | Cosa fa |
| --- | --- |
| `run.bat --test-notify` | Prova le notifiche (console, toast desktop, Telegram). Nessun controllo sul portale. |
| `run.bat --once` | Esegue **un solo controllo** e termina (utile per il primo test). |
| `run.bat` | Avvia il controllo continuo; `Ctrl+C` per fermarlo. |
| `python -m unittest discover -s tests -t .` | Test automatici con dati finti e portale finto locale. |

Log e stato restano nella cartella del progetto: `cup-checker.log` (righe con data/ora e
struttura, senza dati identificativi), `notified.json` (posti già notificati con timestamp, per
non ripetere lo stesso avviso; scadono dopo 18 ore) e `events.jsonl` (solo cambi di stato
comparsi/spariti). Sono tutti in `.gitignore`.

Output tipico:

```
[2026-12-20T15:00:00] nessun posto disponibile al momento (appuntamento attuale: 10/03/2027 09:00; aree controllate: 3)
[2026-12-20T15:30:00] 2 posto/i in anticipo già notificati (nessuna nuova segnalazione)
Posto libero in anticipo! (appuntamento attuale: 10/03/2027 09:00)
Prestazione: VISITA CARDIOLOGICA
  - 01/02/2027 08:30 | AMBULATORIO A | VIA PROVA 2, Prato (PO) | tel. 0574 000000
  Apri il portale: https://prenota.sanita.toscana.it/ (I tuoi appuntamenti -> Spostamento prenotazione)
```

## Avvio automatico all'accesso (opzionale)

Con una finestra nascosta, usando `pythonw.exe`:

```bat
schtasks /Create /F /SC ONLOGON /TN "CUP Toscana Checker" /RL LIMITED /TR "\"C:\Users\Alessio\AppData\Local\Microsoft\WindowsApps\pythonw.exe\" \"C:\Users\Alessio\Documents\progetti\toscana-cup-checker\main.py\""
```

Per rimuoverlo: `schtasks /Delete /TN "CUP Toscana Checker" /F`. In alternativa crea un'attività
in "Utilità di pianificazione" → "All'avvio sessione" che esegue `run.bat` (o `pythonw.exe main.py`).
Se Python non è quello dello Store, usa il percorso di `pythonw.exe` restituito da `where pythonw`.

## Esecuzione su GitHub Actions (gratis, anche a PC spento)

Il workflow `.github/workflows/cup-check.yml` esegue `python main.py --once` su un runner GitHub
con timeout di 3 minuti. **Non ha uno scheduler interno**: si avvia con `workflow_dispatch`, ad
esempio chiamato dall'esterno con cron-job.org a fasce orarie (anche ogni 5 minuti al mattino). Al
massimo una run alla volta (`concurrency`). Quando trova un posto in anticipo invia il messaggio
Telegram e, se `CREATE_GITHUB_ISSUES` è attivo, apre anche una **issue** nel repo. Se il controllo
fallisce il workflow fallisce e l'ultimo errore viene salvato nello stato per non ripetere lo
stesso avviso Telegram a ogni giro. I posti già notificati sono salvati con timestamp in
`state/notified.json` (scadenza 18 ore) e i cambi di stato in `state/events.jsonl`; il workflow
li aggiorna nel repo solo quando cambiano (contengono solo date/orari/struttura, nessun dato
personale).

### 1. Carica il progetto su un repository privato

Crea su GitHub un repo **privato** `toscana-cup-checker` (vuoto, senza README né `.gitignore`).
Poi dalla cartella del progetto:

```bat
cd /d C:\Users\Alessio\Documents\progetti\toscana-cup-checker
git init -b main
git add .
git commit -m "CUP checker con GitHub Actions"
git remote add origin https://github.com/TUO_UTENTE/toscana-cup-checker.git
git push -u origin main
```

`.env`, `notified.json` locale e i log sono in `.gitignore` e non vengono caricati; il workflow in
`.github/workflows/` sì.

### 2. Inserisci i dati nei Secrets (non nel codice)

GitHub → repo → **Settings → Secrets and variables → Actions**:

- tab **Secrets** → *New repository secret*:
  - `FISCAL_CODE`
  - `HEALTH_CARD_NUMBER`
  - `ELECTRONIC_PRESCRIPTION_NUMBER` (oppure `CUP_BOOKING_NUMBER`)
  - opzionali: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
- tab **Variables** (opzionali):
  - `EARLIEST_DATE` (`YYYYMMDD`)
  - `EXTEND_AREA_LEVELS` (default `2`)
  - `NOTIFY_EVERY_CHECK` (default `0`; `1` per un feedback Telegram ad ogni controllo)
  - `CREATE_GITHUB_ISSUES` (default `1`; `0` per disattivare le issue e tenere i dettagli solo su Telegram)

I valori sono gli stessi del tuo `.env` locale: non incollarli in chat, issue o commit.

### 3. Abilita i permessi di scrittura per il workflow

**Settings → Actions → General → Workflow permissions** → seleziona **Read and write
permissions** → *Save*. Serve al workflow per salvare `state/notified.json` e aprire le issue.

### 4. Prova e attiva

Repo → tab **Actions** → workflow **CUP Toscana Checker** → **Run workflow**.

Il primo run scrive nel log `nessun posto disponibile ...` (oppure notifica). Il workflow non ha
una schedulazione interna: per i controlli automatici esterni chiama `workflow_dispatch` (ad
esempio da cron-job.org, con token GitHub e fascia oraria desiderata). La frequenza minima
consigliata resta cauta per non caricare troppo il portale.

Per un **test di feedback** delle notifiche senza aspettare un posto libero: **Actions → CUP
Toscana Checker → Run workflow → spunta "Solo test notifiche (Telegram + issue GitHub)" → Run
workflow**. Se il run è verde e ricevi il messaggio Telegram + la issue "Test notifiche CUP
Toscana", i canali funzionano; se qualcosa non va il run diventa rosso e nel log compare
`Telegram: invio non riuscito` o `GitHub: creazione issue di prova non riuscita`.

### Limiti di GitHub Actions

- **Feedback ad ogni controllo**: su Actions `NOTIFY_EVERY_CHECK` è disattivato di default; metti
  la Variable a `1` se vuoi ricevere un messaggio Telegram breve ad ogni controllo, anche senza
  novità. Quando si libera un posto arriva comunque subito l'avviso completo (prestazione,
  indirizzo e telefono).
- **Issue GitHub opzionali**: imposta `CREATE_GITHUB_ISSUES=0` se vuoi che i dettagli del posto
  restino solo su Telegram (nessuna issue nel repo).
- **Errori ripetuti**: se il portale è in manutenzione, lo stesso errore viene notificato una sola
  volta e lo stato si ripulisce al primo controllo riuscito.
- **Nessun cron interno**: il workflow parte solo con `workflow_dispatch`; la schedulazione
  esterna (cron-job.org o simile) va configurata lì. I workflow su GitHub restano sul branch di
  default (`main`).
- **Minuti Actions**: con molte run al giorno controlla il consumo su repo privati; su repo
  pubblico i runner standard sono gratuiti.
- Senza Telegram le notifiche arrivano come **issue GitHub** + email di GitHub (se
  `CREATE_GITHUB_ISSUES` è attivo). Non usare il loop locale `run.bat` insieme ad Actions, oppure
  tieni conto che potresti ricevere avvisi doppi.

## Come funziona (dettagli tecnici)

Stesse chiamate del frontend del portale (Angular), base:

`https://prenota.sanita.toscana.it/sis-portalepren/sis-portale-prenotazione/sis-portale-prenotazione`

1. `GET /prescrizione?numbersTeam=<tessera>&accessType=<2|3>&accessCode=<NRE|num CUP>`
   con header `cf: <codice fiscale>` → elenco prescrizioni con gli appuntamenti (quello attuale ha
   `statoAppuntamento: "PRENOTATO"`).
2. Scelta la prescrizione con l'appuntamento futuro, si copia l'oggetto prescrizione, si azzerano
   gli `idPrestazione` (il portale li rigenera a ogni ricerca) e si invia
   `POST /getListaDisponibilitaPost` con header `cf` e corpo:

   ```json
   {
     "listaPrescrizioni": { "prescrizione": [ /* copia */ ] },
     "calcoloOrari": "ORARI_PRIMO_ORARIO",
     "calcoloAppuntamenti": "APP_DISP_UNO_PER_STRUTTURA",
     "tipo": "R"
   }
   ```

   È esattamente il corpo usato dalla pagina "Spostamento prenotazione". Il codice `127`
   ("nessun appuntamento disponibile") non è un errore: la risposta contiene comunque
   `sfogliamentoAree` con `attuale` e `successiva` (livello + descrizione dell'area).
3. **Estendi Area di ricerca** (come il pulsante sul calendario): finché la risposta indica
   `sfogliamentoAree.successiva.livello` (es. `1`, poi `2147483647` = "Area fittizia di ultimo
   livello"/tutta la regione), si invia di nuovo `POST /getListaDisponibilitaPost` con la copia
   della prescrizione (aggiornata con gli `idPrestazione` ricevuti dalla prima risposta) e:

   ```json
   {
     "listaPrescrizioni": { "prescrizione": [ /* copia */ ] },
     "calcoloOrari": "ORARI_PRIMO_ORARIO",
     "calcoloAppuntamenti": "APP_DISP_UNO_PER_STRUTTURA",
     "tipo": "S",
     "livelloSfogliamentoAree": 1
   }
   ```

   Al massimo `EXTEND_AREA_LEVELS` volte (default 2). Le risposte dei livelli vengono unite e i
   doppioni scartati per chiave `data|ora|idUnita`.
4. Tra i posti restituiti si tengono solo quelli con data/ora **precedenti** all'appuntamento
   attuale (e non prima di `EARLIEST_DATE`, se impostata). Quelli già notificati sono in
   `notified.json` come `{chiave_slot: timestamp}` e non vengono ripetuti finché non scadono
   (18 ore), così se lo stesso posto sparisce e ricompare dopo qualche giorno viene risegnalato.
   Lo stato viene salvato solo se almeno una notifica è andata a buon fine.
5. Notifica: console + log, Telegram (se configurato), toast desktop.

Nessuna di queste chiamate richiede il captcha né cookie di sessione: il reCAPTCHA del portale
viene validato a parte (`POST /validateCaptcha`) solo per il modulo web.

## Risoluzione problemi

| Messaggio | Causa probabile |
| --- | --- |
| `Configurazione non valida: Mancano FISCAL_CODE e/o HEALTH_CARD_NUMBER` | `.env` non esiste o è nella cartella sbagliata (deve stare nella root del progetto, accanto a `main.py`). |
| `HTTP 500 su prescrizione: Paziente non registrato nell'anagrafe del CUP` | Dati non corrispondenti (codice fiscale / tessera / codice di accesso). Controllali nel portale. |
| `Nessuna prescrizione trovata per i dati indicati (codice portale 999)` | Codice di accesso errato (NRE o numero CUP), oppure ricetta non più valida/scaduta. Prova l'altra opzione (NRE ↔ numero prenotazione CUP). |
| `Nessun appuntamento attivo (PRENOTATO) trovato per questa ricetta` | La ricetta non ha prenotazioni future attive (già disdetta, passata o sbagliata). |
| `HTTP 400 su getListaDisponibilitaPost` | Header `cf` mancante/non valido (controlla `FISCAL_CODE`); errore temporaneo del portale → riprova al giro dopo. |
| `HTTP 500 ...` / `Errore di rete` | Portale momentaneamente giù, manutenzione o rete assente: lo script riprova e manda un solo avviso per lo stesso errore. |
| Il toast di Windows non compare | Controlla le notifiche di Windows e l'audio; su Windows 10/11 serve `powershell.exe` (Windows PowerShell 5.1). Telegram è più affidabile. |
| Il posto era in un'altra area e non viene segnalato | Controlla `EXTEND_AREA_LEVELS` nel `.env` (default `2`, di solito basta; nei log compare "altri livelli di ricerca disponibili" se il portale ne offre ancora). |
| Il posto c'era ma il portale non me lo fa spostare | Mancano meno di 24 ore alla visita attuale oppure lo spostamento online non è abilitato per quella prestazione: contatta il CUP. |

## Test

```bat
python -m unittest discover -s tests -t . -v
```

I test usano solo dati finti e un portale finto locale (`127.0.0.1`): nessuna chiamata reale.
Il primo controllo reale conviene lanciarlo tu con `run.bat --once`, perché `.env` contiene i tuoi
dati.

## Progetto gemello

Per la prenotazione di una **nuova** ricetta (non per spostare una visita già prenotata) esiste
anche un progetto open source non ufficiale: `VoidElle/tuscany-CUP-periodic-checker`. Da lì viene
l'idea del pattern per il toast di Windows. Questo checker è invece costruito sul flusso
"Spostamento prenotazione" e notifica solo i posti che anticipano l'appuntamento attuale.
