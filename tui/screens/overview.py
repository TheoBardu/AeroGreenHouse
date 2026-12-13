"""
overview.py - Schede Riepilogo e Processi.
"""

import os

from rich.text import Text
from textual.binding import Binding

from tui.controller import ND
from tui.screens.base import View, fill_table, fmt, header, make_table, ranged, state_text, when


class RiepilogoView(View):
    """Ultimo valore di ogni grandezza e processi attivi (scheda Riepilogo della GUI)."""

    TITLE = 'Riepilogo'
    SUBTITLE = 'Ultimo valore di ogni sensore e processi in esecuzione - Invio apre la scheda'

    def compose_body(self):
        yield make_table('Voce', 'Valore', 'Acquisito')

    def refresh_data(self):
        ah = self.ctrl.ah
        cfg = self.ctrl.configs
        rows = []

        def sezione(screen, titolo):
            rows.append((f"{screen}:h{len(rows)}", [header(titolo), '', '']))

        def riga(screen, voce, valore, data=''):
            rows.append((f"{screen}:{len(rows)}", [f"  {voce}", valore, data]))

        # Ambiente
        sezione('ambient', 'AMBIENTE')
        r = ah.ambient.last_result
        if r:
            data = when(r.get('timestamp'))
            riga('ambient', 'Temperatura', fmt(r.get('temperature'), '.1f', '°C'), data)
            riga('ambient', "Umidita'", fmt(r.get('humidity'), '.1f', '%'), data)
            riga('ambient', 'VPD', fmt(r.get('vpd'), '.3f', 'kPa'), data)
        else:
            riga('ambient', 'Nessuna misura', ND)

        # Serbatoio
        sezione('tank', 'SERBATOIO')
        r = ah.tank.last_result
        if r:
            soglia = cfg.get('tank', {}).get('water_low_threshold_l')
            vol = r.get('volume_L')
            testo = fmt(vol, '.2f', 'L')
            if soglia is not None and vol is not None:
                testo = Text(testo, style='bold red' if vol < soglia else 'green')
            data = when(r.get('timestamp'))
            riga('tank', 'Volume', testo, data)
            riga('tank', 'Riempimento', fmt(r.get('fill_percent'), '', '%'), data)
        else:
            riga('tank', 'Nessuna misura', ND)

        # Acqua
        sezione('tank', 'ACQUA')
        w = cfg.get('water', {})
        ph, ec = ah.water.last_ph, ah.water.last_ec
        if ph:
            riga('tank', 'pH', ranged(fmt(ph.get('ph'), '.2f'), ph.get('ph'),
                                      w.get('ph_min'), w.get('ph_max')), when(ph.get('timestamp')))
        else:
            riga('tank', 'pH', ND)
        if ec:
            data = when(ec.get('timestamp'))
            riga('tank', 'EC', ranged(fmt(ec.get('ec_us_cm'), '.1f', 'µS/cm'), ec.get('ec_us_cm'),
                                      w.get('ec_min'), w.get('ec_max')), data)
            riga('tank', 'TDS', fmt(ec.get('tds_ppm'), '.1f', 'ppm'), data)
            riga('tank', "Salinita'", fmt(ec.get('salinity_psu'), '.2f', 'PSU'), data)
        else:
            riga('tank', 'EC', ND)

        # Spettro
        sezione('spectro', 'INDICE MCARI2')
        if ah.spectro.history:
            r = ah.spectro.history[0]
            riga('spectro', 'MCARI2', f"{fmt(r.get('mcari2'), '.4f')}  ({r.get('stato', ND)})",
                 when(r.get('timestamp')))
        else:
            riga('spectro', 'Nessuna misura', ND)

        # Crescita
        sezione('growth', 'CRESCITA')
        if ah.plant_growth.history:
            r = ah.plant_growth.history[-1]
            riga('growth', 'Altezza pianta', fmt(r.get('h_plant_cm'), '', 'cm'),
                 when(r.get('timestamp')))
        else:
            riga('growth', 'Nessuna misura', ND)

        # Camera
        sezione('camera', 'CAMERA')
        r = ah.camera.last_photo
        riga('camera', 'Ultima foto', os.path.basename(r['path']) if r else ND,
             when(r.get('timestamp')) if r else '')

        # Giornaliera
        sezione('ambient', 'ELABORAZIONE GIORNALIERA')
        s = ah.daily_th.last_stats
        if s:
            riga('ambient', 'Giorno', str(ah.daily_th.last_date_label))
            riga('ambient', 'T media / max / min',
                 f"{s['avg_temperature']:g} / {s['max_T']:g} / {s['min_T']:g} °C")
            riga('ambient', 'H media / max / min',
                 f"{s['avg_humidity']:g} / {s['max_H']:g} / {s['min_H']:g} %")
        else:
            riga('ambient', 'Nessuna elaborazione', ND)

        # Processi attivi
        sezione('status', 'PROCESSI ATTIVI')
        attivi = [label for _k, label, a in self.ctrl.process_states() if a]
        attivi += [f"Personalizzato - {self.ctrl.store.get(pid)['name']}"
                   for pid in self.ctrl.custom.active_ids() if self.ctrl.store.get(pid)]
        if attivi:
            for label in attivi:
                riga('status', label, state_text(True))
        else:
            riga('status', 'Nessun processo attivo', '')

        # Errori
        sezione('log', 'ULTIMI ERRORI DI LETTURA')
        errori = ah.errors.recent(3)
        if errori:
            for e in errori:
                msg = str(e.get('message', ''))
                if len(msg) > 60:
                    msg = msg[:59] + '…'
                riga('log', e.get('source', ''), Text(msg, style='red'),
                     str(e.get('timestamp', '')))
        else:
            riga('log', 'Nessun errore registrato', '')

        fill_table(self.main_table(), rows)

    def on_data_table_row_selected(self, _event):
        self.action_open()

    def action_open(self):
        """Invio su una riga apre la scheda di dettaglio (come un drill-down di K9S)."""
        key = self.selected()
        if key:
            self.app.action_show(key.split(':', 1)[0])


class ProcessiView(View):
    """Tutti i job e i processi di sistema, con attivazione al volo."""

    TITLE = 'Processi'
    SUBTITLE = 'Job, letture periodiche e acquisizioni - spazio per attivare/disattivare'
    BINDINGS = [Binding('space', 'toggle', 'Attiva/Disattiva')]

    def compose_body(self):
        yield make_table('Processo', 'Stato')

    def refresh_data(self):
        rows = [(key, [label, state_text(attivo)])
                for key, label, attivo in self.ctrl.process_states()]
        fill_table(self.main_table(), rows)

    def on_data_table_row_selected(self, _event):
        self.action_toggle()

    def action_toggle(self):
        key = self.selected()
        if key:
            self.app.toggle_process(key)
