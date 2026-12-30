'''
File divisi per settimana, usati dal log generale e dal registro irrigazioni.

Ogni file porta nel nome il LUNEDI' della settimana a cui si riferisce, nel
formato AAAA_MM_GG gia' usato dagli altri dati: l'ordine alfabetico dei file
coincide cosi' con quello cronologico, anche a cavallo d'anno.
'''

import logging
import os
from datetime import datetime, timedelta


DATE_FORMAT = "%Y_%m_%d"


def weekly_path(directory, filename, when=None):
    '''
    Percorso del file della settimana che contiene <when>.

    Es. 'FnP_AeroGreenHouse' -> 'FnP_AeroGreenHouse_2026_12_28.log'

    :param directory: cartella dei file
    :param filename:  nome base; l'estensione, se c'e', viene mantenuta
    :param when:      datetime o date (adesso se None)
    '''
    if when is None:
        when = datetime.now()
    lunedi = when - timedelta(days=when.weekday())
    base, ext = os.path.splitext(filename)
    return os.path.join(directory, f"{base}_{lunedi.strftime(DATE_FORMAT)}{ext or '.log'}")


class WeeklyFileHandler(logging.FileHandler):
    '''
    FileHandler che scrive in un file diverso per ogni settimana.

    Il file e' scelto a ogni messaggio in base alla sua data: il cambio avviene
    anche se il programma resta acceso per mesi, e dopo un riavvio si continua
    ad appendere al file della settimana in corso.
    '''

    def __init__(self, directory, filename):
        self.directory = directory
        self.filename = filename
        os.makedirs(directory or '.', exist_ok=True)
        super().__init__(weekly_path(directory, filename), encoding='utf-8')

    def emit(self, record):
        # Chiamato da Handler.handle() con il lock dell'handler gia' preso.
        try:
            path = os.path.abspath(weekly_path(
                self.directory, self.filename, datetime.fromtimestamp(record.created)))
            if path != self.baseFilename:
                if self.stream is not None:
                    self.stream.close()
                    self.stream = None
                self.baseFilename = path
                self.stream = self._open()
        except Exception:
            self.handleError(record)
            return
        super().emit(record)
