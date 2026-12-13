"""
jobs.py - Schede Job (voci gpio_pins di config.yaml) e Processi personalizzati.
"""

from rich.text import Text
from textual.binding import Binding

from tui.controller import ND
from tui.screens.base import View, fill_table, make_table, state_text
from tui.screens.modals import ConfirmScreen, CustomEditorScreen, FormScreen


class JobsView(View):
    """Pompe e attuatori: attivazione e modifica dei parametri al volo."""

    TITLE = 'Gestione job'
    SUBTITLE = 'Pompe e attuatori sui pin GPIO - le modifiche valgono dal ciclo successivo'
    BINDINGS = [
        Binding('space', 'toggle', 'Attiva/Disattiva'),
        Binding('e', 'edit', 'Modifica'),
        Binding('n', 'new', 'Nuovo'),
        Binding('x', 'delete', 'Elimina'),
    ]

    def compose_body(self):
        yield make_table('Nome', 'Pin', 'Tipo', 'Interval (min)', 'On time (s)', 'Stato')

    def refresh_data(self):
        rows = []
        for job in self.ctrl.job_entries():
            name = job.get('name', '')
            sensore = job.get('what_type') == 'sensor'
            stato = Text('sensore', style='dim') if sensore else state_text(self.ctrl.job_running(name))
            rows.append((name, [name, str(job.get('pin', ND)), str(job.get('what_type', ND)),
                                str(job.get('interval', ND)), str(job.get('on_time', ND)), stato]))
        fill_table(self.main_table(), rows)

    def on_data_table_row_selected(self, _event):
        self.action_edit()

    def action_toggle(self):
        name = self.selected()
        if name:
            self.app.toggle_process(f"JOB:{name}")

    def _form(self, job):
        nuovo = job is None
        job = job or {'what_type': 'pump'}
        fields = [
            ('name', 'Nome', job.get('name', '')),
            ('pin', 'Pin GPIO (BCM)', job.get('pin', '')),
            ('what_type', 'Tipo (pump / sensor / ...)', job.get('what_type', 'pump')),
            ('interval', 'Intervallo fra le accensioni (minuti)', job.get('interval', '')),
            ('on_time', 'Tempo di accensione (secondi)', job.get('on_time', '')),
        ]
        old_name = None if nuovo else job.get('name')
        note = ("Il job e' attivo: interval e on time valgono dal ciclo successivo."
                if old_name and self.ctrl.job_running(old_name) else
                "La modifica viene scritta subito su config.yaml.")

        def salvato(data):
            if data is None:
                return
            try:
                self.ctrl.save_job(old_name, data)
            except (ValueError, OSError) as e:
                self.app.notify(str(e), severity='error', title='Job non salvato')
                return
            self.app.notify(f"Job '{data['name'].strip()}' salvato.")
            self.refresh_data()

        self.app.push_screen(FormScreen('NUOVO JOB' if nuovo else f"MODIFICA JOB {old_name}",
                                        fields, note), salvato)

    def action_edit(self):
        name = self.selected()
        job = self.ctrl.find_job(name) if name else None
        if job is not None:
            self._form(job)

    def action_new(self):
        self._form(None)

    def action_delete(self):
        name = self.selected()
        if not name:
            return

        def risposta(ok):
            if ok:
                try:
                    self.ctrl.delete_job(name)
                    self.app.notify(f"Job '{name}' eliminato.")
                except OSError as e:
                    self.app.notify(str(e), severity='error')
                self.refresh_data()

        self.app.push_screen(ConfirmScreen(
            f"Eliminare il job '{name}' da config.yaml?\n(se attivo viene prima disattivato)"),
            risposta)


# Simboli della pipeline dei passi (equivalente dei colori della GUI)
STEP_STYLE = {
    'on': ('●', 'green'),
    'off': ('○', 'dim'),
    'starting': ('◐', 'yellow'),
    'queued': ('◌', 'dim'),
    'error': ('✗', 'bold red'),
}


class CustomView(View):
    """Sequenze di job e letture da avviare con un solo tasto."""

    TITLE = 'Processi personalizzati'
    SUBTITLE = 'Sequenze di job e letture - ● attivo ○ fermo ◐ in avvio ◌ in coda ✗ errore'
    BINDINGS = [
        Binding('space', 'toggle', 'Avvia/Ferma'),
        Binding('e', 'edit', 'Modifica'),
        Binding('n', 'new', 'Nuovo'),
        Binding('x', 'delete', 'Elimina'),
    ]

    def compose_body(self):
        yield make_table('Processo', 'Stato', 'Sequenza')

    def refresh_data(self):
        runner = self.ctrl.custom
        cat = self.ctrl.catalog()
        rows = []
        for p in self.ctrl.store.processes:
            stato = runner.state(p['id'])
            if stato == 'active':
                stato_txt = state_text(True)
            elif stato == 'starting':
                stato_txt = Text('◐ IN AVVIO', style='bold yellow')
            else:
                stato_txt = state_text(False)

            seq = Text()
            for i, (s, st) in enumerate(zip(p['steps'], runner.step_states(p['id'], p['steps']))):
                sym, style = STEP_STYLE.get(st, ('•', ''))
                label = cat.get(s['key'], {}).get('label', s['key']).replace('Job - ', '')
                if i:
                    attesa = p['steps'][i - 1].get('wait', 0)
                    seq.append(f"  →{f'({attesa}s)' if attesa else ''}  ", 'dim')
                seq.append(f"{sym} {label}", style)
            rows.append((p['id'], [p['name'], stato_txt, seq]))
        if not rows:
            rows = [('__vuoto__', ["Nessun processo: premi n per crearne uno", '', ''])]
        fill_table(self.main_table(), rows)

    def _pid(self):
        pid = self.selected()
        return None if pid in (None, '__vuoto__') else pid

    def on_data_table_row_selected(self, _event):
        self.action_toggle()

    def action_toggle(self):
        pid = self._pid()
        if pid is None:
            return
        runner = self.ctrl.custom
        name = self.ctrl.store.get(pid)['name']
        if runner.is_active(pid):
            self.app.run_bg(lambda: runner.stop(pid) and f"Processo '{name}' disattivato",
                            'Arresto…')
        else:
            runner.run(pid)
            self.app.notify(f"Processo '{name}' in avvio.")
        self.refresh_data()

    def _editor(self, p):
        def salvato(res):
            if res is None:
                return
            try:
                self.ctrl.store.upsert(p['id'] if p else None, res['name'], res['steps'])
            except (ValueError, OSError) as e:
                self.app.notify(str(e), severity='error', title='Processo non salvato')
                return
            self.app.notify(f"Processo '{res['name'].strip()}' salvato.")
            self.refresh_data()

        active = bool(p) and self.ctrl.custom.is_active(p['id'])
        self.app.push_screen(CustomEditorScreen(self.ctrl.catalog(), p, active), salvato)

    def action_edit(self):
        pid = self._pid()
        if pid:
            self._editor(self.ctrl.store.get(pid))

    def action_new(self):
        self._editor(None)

    def action_delete(self):
        pid = self._pid()
        if pid is None:
            return
        name = self.ctrl.store.get(pid)['name']

        def risposta(ok):
            if ok:
                self.ctrl.custom.stop(pid)
                self.ctrl.store.delete(pid)
                self.app.notify(f"Processo '{name}' eliminato.")
                self.refresh_data()

        self.app.push_screen(ConfirmScreen(
            f"Eliminare il processo '{name}'?\n(se attivo viene prima disattivato)"), risposta)
