"""
custom_processes.py - Processi personalizzati
==============================================
Un processo personalizzato e' una sequenza ordinata di passi (job e letture
gia' esistenti) che la GUI avvia uno dopo l'altro con un solo tasto.

Questo modulo si occupa SOLO della persistenza: niente Tk, niente hardware.
L'esecuzione (avvio/arresto dei passi) vive nella GUI, che conosce i manager.

Formato del file (YAML):

    - id: p1700000000000
      name: Ciclo mattutino
      steps:
        - {key: 'JOB:AEROPONICS', wait: 0}
        - {key: AMBIENT, wait: 10}
        - {key: PH, wait: 0}

`wait` e' l'attesa in secondi prima di avviare il passo successivo.

Lo stato attivo/fermo NON viene salvato: al riavvio dell'applicazione i
processi sottostanti sono tutti fermi, quindi lo sono anche quelli
personalizzati.
"""

import os
import time

import yaml


DEFAULT_FILE = 'custom_processes.yaml'


class CustomProcessStore:
    """Elenco dei processi personalizzati, salvato su un file YAML dedicato."""

    def __init__(self, configs=None, logger=None):
        cfg = (configs or {}).get('custom_processes') or {}
        self.file = cfg.get('file', DEFAULT_FILE)
        self.logger = logger
        self.processes = []
        self.load()

    # ------------------------------------------------------------------
    # File
    # ------------------------------------------------------------------
    def load(self):
        """Legge il file; se manca o e' illeggibile l'elenco resta vuoto."""
        self.processes = []
        if not os.path.exists(self.file):
            return self.processes
        try:
            with open(self.file, 'r') as f:
                data = yaml.safe_load(f) or []
        except Exception as e:
            self._warn(f"PERSONALIZZATI: impossibile leggere {self.file}: {e}")
            return self.processes

        for p in data if isinstance(data, list) else []:
            try:
                steps = [{'key': str(s['key']), 'wait': max(0, int(s.get('wait', 0) or 0))}
                         for s in p.get('steps', [])]
                self.processes.append({'id': str(p['id']), 'name': str(p['name']),
                                       'steps': steps})
            except (KeyError, TypeError, ValueError, AttributeError):
                self._warn(f"PERSONALIZZATI: voce non valida ignorata: {p!r}")
        return self.processes

    def save(self):
        """Scrive l'elenco su file (scrittura atomica via file temporaneo)."""
        tmp = self.file + '.tmp'
        with open(tmp, 'w') as f:
            yaml.safe_dump(self.processes, f, default_flow_style=False,
                           sort_keys=False, allow_unicode=True)
        os.replace(tmp, self.file)

    # ------------------------------------------------------------------
    # Operazioni
    # ------------------------------------------------------------------
    def get(self, proc_id):
        for p in self.processes:
            if p['id'] == proc_id:
                return p
        return None

    def upsert(self, proc_id, name, steps):
        """
        Crea (proc_id None) o aggiorna un processo e salva.

        :param steps: lista di dict {key, wait}
        :return: id del processo
        :raises ValueError: con un messaggio da mostrare all'utente
        """
        name = (name or '').strip()
        if not name:
            raise ValueError("Inserisci un nome per il processo.")
        if not steps:
            raise ValueError("Aggiungi almeno un passo alla sequenza.")
        if any(p['id'] != proc_id and p['name'].lower() == name.lower()
               for p in self.processes):
            raise ValueError("Esiste già un processo con questo nome.")

        clean = []
        for s in steps:
            try:
                wait = max(0, int(s.get('wait', 0) or 0))
            except (TypeError, ValueError):
                raise ValueError("L'attesa fra i passi deve essere un numero intero di secondi.")
            clean.append({'key': s['key'], 'wait': wait})

        existing = self.get(proc_id) if proc_id else None
        if existing:
            existing['name'] = name
            existing['steps'] = clean
        else:
            proc_id = f"p{int(time.time() * 1000)}"
            self.processes.append({'id': proc_id, 'name': name, 'steps': clean})
        self.save()
        return proc_id

    def delete(self, proc_id):
        self.processes = [p for p in self.processes if p['id'] != proc_id]
        self.save()

    def _warn(self, msg):
        if self.logger:
            self.logger.warning(msg)
