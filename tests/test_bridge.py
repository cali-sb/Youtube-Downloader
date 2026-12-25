"""Puente Python-QML: validaciones, historial, actualizaciones y comportamiento de la ventana."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from helpers import ROOT
from PySide6.QtCore import QObject, QUrl
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import config
import downloader
import qt_gui

APP = QApplication.instance() or QApplication([])
QQuickStyle.setStyle('Basic')
URL = 'https://youtube.com/watch?v=A'


class BridgeCase(unittest.TestCase):
    settings = {}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = temp.name
        for name, value in (('load_history', []), ('load_config', config.DEFAULTS | self.settings)):
            self.replace(name, return_value=value)
        self.save_entry = self.replace('save_entry')
        self.open_url = self.replace('QDesktopServices').openUrl
        self.bridge = qt_gui.Bridge()

    def replace(self, name, **kwargs):
        patcher = patch.object(qt_gui, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def wait(self, condition):
        for _ in range(200):
            APP.processEvents()
            if condition():
                return
            QTest.qWait(10)
        self.fail('La operación no terminó')

    def ready(self):
        self.bridge.info = {'title': 'A'}
        self.bridge.analyzed_url = URL

    def result(self):
        return dict(title='A', format='mp4', quality='720p', size_mb=1, elapsed_seconds=1, output_path=self.folder)


class BridgeTests(BridgeCase):
    def test_invalid_urls_are_not_searched(self):
        search = self.replace('get_video_info')
        for url in ('', 'youtube.com/watch?v=A', 'file:///C:/x', 'javascript:alert(1)'):
            self.bridge.analyze(url)
            self.assertTrue(self.bridge.state['error'], url)
        search.assert_not_called()

    def test_search_success_trims_url_and_publishes_info(self):
        search = self.replace('get_video_info', return_value={'title': 'A', 'formats': ['720p']})
        self.bridge.analyze(f'  {URL}\n')
        self.assertTrue(self.bridge.state['searching'])
        self.bridge.analyze('https://otra')
        self.wait(lambda: not self.bridge.state['searching'])
        search.assert_called_once_with(URL)
        self.assertEqual(self.bridge.videoInfo['title'], 'A')
        self.assertFalse(self.bridge.state['error'])

    def test_invalid_download_options_are_rejected(self):
        download = self.replace('download_video')
        self.ready()
        for fmt, quality, folder in (('exe', '720p', self.folder), ('mp4', '', self.folder), ('mp4', '720p', '  ')):
            with self.subTest(fmt=fmt, quality=quality, folder=folder):
                self.bridge.download(URL, fmt, quality, folder)
                self.assertTrue(self.bridge.state['error'])
        download.assert_not_called()

    def test_unusable_folder_is_reported(self):
        download = self.replace('download_video')
        self.ready()
        occupied = Path(self.folder, 'archivo')
        occupied.touch()
        self.bridge.download(URL, 'mp4', '720p', str(occupied))
        self.assertIn('carpeta', self.bridge.state['status'])
        download.assert_not_called()

    def test_download_creates_folder_and_passes_choices(self):
        download = self.replace('download_video', return_value=self.result())
        self.ready()
        folder = os.path.join(self.folder, 'nueva', 'sub')
        self.bridge.download(URL, downloader.ORIGINAL_AUDIO, 'M4A (AAC)', folder)
        self.wait(lambda: not self.bridge.state['downloading'])
        self.assertTrue(os.path.isdir(folder))
        self.assertEqual(download.call_args.args[:4], (URL, 'M4A (AAC)', downloader.ORIGINAL_AUDIO, folder))

    def test_second_click_cancels_running_download(self):
        def slow(*args):
            for _ in range(200):
                if args[5]():
                    raise Exception('Descarga cancelada por el usuario')
                QTest.qSleep(5)
        self.replace('download_video', side_effect=slow)
        self.ready()
        self.bridge.download(URL, 'mp4', '720p', self.folder)
        self.assertTrue(self.bridge.busy())
        self.bridge.download(URL, 'mp4', '720p', self.folder)
        self.wait(lambda: not self.bridge.state['downloading'])
        self.assertEqual(self.bridge.state['status'], 'Descarga cancelada.')
        self.assertFalse(self.bridge.busy())
        self.save_entry.assert_not_called()

    def test_download_error_shows_reason(self):
        self.replace('download_video', side_effect=ValueError('Sin espacio'))
        self.ready()
        self.bridge.download(URL, 'mp4', '720p', self.folder)
        self.wait(lambda: not self.bridge.state['downloading'])
        self.assertTrue(self.bridge.state['error'])
        self.assertIn('Sin espacio', self.bridge.state['status'])

    def test_history_failure_does_not_hide_finished_download(self):
        self.save_entry.side_effect = OSError('Disco lleno')
        self.bridge.patch(downloading=True)
        self.bridge._receive('download', self.result())
        self.assertFalse(self.bridge.state['downloading'])
        self.assertIn('Archivo descargado', self.bridge.state['status'])

    def test_open_folder_setting(self):
        for enabled in (False, True):
            self.bridge.settings['open_folder_after_download'] = enabled
            self.bridge._receive('download', self.result())
            self.assertEqual(self.open_url.called, enabled)

    def test_progress_text_and_limits(self):
        self.bridge._receive('progress', (50, 2 * 1048576))
        self.assertEqual((self.bridge.state['progress'], self.bridge.state['speed']), (.5, '2.0 MB/s'))
        self.bridge._receive('progress', (130, 0))
        self.assertEqual((self.bridge.state['progress'], self.bridge.state['speed']), (1., ''))
        self.assertIn('Procesando', self.bridge.state['status'])

    def test_open_path_selects_file_or_falls_back_to_folder(self):
        file = Path(self.folder, 'a.mp4')
        file.touch()
        with patch('subprocess.Popen') as popen, patch.object(qt_gui.sys, 'platform', 'win32'):
            self.bridge.openPath(str(file), self.folder)
        self.assertEqual(popen.call_args.args[0], ['explorer', '/select,', str(file)])
        self.bridge.openPath(str(file) + '.borrado', self.folder)
        self.open_url.assert_called_once()
        self.bridge.openPath('', os.path.join(self.folder, 'no-existe'))
        self.assertTrue(self.bridge.state['error'])

    def test_clear_history_success_and_failure(self):
        self.bridge.patch(history=[{'title': 'A'}])
        clear = self.replace('clear_history', side_effect=OSError('Bloqueado'))
        self.bridge.clearHistory()
        self.assertEqual(len(self.bridge.entries), 1)
        self.assertTrue(self.bridge.state['error'])
        clear.side_effect = None
        self.bridge.clearHistory()
        self.assertEqual(self.bridge.entries, [])

    def test_unknown_theme_is_not_saved(self):
        save = self.replace('save_config')
        self.bridge.saveSettings({'theme': 'rosa'})
        save.assert_not_called()


class UpdateFlowTests(BridgeCase):
    def setUp(self):
        super().setUp()
        self.updater = self.replace('updater')
        self.update = {'version': '9.0', 'notes': 'Novedades', 'url': 'https://r'}

    def test_available_update_is_announced(self):
        self.updater.check_for_update.return_value = self.update
        self.bridge.checkUpdates()
        self.wait(lambda: self.bridge.state['updateState'] == 'available')
        self.assertIn('9.0', self.bridge.state['updateMessage'])
        self.assertEqual(self.bridge.state['updateNotes'], 'Novedades')

    def test_from_source_opens_the_web_page(self):
        self.bridge.update = self.update
        self.updater.is_installed_build.return_value = False
        self.bridge.installUpdate()
        self.open_url.assert_called_once()
        self.updater.download_installer.assert_not_called()

    def test_failed_install_can_be_retried(self):
        self.bridge.update = self.update
        self.updater.download_installer.side_effect = IOError('La huella no coincide')
        self.bridge.installUpdate()
        self.wait(lambda: self.bridge.state['updateState'] == 'available')
        self.assertIn('huella', self.bridge.state['updateMessage'])
        self.updater.launch_installer.assert_not_called()

    def test_cancelled_update_is_not_launched(self):
        self.bridge.cancel_update.set()
        self.bridge._receive('install', 'Setup.exe')
        self.updater.launch_installer.assert_not_called()
        self.assertIn('cancelada', self.bridge.state['updateMessage'])

    def test_download_and_update_exclude_each_other(self):
        download = self.replace('download_video')
        self.ready()
        self.bridge.update = self.update
        self.bridge.patch(updateState='downloading')
        self.bridge.download(URL, 'mp4', '720p', self.folder)
        download.assert_not_called()
        self.bridge.patch(updateState='available', downloading=True)
        self.bridge.installUpdate()
        self.updater.download_installer.assert_not_called()


class WindowTests(BridgeCase):
    settings = {'default_format': downloader.ORIGINAL_AUDIO, 'default_quality_audio': '128kbps',
                'default_quality_video': '720p'}

    def setUp(self):
        super().setUp()
        self.engine = QQmlApplicationEngine()
        self.engine.rootContext().setContextProperty('backend', self.bridge)
        self.engine.load(QUrl.fromLocalFile(str(ROOT / 'src/qml/Main.qml')))
        self.window = self.engine.rootObjects()[0]
        self.addCleanup(self.close)
        self.formats = self.window.findChild(QObject, 'formatSelect')
        self.quality = self.window.findChild(QObject, 'qualitySelect')

    def close(self):
        self.bridge.patch(downloading=False, updateState='idle')
        self.window.close()
        self.engine.deleteLater()
        APP.processEvents()

    def choose(self, name):
        names = downloader.VIDEO_FORMATS + downloader.AUDIO_FORMATS
        self.formats.setProperty('currentIndex', names.index(name))
        QTest.qWait(20)
        return self.quality.property('currentText')

    def test_saved_preferences_are_preselected(self):
        self.assertEqual(self.formats.property('currentText'), downloader.ORIGINAL_AUDIO)
        self.bridge.patch(info={'title': 'A', 'formats': ['1080p', '720p']})
        self.assertEqual(self.choose('mp3'), '128kbps')
        self.assertEqual(self.choose('mp4'), '720p')
        self.assertEqual(self.choose(downloader.ORIGINAL_AUDIO), 'Mejor disponible')

    def test_preferred_video_quality_is_selected_after_search(self):
        self.choose('mp4')
        self.bridge.patch(info={'title': 'A', 'formats': ['1080p', '720p', '360p']})
        self.assertEqual(self.quality.property('currentText'), '720p')

    def test_highest_quality_when_preferred_is_missing(self):
        self.bridge.patch(info={'title': 'A', 'formats': ['480p', '360p']})
        self.assertEqual(self.choose('mp4'), '480p')

    def test_controls_are_locked_while_working(self):
        url = self.window.findChild(QObject, 'urlInput')
        self.assertTrue(url.property('enabled'))
        for key in ('searching', 'downloading'):
            self.bridge.patch(**{key: True})
            self.assertFalse(url.property('enabled'))
            self.assertFalse(self.formats.property('enabled'))
            self.bridge.patch(**{key: False})
        self.assertTrue(url.property('enabled'))

    def test_window_does_not_close_while_busy(self):
        self.bridge.patch(downloading=True)
        self.assertFalse(self.window.close())
        self.assertTrue(self.window.isVisible())
        self.bridge.patch(downloading=False)
        self.assertTrue(self.window.close())


if __name__ == '__main__':
    unittest.main()
