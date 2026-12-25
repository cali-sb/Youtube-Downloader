import yt_dlp
from yt_dlp.postprocessor import FFmpegVideoConvertorPP
import os
import re
import time
import sys

# Pistas tal y como las sirve YouTube, sin recodificar. El contenedor depende del vídeo.
ORIGINAL_VIDEO = "Vídeo original"
ORIGINAL_AUDIO = "Audio original"
# Calidades de "Audio original": la mejor pista (casi siempre Opus) o la AAC, más compatible
ORIGINAL_AUDIO_QUALITIES = ["Mejor disponible", "M4A (AAC)"]

# Formatos de audio soportados
AUDIO_FORMATS = [ORIGINAL_AUDIO, "mp3", "aac", "flac", "ogg", "wav", "m4a"]

# Formatos de vídeo soportados
VIDEO_FORMATS = [ORIGINAL_VIDEO, "mp4", "mkv", "avi", "webm", "mov"]

# Calidades de audio disponibles
AUDIO_QUALITIES = ["320kbps", "192kbps", "128kbps"]


class ConvertVideoPP(FFmpegVideoConvertorPP):
    """Pasa a AVI o MOV el MKV descargado. YouTube sirve sobre todo AV1, VP9 y Opus, que
    no caben en esos contenedores. MOV copia H.264 + AAC sin pérdida si los hay; lo demás
    se recodifica. Sin estas opciones, FFmpeg usaría Xvid a 200 kbps en AVI."""
    _copy_streams = False

    def run(self, info):
        self._copy_streams = (info.get('vcodec') or '').startswith(('avc1', 'h264')) \
            and (info.get('acodec') or '').startswith(('mp4a', 'aac'))
        return super().run(info)

    def _options(self, target_ext):
        if target_ext == 'mov' and self._copy_streams:
            return self.stream_copy_opts()
        if target_ext == 'avi':
            codecs = ('-c:v', 'libxvid', '-q:v', '4', '-vtag', 'XVID', '-c:a', 'libmp3lame', '-q:a', '2')
        else:
            codecs = ('-c:v', 'libx264', '-crf', '18', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
                      '-c:a', 'aac', '-b:a', '192k')
        return (*self.stream_copy_opts(False), *codecs)


def remove_partial_files(folder, existing, filename):
    # Solo borra lo creado por esta descarga: mismo título y no presente al empezar.
    if not filename:
        return
    title = re.sub(r'(\.f[\w-]+)?\.\w+$', '', os.path.basename(filename))
    for name in set(os.listdir(folder)) - existing:
        if name.startswith(title + '.'):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass


def get_ffmpeg_path():
    if getattr(sys, 'frozen', False):
        base_path = os.path.join(sys._MEIPASS, 'ffmpeg')
    else:
        base_path = os.path.join(os.path.dirname(__file__), '..')

    ffmpeg = os.path.join(base_path, 'ffmpeg.exe')
    if os.path.exists(ffmpeg):
        return base_path
    return None


def get_js_runtimes():
    # yt-dlp necesita un motor JavaScript para obtener todos los formatos de YouTube.
    if getattr(sys, 'frozen', False):
        deno = os.path.join(sys._MEIPASS, 'deno', 'deno.exe')
    else:
        deno = os.path.join(os.path.dirname(__file__), '..', 'vendor', 'deno', 'deno.exe')
    return {'deno': {'path': deno} if os.path.exists(deno) else {}, 'node': {}}


def get_video_info(url: str) -> dict:
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'noplaylist': True,
        'js_runtimes': get_js_runtimes(),
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if info.get('_type') == 'playlist':
            raise ValueError("Las URLs de playlist no están soportadas. Pega la URL de un vídeo individual.")
        formats = []
        seen = set()
        for f in info.get('formats', []):
            height = f.get('height')
            if height and f.get('vcodec') != 'none':
                label = f"{height}p"
                if label not in seen:
                    seen.add(label)
                    formats.append(label)
        formats.sort(key=lambda x: int(x[:-1]), reverse=True)
        return {
            'title': info.get('title', 'Sin título'),
            'duration': info.get('duration', 0),
            'thumbnail': info.get('thumbnail', ''),
            'uploader': info.get('uploader') or info.get('channel', 'Desconocido'),
            'formats': formats,
        }


