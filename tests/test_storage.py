"""Configuración e historial, siempre en una carpeta temporal: no tocan los datos del usuario."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import helpers  # noqa: F401
import config
import history
from downloader import AUDIO_FORMATS, AUDIO_QUALITIES, VIDEO_FORMATS

RESULT = dict(title='Canción ñ', format='opus original', quality='129kbps', size_mb=3.2, elapsed_seconds=2,
              output_path='D:/x', file_path='D:/x/a.opus', thumbnail_url='http://t')


class StorageCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name, 'data.json')
        for module, name in ((config, 'CONFIG_FILE'), (history, 'HISTORY_FILE')):
            patcher = patch.object(module, name, str(self.file))
            patcher.start()
            self.addCleanup(patcher.stop)


class ConfigTests(StorageCase):
    def test_defaults_without_file_are_a_copy(self):
        loaded = config.load_config()
        self.assertEqual(loaded, config.DEFAULTS)
        loaded['theme'] = 'light'
        self.assertEqual(config.DEFAULTS['theme'], 'dark')

    def test_round_trip(self):
        values = config.DEFAULTS | {'theme': 'light', 'default_format': 'Audio original', 'default_output_path': 'D:/Música'}
        config.save_config(values)
        self.assertEqual(config.load_config(), values)

    def test_old_config_keeps_values_and_gains_new_keys(self):
        self.file.write_text('{"theme": "light"}', encoding='utf-8')
        self.assertEqual(config.load_config(), config.DEFAULTS | {'theme': 'light'})

    def test_damaged_file_falls_back_to_defaults(self):
        for text in ('', '{"theme":', '[]'):
            with self.subTest(text=text):
                self.file.write_text(text, encoding='utf-8')
                self.assertEqual(config.load_config(), config.DEFAULTS)

    def test_defaults_are_selectable(self):
        self.assertIn(config.DEFAULTS['default_format'], VIDEO_FORMATS + AUDIO_FORMATS)
        self.assertIn(config.DEFAULTS['default_quality_video'], config.VIDEO_QUALITY_OPTIONS)
        self.assertIn(config.DEFAULTS['default_quality_audio'], AUDIO_QUALITIES)


class HistoryTests(StorageCase):
    def test_entry_fields(self):
        entry = history.build_entry(RESULT)
        self.assertEqual(entry['format'], 'OPUS ORIGINAL')
        self.assertEqual(entry['file_path'], 'D:/x/a.opus')
        self.assertRegex(entry['date'], r'^\d\d/\d\d/\d{4} \d\d:\d\d$')

    def test_newest_first_and_limited(self):
        for number in range(history.MAX_HISTORY_ENTRIES + 3):
            history.save_entry({'title': f'ñ{number}'})
        entries = history.load_history()
        self.assertEqual(len(entries), history.MAX_HISTORY_ENTRIES)
        self.assertEqual(entries[0]['title'], f'ñ{history.MAX_HISTORY_ENTRIES + 2}')

    def test_missing_or_damaged_file_is_empty(self):
        self.assertEqual(history.load_history(), [])
        self.file.write_text('{roto', encoding='utf-8')
        self.assertEqual(history.load_history(), [])

    def test_clear(self):
        history.clear_history()
        history.save_entry(history.build_entry(RESULT))
        history.clear_history()
        self.assertFalse(os.path.exists(history.HISTORY_FILE))


if __name__ == '__main__':
    unittest.main()
