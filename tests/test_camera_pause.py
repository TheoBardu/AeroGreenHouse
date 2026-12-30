#!/usr/bin/env python3
"""
test_camera_pause.py - Fascia oraria senza foto dell'acquisizione periodica.

Senza hardware e senza attese reali (scatto, orologio e attesa sono simulati):

    python3 tests/test_camera_pause.py
"""

import importlib
import os
import sys
import types
import unittest
from datetime import datetime
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Come in test_weekly_logs.py: il pacchetto senza eseguirne l'__init__, che
# importerebbe le librerie del Raspberry.
with mock.patch.dict(sys.modules):
    _pkg = types.ModuleType('managers_classes')
    _pkg.__path__ = [os.path.join(ROOT, 'managers_classes')]
    sys.modules['managers_classes'] = _pkg
    CM = importlib.import_module('managers_classes.camera_manager')


def manager(**camera):
    camera.setdefault('saving_dir', '/cartella/inesistente')
    return CM.CameraManager({'camera': camera}, mock.Mock())


def alle(ora):
    h, m = ora.split(':')
    return datetime(2026, 1, 1, int(h), int(m))


class Orari(unittest.TestCase):

    def test_validi(self):
        self.assertEqual(CM.format_hhmm(' 6:05 '), '06:05')
        self.assertEqual(CM.format_hhmm(1320), '22:00')   # YAML senza virgolette

    def test_non_validi(self):
        for v in ('24:00', '12:60', '12', '', 'abc', None, True, -1, 1440, 6.0):
            with self.subTest(v=v), self.assertRaises(ValueError):
                CM.parse_hhmm(v)

    def test_uguali(self):
        with self.assertRaises(ValueError):
            CM.check_pause('6:00', '06:00')


class Fascia(unittest.TestCase):

    def verifica(self, cam, dentro, fuori):
        for ora in dentro:
            self.assertTrue(cam.in_pause(alle(ora)), ora)
        for ora in fuori:
            self.assertFalse(cam.in_pause(alle(ora)), ora)

    def test_oltre_mezzanotte(self):
        cam = manager(pause_enabled=True, pause_start='22:00', pause_end='06:00')
        self.verifica(cam, ['22:00', '23:59', '00:00', '05:59'],
                      ['06:00', '12:00', '21:59'])

    def test_diurna(self):
        cam = manager(pause_enabled=True, pause_start='12:00', pause_end='14:00')
        self.verifica(cam, ['12:00', '13:59'], ['11:59', '14:00', '00:00'])

    def test_disattivata(self):
        cam = manager(pause_start='22:00', pause_end='06:00')
        self.verifica(cam, [], ['23:00', '12:00'])

    def test_config_senza_chiavi(self):
        configs = {}
        cam = CM.CameraManager(configs, mock.Mock())
        self.assertEqual(configs['camera'], CM.PAUSE_DEFAULTS)
        self.assertEqual(cam.pause_text(), 'disattivata')


class Loop(unittest.TestCase):

    def esegui(self, cam, ore, durante=None):
        """Una scadenza per ogni ora di `ore`; ritorna quelle con uno scatto."""
        stato = {'i': 0}
        scatti = []

        def attesa(_secondi):
            stato['i'] += 1
            if durante:
                durante(stato['i'])
            if stato['i'] == len(ore):
                cam._stop_event.set()

        with mock.patch.object(CM, 'datetime') as dt, \
                mock.patch.object(cam, 'take_picture',
                                  side_effect=lambda: scatti.append(ore[stato['i']])), \
                mock.patch.object(cam._stop_event, 'wait', side_effect=attesa):
            dt.now.side_effect = lambda: alle(ore[stato['i']])
            cam._acquisition_loop(None)
        return scatti

    def test_salta(self):
        cam = manager(pause_enabled=True)
        self.assertEqual(self.esegui(cam, ['23:00', '05:00', '06:00', '21:00', '22:00']),
                         ['06:00', '21:00'])

    def test_modifica_durante_acquisizione(self):
        cam = manager(pause_enabled=True)

        def cambia(i):
            if i == 2:      # come la GUI: sostituisce l'intera sezione
                cam.configs['camera'] = {'pause_enabled': True, 'pause_start': '21:00',
                                         'pause_end': '07:00'}

        self.assertEqual(self.esegui(cam, ['06:30', '21:30', '06:30', '21:30', '07:00'], cambia),
                         ['06:30', '21:30', '07:00'])

    def test_orari_non_validi_si_scatta(self):
        cam = manager(pause_enabled=True, pause_start='boh')
        self.assertEqual(self.esegui(cam, ['23:00']), ['23:00'])
        cam.logger.warning.assert_called_once()


if __name__ == '__main__':
    unittest.main()
