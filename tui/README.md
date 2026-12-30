# AeroGreenHouse - Interfaccia da terminale (TUI)

Interfaccia navigabile da tastiera, in stile **K9S**, che porta nel terminale quello che
fa `gui.py`: valori dei sensori, attivazione/disattivazione di job e processi, modifica dei
parametri, processi personalizzati, configurazione e log. Funziona via SSH, senza display, e si
può chiudere lasciando i processi attivi in background (vedi "Apertura e chiusura").

Non modifica nessun file esistente: usa `aeroHelper` e i manager di `managers_classes/`
esattamente come la GUI e la shell `main.py`.

---

## Installazione (Raspberry)

```bash
cd /home/fishnplants/Desktop/codes/python/AeroGreenHouse
sudo apt install tmux                               # tiene vivi i processi a TUI chiusa
python3 -m pip install -r tui/requirements.txt      # Textual
bash tui/install.sh                                 # crea il comando `aerogreenhouse`
```

- Su Raspberry Pi OS Bookworm senza virtualenv pip rifiuta l'installazione di sistema:
  aggiungere `--break-system-packages`, oppure creare un venv in `venv/` (o `.venv/`)
  nella root del progetto: il launcher lo usa automaticamente.
- `install.sh` crea solo il link `~/.local/bin/aerogreenhouse`. Se quella cartella non è
  nel `PATH` lo script dice cosa aggiungere a `~/.bashrc`.
- Disinstallazione: `rm ~/.local/bin/aerogreenhouse`.

## Apertura e chiusura

La TUI gira in background in una sessione `tmux` dedicata, avviata e gestita dal comando
`aerogreenhouse`. Ci si può collegare via SSH, aprirla, chiuderla e riaprirla quando si vuole:
i processi (job, letture, camera, clima, processi personalizzati) restano attivi finché non si
sceglie di fermarli.

| Comando / tasto | Effetto |
|---|---|
| `aerogreenhouse` | apre la TUI. Se è già in esecuzione ci si ricollega e si ritrova lo stato attuale, altrimenti la avvia |
| `d` oppure `:exit` | **exit**: chiude l'interfaccia, i processi continuano in background |
| `q` oppure `:quit` | **quit**: chiude l'interfaccia e **ferma tutti i processi**, spegnendo i relè. Chiede conferma se ci sono processi attivi o config non salvata |
| `Ctrl+C` | come `d` (un Ctrl+C dato per abitudine non ferma la serra) |
| connessione SSH che cade | come `d`: i processi continuano |
| `aerogreenhouse stop` | ferma tutto senza aprire la TUI (stesso arresto ordinato di `q`) |
| `aerogreenhouse status` | dice se è in esecuzione |
| `aerogreenhouse start` | la avvia in background senza aprirla |
| `aerogreenhouse run` | la esegue in primo piano senza tmux, come prima: chiudendola si ferma tutto e `d` non è disponibile |

Avvio automatico all'accensione del Raspberry, con i processi da riattivare poi dalla TUI:

```bash
crontab -e
# aggiungere la riga:
@reboot $HOME/.local/bin/aerogreenhouse start
```

Note:
- La TUI tiene in memoria anche le modifiche alla configurazione non scritte con `w`: con `d`
  non si perdono, con `q` sì.
- Se due persone sono collegate insieme vedono la stessa TUI.
- Mentre la TUI è in esecuzione, anche in background, non avviare `gui.py` o `main.py`:
  userebbero gli stessi GPIO e le stesse porte seriali.
- I processi girano dentro il processo della TUI: se la TUI va in errore e si chiude, si
  fermano anche loro.
- Il server tmux è separato (`tmux -L aerogreenhouse`, configurazione in `tui/tmux.conf`):
  le sessioni tmux personali non vengono toccate.

---

## Tasti

| Tasto | Azione |
|---|---|
| `↑/↓`, `j/k` | scorre l'elenco delle schede o le righe della scheda |
| `Invio`, `→` | entra nella scheda selezionata |
| `Esc` | torna all'elenco delle schede |
| `1`…`9`, `0` | salto diretto alle prime dieci schede |
| `:` + nome | salto per nome (`:h2o`, `:job`, `:log`, `:camera`…), `Tab` completa |
| `?` | aiuto |
| `d`, `Ctrl+C` | esce lasciando attivi i processi |
| `q` | esce e ferma tutto (chiede conferma se ci sono processi attivi o config non salvata) |

Dentro le schede i tasti disponibili sono sempre nella barra in basso:

| Tasto | Azione |
|---|---|
| `spazio` | attiva/disattiva il processo della riga selezionata |
| `r` | lettura immediata (schede dei sensori) |
| `e`, `Invio` | modifica (Job, Configurazione) |
| `n` / `x` | nuovo / elimina (Job, Personalizzati) |
| `c` | calibrazione (Spettro, Crescita), pulisci errori (Log) |
| `w` | scrive la configurazione su `config.yaml` |

