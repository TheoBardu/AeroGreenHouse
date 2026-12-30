#!/usr/bin/env python3
"""
test_tui.py - Prova la TUI AeroGreenHouse SENZA Raspberry e senza hardware.

Non va installato: si esegue direttamente dalla root del progetto (o da
qualunque cartella) con

    python3 tui/test_tui.py               # TUI interattiva in simulazione
    TUI_SMOKE=1 python3 tui/test_tui.py   # test automatico headless, poi esce

Riusa per intero l'ambiente simulato di tests/test_gui.py, senza
modificarlo: importarlo basta a installare gli stub hardware (GPIO, sensori,
camera), l'Arduino finto sulla porta seriale /dev/ttySIM0, i dati di esempio
in tests/_gui_test_data/ e la configurazione con percorsi e intervalli brevi.

'Scrivi config' (w) salva su tests/_gui_test_data/config_sim.yaml: il
config.yaml reale non viene mai toccato.
"""

import asyncio
import filecmp
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(HERE)
TESTS_DIR = os.path.join(PROJECT_ROOT, 'tests')
sys.path.insert(0, TESTS_DIR)
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

try:
    import textual  # noqa: F401
except ImportError:
    print("Manca la libreria Textual: python3 -m pip install -r tui/requirements.txt")
    sys.exit(1)

# Import con effetti collaterali voluti: stub hardware, dati simulati, patch
# di aeroHelper.load_config (vedi la docstring di tests/test_gui.py).
import test_gui  # noqa: E402

from tui.app import AeroTUI, run  # noqa: E402
from tui.controller import Controller  # noqa: E402


