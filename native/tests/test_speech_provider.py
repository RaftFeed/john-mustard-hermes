from pathlib import Path
import sys
import tempfile
import unittest

import upstream  # noqa: F401
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.speech import FishVoice


class SpeechProviderTests(unittest.TestCase):
    def test_preserves_configured_voice_through_native_provider_abc(self):
        seen = []
        def fetch(key, payload, model):
            seen.append((key, payload, model))
            return b'fixture-audio'
        config = {'FISH_API_KEY': 'fixture-secret', 'FISH_AUDIO_VOICE_ID': 'a' * 32,
                  'FISH_AUDIO_MODEL': 'fixture-model'}
        provider = FishVoice(read_config=config.get, fetch=fetch)
        with tempfile.TemporaryDirectory() as directory:
            output = provider.synthesize('Native speech', str(Path(directory) / 'voice.ogg'), format='ogg')
            self.assertEqual(Path(output).suffix, '.mp3')
            self.assertEqual(Path(output).read_bytes(), b'fixture-audio')
        self.assertEqual(seen[0][1]['reference_id'], 'a' * 32)
        self.assertEqual(seen[0][2], 'fixture-model')
        self.assertTrue(provider.voice_compatible)

    def test_missing_key_and_empty_audio_fail_honestly(self):
        missing = FishVoice(read_config=lambda *args: None)
        self.assertFalse(missing.is_available())
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                missing.synthesize('test', str(Path(directory) / 'voice.mp3'))
            empty = FishVoice(read_config=lambda key, default='': 'fixture' if key == 'FISH_API_KEY' else default,
                              fetch=lambda *args: b'')
            with self.assertRaises(ValueError):
                empty.synthesize('test', str(Path(directory) / 'voice.mp3'))
