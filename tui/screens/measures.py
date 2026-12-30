"""
measures.py - Schede dei sensori: Ambiente, Clima, H2O, Spettro, Crescita, Camera.

Tutte seguono lo stesso schema: la tabella e' divisa in gruppi, uno per
processo (es. TANK, PH, EC nella scheda H2O). Il tasto agisce sul gruppo
della riga selezionata:

    spazio  attiva/disattiva la lettura periodica del gruppo
    r       lettura immediata
    c       calibrazione (solo Spettro e Crescita)
    f       scatta una foto, da qualsiasi riga (solo Camera)
"""

from rich.text import Text
from textual.binding import Binding

from tui.controller import ND
from tui.screens.base import View, fill_table, fmt, header, make_table, ranged, state_text, when
from tui.screens.modals import ConfirmScreen


class GroupView(View):

    BINDINGS = [
        Binding('space', 'toggle', 'Attiva/Disattiva lettura'),
        Binding('r', 'read', 'Leggi ora'),
    ]

    # Chiavi senza lettura immediata (es. il controllo clima)
    NO_READ = ()

    def compose_body(self):
        yield make_table('Voce', 'Valore', 'Info')

    def groups(self):
        """Lista di (chiave_processo, titolo, [(voce, valore, info)])."""
        return []

    def refresh_data(self):
        rows = []
        for key, titolo, items in self.groups():
            rows.append((f"{key}|h", [header(titolo), state_text(self.ctrl.is_running(key)),
                                      Text('spazio: on/off · r: leggi ora', style='dim')
                                      if key not in self.NO_READ else
                                      Text('spazio: on/off', style='dim')]))
            for i, (voce, valore, info) in enumerate(items):
                rows.append((f"{key}|{i}", [f"  {voce}", valore, info]))
        fill_table(self.main_table(), rows)

    def group_key(self):
        k = self.selected()
        return k.split('|', 1)[0] if k else None

    def action_toggle(self):
        key = self.group_key()
        if key:
            self.app.toggle_process(key)

    def action_read(self):
        key = self.group_key()
        if not key:
            return
        if key in self.NO_READ:
            self.app.notify('Nessuna lettura immediata per questa voce.', severity='warning')
            return
        self.app.run_bg(lambda: self.ctrl.read_now(key), 'Lettura in corso…')


class AmbienteView(GroupView):
    TITLE = 'Ambiente'
    SUBTITLE = "Temperatura, umidita' e VPD dal DHT22, con la sintesi giornaliera"

    def groups(self):
        ah = self.ctrl.ah
        r = ah.ambient.last_result or {}
        data = when(r.get('timestamp')) if r else ''
        amb = [
            ('Temperatura', fmt(r.get('temperature'), '.1f', '°C'), data),
            ("Umidita'", fmt(r.get('humidity'), '.1f', '%'), data),
            ('VPD', fmt(r.get('vpd'), '.4f', 'kPa'), data),
            ('Intervallo lettura', self.ctrl.time_text('dht22.read_interval'), 'Configurazione › dht22'),
        ]
        d = ah.daily_th
        s = d.last_stats or {}
        daily = [('Giorno elaborato', str(d.last_date_label) if s else ND,
                  'job schedulato alle 00:01; r elabora subito')]
        for etichetta, k_max, k_min, k_avg, u in (
                ('Temperatura', 'max_T', 'min_T', 'avg_temperature', '°C'),
                ("Umidita'", 'max_H', 'min_H', 'avg_humidity', '%'),
                ('VPD', 'max_VPD', 'min_VPD', 'avg_vpd', 'kPa')):
            if s:
                daily.append((f"{etichetta} media", f"{s[k_avg]:g} {u}",
                              f"max {s[k_max]:g} / min {s[k_min]:g}"))
        daily.append(('Plot', str(d.last_plot_path or ND), ''))
        return [('AMBIENT', 'LETTURA AMBIENT (DHT22)', amb),
                ('DAILY', 'ELABORAZIONE GIORNALIERA', daily)]


