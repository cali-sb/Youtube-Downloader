"""Descargas y conversiones reales con yt-dlp y FFmpeg contra un servidor local (sin Internet)."""
import os
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from helpers import HAS_FFMPEG, audio_digest, codecs, ffmpeg
import downloader


class QuietHandler(SimpleHTTPRequestHandler):
    extensions_map = {'.mp4': 'video/mp4', '.webm': 'video/webm'}

    def log_message(self, *args):
        pass


@unittest.skipUnless(HAS_FFMPEG, 'Hace falta FFmpeg en el PATH')
class ConversionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.source = Path(temp.name)
        inputs = ('-f', 'lavfi', '-i', 'testsrc=size=160x120:rate=10:duration=1',
                  '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1')
        ffmpeg(*inputs, '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', cls.source / 'clip.mp4')
        ffmpeg(*inputs, '-c:v', 'libvpx', '-c:a', 'libopus', cls.source / 'clip.webm')
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietHandler, directory=temp.name))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def download(self, source, fmt, quality):
        url = f'http://127.0.0.1:{self.server.server_port}/{source}'
        # Con progress_hooks, yt-dlp escribe igualmente la barra de progreso en la consola.
        return downloader.download_video(url, quality, fmt, str(self.folder))

    def check(self, source, fmt, quality, extension, expected):
        result = self.download(source, fmt, quality)
        path = Path(result['file_path'])
        self.assertEqual(path.suffix, extension)
        self.assertEqual(codecs(path), expected)
        self.assertEqual(os.listdir(self.folder), [path.name], 'quedan temporales')
        return path

    def test_mp3(self):
        self.check('clip.mp4', 'mp3', '192kbps', '.mp3', ['mp3'])

    def test_aac(self):
        self.check('clip.webm', 'aac', '192kbps', '.aac', ['aac'])

    def test_flac(self):
        self.check('clip.mp4', 'flac', '192kbps', '.flac', ['flac'])

    def test_ogg(self):
        self.check('clip.mp4', 'ogg', '192kbps', '.ogg', ['vorbis'])

    def test_wav(self):
        self.check('clip.mp4', 'wav', '192kbps', '.wav', ['pcm_s16le'])

    def test_m4a(self):
        self.check('clip.webm', 'm4a', '192kbps', '.m4a', ['aac'])

    def test_avi(self):
        self.check('clip.webm', 'avi', '144p', '.avi', ['mpeg4', 'mp3'])

    def test_mov(self):
        self.check('clip.webm', 'mov', '144p', '.mov', ['h264', 'aac'])

    def test_original_aac_is_not_reencoded(self):
        path = self.check('clip.mp4', downloader.ORIGINAL_AUDIO, 'M4A (AAC)', '.m4a', ['aac'])
        self.assertEqual(audio_digest(path), audio_digest(self.source / 'clip.mp4'))

    def test_original_opus_is_not_reencoded(self):
        path = self.check('clip.webm', downloader.ORIGINAL_AUDIO, 'Mejor disponible', '.opus', ['opus'])
        self.assertEqual(audio_digest(path), audio_digest(self.source / 'clip.webm'))

    def test_original_video_is_the_same_file(self):
        path = self.check('clip.webm', downloader.ORIGINAL_VIDEO, '144p', '.webm', ['vp8', 'opus'])
        self.assertEqual(path.read_bytes(), (self.source / 'clip.webm').read_bytes())

    def test_audio_download_keeps_video_with_same_title(self):
        # Hasta la 1.0.2, bajar el MP3 borraba el .webm descargado antes.
        self.download('clip.webm', 'webm', '144p')
        self.download('clip.webm', 'mp3', '192kbps')
        self.download('clip.webm', downloader.ORIGINAL_AUDIO, 'Mejor disponible')
        self.assertEqual(sorted(os.listdir(self.folder)), ['clip.mp3', 'clip.opus', 'clip.webm'])
        self.assertEqual(codecs(self.folder / 'clip.webm'), ['vp8', 'opus'])


if __name__ == '__main__':
    unittest.main()