def download_video(url: str, quality: str, output_format: str, output_path: str,
                   progress_callback=None, cancel_check=None) -> dict:
    start_time = time.time()
    if output_format not in (ORIGINAL_VIDEO, ORIGINAL_AUDIO):
        output_format = output_format.lower()
    is_audio = output_format in AUDIO_FORMATS
    final_template = os.path.join(output_path, '%(title)s.%(ext)s')
    existing_files = set(os.listdir(output_path)) if os.path.isdir(output_path) else set()
    current_file = [None]

    ffmpeg_location = get_ffmpeg_path()

    if is_audio:
        codec_map = {
            # 'best' copia la pista (Opus -> .opus, AAC -> .m4a) en vez de recodificarla.
            ORIGINAL_AUDIO: ('best', None),
            'mp3':  ('mp3',    quality.replace('kbps', '')),
            'aac':  ('aac',    quality.replace('kbps', '')),
            'flac': ('flac',   '0'),
            'ogg':  ('vorbis', quality.replace('kbps', '')),
            'wav':  ('wav',    '0'),
            'm4a':  ('m4a',    quality.replace('kbps', '')),
        }
        codec, q = codec_map[output_format]
        ydl_opts = {
            'format': 'bestaudio/best',
            'noplaylist': True,
            # Nombre propio mientras se procesa: con el definitivo, yt-dlp tomaría un vídeo
            # ya descargado con el mismo título (.webm) como fuente y lo borraría al acabar.
            'outtmpl': os.path.join(output_path, '%(title)s.f%(format_id)s.%(ext)s'),
            'postprocessors': [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': codec,
                'preferredquality': q,
            }],
            'quiet': True,
            'no_warnings': True,
            'js_runtimes': get_js_runtimes(),
        }
        if output_format == ORIGINAL_AUDIO and quality == ORIGINAL_AUDIO_QUALITIES[1]:
            ydl_opts['format'] = 'bestaudio[acodec^=mp4a]/bestaudio/best'
        if output_format == 'aac':
            # yt-dlp guarda el AAC como .m4a; se pasa a .aac sin recodificar.
            ydl_opts['postprocessors'].append({'key': 'FFmpegVideoRemuxer', 'preferedformat': 'aac'})
        if ffmpeg_location:
            ydl_opts['ffmpeg_location'] = ffmpeg_location
    else:
        height = quality.replace('p', '')
        format_map = {
            # Sin contenedor fijo: yt-dlp elige el que admite ambas pistas y solo las une.
            ORIGINAL_VIDEO: (f'bestvideo[height<={height}]+bestaudio/best', None),
            'mp4':  (f'bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<={height}]+bestaudio/best', 'mp4'),
            'mkv':  (f'bestvideo[height<={height}]+bestaudio/best', 'mkv'),
            'avi':  (f'bestvideo[height<={height}]+bestaudio/best', 'mkv'),
            'webm': (f'bestvideo[height<={height}][ext=webm]+bestaudio[ext=webm]/bestvideo[height<={height}]+bestaudio/best', 'webm'),
            'mov':  (f'bestvideo[height<={height}][vcodec^=avc1]+bestaudio[acodec^=mp4a]/bestvideo[height<={height}]+bestaudio/best', 'mkv'),
        }
        fmt_selector, merge_fmt = format_map.get(output_format, (f'bestvideo[height<={height}]+bestaudio/best', output_format))
        ydl_opts = {
            'format': fmt_selector,
            'noplaylist': True,
            'outtmpl': final_template,
            'merge_output_format': merge_fmt,
            'quiet': True,
            'no_warnings': True,
            'js_runtimes': get_js_runtimes(),
        }
        if ffmpeg_location:
            ydl_opts['ffmpeg_location'] = ffmpeg_location

    thumbnail_url = [None]

    def progress_hook(d):
        current_file[0] = d.get('filename') or current_file[0]
        if cancel_check and cancel_check():
            raise Exception("Descarga cancelada por el usuario")
        if d['status'] == 'downloading' and progress_callback:
            total = d.get('total_bytes') or d.get('total_bytes_estimate', 0)
            downloaded = d.get('downloaded_bytes', 0)
            speed = d.get('speed', 0) or 0
            if total > 0:
                percentage = (downloaded / total) * 100
                progress_callback(percentage, speed)
        elif d['status'] == 'finished':
            if progress_callback:
                progress_callback(100, 0)

    ydl_opts['progress_hooks'] = [progress_hook]

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            if output_format in ('avi', 'mov'):
                ydl.add_post_processor(ConvertVideoPP(ydl, output_format), when='post_process')
            info = ydl.extract_info(url, download=True)
            title = info.get('title', 'Sin título')
            thumbnail_url[0] = info.get('thumbnail', '')
            file_path = info['requested_downloads'][0]['filepath']
            if is_audio:
                extension = os.path.splitext(file_path)[1]
                final_path = os.path.splitext(ydl.prepare_filename(info, outtmpl=final_template))[0] + extension
                os.replace(file_path, final_path)
                file_path = final_path

        elapsed_time = round(time.time() - start_time, 1)
        file_size = round(os.path.getsize(file_path) / (1024 * 1024), 2)
        shown_format, shown_quality = output_format, quality
        if output_format in (ORIGINAL_VIDEO, ORIGINAL_AUDIO):
            # En el historial interesa el tipo de archivo que ha salido.
            shown_format = os.path.splitext(file_path)[1][1:] + ' original'
            if is_audio and info.get('abr'):
                shown_quality = f"{info['abr']:.0f}kbps"

        return {
            'title': title,
            'format': shown_format,
            'quality': shown_quality,
            'size_mb': file_size,
            'elapsed_seconds': elapsed_time,
            'output_path': output_path,
            'file_path': file_path,
            'thumbnail_url': thumbnail_url[0],
        }

    except Exception as e:
        remove_partial_files(output_path, existing_files, current_file[0])
        error_msg = str(e)
        if "cancelada" not in error_msg and ("Sign in" in error_msg or "bot" in error_msg):
            raise Exception("Este vídeo requiere estar logueado en YouTube.") from e
        raise
