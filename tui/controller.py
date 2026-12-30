"""
controller.py - Unico punto di contatto fra la TUI e aeroHelper.

Come gui.py e main.py, la TUI non contiene logica di processo: thread,
scheduling, formule e I/O restano nei manager (managers_classes/). Qui ci
sono solo i "fili" che le schermate usano:

- catalogo dei processi (job + letture) con start/stop/running, con le
  stesse chiavi dei processi personalizzati della GUI;
- gestione dei job di config (attiva, disattiva, crea, modifica, elimina);
- letture immediate e calibrazioni;
- lettura/modifica/scrittura della configurazione;
- arresto completo di tutto all'uscita.
"""

import contextlib
import io
import time

import yaml

from helper_aeroGreenHouse import aeroHelper
from managers_classes import arduino_link, time_units
from managers_classes.camera_manager import check_pause
from managers_classes.custom_processes import CustomProcessStore
from main import cast_value, format_acq_date, ND  # noqa: F401 (riesportati alle viste)

from tui import log_handler
from tui.custom_runner import CustomRunner


# Processi di sistema: (chiave, etichetta). Le chiavi sono le stesse di
# gui.CUSTOM_SYSTEM_STEPS, cosi' custom_processes.yaml resta compatibile.
SYSTEM_STEPS = (
    ('AMBIENT', 'Lettura Ambient (T/H/VPD)'),
    ('CLIMA', 'Controllo Climatizzatore'),
    ('TANK', 'Lettura Serbatoio'),
    ('PH', 'Lettura pH'),
    ('EC', 'Lettura EC'),
    ('SPECTRO', 'Lettura Spettrometro'),
    ('GROWTH', 'Misura Crescita'),
    ('CAMERA', 'Acquisizione Camera'),
    ('DAILY', 'Elaborazione Giornaliera'),
)

# L'anteprima della camera e' un processo (compare in "Processi") ma non un
# passo da mettere in sequenza, come nella GUI.
PREVIEW_KEY = 'PREVIEW'

# Etichette leggibili per i campi di configurazione noti; le chiavi non
# elencate vengono mostrate con il loro percorso.
CONFIG_LABELS = {
    'T_var.Topt': 'T ottimale (°C)',
    'T_var.Hopt': 'H ottimale (%)',
    'dht22.pin': 'DHT22 - pin',
    'dht22.read_interval': 'DHT22 - intervallo lettura',
    'ir_control.tx_pin': 'IR - TX pin GPIO',
    'ir_control.file_ac_name': 'IR - file comandi AC',
    'ir_control.time_max_on': 'IR - tempo max accensione',
    'ir_control.control_time': 'IR - separazione controllo',
    'ir_control.T_max': 'IR - temperatura accensione (°C)',
    'ir_control.H_max': 'IR - umidita\' accensione (%)',
    'water.ph_read_interval': 'Intervallo lettura pH',
    'water.ec_read_interval': 'Intervallo lettura EC',
    'water.ph_min': 'pH minimo',
    'water.ph_max': 'pH massimo',
    'water.ec_min': 'EC minima (µS/cm)',
    'water.ec_max': 'EC massima (µS/cm)',
    'tank.tank_height_cm': 'Altezza tanica (cm)',
    'tank.sensor_offset_cm': 'Offset sensore (cm)',
    'tank.tank_area_cm2': 'Area sezione (cm²)',
    'tank.water_low_threshold_l': 'Soglia minima (L)',
    'tank.read_interval': 'Intervallo lettura',
    'tank.n_samples': 'N. campioni',
    'spectro.read_interval': 'Intervallo lettura',
    'plant_growth.reference_height_cm': 'Altezza riferimento (cm)',
    'plant_growth.read_interval_days': 'Intervallo misura',
    'camera.separation_hours': 'Separazione scatti',
    'camera.exposure_time_us': 'Esposizione (µs, 0 = automatica)',
    'camera.analogue_gain': 'Guadagno analogico',
    'camera.pause_enabled': 'Fascia senza foto - attiva',
    'camera.pause_start': 'Fascia senza foto - inizio',
    'camera.pause_end': 'Fascia senza foto - fine',
    'config_reload_interval': 'Config reload interval',
}