class ClimaView(GroupView):
    TITLE = 'Climatizzatore'
    SUBTITLE = 'Controllo automatico del condizionatore via infrarossi (richiede la lettura Ambient)'
    NO_READ = ('CLIMA',)

    def groups(self):
        ah = self.ctrl.ah
        ir = self.ctrl.configs.get('ir_control', {})
        items = [
            ('Ultimo comando inviato', self.ctrl.last_ac_command(), ''),
            ('T attuale', fmt(ah.ambient.last_T, '.1f', '°C'),
             '' if ah.ambient.last_T is not None else 'avvia la lettura Ambient'),
            ('H attuale', fmt(ah.ambient.last_H, '.1f', '%'), ''),
            ('Soglia accensione T', fmt(ir.get('T_max'), '', '°C'), 'Configurazione › ir_control'),
            ('Soglia accensione H', fmt(ir.get('H_max'), '', '%'), ''),
            ('Separazione controllo', self.ctrl.time_text('ir_control.control_time'), ''),
            ('Tempo max accensione', self.ctrl.time_text('ir_control.time_max_on'), ''),
        ]
        return [('CLIMA', 'CONTROLLO CLIMATIZZATORE', items)]


class H2OView(GroupView):
    TITLE = 'H2O'
    SUBTITLE = "Livello del serbatoio, pH e conducibilita' elettrica dell'acqua"

    def groups(self):
        ah = self.ctrl.ah
        cfg = self.ctrl.configs
        w = cfg.get('water', {})
        t = cfg.get('tank', {})

        r = ah.tank.last_result or {}
        data = when(r.get('timestamp')) if r else ''
        soglia = t.get('water_low_threshold_l')
        vol = r.get('volume_L')
        vol_txt = fmt(vol, '.2f', 'L')
        if r and soglia is not None and vol is not None:
            vol_txt = Text(vol_txt, style='bold red' if vol < soglia else 'green')
        tank = [
            ('Volume', vol_txt, f"soglia minima {fmt(soglia, '', 'L')}"),
            ('Riempimento', fmt(r.get('fill_percent'), '', '%'), data),
            ('Livello acqua', fmt(r.get('water_level_cm'), '', 'cm'), ''),
            ('Intervallo lettura', self.ctrl.time_text('tank.read_interval'), ''),
        ]

        ph = ah.water.last_ph or {}
        ph_items = [
            ('pH', ranged(fmt(ph.get('ph'), '.2f'), ph.get('ph'), w.get('ph_min'), w.get('ph_max'))
             if ph else ND, when(ph.get('timestamp')) if ph else ''),
            ('Intervallo ottimale', f"{w.get('ph_min', ND)} - {w.get('ph_max', ND)}", ''),
            ('Intervallo lettura', self.ctrl.time_text('water.ph_read_interval'), ''),
        ]

        ec = ah.water.last_ec or {}
        ec_items = [
            ('EC', ranged(fmt(ec.get('ec_us_cm'), '.1f', 'µS/cm'), ec.get('ec_us_cm'),
                          w.get('ec_min'), w.get('ec_max')) if ec else ND,
             when(ec.get('timestamp')) if ec else ''),
            ('TDS', fmt(ec.get('tds_ppm'), '.1f', 'ppm'), ''),
            ("Salinita'", fmt(ec.get('salinity_psu'), '.2f', 'PSU'), ''),
            ('Intervallo ottimale', f"{w.get('ec_min', ND)} - {w.get('ec_max', ND)} µS/cm", ''),
            ('Intervallo lettura', self.ctrl.time_text('water.ec_read_interval'), ''),
        ]
        return [('TANK', 'SERBATOIO', tank), ('PH', 'pH', ph_items), ('EC', 'CONDUCIBILITA\' (EC)', ec_items)]


class SpettroView(GroupView):
    TITLE = 'Spettrometro'
    SUBTITLE = 'Indice MCARI2 e stato di salute della coltura'
    BINDINGS = GroupView.BINDINGS + [Binding('c', 'calibrate', 'Taratura')]

    def groups(self):
        sp = self.ctrl.ah.spectro
        hist = sp.history or []
        ultimo = hist[0] if hist else {}
        items = [
            ('MCARI2', fmt(ultimo.get('mcari2'), '.4f'), when(ultimo.get('timestamp')) if ultimo else ''),
            ('Stato', str(ultimo.get('stato', ND)), str(ultimo.get('testo', ''))),
            ('Taratura', 'presente' if sp.has_calibration() else Text('MANCANTE', style='bold red'),
             'c: tara sul pannello bianco'),
        ]
        storico = [(when(h.get('timestamp')), fmt(h.get('mcari2'), '.4f'), str(h.get('stato', '')))
                   for h in hist]
        return [('SPECTRO', 'LETTURA SPETTROMETRO', items),
                ('SPECTRO', 'STORICO (piu\' recente in alto)', storico or [('Nessuna misura', ND, '')])]

    def refresh_data(self):
        # Due gruppi con la stessa chiave: si rinominano le righe del secondo
        # per non avere chiavi duplicate nella tabella.
        rows = []
        for n, (key, titolo, items) in enumerate(self.groups()):
            rows.append((f"{key}|h{n}", [header(titolo),
                                         state_text(self.ctrl.is_running(key)) if n == 0 else '',
                                         Text('spazio: on/off · r: leggi ora', style='dim') if n == 0 else '']))
            for i, (voce, valore, info) in enumerate(items):
                rows.append((f"{key}|{n}.{i}", [f"  {voce}", valore, info]))
        fill_table(self.main_table(), rows)

    def action_calibrate(self):
        def risposta(ok):
            if ok:
                self.app.run_bg(self.ctrl.calibrate_spectro, 'Taratura in corso…')

        self.app.push_screen(ConfirmScreen(
            "Puntare il sensore sul pannello bianco di riferimento.\n\n"
            "La misura viene eseguita con il LED bianco acceso e sostituisce "
            "la taratura precedente. Procedere?", 'Taratura spettrometro'), risposta)


