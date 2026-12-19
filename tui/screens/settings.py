"""
settings.py - Schede Configurazione e Log.
"""

import logging

from rich.text import Text
from textual.binding import Binding
from textual.widgets import RichLog, Static

from managers_classes import time_units
from tui.screens.base import View, fill_table, header, make_table
from tui.screens.modals import FormScreen, TextScreen


class ConfigView(View):
    """Tutti i parametri di config.yaml, modificabili al volo."""

    TITLE = 'Configurazione'
    SUBTITLE = 'Invio/e modifica (vale subito in memoria) · w scrive su config.yaml'
    BINDINGS = [
        Binding('e', 'edit', 'Modifica'),
        Binding('w', 'write', 'Scrivi config'),
        Binding('p', 'ports', 'Porte USB'),
        Binding('a', 'arduino', 'Test sensori Arduino'),
    ]

    def compose_body(self):
        yield Static('', id='dirty')
        yield make_table('Parametro', 'Valore', 'Chiave')

    def refresh_data(self):
        rows = []
        sezione_corrente = None
        for sezione, path, label, value in self.ctrl.config_items():
            if sezione != sezione_corrente:
                rows.append((f"#{sezione}", [header(sezione.upper()), '', '']))
                sezione_corrente = sezione
            testo = self.ctrl.time_text(path) if path in time_units.TIME_PARAMS else str(value)
            rows.append((path, [f"  {label}", testo, Text(path, style='dim')]))
        fill_table(self.main_table(), rows)
        self.query_one('#dirty', Static).update(
            "[bold yellow]● Modifiche non ancora scritte su config.yaml (w per salvare)[/]"
            if self.ctrl.config_dirty else '')

    def on_data_table_row_selected(self, _event):
        self.action_edit()

    def action_edit(self):
        path = self.selected()
        if not path or path.startswith('#'):
            return
        is_time = path in time_units.TIME_PARAMS
        vecchio = self.ctrl.get_value(path)

        def fatto(res):
            if res is None:
                return
            try:
                if is_time:
                    prima, dopo = self.ctrl.set_time(path, res['value'], res['unit'])
                else:
                    prima, dopo = self.ctrl.set_value(path, res['value'])
            except ValueError as e:
                self.app.notify(f"{path}: {e}", severity='error', title='Valore non valido')
                return
            self.app.notify(f"{path}: {prima} → {dopo}  (w per scriverlo su file)")
            self.refresh_data()

        if is_time:
            configs = self.ctrl.configs
            self.app.push_screen(FormScreen(
                f"Modifica {path}",
                [('value', 'Valore', time_units.display_value(configs, path)),
                 ('unit', "Unita' di misura", time_units.get_unit(configs, path))],
                note="Cambiando unita' il numero resta uguale e viene letto nella nuova unita'.",
                choices={'unit': [(t, u) for u, t in time_units.UNIT_LABELS.items()]}), fatto)
            return

        self.app.push_screen(FormScreen(
            f"Modifica {path}", [('value', f"Valore ({type(vecchio).__name__})", vecchio)],
            note="La modifica vale subito per i processi in esecuzione."), fatto)

    def action_write(self):
        try:
            f = self.ctrl.write_config()
            self.app.notify(f"Configurazione salvata in {f}")
        except OSError as e:
            self.app.notify(f"Errore nel salvataggio: {e}", severity='error')
        self.refresh_data()

    def action_ports(self):
        porte = self.ctrl.arduino_ports()
        if not porte:
            testo = 'Nessuna porta USB rilevata.'
        else:
            testo = '\n'.join(f"{p['device']:<22}{p['description']}" for p in porte)
        self.app.push_screen(TextScreen('Porte USB collegate', testo))

    def action_arduino(self):
        """Lettura vera di ogni sensore: e' lenta, quindi gira in un thread."""
        def lavoro():
            righe = self.ctrl.arduino_status()
            testo = f"{'SENSORE':<12}{'SCHEDA':<12}{'COMANDO':<20}ESITO\n"
            testo += '\n'.join(f"{a:<12}{b:<12}{c:<20}{d}" for a, b, c, d in righe)
            self.app.call_from_thread(self.app.push_screen,
                                      TextScreen('Stato sensori Arduino', testo))
            return None

        self.app.run_bg(lavoro, 'Interrogo le schede Arduino…')


LEVEL_STYLE = {
    logging.ERROR: 'bold red',
    logging.CRITICAL: 'bold red',
    logging.WARNING: 'yellow',
    logging.DEBUG: 'dim',
}


class LogView(View):
    """Log del sistema e errori di lettura delle sonde."""

    TITLE = 'Log e output'
    SUBTITLE = 'Messaggi del sistema (file di log invariato) ed errori di lettura'
    BINDINGS = [
        Binding('c', 'clear_errors', 'Pulisci errori'),
        Binding('l', 'clear_log', 'Pulisci log'),
    ]

    def compose_body(self):
        yield RichLog(id='loglines', wrap=True, max_lines=1000)
        yield Static('[b]Errori di lettura[/b]', classes='subtitle')
        yield make_table('Quando', 'Sorgente', 'Messaggio', id='errors')

    def on_mount(self):
        self._version = -1

    def refresh_data(self):
        handler = self.ctrl.log
        nuove = handler.version - self._version
        if nuove:
            log = self.query_one('#loglines', RichLog)
            righe = list(handler.lines)
            if self._version < 0 or nuove > len(righe):
                # Primo disegno o dopo una pulizia: si riscrive tutto.
                log.clear()
            else:
                # Solo le righe arrivate dall'ultimo refresh.
                righe = righe[-nuove:]
            for level, riga in righe:
                log.write(Text(riga, style=LEVEL_STYLE.get(level, '')))
            self._version = handler.version

        errori = self.ctrl.ah.errors.recent(50)
        rows = [(str(i), [str(e.get('timestamp', '')), str(e.get('source', '')),
                          Text(str(e.get('message', '')), style='red')])
                for i, e in enumerate(reversed(errori))]
        if not rows:
            rows = [('none', ['', '', 'Nessun errore registrato'])]
        fill_table(self.query_one('#errors'), rows)

    def action_clear_errors(self):
        self.ctrl.ah.errors.clear()
        self.app.notify('Elenco errori svuotato (i file su disco restano).')
        self.refresh_data()

    def action_clear_log(self):
        self.ctrl.log.clear()
        self.refresh_data()
