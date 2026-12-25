"""Utilidades comunes. Importar este módulo deja `src` disponible para las pruebas."""
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'src') not in sys.path:
    sys.path.insert(0, str(ROOT / 'src'))

HAS_FFMPEG = bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))


def ffmpeg(*args):
    return subprocess.run(['ffmpeg', '-v', 'error', '-y', *map(str, args)],
                          check=True, capture_output=True).stdout


def codecs(path):
    """Códecs del archivo, primero el vídeo: ['h264', 'aac']."""
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,codec_name',
                          '-of', 'csv=p=0', str(path)], check=True, capture_output=True, text=True).stdout
    rows = [line.strip().split(',') for line in out.splitlines() if line.strip()]
    return [name for name, kind, *_ in sorted(rows, key=lambda row: row[1] != 'video')]


def audio_digest(path):
    """Huella de los paquetes de audio: solo coincide si no se ha recodificado."""
    return hashlib.sha256(ffmpeg('-i', path, '-map', '0:a', '-c', 'copy', '-f', 'data', '-')).hexdigest()
