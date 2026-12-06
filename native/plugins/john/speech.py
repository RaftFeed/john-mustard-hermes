"""Fish voice through Hermes' native TTS provider interface."""

import json
from pathlib import Path
import urllib.error
import urllib.request

from agent.tts_provider import TTSProvider


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        raise ValueError('Redirect penyedia suara tidak diizinkan.')


def request_audio(key, payload, model):
    request = urllib.request.Request('https://api.fish.audio/v1/tts',
        data=json.dumps(payload).encode(), method='POST',
        headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'model': model})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=25) as response:
            if not response.headers.get_content_type().startswith('audio/'):
                raise ValueError('Penyedia suara tidak mengembalikan audio.')
            data = response.read(5 * 1024 * 1024 + 1)
            if len(data) > 5 * 1024 * 1024:
                raise ValueError('Audio melebihi batas ukuran.')
            return data
    except urllib.error.URLError:
        raise RuntimeError('Penyedia suara belum tersedia.') from None


class FishVoice(TTSProvider):
    name = 'john-fish'

    def __init__(self, *, read_config=None, fetch=request_audio):
        if read_config is None:
            from agent.secret_scope import get_secret
            read_config = get_secret
        self.read_config, self.fetch = read_config, fetch

    def is_available(self):
        return bool(self.read_config('FISH_API_KEY', ''))

    @property
    def voice_compatible(self):
        return True

    def synthesize(self, text, output_path, *, voice=None, model=None, speed=None, format='mp3', **extra):
        key = self.read_config('FISH_API_KEY', '')
        if not key or not isinstance(text, str) or not text.strip():
            raise ValueError('Kunci suara atau teks belum tersedia.')
        payload = {'text': text[:1500], 'format': 'mp3'}
        reference = voice or self.read_config('FISH_AUDIO_VOICE_ID', '')
        if reference:
            payload['reference_id'] = reference
        selected_model = model or self.read_config('FISH_AUDIO_MODEL', '') or 's2.1-pro-free'
        audio = self.fetch(key, payload, selected_model)
        if not isinstance(audio, bytes) or not audio or len(audio) > 5 * 1024 * 1024:
            raise ValueError('Audio hasil sintesis kosong atau tidak valid.')
        path = Path(output_path).with_suffix('.mp3')
        path.write_bytes(audio)
        return str(path)
