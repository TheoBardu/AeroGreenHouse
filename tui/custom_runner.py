"""
custom_runner.py - Esecuzione dei processi personalizzati nella TUI.

Stessa logica di gui.run_custom_process / _custom_next_step /
stop_custom_process (gui.py), ma con un thread per processo al posto di
root.after() di Tk:

- i passi partono in ordine, con l'attesa `wait` (s) dopo ciascuno;
- un passo gia' in esecuzione conta come avviato;
- un passo che non parte viene segnato in errore e la sequenza prosegue;
- all'arresto si fermano i passi avviati, tranne quelli che servono anche a
  un altro processo personalizzato ancora attivo.

La persistenza resta in managers_classes/custom_processes.CustomProcessStore,
quindi il file custom_processes.yaml e' condiviso con la GUI.
"""

import threading


class CustomRunner:

    def __init__(self, ctrl):
        """
        :param ctrl: tui.controller.Controller (fornisce store, catalogo e logger)
        """
        self.ctrl = ctrl
        self._rt = {}                  # pid -> stato di esecuzione
        self._lock = threading.RLock()

    # ------------------------------------------------------------------
    # Stato
    # ------------------------------------------------------------------
    def is_active(self, pid):
        return pid in self._rt

    def active_ids(self):
        return list(self._rt)

    def state(self, pid):
        """'off', 'starting' (sequenza in corso) o 'active'."""
        rt = self._rt.get(pid)
        return rt['state'] if rt else 'off'

    def step_states(self, pid, steps):
        """
        Stato di ogni passo, come la pipeline della GUI:
        'on', 'off', 'starting', 'queued', 'error'.
        """
        cat = self.ctrl.catalog()
        rt = self._rt.get(pid)
        stati = []
        for i, s in enumerate(steps):
            running = self._running(cat, s['key'])
            if rt is None:
                stati.append('on' if running else 'off')
            elif i < rt['progress']:
                if i in rt['errors']:
                    stati.append('error')
                else:
                    stati.append('on' if running else 'off')
            elif i == rt['progress']:
                stati.append('starting')
            else:
                stati.append('queued')
        return stati

    @staticmethod
    def _running(cat, key):
        step = cat.get(key)
        if step is None:
            return False
        try:
            return bool(step['running']())
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Avvio / arresto
    # ------------------------------------------------------------------
    def run(self, pid):
        """Avvia il processo. False se non esiste o e' gia' attivo."""
        p = self.ctrl.store.get(pid)
        with self._lock:
            if p is None or pid in self._rt:
                return False
            rt = {
                'state': 'starting', 'progress': 0, 'errors': set(),
                'steps': [dict(s) for s in p['steps']], 'name': p['name'],
                'cancel': threading.Event(),
            }
            self._rt[pid] = rt
        self.ctrl.logger.info(f"PERSONALIZZATI: avvio del processo '{p['name']}'")
        threading.Thread(target=self._sequence, args=(pid, rt), daemon=True).start()
        return True

    def _sequence(self, pid, rt):
        steps = rt['steps']
        for i, s in enumerate(steps):
            # Il lock copre l'avvio del passo: se stop() arriva nel frattempo
            # aspetta, e trova progress gia' aggiornato (quindi ferma anche
            # questo passo invece di lasciarlo acceso).
            with self._lock:
                if rt['cancel'].is_set():
                    return
                err = self._start_step(s['key'])
                if err:
                    rt['errors'].add(i)
                    self.ctrl.logger.warning(
                        f"PERSONALIZZATI: '{rt['name']}' - passo {i + 1} "
                        f"({self.ctrl.step_label(s['key'])}) non avviato: {err}")
                rt['progress'] = i + 1

            if i < len(steps) - 1 and s.get('wait', 0) > 0:
                if rt['cancel'].wait(int(s['wait'])):
                    return

        with self._lock:
            if not rt['cancel'].is_set():
                rt['state'] = 'active'
                self.ctrl.logger.info(f"PERSONALIZZATI: processo '{rt['name']}' ATTIVO")

    def _start_step(self, key):
        """Avvia un passo: None se partito (o gia' in esecuzione), altrimenti il motivo."""
        step = self.ctrl.catalog().get(key)
        if step is None:
            return "passo non piu' disponibile"
        try:
            if step['running']():
                return None
            return step['start']()
        except Exception as e:
            return str(e)

    def stop(self, pid):
        """Ferma il processo e i suoi passi non condivisi. False se non era attivo."""
        with self._lock:
            rt = self._rt.pop(pid, None)
            if rt is None:
                return False
            rt['cancel'].set()

            condivisi = {s['key'] for altro in self._rt.values() for s in altro['steps']}
            cat = self.ctrl.catalog()
            for s in rt['steps'][:rt['progress']]:
                if s['key'] in condivisi:
                    continue
                step = cat.get(s['key'])
                if step is None or not self._running(cat, s['key']):
                    continue
                try:
                    step['stop']()
                except Exception as e:
                    self.ctrl.logger.error(
                        f"PERSONALIZZATI: arresto di {step['label']} non riuscito: {e}")
        self.ctrl.logger.info(f"PERSONALIZZATI: processo '{rt['name']}' DISATTIVATO")
        return True

    def stop_all(self):
        for pid in list(self._rt):
            self.stop(pid)
