"""Coherencia entre ficheros del proyecto que tienen que coincidir para publicar."""
import json
import re
import unittest

from helpers import ROOT
import config
import downloader
import updater
from version import __version__

QML = (ROOT / 'src/qml/Main.qml').read_text(encoding='utf-8')


def qml_list(name):
    return json.loads(re.search(rf'property var {name}: (\[.*?\])', QML).group(1))


class ProjectTests(unittest.TestCase):
    def test_version_has_three_numbers(self):
        self.assertRegex(__version__, r'^\d+\.\d+\.\d+$')

    def test_installer_name_is_recognised_by_updater(self):
        script = (ROOT / 'installer.iss').read_text(encoding='utf-8')
        base = re.search(r'OutputBaseFilename=(.+)', script).group(1).strip()
        self.assertRegex(base.replace('{#MyAppVersion}', __version__) + '.exe', updater.INSTALLER_RE)

    def test_repository_links_match(self):
        self.assertIn(f'"{updater.REPO_URL}"', QML)
        self.assertIn(updater.REPO_URL + '/releases', (ROOT / 'readme.MD').read_text(encoding='utf-8'))

    def test_quality_lists_match(self):
        self.assertEqual(qml_list('videoQualities'), config.VIDEO_QUALITY_OPTIONS)
        self.assertEqual(qml_list('audioQualities'), downloader.AUDIO_QUALITIES)

    def test_dependencies_are_pinned(self):
        for line in (ROOT / 'requirements.txt').read_text(encoding='utf-8').splitlines():
            if line.strip() and not line.startswith('#'):
                self.assertRegex(line, r'^[\w.-]+==[\w.]+$')

    def test_package_includes_external_tools(self):
        spec = (ROOT / 'YouTubeDownloader.spec').read_text(encoding='utf-8')
        for tool in ('ffmpeg.exe', 'ffprobe.exe', 'deno/deno.exe', 'src/qml'):
            self.assertIn(tool, spec)


if __name__ == '__main__':
    unittest.main()
