"""Transkripsi lokal dengan pembersihan audio sebelum Whisper.

Voice note WhatsApp sering masuk dengan level rendah dan noise latar, sehingga
Whisper salah menebak nama diri ("Asep" -> "Pakasa"). Provider ini membersihkan
audio lewat ffmpeg (highpass, denoise, normalisasi) lalu men-transkrip dengan
faster-whisper memakai model, bahasa, dan initial_prompt dari ``stt.local``.
"""

import glob
import logging
import os
import shutil
import subprocess
import tempfile
import threading

from agent.transcription_provider import TranscriptionProvider

logger = logging.getLogger(__name__)

PROVIDER_NAME = 'john-whisper'
DEFAULT_MODEL = 'medium'
DEFAULT_LANGUAGE = 'id'
MAX_SECONDS = 600
_MODEL_CACHE = {}
_MODEL_LOCK = threading.Lock()


def _ffmpeg_path():
    configured = os.environ.get('JOHN_FFMPEG', '').strip()
    if configured and os.path.isfile(configured):
        return configured
    found = shutil.which('ffmpeg')
    if found:
        return found
    for candidate in sorted(glob.glob(os.path.expanduser('~/.hermes/tools/ffmpeg-*/bin/ffmpeg'))):
        if os.path.isfile(candidate):
            return candidate
    return None


def _local_settings():
    """Model, bahasa dan prompt dari config Hermes; default aman bila gagal."""
    try:
        from hermes_cli.config import load_config
        stt_cfg = load_config().get('stt') or {}
        local = stt_cfg.get('local') or {}
    except Exception:  # config rusak tidak boleh mematikan transkripsi
        stt_cfg, local = {}, {}
    model = str(local.get('model') or DEFAULT_MODEL)
    language = str(local.get('language') or DEFAULT_LANGUAGE)
    prompt = local.get('initial_prompt') or stt_cfg.get('prompt')
    prompt = prompt.strip() if isinstance(prompt, str) and prompt.strip() else None
    return model, language, prompt


def _clean_audio(source, work_dir, ffmpeg):
    """Highpass + denoise + loudnorm ke 16 kHz mono WAV. None bila ffmpeg gagal."""
    target = os.path.join(work_dir, 'clean.wav')
    command = [
        ffmpeg, '-nostdin', '-y', '-i', source,
        '-af', 'highpass=f=120,afftdn=nf=-25,dynaudnorm=p=0.9',
        '-ar', '16000', '-ac', '1', '-t', str(MAX_SECONDS), target,
    ]
    try:
        subprocess.run(command, capture_output=True, timeout=120, check=True)
    except Exception as exc:
        logger.warning('Pembersihan audio gagal (%s); memakai audio asli.', exc)
        return None
    return target if os.path.isfile(target) and os.path.getsize(target) > 0 else None


def _load_model(model_name):
    from faster_whisper import WhisperModel
    with _MODEL_LOCK:
        cached = _MODEL_CACHE.get(model_name)
        if cached is None:
            cached = WhisperModel(model_name, device='cpu', compute_type='int8')
            _MODEL_CACHE[model_name] = cached
        return cached


class JohnWhisper(TranscriptionProvider):
    """faster-whisper lokal dengan pra-pembersihan audio."""

    @property
    def name(self):
        return PROVIDER_NAME

    def is_available(self):
        try:
            import faster_whisper  # noqa: F401
        except Exception:
            return False
        return True

    def transcribe(self, file_path, *, model=None, language=None, **extra):
        work_dir = None
        try:
            configured_model, configured_language, configured_prompt = _local_settings()
            selected_model = str(model or configured_model or DEFAULT_MODEL)
            selected_language = str(language or configured_language or DEFAULT_LANGUAGE)
            prompt = extra.get('prompt') or configured_prompt

            source = file_path
            ffmpeg = _ffmpeg_path()
            if ffmpeg:
                work_dir = tempfile.mkdtemp(prefix='john-stt-')
                cleaned = _clean_audio(file_path, work_dir, ffmpeg)
                if cleaned:
                    source = cleaned

            whisper = _load_model(selected_model)
            kwargs = {
                'beam_size': 5,
                'condition_on_previous_text': False,
                'vad_filter': True,
                'task': 'transcribe',
                'language': selected_language,
            }
            if prompt:
                kwargs['initial_prompt'] = prompt
            segments, _info = whisper.transcribe(source, **kwargs)
            transcript = ' '.join(segment.text.strip() for segment in segments).strip()
            if not transcript:
                return {'success': False, 'transcript': '', 'provider': self.name,
                        'error': 'Transkripsi kosong; audio tidak terdengar jelas.'}
            return {'success': True, 'transcript': transcript, 'provider': self.name}
        except Exception as exc:
            logger.warning('Transkripsi %s gagal: %s', PROVIDER_NAME, exc)
            return {'success': False, 'transcript': '', 'provider': self.name,
                    'error': f'Transkripsi lokal gagal: {exc}'}
        finally:
            if work_dir:
                shutil.rmtree(work_dir, ignore_errors=True)
