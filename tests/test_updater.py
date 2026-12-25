"""Actualizador con respuestas simuladas: no se conecta a GitHub ni ejecuta instaladores."""
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import helpers  # noqa: F401
import requests
import updater

DATA = b'instalador' * 100


def release(tag, name='YouTubeDownloader-Setup-v{}.exe', **extra):
    asset = {'name': name.format(tag), 'browser_download_url': 'https://x/' + tag, 'size': 5, 'digest': 'sha256:abc'}
    return {'tag_name': tag, 'assets': [asset], 'body': ' a\r\nb ', 'html_url': 'https://r/' + tag, **extra}


class CheckTests(unittest.TestCase):
    def check(self, *releases, current='1.0.2'):
        with patch.object(updater.requests, 'get') as get, patch.object(updater, '__version__', current):
            get.return_value.json.return_value = list(releases)
            return updater.check_for_update()

    def test_picks_highest_version_not_first(self):
        found = self.check(release('1.1.0'), release('1.10.0'), release('1.9.0'))
        self.assertEqual(found['tag'], '1.10.0')
        self.assertEqual((found['asset_url'], found['sha256'], found['notes']), ('https://x/1.10.0', 'abc', 'a\nb'))

    def test_same_or_older_version_is_not_offered(self):
        self.assertIsNone(self.check(release('1.0.2'), release('v0.6')))
        self.assertIsNone(self.check())

    def test_v_prefix_and_prereleases_are_accepted(self):
        self.assertEqual(self.check(release('v1.1.0', prerelease=True))['tag'], 'v1.1.0')

    def test_unusable_releases_are_skipped(self):
        self.assertIsNone(self.check(release('2.0', draft=True), release('nightly'), release('2.1', name='fuente.zip'),
                                     {'tag_name': '3.0', 'assets': []}))

    def test_missing_digest_is_tolerated(self):
        found = release('2.0')
        del found['assets'][0]['digest']
        self.assertIsNone(self.check(found)['sha256'])

    def test_http_errors_propagate(self):
        with patch.object(updater.requests, 'get') as get:
            get.return_value.raise_for_status.side_effect = requests.HTTPError('403')
            with self.assertRaises(requests.HTTPError):
                updater.check_for_update()


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = os.path.join(temp.name, 'update')
        patcher = patch.object(updater, 'DOWNLOAD_DIR', self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)

    def download(self, cancelled=lambda: False, progress=None, **changes):
        update = {'asset_name': 'Setup.exe', 'asset_url': 'https://x', 'size': len(DATA),
                  'sha256': hashlib.sha256(DATA).hexdigest()} | changes
        response = MagicMock(headers={})
        response.__enter__.return_value = response
        response.iter_content.return_value = [DATA[:400], DATA[400:]]
        with patch.object(updater.requests, 'get', return_value=response):
            return updater.download_installer(update, progress, cancelled)

    def test_verified_download(self):
        progress = []
        path = self.download(progress=progress.append)
        self.assertEqual(Path(path).read_bytes(), DATA)
        self.assertEqual(progress, [.4, 1.0])
        self.assertEqual(os.listdir(self.folder), ['Setup.exe'])

    def test_wrong_hash_or_size_is_rejected_and_deleted(self):
        for changes, message in (({'sha256': '0' * 64}, 'SHA-256'), ({'size': 5000}, 'incompleta')):
            with self.subTest(message=message):
                with self.assertRaisesRegex(IOError, message):
                    self.download(**changes)
                self.assertEqual(os.listdir(self.folder), [])

    def test_cancel_deletes_partial(self):
        with self.assertRaises(updater.UpdateCancelled):
            self.download(cancelled=lambda: True)
        self.assertEqual(os.listdir(self.folder), [])

    def test_asset_name_cannot_leave_the_folder(self):
        path = self.download(asset_name='../../Setup.exe')
        self.assertEqual(os.path.dirname(path), self.folder)

    def test_cleanup(self):
        updater.cleanup_downloads()
        self.download()
        updater.cleanup_downloads()
        self.assertEqual(os.listdir(self.folder), [])

    def launch(self, executable):
        env = {'LOCALAPPDATA': r'C:\Users\u\AppData\Local', '_PYI_ARCHIVE_FILE': 'x', '_MEIPASS2': 'x'}
        with patch.dict(os.environ, env, clear=True), patch.object(sys, 'executable', executable), \
                patch.object(updater.os, 'startfile', create=True) as start:
            updater.launch_installer('Setup.exe')
            return start.call_args.args, dict(os.environ)

    def test_launch_arguments_and_clean_environment(self):
        (path, _, args), env = self.launch(r'C:\Program Files\YouTube Downloader\YouTubeDownloader.exe')
        self.assertEqual(path, 'Setup.exe')
        self.assertIn('/update=1', args)
        self.assertNotIn('/CURRENTUSER', args)
        self.assertNotIn('_PYI_ARCHIVE_FILE', env)
        self.assertNotIn('_MEIPASS2', env)
        self.assertEqual(env['PYINSTALLER_RESET_ENVIRONMENT'], '1')

    def test_per_user_install_updates_without_admin(self):
        args = self.launch(r'c:\users\u\appdata\local\Programs\YouTubeDownloader.exe')[0][2]
        self.assertIn('/CURRENTUSER', args)


if __name__ == '__main__':
    unittest.main()
