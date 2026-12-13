"""
log_handler.py - Log del sistema mostrati dentro la TUI.

aeroHelper configura il root logger con un FileHandler (da tenere) e uno
StreamHandler verso il terminale: quest'ultimo scriverebbe sopra l'interfaccia
e la romperebbe, quindi viene rimosso e sostituito da un handler che tiene le
ultime righe in memoria per la schermata Log.
"""

import logging
from collections import deque


class TUILogHandler(logging.Handler):
    """Tiene in memoria le ultime `maxlen` righe di log formattate."""

    def __init__(self, maxlen=500):
        super().__init__()
        self.lines = deque(maxlen=maxlen)
        # Contatore delle righe ricevute: la schermata Log ridisegna solo se
        # e' cambiato, invece di riscrivere tutto a ogni refresh.
        self.version = 0
        self.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S"))

    def emit(self, record):
        try:
            self.lines.append((record.levelno, self.format(record)))
            self.version += 1
        except Exception:
            self.handleError(record)

    def clear(self):
        self.lines.clear()
        self.version += 1


def install(maxlen=500):
    """
    Toglie gli StreamHandler verso il terminale dal root logger e aggiunge
    il TUILogHandler. I FileHandler restano: il file di log continua a essere
    scritto come con la GUI.
    """
    root = logging.getLogger()
    for h in list(root.handlers):
        # FileHandler e' una sottoclasse di StreamHandler: si confronta il
        # tipo esatto per non togliere anche il file di log.
        if type(h) is logging.StreamHandler:
            root.removeHandler(h)
    handler = TUILogHandler(maxlen)
    root.addHandler(handler)
    return handler
