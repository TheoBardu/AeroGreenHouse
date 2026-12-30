import threading
from datetime import datetime
from time import sleep, monotonic


# =====================================================================
# Categoria JOB (AEROPONICS / IDROPONICS / job generici - GPIO pumps)
# =====================================================================
class JobsManager():
    '''
    Class for aeroGreenHouse JOBs control (AEROPONICS, IDROPONICS, job generici).
    Tutta la logica dei job e dei thread relativi vive qui.
    '''

    def __init__(self, configs, logger, gpios, irrigation=None):
        '''
        :param configs: dizionario di configurazione (config.yaml)
        :param logger:  logger condiviso
        :param gpios:   modulo GPIO gia' inizializzato dal core (aeroHelper)
        :param irrigation: IrrigationRecorder su cui registrare le irrigazioni (opzionale)
        '''
        self.configs = configs
        self.logger = logger
        self.gpios = gpios
        self.irrigation = irrigation
        self._aero_pump_lock = threading.Lock()  # un solo impulso AEROPONICS alla volta

        # GPIO jobs control
        self.aeroponics_job_active = False  # controlla se viene eseguito il job aeroponics
        self.idroponics_job_active = False  # controlla se viene eseguito il job idroponics
        self.general_jobs_active = {}       # stato dei job generici {name: bool}

    def runner(self, job, *args, **kwargs):
        '''
        Function that runs in multi-thread the AeroSystems jobs

        :param job: Name of the function to run
        :param args: Arguments of the function <job>
        :param kwargs: Keyworkds arguments of the function <job>
        '''
        job_thread = threading.Thread(target=job, args=args, kwargs=kwargs, daemon=True)
        job_thread.start()

    ###########################################
    # Avvio dei thread dei job (spostato da gui.py)
    ###########################################

    def start_aeroponics(self):
        '''Avvia il job AEROPONICS in un thread dedicato. Ritorna False se gia' attivo.'''
        if self.aeroponics_job_active:
            return False
        self.aeroponics_job_active = True
        threading.Thread(target=self.activate_aeroponics, daemon=True).start()
        return True

    def start_idroponics(self):
        '''Avvia il job IDROPONICS in un thread dedicato. Ritorna False se gia' attivo.'''
        if self.idroponics_job_active:
            return False
        self.idroponics_job_active = True
        threading.Thread(target=self.activate_idroponics, daemon=True).start()
        return True

    def start_general(self, gpio, on_time, interval, name):
        '''Avvia un job generico in un thread dedicato. Ritorna False se gia' attivo.'''
        if self.general_jobs_active.get(name, False):
            return False
        self.general_jobs_active[name] = True
        threading.Thread(
            target=self.on_off_general,
            kwargs=dict(gpio=gpio, on_period=on_time, off_period=interval, name=name),
            daemon=True
        ).start()
        return True

    ###########################################
    # Activation of GPIOs
    ###########################################

    ###########################################
    # Parametri dei job letti "on the fly"
    ###########################################

    def _job_cfg(self, name):
        '''Voce di gpio_pins con quel <name>, o None se non c'e'.'''
        return next(
            (j for j in self.configs.get('gpio_pins', []) or [] if j.get('name') == name),
            None
        )

    def _read_job_params(self, name):
        '''
        Legge dalla configurazione corrente i parametri del job <name>.

        La configurazione viene riletta a ogni chiamata: e' cosi' che una
        modifica salvata mentre il job gira arriva al ciclo successivo.

        :return: dict {pin, on_time (s), interval (min)} oppure None se la voce
                 manca o ha valori non validi
        '''
        cfg = self._job_cfg(name)
        if cfg is None:
            return None
        try:
            params = {
                'pin': int(cfg['pin']),
                'on_time': int(cfg['on_time']),
                'interval': float(cfg['interval']),
            }
        except (KeyError, TypeError, ValueError):
            return None
        if params['interval'] <= 0 or params['on_time'] < 0:
            return None
        return params

    def _cycle_loop(self, name, is_active, fire, fallback=None):
        '''
        Loop comune dei job ciclici (sostituisce schedule.Scheduler).

        Ogni secondo rilegge interval e on_time del job: la prossima
        accensione cade <interval> minuti dopo l'ultima, calcolati con
        l'intervallo corrente, e <fire> riceve i parametri letti in quel
        momento. Cosi' una modifica salvata a job attivo vale dal ciclo
        successivo, senza fermare il job.

        :param name:      nome del job (campo 'name' in gpio_pins)
        :param is_active: callable che dice se il job deve continuare
        :param fire:      callable(params) eseguito in un thread a ogni ciclo
        :param fallback:  parametri da usare se la voce in config manca
        '''
        params = self._read_job_params(name) or fallback
        if params is None:
            self.logger.error(f'{name}: parametri mancanti o non validi in config - job non avviato')
            return

        self.logger.info(f'{name} system control ## ACTIVATED ## '
                         f"(gpio={params['pin']}, on={params['on_time']}s, "
                         f"interval={params['interval']:g}min)")

        last_start = monotonic()
        warned = False

        while is_active():
            current = self._read_job_params(name)
            if current is None:
                if not warned:
                    self.logger.warning(
                        f'{name}: voce in config mancante o non valida - '
                        f"uso gli ultimi parametri validi (gpio={params['pin']}, "
                        f"on={params['on_time']}s, interval={params['interval']:g}min)")
                    warned = True
            else:
                warned = False
                if current != params:
                    self.logger.info(
                        f'{name}: parametri aggiornati -> '
                        f"gpio={current['pin']}, on={current['on_time']}s, "
                        f"interval={current['interval']:g}min")
                    params = current

            if monotonic() - last_start >= params['interval'] * 60:
                last_start = monotonic()
                self.runner(fire, dict(params))

            sleep(1)

        self.logger.info(f'{name} system control ## DEACTIVATED ##')

    def activate_aeroponics(self):
        '''
        Function that activate the AEROPONICS controller system.
        Interval e on_time vengono riletti dalla config a ogni ciclo.
        '''
        self._cycle_loop(
            'AEROPONICS',
            is_active=lambda: self.aeroponics_job_active,
            fire=lambda p: self.pump_aerophonics(gpio=p['pin'], irrigation_time=p['on_time']),
        )

    def activate_idroponics(self):
        '''
        Function that activate the IDROPONICS controller system.
        Interval e on_time vengono riletti dalla config a ogni ciclo.
        '''
        def _fire(p):
            sensor = self._job_cfg('MOISTURE')
            if sensor is None or 'pin' not in sensor:
                self.logger.error('IDROPONICS: sensore MOISTURE non trovato in config - ciclo saltato')
                return
            self.pump_idrophonics(gpio_pump=p['pin'], gpio_sensor=int(sensor['pin']),
                                  max_irrigation_time=p['on_time'])

        self._cycle_loop(
            'IDROPONICS',
            is_active=lambda: self.idroponics_job_active,
            fire=_fire,
        )

    def on_off_general(self, gpio, on_period, off_period, name):
        '''
        General function for activating and deactivating a GPIO pin
        with configurable on/off periods.

        Parameters are read from config.yaml for the entry matching <name>
        at every cycle, so changes saved while the job runs apply to the next
        cycle. The passed arguments (gpio, on_period, off_period) are used as
        fallback if the config entry is not found.

        :param gpio:       GPIO pin number (BCM numbering)
        :param on_period:  (s)   time the GPIO stays ON (replaces irrigation_time)
        :param off_period: (min) interval between activations - i.e. OFF period
        :param name:       name of the process; must match a 'name' field under
                        gpio_pins in config.yaml
        '''
        self.general_jobs_active[name] = True

        def _pulse(p):
            pin, on_time = p['pin'], p['on_time']
            self.gpios.output(pin, False)          # relay ON  (active-low board)
            self.logger.info(f'{name}: GPIO {pin} ON')

            for i in range(on_time):
                if i == on_time - 1:
                    self.gpios.output(pin, True)   # relay OFF
                    self.logger.info(f'{name}: GPIO {pin} OFF')
                    break
                sleep(1)

        self._cycle_loop(
            name,
            is_active=lambda: self.general_jobs_active.get(name, False),
            fire=_pulse,
            fallback={'pin': int(gpio), 'on_time': int(on_period), 'interval': float(off_period)},
        )

    ###########################################
    # Deactivation of GPIOs
    ###########################################

    def deactivate_aeroponics(self):
        self.aeroponics_job_active = False

    def deactivate_idroponics(self):
        self.idroponics_job_active = False

    def deactivate_general(self, name):
        '''
        Stops the on_off_general loop for the job identified by <name>.

        :param name: name of the process to deactivate
        '''
        if hasattr(self, 'general_jobs_active'):
            self.general_jobs_active[name] = False

    ###########################################
    # GPIO pins for watering (PUMPs)
    ###########################################

    def pump_aerophonics(self, gpio, irrigation_time):
        '''
        Function for activating and deactivating the gpio for aerophonics watering system

        :param gpio: GPIO number
        :param irrigation_time: (s), time that the pump is activated
        '''

        if irrigation_time <= 0:
            self.logger.warning('AEROPONICS: tempo di accensione a 0s - irrigazione saltata')
            return

        # Due impulsi sovrapposti si spegnerebbero la pompa a vicenda.
        if not self._aero_pump_lock.acquire(blocking=False):
            self.logger.warning('AEROPONICS: irrigazione precedente ancora in corso - ciclo saltato')
            return

        try:
            start = datetime.now()
            t0 = monotonic()
            try:
                self.gpios.output(gpio, False)  # turning on pump
                self.logger.info('AEROPONICS: Turning on the pump')
                sleep(irrigation_time)
            finally:
                self.gpios.output(gpio, True)  # turning off the pump, sempre
            on_s = monotonic() - t0

            self.logger.info('AEROPONICS: Turning off the pump')
            self.logger.info(f"AEROPONICS: irrigazione avviata {start.strftime('%Y/%m/%d %H:%M:%S')}, "
                             f'pompa accesa {on_s:.1f}s (impostati {irrigation_time}s)')
            if self.irrigation is not None:
                self.irrigation.record('AEROPONICS', start, gpio, irrigation_time, on_s)
        finally:
            self._aero_pump_lock.release()

    def pump_idrophonics(self, gpio_pump, gpio_sensor, max_irrigation_time):
        '''
        Function for activating and deactivating the gpio for idroponics watering system

        :param gpio: GPIO number
        :param max_irrigation_time: (s), maximum time that the pump is activated
        '''

        # uncomment this and remove the input variable in the function if does not work
        # gpio_pump = self.configs['gpio_pins'][1]['pin']
        # gpio_sensor = self.configs['gpio_pins'][2]['pin']
        # max_irrigation_time = self.configs['gpio_pins'][1]['on_time']

        for i in range(max_irrigation_time):

            # tempo massimo raggiunto
            if i == max_irrigation_time - 1:
                self.logger.info("IDROPONICS: Maximum time reached. Turning OFF the pump")
                self.gpios.output(gpio_pump, True)
                break

            # not activation of the pump
            if self.gpios.input(gpio_sensor) == 0:
                self.logger.info('IDROPONICS: Water level high. pump OFF.')
                self.gpios.output(gpio_pump, True)
                break

            # activation of the pump
            else:
                self.gpios.output(gpio_pump, False)  # turning on pump
                self.logger.info('IDROPONICS: Water level low, pump ON')
                sleep(1)

    ###########################################
    # Irrigation time modifier for Aerophonics
    ###########################################

    def T_modifier(self, T: float, t_old: float):
        '''
        Funzione per modificare il tempo di irrigazione in base alla temperatura settata

        INPUT:
            T =  Temperatura rilevata in C
            t_old = vecchio tempo di attesa tra le irrigazioni (in minuti)

        OUTPUT:
            t_new: nuovo tempo di sospensione tra le irrigazioni (in minuti)
        '''

        from math import exp
        Topt = self.configs['T_var']['Topt']
        a = -0.2
        amp = 1
        t_modifier = amp / (exp(a * (T - Topt)) + 1) - amp / 2  # time modifier
        t_new = t_new - t_new * t_modifier  # new time separation
        return t_new
