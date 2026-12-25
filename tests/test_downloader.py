"""Motor de descarga sin conexión: opciones, elección de pistas, errores y limpieza."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import helpers  # noqa: F401  (añade src a sys.path)
import downloader
import yt_dlp

REAL_YDL = yt_dlp.YoutubeDL
HTTP = {'protocol': 'https', 'url': 'http://127.0.0.1/x'}


def video(fid, ext, codec, height):
    return dict(HTTP, format_id=fid, ext=ext, vcodec=codec, acodec='none', height=height, width=height * 16 // 9)


def audio(fid, ext, codec, abr):
    return dict(HTTP, format_id=fid, ext=ext, vcodec='none', acodec=codec, abr=abr)


# Las pistas que ofrece YouTube en un vídeo normal.
YOUTUBE = [
    audio('140', 'm4a', 'mp4a.40.2', 129.4), audio('251', 'webm', 'opus', 129.5),
    video('136', 'mp4', 'avc1.4D401F', 720), video('247', 'webm', 'vp9', 720), video('398', 'mp4', 'av01.0.08M.08', 720),
    video('137', 'mp4', 'avc1.640028', 1080), video('248', 'webm', 'vp9', 1080), video('399', 'mp4', 'av01.0.09M.08', 1080),
]


class EngineCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = temp.name

    def run_fake(self, fmt, quality, info=None, before=None, name=None, **kwargs):
        """Ejecuta download_video con un YoutubeDL falso y devuelve (opciones, resultado, mock)."""
        name = name or 'A.' + fmt.lower()
        with patch.object(downloader.yt_dlp, 'YoutubeDL') as ydl:
            instance = ydl.return_value.__enter__.return_value

            def extract(url, download):
                if before:
                    before(ydl.call_args.args[0])
                path = Path(self.folder, name)
                path.write_bytes(b'x' * 1024 * 1024)
                return {'title': 'A', 'thumbnail': 'http://t/a.jpg',
                        'requested_downloads': [{'filepath': str(path)}], **(info or {})}
            instance.extract_info.side_effect = extract
            instance.prepare_filename.return_value = os.path.join(self.folder, 'A.webm')
            result = downloader.download_video('u', quality, fmt, self.folder, **kwargs)
        return ydl.call_args.args[0], result, instance


class FormatSelectionTests(EngineCase):
    """Pasa el selector real de la app por yt-dlp con la lista de pistas de YouTube."""

    def pick(self, fmt, quality, formats=YOUTUBE):
        options, _, _ = self.run_fake(fmt, quality)
        info = {'id': 'x', 'title': 'x', 'extractor': 'youtube', 'extractor_key': 'Youtube',
                'webpage_url': 'http://127.0.0.1/', 'formats': [dict(f) for f in formats]}
        with REAL_YDL({'quiet': True, 'no_warnings': True, 'format': options['format'],
                       'merge_output_format': options.get('merge_output_format')}) as ydl:
            chosen = ydl.process_ie_result(info, download=False)
        return chosen['format_id'].split('+'), chosen['ext']

    def test_original_audio_best_and_m4a(self):
        self.assertEqual(self.pick(downloader.ORIGINAL_AUDIO, 'Mejor disponible'), (['251'], 'webm'))
        self.assertEqual(self.pick(downloader.ORIGINAL_AUDIO, 'M4A (AAC)'), (['140'], 'm4a'))

    def test_original_audio_m4a_falls_back_when_there_is_no_aac(self):
        formats = [f for f in YOUTUBE if f['format_id'] != '140']
        self.assertEqual(self.pick(downloader.ORIGINAL_AUDIO, 'M4A (AAC)', formats)[0], ['251'])

    def test_original_video_uses_best_tracks(self):
        self.assertEqual(self.pick(downloader.ORIGINAL_VIDEO, '1080p')[0], ['399', '251'])

    def test_requested_height_is_never_exceeded(self):
        for fmt in downloader.VIDEO_FORMATS:
            with self.subTest(fmt=fmt):
                (video_id, _), _ = self.pick(fmt, '720p')
                self.assertIn(video_id, ('136', '247', '398'))

    def test_containers_get_compatible_tracks(self):
        self.assertEqual(self.pick('mp4', '1080p'), (['399', '140'], 'mp4'))
        self.assertEqual(self.pick('webm', '1080p'), (['248', '251'], 'webm'))
        self.assertEqual(self.pick('mov', '1080p')[0], ['137', '140'])

    def test_falls_back_to_single_file_with_both_tracks(self):
        muxed = [dict(HTTP, format_id='18', ext='mp4', vcodec='avc1', acodec='mp4a', height=360)]
        for fmt in downloader.VIDEO_FORMATS + downloader.AUDIO_FORMATS:
            with self.subTest(fmt=fmt):
                quality = '360p' if fmt in downloader.VIDEO_FORMATS else '192kbps'
                self.assertEqual(self.pick(fmt, quality, muxed)[0], ['18'])


class OptionsTests(EngineCase):
    def test_audio_codec_and_bitrate(self):
        expected = {'mp3': ('mp3', '192'), 'aac': ('aac', '192'), 'ogg': ('vorbis', '192'),
                    'm4a': ('m4a', '192'), 'flac': ('flac', '0'), 'wav': ('wav', '0')}
        self.assertEqual(set(expected), set(downloader.AUDIO_FORMATS) - {downloader.ORIGINAL_AUDIO})
        for fmt, wanted in expected.items():
            with self.subTest(fmt=fmt):
                first = self.run_fake(fmt, '192kbps')[0]['postprocessors'][0]
                self.assertEqual((first['preferredcodec'], first['preferredquality']), wanted)

    def test_only_avi_and_mov_are_converted(self):
        for fmt in downloader.VIDEO_FORMATS:
            with self.subTest(fmt=fmt):
                options, _, ydl = self.run_fake(fmt, '720p')
                self.assertNotIn('postprocessors', options)
                self.assertEqual(ydl.add_post_processor.called, fmt in ('avi', 'mov'))

    def test_playlists_disabled_and_js_runtime_set(self):
        for fmt, quality in (('mp4', '720p'), ('mp3', '192kbps')):
            options, _, _ = self.run_fake(fmt, quality)
            self.assertTrue(options['noplaylist'])
            self.assertIn('deno', options['js_runtimes'])

    def test_uppercase_format_is_accepted(self):
        self.assertEqual(self.run_fake('MP3', '192kbps')[1]['format'], 'mp3')

    def test_result_describes_the_file(self):
        _, result, _ = self.run_fake('mp4', '720p')
        self.assertEqual(result['size_mb'], 1.0)
        self.assertEqual(result['file_path'], os.path.join(self.folder, 'A.mp4'))
        self.assertEqual((result['title'], result['quality'], result['thumbnail_url'], result['output_path']),
                         ('A', '720p', 'http://t/a.jpg', self.folder))

    def test_original_results_show_real_type_and_bitrate(self):
        _, result, _ = self.run_fake(downloader.ORIGINAL_VIDEO, '720p', name='A.mkv')
        self.assertEqual((result['format'], result['quality']), ('mkv original', '720p'))
        _, result, _ = self.run_fake(downloader.ORIGINAL_AUDIO, 'Mejor disponible', name='A.f251.opus')
        self.assertEqual((result['format'], result['quality']), ('opus original', 'Mejor disponible'))


class ProgressAndErrorTests(EngineCase):
    def test_progress_uses_exact_or_estimated_size(self):
        seen = []

        def before(options):
            hook = options['progress_hooks'][0]
            hook({'status': 'downloading', 'total_bytes': 200, 'downloaded_bytes': 50, 'speed': 10})
            hook({'status': 'downloading', 'total_bytes_estimate': 100, 'downloaded_bytes': 80, 'speed': None})
            hook({'status': 'downloading', 'downloaded_bytes': 80})
            hook({'status': 'finished'})
        self.run_fake('mp4', '720p', before=before, progress_callback=lambda p, s: seen.append((p, s)))
        self.assertEqual(seen, [(25, 10), (80, 0), (100, 0)])

    def test_cancel_stops_and_removes_partial_files(self):
        def before(options):
            Path(self.folder, 'A.f399.mp4.part').touch()
            options['progress_hooks'][0]({'status': 'downloading', 'filename': os.path.join(self.folder, 'A.f399.mp4')})
        with self.assertRaisesRegex(Exception, 'cancelada'):
            self.run_fake('mp4', '720p', before=before, cancel_check=lambda: True)
        self.assertEqual(os.listdir(self.folder), [])

    def test_login_errors_are_explained(self):
        def before(options):
            raise ValueError("Sign in to confirm you're not a bot")
        with self.assertRaisesRegex(Exception, 'logueado en YouTube'):
            self.run_fake('mp4', '720p', before=before)

    def test_cleanup_keeps_previous_and_unrelated_files(self):
        for name in ('A.mp4', 'A.f251.webm.part', 'AB.mp4', 'Otro.part'):
            Path(self.folder, name).touch()
        downloader.remove_partial_files(self.folder, {'A.mp4'}, os.path.join(self.folder, 'A.f251.webm'))
        self.assertEqual(sorted(os.listdir(self.folder)), ['A.mp4', 'AB.mp4', 'Otro.part'])
        downloader.remove_partial_files(self.folder, set(), None)
        self.assertEqual(len(os.listdir(self.folder)), 3)


class VideoInfoTests(unittest.TestCase):
    def info(self, **data):
        with patch.object(downloader.yt_dlp, 'YoutubeDL') as ydl:
            ydl.return_value.__enter__.return_value.extract_info.return_value = data
            return downloader.get_video_info('u')

    def test_qualities_are_unique_sorted_and_only_video(self):
        info = self.info(title='A', formats=[
            {'height': 144, 'vcodec': 'vp9'}, {'height': 1080, 'vcodec': 'vp9'}, {'height': 720, 'vcodec': 'avc1'},
            {'height': 1080, 'vcodec': 'avc1'}, {'height': 45, 'vcodec': 'none'}, {'height': None, 'vcodec': 'none'}])
        self.assertEqual(info['formats'], ['1080p', '720p', '144p'])

    def test_missing_data_has_defaults(self):
        info = self.info()
        self.assertEqual((info['title'], info['uploader'], info['formats']), ('Sin título', 'Desconocido', []))
        self.assertEqual(self.info(channel='Canal')['uploader'], 'Canal')

    def test_playlist_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'playlist'):
            self.info(_type='playlist')


class BundledToolsTests(unittest.TestCase):
    def test_packaged_app_uses_its_own_ffmpeg_and_deno(self):
        with tempfile.TemporaryDirectory() as root, patch.object(sys, 'frozen', True, create=True), \
                patch.object(sys, '_MEIPASS', root, create=True):
            self.assertIsNone(downloader.get_ffmpeg_path())
            self.assertEqual(downloader.get_js_runtimes()['deno'], {})
            for tool in ('ffmpeg/ffmpeg.exe', 'deno/deno.exe'):
                Path(root, tool).parent.mkdir()
                Path(root, tool).touch()
            self.assertEqual(downloader.get_ffmpeg_path(), os.path.join(root, 'ffmpeg'))
            self.assertEqual(downloader.get_js_runtimes()['deno'], {'path': os.path.join(root, 'deno', 'deno.exe')})


if __name__ == '__main__':
    unittest.main()
