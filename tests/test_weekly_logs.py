#!/usr/bin/env python3
"""
test_weekly_logs.py - Log settimanali e registro delle irrigazioni.

Senza hardware e senza attese reali (GPIO e tempo sono simulati):

    python3 tests/test_weekly_logs.py
"""

import importlib
import logging
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# managers_classes/__init__.py importa tutti i manager, e con loro le librerie
# del Raspberry: qui serve solo il pacchetto, senza eseguirne l'__init__.
# Il pacchetto finto vale solo per questi import, poi si ripristina.
with mock.patch.dict(sys.modules):
    _pkg = types.ModuleType('managers_classes')
    _pkg.__path__ = [os.path.join(ROOT, 'managers_classes')]
    sys.modules['managers_classes'] = _pkg
    WF = importlib.import_module('managers_classes.weekly_files')
    IL = importlib.import_module('managers_classes.irrigation_log')
    JM = importlib.import_module('managers_classes.jobs_manager')


def leggi(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


class WeeklyFiles(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.join(tmp.name, 'log')

    def nome(self, *data):
        return os.path.basename(WF.weekly_path('', 'FnP', datetime(*data)))

    def test_settimane(self):
        self.assertEqual(self.nome(2026, 12, 28), 'FnP_2026_12_28.log')
        self.assertEqual(self.nome(2027, 1, 3, 23, 59, 59), 'FnP_2026_12_28.log')
        self.assertEqual(self.nome(2027, 1, 4), 'FnP_2027_01_04.log')

    def test_estensione_mantenuta(self):
        self.assertEqual(WF.weekly_path('d', 'a.txt', datetime(2026, 12, 30)),
                         os.path.join('d', 'a_2026_12_28.txt'))

    def scrivi(self, handler, testo, *data):
        r = logging.LogRecord('t', logging.INFO, '', 0, testo, None, None)
        r.created = datetime(*data).timestamp()
        handler.handle(r)

    def test_rotazione_e_riavvio(self):
        h = WF.WeeklyFileHandler(self.dir, 'FnP')
        self.scrivi(h, 'domenica', 2027, 1, 3, 23, 59)
        self.scrivi(h, 'lunedi', 2027, 1, 4, 0, 0)
        h.close()
        h = WF.WeeklyFileHandler(self.dir, 'FnP')
        self.scrivi(h, 'dopo riavvio', 2027, 1, 5)
        h.close()
        self.assertEqual(leggi(os.path.join(self.dir, 'FnP_2026_12_28.log')), 'domenica\n')
        self.assertEqual(leggi(os.path.join(self.dir, 'FnP_2027_01_04.log')),
                         'lunedi\ndopo riavvio\n')


class PompaAeroponica(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.logger = mock.Mock()
        self.gpio = mock.Mock()
        configs = {'irrigation_log': {'saving_dir': self.dir}}
        self.jobs = JM.JobsManager(configs, self.logger, self.gpio,
                                   IL.IrrigationRecorder(configs, self.logger))
        self.ora = 100.0
        self.durante = None     # eseguito mentre la pompa e' accesa

        def sleep(s):
            if self.durante:
                self.durante()
            self.ora += s

        orologio = mock.Mock()
        orologio.now.return_value = datetime(2026, 12, 30, 8, 0, 0)
        for nome, finto in (('sleep', sleep), ('monotonic', lambda: self.ora),
                            ('datetime', orologio)):
            p = mock.patch.object(JM, nome, finto)
            p.start()
            self.addCleanup(p.stop)

    def test_registra_30_secondi(self):
        self.jobs.pump_aerophonics(19, 30)
        self.jobs.pump_aerophonics(19, 30)
        self.assertEqual(self.gpio.output.call_args_list,
                         [mock.call(19, False), mock.call(19, True)] * 2)
        riga = '2026/12/30 08:00:00\tAEROPONICS\t19\t30\t30.0\n'
        self.assertEqual(leggi(os.path.join(self.dir, 'IRRIGATION_2026_12_28.txt')),
                         IL.HEADER + riga * 2)
        log = [c.args[0] for c in self.logger.info.call_args_list]
        self.assertIn('AEROPONICS: irrigazione avviata 2026/12/30 08:00:00, '
                      'pompa accesa 30.0s (impostati 30s)', log)

    def test_zero_secondi_non_accende(self):
        self.jobs.pump_aerophonics(19, 0)
        self.gpio.output.assert_not_called()
        self.assertEqual(os.listdir(self.dir), [])

    def test_impulso_sovrapposto_saltato(self):
        def secondo():
            self.durante = None
            self.jobs.pump_aerophonics(19, 30)
        self.durante = secondo
        self.jobs.pump_aerophonics(19, 30)
        self.assertEqual(self.gpio.output.call_count, 2)
        self.logger.warning.assert_called_once()

    def test_errore_spegne_e_libera(self):
        def guasto():
            self.durante = None
            raise RuntimeError('guasto')
        self.durante = guasto
        with self.assertRaises(RuntimeError):
            self.jobs.pump_aerophonics(19, 30)
        self.assertEqual(self.gpio.output.call_args, mock.call(19, True))
        self.jobs.pump_aerophonics(19, 30)
        self.assertEqual(self.gpio.output.call_count, 4)

    def test_file_non_scrivibile_non_ferma(self):
        with mock.patch.object(IL.os, 'makedirs', side_effect=OSError('disco pieno')):
            self.jobs.pump_aerophonics(19, 30)
        self.logger.error.assert_called_once()


if __name__ == '__main__':
    unittest.main()