class CrescitaView(SpettroView):
    TITLE = 'Crescita'
    SUBTITLE = 'Altezza della pianta e andamento nel tempo'
    BINDINGS = GroupView.BINDINGS + [Binding('c', 'calibrate', 'Calibrazione')]

    def groups(self):
        pg = self.ctrl.ah.plant_growth
        cfg = self.ctrl.configs.get('plant_growth', {})
        hist = pg.history or []
        ultimo = hist[-1] if hist else {}
        items = [
            ('Altezza pianta', fmt(ultimo.get('h_plant_cm'), '', 'cm'),
             when(ultimo.get('timestamp')) if ultimo else ''),
            ('Altezza di riferimento', fmt(cfg.get('reference_height_cm'), '', 'cm'),
             'c: calibra a camera vuota'),
            ('Intervallo misura', self.ctrl.time_text('plant_growth.read_interval_days'), ''),
        ]
        storico = [(when(h.get('timestamp')), fmt(h.get('h_plant_cm'), '', 'cm'), '')
                   for h in reversed(hist[-15:])]
        return [('GROWTH', 'MISURA CRESCITA', items),
                ('GROWTH', 'STORICO (ultime 15, piu\' recente in alto)',
                 storico or [('Nessuna misura', ND, '')])]

    def action_calibrate(self):
        if self.ctrl.ah.plant_growth.is_running():
            self.app.notify("Ferma prima la lettura periodica della crescita (spazio).",
                            severity='warning')
            return

        def risposta(ok):
            if ok:
                self.app.run_bg(self.ctrl.calibrate_growth, 'Calibrazione in corso…')

        self.app.push_screen(ConfirmScreen(
            "Eseguire la calibrazione del sensore di altezza?\n\n"
            "Va fatta a camera radicale vuota: la distanza misurata diventa lo zero "
            "della crescita e viene scritta in config.yaml.", 'Calibrazione crescita'), risposta)


class CameraView(GroupView):
    TITLE = 'Camera'
    SUBTITLE = "Acquisizione periodica delle foto e anteprima dal vivo (l'anteprima richiede un display)"
    NO_READ = ('PREVIEW',)

    BINDINGS = [Binding('f', 'take_photo', 'Scatta foto')]

    def groups(self):
        cam = self.ctrl.ah.camera
        r = cam.last_photo or {}
        exp_us = cam.exposure_time_us()
        acq = [
            ('Ultima foto', r.get('path', ND), when(r.get('timestamp')) if r else ''),
            ('Separazione scatti', self.ctrl.time_text('camera.separation_hours'), ''),
            ('Fascia senza foto', cam.pause_text(),
             'in pausa ora' if cam.in_pause() else 'Configurazione › camera'),
            ('Esposizione', fmt(exp_us / 1_000_000, 'g', 's') if exp_us else 'automatica',
             'Configurazione › camera'),
        ]
        if exp_us:      # con l'esposizione automatica il guadagno e' ignorato
            acq.append(('Guadagno analogico', fmt(cam.analogue_gain(), 'g'),
                        'Configurazione › camera'))
        acq.append(('Cartella', str(cam.saving_dir()), 'f: scatta una foto ora'))
        prev = [('Finestra', 'aperta' if cam.is_previewing() else 'chiusa',
                 'non condivisibile con l\'acquisizione')]
        return [('CAMERA', 'ACQUISIZIONE FOTO', acq), ('PREVIEW', 'ANTEPRIMA DAL VIVO', prev)]

    def action_take_photo(self):
        self.app.run_bg(lambda: self.ctrl.read_now('CAMERA'), 'Scatto in corso…')
