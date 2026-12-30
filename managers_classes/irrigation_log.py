'''
Registro delle irrigazioni: quando si e' accesa la pompa e per quanto tempo.

Una riga per irrigazione, in file di testo settimanali separati da tab
(IRRIGATION_<lunedi'>.txt) che si aprono direttamente con un foglio di calcolo.
'''

import os
import threading

from managers_classes.weekly_files import weekly_path


# Formato dei timestamp, lo stesso usato da tutti gli altri manager.
TS_FORMAT = "%Y/%m/%d %H:%M:%S"

FILE_NAME = "IRRIGATION.txt"
DEFAULT_SAVE_DIR = "/home/fishnplants/Desktop/data/IRRIGATION/"

# set_s = secondi impostati, on_s = secondi di accensione misurati
HEADER = "datetime\tjob\tpin\tset_s\ton_s\n"


class IrrigationRecorder():
    '''
    Scrive le irrigazioni su file.

    La cartella e' 'irrigation_log.saving_dir' di config.yaml; se la sezione
    manca si usa DEFAULT_SAVE_DIR.
    '''

    def __init__(self, configs, logger):
        '''
        :param configs: dizionario di configurazione (config.yaml)
        :param logger:  logger condiviso
        '''
        self.configs = configs
        self.logger = logger
        self._lock = threading.Lock()

    def record(self, job, start, pin, set_s, on_s):
        '''
        Registra un'irrigazione conclusa.

        :param job:   nome del job, es. 'AEROPONICS'
        :param start: datetime di accensione della pompa
        :param pin:   GPIO della pompa
        :param set_s: (s) durata impostata
        :param on_s:  (s) durata misurata
        '''
        cfg = self.configs.get('irrigation_log') or {}
        save_dir = cfg.get('saving_dir') or DEFAULT_SAVE_DIR
        # La settimana e' quella dell'accensione, come la data nella riga.
        file_path = weekly_path(save_dir, FILE_NAME, start)
        try:
            with self._lock:
                os.makedirs(save_dir, exist_ok=True)
                write_header = not os.path.exists(file_path)
                with open(file_path, "a") as f:
                    if write_header:
                        f.write(HEADER)
                    f.write(f"{start.strftime(TS_FORMAT)}\t{job}\t{pin}\t{set_s}\t{on_s:.1f}\n")
        except OSError as e:
            # Un disco pieno non deve fermare l'irrigazione: la durata resta
            # comunque nel log.
            self.logger.error(f"IRRIGAZIONE: impossibile salvare su {file_path}: {e}")
