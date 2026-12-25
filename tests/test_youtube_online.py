"""Descargas reales de YouTube, para detectar cambios que rompan la app. Necesitan Internet:

    $env:YTD_ONLINE = '1'; .\\venv\\Scripts\\python.exe -m unittest discover -s tests -p "test_youtube*"
"""
import os
import tempfile
import unittest
from pathlib import Path

from helpers import HAS_FFMPEG, audio_digest, codecs
import downloader
import yt_dlp

URL = 'https://www.youtube.com/watch?v=jNQXAC9IVRw'  # «Me at the zoo», 19 segundos


@unittest.skipUnless(os.environ.get('YTD_ONLINE') == '1' and HAS_FFMPEG, 'Requiere YTD_ONLINE=1 y FFmpeg')
class YouTubeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = temp.name

    def download(self, fmt, quality):
        return Path(downloader.download_video(URL, quality, fmt, self.folder)['file_path'])

    def test_search(self):
        info = downloader.get_video_info(URL)
        self.assertEqual(info['title'], 'Me at the zoo')
        self.assertIn('240p', info['formats'])
        self.assertTrue(info['thumbnail'])

    def test_javascript_runtime_is_available(self):
        with yt_dlp.YoutubeDL({'js_runtimes': downloader.get_js_runtimes()}) as ydl:
            found = [runtime.info for runtime in ydl._js_runtimes.values() if runtime.info]
        self.assertTrue(any(info.supported for info in found), 'Falta Deno (vendor/deno/deno.exe) o Node')

    def test_mp4(self):
        path = self.download('mp4', '240p')
        self.assertEqual((path.suffix, codecs(path)[1]), ('.mp4', 'aac'))

    def test_mp3(self):
        self.assertEqual(codecs(self.download('mp3', '192kbps')), ['mp3'])

    def test_original_video(self):
        self.assertEqual(len(codecs(self.download(downloader.ORIGINAL_VIDEO, '240p'))), 2)

    def test_original_m4a_is_identical_to_youtube(self):
        path = self.download(downloader.ORIGINAL_AUDIO, 'M4A (AAC)')
        self.assertEqual((path.suffix, codecs(path)), ('.m4a', ['aac']))
        raw = os.path.join(self.folder, 'raw.m4a')
        with yt_dlp.YoutubeDL({'quiet': True, 'fixup': 'never', 'format': 'bestaudio[acodec^=mp4a]', 'outtmpl': raw,
                               'js_runtimes': downloader.get_js_runtimes()}) as ydl:
            ydl.download([URL])
        self.assertEqual(audio_digest(path), audio_digest(raw))


if __name__ == '__main__':
    unittest.main()