# Fascia senza foto: le tre chiavi si modificano insieme (set_camera_pause)
CAMERA_PAUSE_KEYS = ('camera.pause_enabled', 'camera.pause_start', 'camera.pause_end')

# Le sezioni gestite da altre schermate non compaiono in Configurazione.
CONFIG_HIDDEN = ('gpio_pins', 'custom_processes', time_units.SECTION)

TRUE_WORDS = ('true', 'yes', 'on', 'si', 'sì', '1')
FALSE_WORDS = ('false', 'no', 'off', '0')


class Controller:

    def __init__(self, config_file='config.yaml'):
        """
        :param config_file: file su cui 'Scrivi config' salva la configurazione.
                            La simulazione (test_tui.py) lo dirotta su una copia.
        """
        # aeroHelper stampa l'intera configurazione all'avvio: in un'interfaccia
        # a tutto schermo e' solo rumore, la si silenzia.
        with contextlib.redirect_stdout(io.StringIO()):
            self.ah = aeroHelper()
        self.log = log_handler.install()
        self.logger = self.ah.logger
        self.config_file = config_file
        self.config_dirty = False

        self.store = CustomProcessStore(self.ah.configs, self.logger)
        self.custom = CustomRunner(self)
        self._shut = False
        self.logger.info('TUI: interfaccia da terminale avviata')

    @property
    def configs(self):
        return self.ah.configs

    # ==================================================================
    # Job (voci di gpio_pins)
    # ==================================================================
    def job_entries(self):
        return self.configs.get('gpio_pins', []) or []

    def find_job(self, name):
        for j in self.job_entries():
            if j.get('name') == name:
                return j
        return None

    def job_running(self, name):
        jobs = self.ah.jobs
        if name == 'AEROPONICS':
            return jobs.aeroponics_job_active
        if name == 'IDROPONICS':
            return jobs.idroponics_job_active
        return jobs.general_jobs_active.get(name, False)

    def start_job(self, name):
        """Attiva un job. None se partito, altrimenti il motivo."""
        job = self.find_job(name)
        if job is None:
            return f"job '{name}' non trovato in config"
        if job.get('what_type') == 'sensor':
            return f"'{name}' e' un sensore, non un job attivabile"
        if self.job_running(name):
            return f"il job {name} e' gia' attivo"
        if name == 'AEROPONICS':
            started = self.ah.jobs.start_aeroponics()
        elif name == 'IDROPONICS':
            started = self.ah.jobs.start_idroponics()
        else:
            try:
                pin, interval, on_time = int(job['pin']), float(job['interval']), int(job['on_time'])
            except (KeyError, TypeError, ValueError):
                return f"il job {name} non ha parametri validi"
            started = self.ah.jobs.start_general(pin, on_time, interval, name)
        return None if started else "avvio non riuscito"

    def stop_job(self, name):
        if name == 'AEROPONICS':
            self.ah.jobs.deactivate_aeroponics()
        elif name == 'IDROPONICS':
            self.ah.jobs.deactivate_idroponics()
        else:
            self.ah.jobs.deactivate_general(name)

    def save_job(self, old_name, data):
        """
        Crea (old_name None) o modifica un job e scrive config.yaml.

        La modifica avviene in place sul dizionario dei manager: un job attivo
        rilegge interval/on_time/pin a ogni ciclo, quindi il cambio vale dal
        ciclo successivo senza fermarlo.

        :param data: dict di stringhe {name, pin, what_type, interval, on_time}
        :raises ValueError: messaggio da mostrare all'utente
        """
        name = (data.get('name') or '').strip()
        if not name:
            raise ValueError("Inserisci un nome per il job.")
        tipo = (data.get('what_type') or 'pump').strip() or 'pump'
        try:
            pin = int(data['pin'])
        except (KeyError, TypeError, ValueError):
            raise ValueError("Il pin GPIO deve essere un numero intero.")

        nuovo = {'name': name, 'pin': pin, 'what_type': tipo}
        if tipo != 'sensor':
            try:
                interval = cast_value(str(data.get('interval', '')).strip())
                on_time = int(data['on_time'])
            except (KeyError, TypeError, ValueError):
                raise ValueError("On time deve essere un intero (s).")
            if not isinstance(interval, (int, float)) or isinstance(interval, bool) or interval <= 0:
                raise ValueError("Interval deve essere un numero di minuti > 0.")
            if on_time < 0:
                raise ValueError("On time non puo' essere negativo.")
            nuovo.update(interval=interval, on_time=on_time)

        altro = self.find_job(name)
        if altro is not None and name != old_name:
            raise ValueError(f"Esiste gia' un job chiamato '{name}'.")

        if old_name is None:
            self.configs.setdefault('gpio_pins', []).append(nuovo)
        else:
            job = self.find_job(old_name)
            if job is None:
                raise ValueError(f"Job '{old_name}' non trovato.")
            if name != old_name and self.job_running(old_name):
                raise ValueError("Disattiva il job prima di rinominarlo.")
            if tipo != job.get('what_type') and self.job_running(old_name):
                raise ValueError("Disattiva il job prima di cambiarne il tipo.")
            # Aggiornamento in place: e' lo stesso dict che il loop del job rilegge.
            for k in ('interval', 'on_time'):
                if k not in nuovo:
                    job.pop(k, None)
            job.update(nuovo)

        self._setup_pin(pin, tipo)
        self.write_config()

    def _setup_pin(self, pin, tipo):
        """Un pin nuovo va configurato, altrimenti GPIO.output fallisce al primo ciclo."""
        try:
            g = self.ah.gpios
            if tipo == 'sensor':
                g.setup(pin, g.IN)
            else:
                g.setup(pin, g.OUT)
                g.output(pin, True)        # relè spento (scheda active-low)
        except Exception as e:
            self.logger.warning(f"TUI: impossibile configurare il GPIO {pin}: {e}")

    def delete_job(self, name):
        """Elimina un job (lo disattiva prima) e scrive config.yaml."""
        if self.job_running(name):
            self.stop_job(name)
        pins = self.job_entries()
        self.configs['gpio_pins'] = [j for j in pins if j.get('name') != name]
        self.write_config()

    # ==================================================================
    # Catalogo dei processi (equivalente di gui._custom_catalog)
    # ==================================================================
    def catalog(self):
        """
        chiave -> {label, start, stop, running}. `start` ritorna None se il
        processo e' partito, altrimenti il motivo del fallimento.
        """
        ah = self.ah

        def ok(started, motivo="avvio non riuscito (gia' in corso?)"):
            return None if started else motivo

        def start_clima():
            r = ah.climate.start()
            if r == 'no_ambient':
                return "nessuna lettura ambient disponibile (avvia prima la lettura Ambient)"
            return None

        def start_spectro():
            if not ah.spectro.has_calibration():
                return "taratura dello spettrometro mancante (tasto c nella scheda Spettro)"
            return ok(ah.spectro.start_reading())

        def start_camera():
            if ah.camera.is_previewing():
                return "anteprima della camera attiva: chiudila prima"
            return ok(ah.camera.start_acquisition())

        system = {
            'AMBIENT': (lambda: ok(ah.ambient.start_reading()),
                        ah.ambient.stop_reading, ah.ambient.is_running),
            'CLIMA': (start_clima, ah.climate.stop, ah.climate.is_running),
            'TANK': (lambda: ok(ah.tank.start_reading()), ah.tank.stop_reading, ah.tank.is_running),
            'PH': (lambda: ok(ah.water.start_ph_reading()),
                   ah.water.stop_ph_reading, ah.water.is_ph_running),
            'EC': (lambda: ok(ah.water.start_ec_reading()),
                   ah.water.stop_ec_reading, ah.water.is_ec_running),
            'SPECTRO': (start_spectro, ah.spectro.stop_reading, ah.spectro.is_running),
            'GROWTH': (lambda: ok(ah.plant_growth.start_reading()),
                       ah.plant_growth.stop_reading, ah.plant_growth.is_running),
            'CAMERA': (start_camera, ah.camera.stop_acquisition, ah.camera.is_acquiring),
            'DAILY': (lambda: ok(ah.daily_th.start()), ah.daily_th.stop, ah.daily_th.is_running),
        }

        cat = {}
        for job in self.job_entries():
            name = job.get('name', '')
            if not name or job.get('what_type') == 'sensor':
                continue
            cat[f'JOB:{name}'] = dict(
                label=f"Job - {name}",
                start=lambda n=name: self.start_job(n),
                stop=lambda n=name: self.stop_job(n),
                running=lambda n=name: self.job_running(n))

        for key, label in SYSTEM_STEPS:
            start, stop, running = system[key]
            cat[key] = dict(label=label, start=start, stop=stop, running=running)
        return cat

    def process_catalog(self):
        """Catalogo + anteprima camera: e' l'elenco della schermata Processi."""
        cat = self.catalog()
        cam = self.ah.camera

        def start_preview():
            if cam.is_acquiring():
                return "acquisizione foto in corso: fermala prima"
            return None if cam.start_preview() else "anteprima gia' attiva"

        cat[PREVIEW_KEY] = dict(label='Anteprima Camera', start=start_preview,
                                stop=cam.stop_preview, running=cam.is_previewing)
        return cat

    def step_label(self, key):
        step = self.catalog().get(key)
        return step['label'] if step else key

    def is_running(self, key):
        step = self.process_catalog().get(key)
        try:
            return bool(step and step['running']())
        except Exception:
            return False

    def toggle(self, key):
        """
        Attiva/disattiva un processo del catalogo.

        :return: (ok, messaggio)
        """
        step = self.process_catalog().get(key)
        if step is None:
            return False, f"processo '{key}' non disponibile"
        try:
            if step['running']():
                step['stop']()
                return True, f"{step['label']}: disattivato"
            err = step['start']()
        except Exception as e:
            err = str(e)
        if err:
            return False, f"{step['label']}: {err}"
        return True, f"{step['label']}: attivato"

    def process_states(self):
        """Lista ordinata (chiave, etichetta, attivo) di tutti i processi."""
        stati = []
        for key, step in self.process_catalog().items():
            try:
                attivo = bool(step['running']())
            except Exception:
                attivo = False
            stati.append((key, step['label'], attivo))
        return stati

    def active_count(self):
        return sum(1 for _k, _l, a in self.process_states() if a) + len(self.custom.active_ids())

    # ==================================================================
    # Letture immediate e calibrazioni (chiamate da un thread della TUI)
    # ==================================================================
    def read_now(self, key):
        """
        Esegue una lettura singola.

        :return: testo con il risultato
        :raises RuntimeError: con il motivo del fallimento
        """
        ah = self.ah
        if key == 'AMBIENT':
            t, h, vpd, _ts = ah.ambient.read_now()
            return f"T = {t:.1f} °C | H = {h:.1f} % | VPD = {vpd:.4f} kPa"
        if key == 'TANK':
            r = ah.tank.read_now()
            if r is None:
                raise RuntimeError("misura non valida: verificare il sensore ultrasonico")
            return f"Serbatoio: {r['volume_L']:.2f} L ({r['fill_percent']} %)"
        if key == 'PH':
            r = ah.water.read_ph_now()
            if r is None:
                raise RuntimeError("lettura pH non riuscita (vedi errori nella scheda Log)")
            return f"pH = {r['ph']:.2f}"
        if key == 'EC':
            r = ah.water.read_ec_now()
            if r is None:
                raise RuntimeError("lettura EC non riuscita (vedi errori nella scheda Log)")
            return f"EC = {r['ec_us_cm']:.1f} µS/cm | TDS = {r['tds_ppm']:.1f} ppm"
        if key == 'SPECTRO':
            if not ah.spectro.has_calibration():
                raise RuntimeError("taratura dello spettrometro mancante")
            r = ah.spectro.read_now()
            return f"MCARI2 = {r['mcari2']:.4f} ({r['stato']})"
        if key == 'GROWTH':
            r = ah.plant_growth.read_now()
            if r is None:
                raise RuntimeError("misura non valida: verificare il sensore di altezza")
            return f"Altezza pianta = {r['h_plant_cm']} cm"
        if key == 'CAMERA':
            if ah.camera.is_previewing():
                raise RuntimeError("anteprima attiva: chiudila prima di scattare")
            r = ah.camera.take_picture()
            return f"Foto salvata: {r['path']}"
        if key == 'DAILY':
            if ah.daily_th.run_now() is None:
                raise RuntimeError("nessun dato da elaborare per il giorno precedente")
            return f"Elaborazione completata ({ah.daily_th.last_date_label})"
        raise RuntimeError(f"lettura immediata non disponibile per {key}")

    def calibrate_spectro(self):
        ref = self.ah.spectro.calibrate()
        return "Taratura completata: " + ", ".join(f"{k}nm={v:.1f}" for k, v in ref.items())

    def calibrate_growth(self):
        if self.ah.plant_growth.is_running():
            raise RuntimeError("ferma prima la lettura periodica della crescita")
        ref = self.ah.plant_growth.calibration_distance()
        if ref is None:
            raise RuntimeError("il sensore non ha restituito una misura valida")
        return f"Calibrazione completata: altezza di riferimento {ref} cm"

    def last_ac_command(self):
        ir = getattr(self.ah.climate, 'ir_controller', None)
        return getattr(ir, 'last_command_sent', None) or ND

    # ==================================================================
    # Configurazione
    # ==================================================================
    def config_items(self):
        """
        Tutti i valori foglia della configurazione: lista di
        (sezione, percorso_puntato, etichetta, valore). gpio_pins (scheda Job)
        e custom_processes non compaiono.
        """
        items = []

        def walk(node, path, sezione):
            if isinstance(node, dict):
                for k, v in node.items():
                    walk(v, f"{path}.{k}" if path else str(k), sezione)
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    walk(v, f"{path}.{i}", sezione)
            else:
                items.append((sezione, path, CONFIG_LABELS.get(path, path), node))

        for key, value in self.configs.items():
            if key in CONFIG_HIDDEN:
                continue
            if isinstance(value, (dict, list)):
                walk(value, key, key)
            else:
                items.append(('generale', key, CONFIG_LABELS.get(key, key), value))
        return items

    def _resolve(self, dotted):
        parti = dotted.split('.')
        nodo = self.configs
        for p in parti[:-1]:
            nodo = nodo[int(p)] if isinstance(nodo, list) else nodo[p]
        last = parti[-1]
        return nodo, (int(last) if isinstance(nodo, list) else last)

    def get_value(self, dotted):
        nodo, k = self._resolve(dotted)
        return nodo[k]

    def set_value(self, dotted, raw):
        """
        Modifica un valore in memoria, convertendolo nel tipo del valore attuale.

        I manager leggono lo stesso dizionario, quindi la modifica vale subito;
        per renderla permanente serve write_config().

        :return: (vecchio, nuovo)
        :raises ValueError: se il valore non e' del tipo atteso
        """
        nodo, k = self._resolve(dotted)
        vecchio = nodo[k]
        raw = raw.strip()
        if isinstance(vecchio, bool):
            if raw.lower() in TRUE_WORDS:
                nuovo = True
            elif raw.lower() in FALSE_WORDS:
                nuovo = False
            else:
                raise ValueError("valore atteso: true / false")
        elif isinstance(vecchio, int):
            try:
                nuovo = int(raw)
            except ValueError:
                try:
                    nuovo = float(raw)
                except ValueError:
                    raise ValueError("valore atteso: un numero")
        elif isinstance(vecchio, float):
            try:
                nuovo = float(raw)
            except ValueError:
                raise ValueError("valore atteso: un numero")
        elif isinstance(vecchio, str):
            nuovo = raw
        else:
            nuovo = cast_value(raw)
        nodo[k] = nuovo
        self.config_dirty = True
        if dotted.startswith('arduino.'):
            # Porte e pin delle sonde: i manager li usano solo dopo un reload.
            self.ah.arduino.reload()
        return vecchio, nuovo

    def time_text(self, path):
        """Tempo di configurazione nell'unita' scelta, es. '30 min'."""
        return time_units.display_text(self.configs, path)

    def set_time(self, path, raw, unit):
        """
        Modifica un tempo in memoria: `raw` e' espresso in `unit`.

        :return: (vecchio, nuovo) come testo con unita'
        :raises ValueError: se il valore non e' un numero maggiore di zero
        """
        vecchio = self.time_text(path)
        try:
            native = time_units.to_native(path, raw, unit)
        except ValueError:
            raise ValueError("valore atteso: un numero maggiore di zero")
        time_units.store(self.configs, path, native, unit)
        self.config_dirty = True
        return vecchio, self.time_text(path)

    def set_camera_pause(self, enabled, start, end):
        """
        Modifica in memoria la fascia oraria senza foto. Vale dallo scatto
        periodico successivo. Se disattivata gli orari salvati restano.

        :return: la nuova fascia come testo
        :raises ValueError: se gli orari non sono validi o sono uguali
        """
        nuovi = {'pause_enabled': enabled}
        if enabled:
            nuovi['pause_start'], nuovi['pause_end'] = check_pause(start, end)
        self.configs['camera'].update(nuovi)
        self.config_dirty = True
        return self.ah.camera.pause_text()

    def write_config(self):
        """Scrive la configurazione corrente sul file (come 'Salva' della GUI)."""
        with open(self.config_file, 'w') as f:
            yaml.dump(self.configs, f, default_flow_style=False, sort_keys=False,
                      allow_unicode=True)
        self.config_dirty = False
        self.logger.info(f"TUI: configurazione salvata in {self.config_file}")
        return self.config_file

    # ==================================================================
    # Arduino
    # ==================================================================
    def arduino_ports(self):
        return arduino_link.list_serial_ports()

    def arduino_status(self):
        """Per ogni sensore: (sensore, scheda, comando, esito). Fa letture vere."""
        hub = self.ah.arduino
        righe = []
        for key in arduino_link.SENSOR_KEYS:
            board = hub.board_for(key)
            if board is None:
                righe.append((key, '-', '-', 'non configurato'))
                continue
            comando = board.command_preview(key)
            try:
                esito = str(hub.read_raw(key))
            except arduino_link.ArduinoError as e:
                esito = f"ERRORE: {e.message}"
            righe.append((key, board.name, comando, esito))
        return righe

    # ==================================================================
    # Uscita
    # ==================================================================
    def shutdown(self):
        """
        Ferma tutto e rilascia l'hardware. Idempotente: puo' essere chiamata
        sia dall'uscita normale sia da un segnale.
        """
        if self._shut:
            return
        self._shut = True
        log = self.logger
        ah = self.ah

        def safe(descr, fn, *a):
            try:
                fn(*a)
            except Exception as e:
                log.error(f"TUI: arresto di {descr} non riuscito: {e}")

        safe('processi personalizzati', self.custom.stop_all)

        for job in self.job_entries():
            if job.get('what_type') != 'sensor' and job.get('name'):
                safe(f"job {job['name']}", self.stop_job, job['name'])

        safe('lettura ambient', ah.ambient.stop_reading)
        if ah.climate.is_running():
            safe('controllo clima', ah.climate.stop)
        safe('lettura serbatoio', ah.tank.stop_reading)
        safe('letture acqua', ah.water.stop_all)
        safe('lettura spettrometro', ah.spectro.stop_reading)
        safe('misura crescita', ah.plant_growth.stop_reading)
        safe('acquisizione camera', ah.camera.stop_acquisition)
        safe('anteprima camera', ah.camera.stop_preview)
        safe('elaborazione giornaliera', ah.daily_th.stop)

        # I thread dei manager escono al loro prossimo controllo dello stop
        # (di solito entro 1-2 s): si aspetta un poco, cosi' nessuno tocca
        # GPIO o porte seriali dopo il cleanup.
        scadenza = time.monotonic() + 3
        while time.monotonic() < scadenza and any(a for _k, _l, a in self.process_states()):
            time.sleep(0.1)

        # Relè spenti esplicitamente: un impulso di pompa in corso non va
        # lasciato acceso fino al cleanup.
        for job in self.job_entries():
            if job.get('what_type') == 'sensor' or 'pin' not in job:
                continue
            safe(f"GPIO {job['pin']}", ah.gpios.output, int(job['pin']), True)

        log.info('TUI: tutti i processi fermati, uscita')
        safe('cleanup GPIO', ah.cleanup_gpios)