async def smoke(ctrl):
    """Pilota automatico: visita tutte le schede, prova job, config e uscita."""
    app = AeroTUI(ctrl, simulation=True, detachable=False)
    errori = []

    def check(cond, msg):
        if not cond:
            errori.append(msg)

    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.pause()

        # 1) Tutte le schede, con i tasti numerici e con ':'
        for tasto in '1234567890':
            await pilot.press(tasto)
            await pilot.pause()
            app._tick()
        for nome in ('camera', 'log'):
            await pilot.press('colon')
            await pilot.pause()
            for c in nome:
                await pilot.press(c)
            await pilot.press('enter')
            await pilot.pause()
            check(app.current_view().id == nome, f"':{nome}' non apre la scheda {nome}")
            app._tick()

        # 2) Job: attiva AEROPONICS con spazio
        await pilot.press('4')
        await pilot.pause()
        check(app.current_view().id == 'jobs', 'tasto 4 non apre Job')
        await pilot.press('space')
        await app.workers.wait_for_complete()
        await pilot.pause()
        check(ctrl.job_running('AEROPONICS'), 'AEROPONICS non si e\' attivato')

        # 3) Modifica dell'interval a job attivo (vale "al volo")
        await pilot.press('e')
        await pilot.pause()
        inp = app.screen.query_one('#f-interval')
        inp.value = '7'
        await pilot.press('ctrl+s')
        await pilot.pause()
        check(ctrl.find_job('AEROPONICS')['interval'] == 7, 'interval non aggiornato')
        check(ctrl.ah.jobs._read_job_params('AEROPONICS')['interval'] == 7,
              'il JobsManager non vede il nuovo interval')

        # 4) H2O: lettura immediata pH e avvio lettura periodica serbatoio
        await pilot.press('8')
        await pilot.pause()
        await pilot.press('r')            # prima riga = gruppo SERBATOIO
        await app.workers.wait_for_complete()
        await pilot.press('space')
        await app.workers.wait_for_complete()
        await pilot.pause()
        check(ctrl.ah.tank.is_running(), 'lettura serbatoio non avviata')

        # 5) Processo personalizzato: avvio e arresto
        pid = ctrl.store.processes[0]['id'] if ctrl.store.processes else None
        if pid:
            ctrl.custom.run(pid)
            await asyncio.sleep(0.5)
            check(ctrl.custom.is_active(pid), 'processo personalizzato non attivo')

        # 6) Configurazione: modifica di un valore in memoria
        ctrl.set_value('water.ph_min', '5.8')
        check(ctrl.configs['water']['ph_min'] == 5.8, 'set_value non applicato')
        check(ctrl.config_dirty, 'config non segnata come modificata')
        await pilot.press('2')
        await pilot.pause()
        app._tick()

        # 6a) Unita' di misura: 30 letto in minuti = 1800 s nel config
        tabella = app.current_view().main_table()
        tabella.move_cursor(row=tabella.get_row_index('water.ph_read_interval'))
        await pilot.press('e')
        await pilot.pause()
        numero = app.screen.query_one('#f-value')
        numero.value = '30'
        app.screen.query_one('#f-unit').value = 'min'
        await pilot.pause()
        check(numero.value == '30', "il cambio di unita' ha modificato il numero")
        await pilot.press('ctrl+s')
        await pilot.pause()
        check(ctrl.configs['water']['ph_read_interval'] == 1800, '30 min non salvati come 1800 s')
        check(ctrl.time_text('water.ph_read_interval') == '30 min', "unita' scelta non ricordata")

        # 6b) Camera: 'f' scatta da qualsiasi riga (storico + image.jpg); con
        #     l'anteprima aperta la camera e' occupata e non si scatta
        cam = ctrl.ah.camera
        await pilot.press('colon')
        await pilot.pause()
        for c in 'camera':
            await pilot.press(c)
        await pilot.press('enter')
        await pilot.pause()
        cam.last_photo = None
        await pilot.press('f')
        await app.workers.wait_for_complete()
        await pilot.pause()
        check(cam.last_photo is not None, 'f nella scheda Camera non ha scattato')
        if cam.last_photo:
            check(filecmp.cmp(cam.last_photo['path'],
                              os.path.join(cam.saving_dir(), 'image.jpg'), shallow=False),
                  "image.jpg non e' la copia dell'ultimo scatto")
        cam.last_photo = None
        cam.start_preview()
        await pilot.press('f')
        await app.workers.wait_for_complete()
        await pilot.pause()
        check(cam.last_photo is None, "f ha scattato con l'anteprima attiva")
        cam.stop_preview()

        # 6c) Fascia senza foto: un solo modulo per flag e orari, che vale
        #     subito per il CameraManager
        def righe_camera():
            return {r[1]: r[2] for g in app.current_view().groups() for r in
                    [('', *i[:2]) for i in g[2]]}

        check(righe_camera().get('Fascia senza foto') == 'disattivata',
              'fascia senza foto non disattivata in partenza')

        async def apri_fascia():
            await pilot.press('2')
            await pilot.pause()
            app._tick()
            tab = app.current_view().main_table()
            tab.move_cursor(row=tab.get_row_index('camera.pause_start'))
            await pilot.press('e')
            await pilot.pause()
            return [app.screen.query_one(f'#f-{k}') for k in ('enabled', 'start', 'end')]

        attiva, inizio, fine = await apri_fascia()
        check(inizio.disabled and fine.disabled, 'orari compilabili con la fascia su No')
        attiva.value = True
        await pilot.pause()
        check(not inizio.disabled and not fine.disabled, 'orari bloccati con la fascia su Si')
        inizio.value, fine.value = '21:00', '7:00'
        await pilot.press('ctrl+s')
        await pilot.pause()
        check(cam.pause_window() == ('21:00', '07:00'), 'fascia non applicata al CameraManager')

        attiva, inizio, fine = await apri_fascia()
        inizio.value = '25:00'
        await pilot.press('ctrl+s')
        await pilot.pause()
        check(cam.pause_window() == ('21:00', '07:00'), 'orario non valido accettato')

        await pilot.press('colon')
        await pilot.pause()
        for c in 'camera':
            await pilot.press(c)
        await pilot.press('enter')
        await pilot.pause()
        check(righe_camera().get('Fascia senza foto') == '21:00 → 07:00',
              'fascia senza foto non mostrata nella scheda Camera')
        ctrl.set_camera_pause(False, '', '')
        check(cam.pause_window() is None and ctrl.configs['camera']['pause_start'] == '21:00',
              'fascia non disattivata o orari persi')

        # 7) Exit (d): fuori da tmux non e' disponibile, la TUI resta aperta
        await pilot.press('d')
        await pilot.pause()
        check(app.is_running, "d senza tmux ha chiuso la TUI")
        check(ctrl.job_running('AEROPONICS'), "d senza tmux ha fermato AEROPONICS")

        # 8) Exit nella sessione tmux (detach simulato): la TUI chiede il
        #    detach e non esce, i processi restano attivi. Anche :exit e Ctrl+C.
        detach_chiamati = []
        app.detachable = True
        app._tmux_detach = lambda: detach_chiamati.append(1)
        await pilot.press('d')
        await pilot.pause()
        await pilot.press('colon')
        await pilot.pause()
        for c in 'exit':
            await pilot.press(c)
        await pilot.press('enter')
        await pilot.pause()
        await pilot.press('ctrl+c')
        await pilot.pause()
        check(len(detach_chiamati) == 3,
              f"detach richiesto {len(detach_chiamati)} volte invece di 3 (d, :exit, Ctrl+C)")
        check(app.is_running, "l'exit ha chiuso il processo della TUI")
        check(ctrl.job_running('AEROPONICS'), "l'exit ha fermato AEROPONICS")
        check(ctrl.ah.tank.is_running(), "l'exit ha fermato la lettura serbatoio")

        # 9) :quit apre la conferma di arresto; Esc la annulla
        await pilot.press('colon')
        await pilot.pause()
        for c in 'quit':
            await pilot.press(c)
        await pilot.press('enter')
        await pilot.pause()
        check(len(app.screen_stack) > 1, ':quit non chiede conferma con processi attivi')
        await pilot.press('escape')
        await pilot.pause()
        check(app.is_running and len(app.screen_stack) == 1, 'Esc sulla conferma di :quit')

        # 10) Quit (q): compare la conferma, si risponde si'
        await pilot.press('q')
        await pilot.pause()
        check(len(app.screen_stack) > 1, 'nessuna conferma di uscita con processi attivi')
        await pilot.press('s')
        await pilot.pause()

    ctrl.shutdown()
    check(ctrl.active_count() == 0, f"dopo lo shutdown restano {ctrl.active_count()} processi attivi")
    check(not ctrl.job_running('AEROPONICS'), 'AEROPONICS ancora attivo dopo lo shutdown')
    return errori


def main():
    ctrl = Controller(config_file=test_gui.SIM_CONFIG)

    if os.environ.get('TUI_SMOKE'):
        errori = asyncio.run(smoke(ctrl))
        if errori:
            print('[FALLITO] ' + '\n[FALLITO] '.join(errori))
            return 1
        print('[OK] TUI: schede, job, modifica al volo, letture, processi personalizzati '
              'e uscita funzionano (simulazione).')
        return 0

    run(ctrl, simulation=True)
    print(f"Dati e log simulati in: {test_gui.TEST_DATA_DIR}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
