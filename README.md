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
     novità (default `0`; su GitHub Actions è attivo di default).
   - `NOTIFY_DESKTOP`: `1`/`0` per il toast di Windows (default `1` su Windows).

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
struttura, senza dati identificativi) e `notified.json` (posti già notificati, per non ripetere
lo stesso avviso). Entrambi sono in `.gitignore`.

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

Il workflow `.github/workflows/cup-check.yml` esegue `python main.py --once` **ogni 30 minuti** su
un runner GitHub. Quando trova un posto in anticipo apre una **issue** nel repo (GitHub ti manda
email/notifica) e, se configurato, invia anche il messaggio Telegram. Se il controllo fallisce
(portale giù, ricetta scaduta, ecc.) il workflow fallisce e GitHub manda l'email di errore. I posti
già notificati sono salvati in `state/notified.json`, che il workflow aggiorna nel repo (contiene
solo data/ora/struttura, nessun dato personale).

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

I valori sono gli stessi del tuo `.env` locale: non incollarli in chat, issue o commit.

### 3. Abilita i permessi di scrittura per il workflow

**Settings → Actions → General → Workflow permissions** → seleziona **Read and write
permissions** → *Save*. Serve al workflow per salvare `state/notified.json` e aprire le issue.

### 4. Prova e attiva

Repo → tab **Actions** → workflow **CUP Toscana Checker** → **Run workflow**.

Il primo run scrive nel log `nessun posto disponibile ...` (oppure notifica). Da lì in poi parte da
solo ogni 30 minuti (`cron: "*/30 * * * *"`). Per cambiare frequenza modifica la riga `cron:` nel
workflow (GitHub accetta minimo ogni 5 minuti; sotto i 30 minuti non è consigliato per il portale).

Per un **test di feedback** delle notifiche senza aspettare un posto libero: **Actions → CUP
Toscana Checker → Run workflow → spunta "Solo test notifiche (Telegram + issue GitHub)" → Run
workflow**. Se il run è verde e ricevi il messaggio Telegram + la issue "Test notifiche CUP
Toscana", i canali funzionano; se qualcosa non va il run diventa rosso e nel log compare
`Telegram: invio non riuscito` o `GitHub: creazione issue di prova non riuscita`.

### Limiti di GitHub Actions

- **Feedback ad ogni controllo**: su Actions `NOTIFY_EVERY_CHECK` è attivo di default, quindi ogni
  30 minuti ricevi su Telegram un messaggio breve tipo `Nessun posto disponibile al momento.
  Appuntamento attuale: ...; aree controllate: 3.` (se non ci sono novità). Quando si libera un
  posto arriva l'avviso completo al posto del messaggio di stato. Per disattivare il feedback
  imposta la Variable `NOTIFY_EVERY_CHECK` a `0`.
- Il cron di GitHub può partire con qualche minuto di ritardo: irrilevante per questo uso.
- I workflow schedulati girano solo sul branch di default (`main`) e vanno tenuti abilitati: dopo
  60 giorni senza attività sul repo GitHub può disattivarli (si riattivano dalla tab Actions).
- Piano Free: circa 1440 minuti/mese (1 minuto per run arrotondato per eccesso × 48 run al giorno),
  entro i 2000 minuti gratuiti dei repo privati.
- Senza Telegram le notifiche arrivano come **issue GitHub** + email di GitHub (controlla le
  impostazioni email/notifiche del tuo account). Non usare il loop locale `run.bat` insieme ad
  Actions, oppure tieni conto che potresti ricevere avvisi doppi.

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
   `notified.json` e non vengono ripetuti.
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