## Schede

Stesse schede della GUI, nello stesso ordine.

| # | Scheda | Cosa mostra / cosa si fa |
|---|---|---|
| 1 | Riepilogo | ultimo valore di T, H, VPD, serbatoio, pH, EC, MCARI2, crescita, foto, sintesi giornaliera, processi attivi, ultimi errori. `Invio` apre la scheda della riga |
| 2 | Configurazione | tutti i parametri di `config.yaml`; `Invio` modifica (vale subito), `w` scrive su file, `p` porte USB, `a` test dei sensori Arduino. La fascia oraria senza foto (sezione camera) si imposta da un solo modulo: Sì/No, inizio e fine |
| 3 | Processi | tutti i job e i processi di sistema con stato ATTIVO/FERMO; `spazio` li accende/spegne |
| 4 | Job | voci `gpio_pins`: attiva/disattiva, modifica pin/interval/on time (un job attivo usa i nuovi valori dal ciclo successivo), nuovo, elimina |
| 5 | Personalizzati | sequenze di passi (condivise con la GUI in `custom_processes.yaml`): avvio/arresto, editor con aggiunta, ordine e attese dei passi |
| 6 | Ambiente | lettura DHT22 ed elaborazione giornaliera |
| 7 | Clima | controllo automatico del condizionatore IR (richiede la lettura Ambient attiva) |
| 8 | H2O | serbatoio, pH, EC, con i valori fuori intervallo in rosso |
| 9 | Spettro | indice MCARI2 e storico, taratura (`c`) |
| 0 | Crescita | altezza pianta e storico, calibrazione (`c`) |
| | Camera | acquisizione periodica, scatto immediato (`f`, da qualsiasi riga) con l'esposizione della configurazione, fascia oraria senza foto impostata, anteprima (serve un display) |
| | Log | log del sistema ed errori di lettura delle sonde |

Nelle schede dei sensori la tabella è divisa in gruppi (es. SERBATOIO, pH, EC): `spazio` e
`r` agiscono sul gruppo della riga selezionata.

---

## Prova senza hardware (Mac / PC)

La simulazione **non va installata**: si esegue direttamente.

```bash
python3 -m pip install -r tui/requirements.txt
python3 tui/test_tui.py
```

Per provare anche l'uscita in background serve tmux (`brew install tmux` su Mac):
`tui/aerogreenhouse --sim` apre la simulazione in una sessione separata
(`aerogreenhouse-sim`); valgono anche `--sim stop`, `--sim status`, `--sim start`.

Riusa l'ambiente simulato di `tests/test_gui.py` (stub di GPIO e sensori, Arduino finto,
dati di esempio in `tests/_gui_test_data/`). `w` scrive su
`tests/_gui_test_data/config_sim.yaml`: il `config.yaml` reale non viene toccato.

Test automatico headless (visita le schede, attiva un job, ne modifica l'interval al volo,
avvia letture e un processo personalizzato, prova `d`/`:exit`/`Ctrl+C` che lasciano tutto attivo,
poi esce con `q` e verifica che tutto sia fermo):

```bash
TUI_SMOKE=1 python3 tui/test_tui.py
```

---

## Struttura

| File | Ruolo |
|---|---|
| `aerogreenhouse` | launcher: va nella root del progetto, sceglie il Python (venv se presente), avvia `tui.app` nella sessione tmux o vi si ricollega; `start`/`stop`/`status`/`run` |
| `tmux.conf` | configurazione del server tmux dedicato (niente barra di stato, Esc immediato, colori) |
| `install.sh` | crea il link `~/.local/bin/aerogreenhouse` e controlla Textual e tmux |
| `app.py` | applicazione Textual: barra superiore, elenco schede, navigazione, uscita sicura |
| `controller.py` | unico punto di contatto con `aeroHelper`: catalogo processi, job, letture, config, shutdown |
| `custom_runner.py` | esecuzione dei processi personalizzati con thread (la GUI usa `root.after` di Tk) |
| `log_handler.py` | porta i log dentro la scheda Log (il file di log resta invariato) |
| `screens/` | una vista per scheda e le finestre modali |
| `test_tui.py` | simulazione e smoke test |

Note:
- Come in `main.py` e `gui.py`, la scrittura di `config.yaml` passa da `yaml.dump`: i
  commenti presenti nel file vengono persi al primo salvataggio.
- Un job creato dalla TUI ha sempre `what_type` (default `pump`), necessario a
  `aeroHelper.initialize_gpio` al riavvio, e il suo pin viene configurato subito come uscita.
