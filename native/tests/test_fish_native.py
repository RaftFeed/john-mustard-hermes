"""Native voice adapter contract; all provider calls are synthetic."""

from pathlib import Path
import sys
import tempfile
import unittest

import upstream  # noqa: F401
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.speech import FishVoice


class FishNativeTests(unittest.TestCase):
    def test_voice_and_model_are_preserved_and_output_can_be_converted(self):
        calls = []
        config = {'FISH_API_KEY': 'fixture-key', 'FISH_AUDIO_VOICE_ID': 'b' * 32,
                  'FISH_AUDIO_MODEL': 'fixture-model'}
        voice = FishVoice(read_config=config.get,
                          fetch=lambda *args: calls.append(args) or b'fixture-mp3')
        with tempfile.TemporaryDirectory() as directory:
            output = voice.synthesize('Halo', str(Path(directory) / 'reply.ogg'), format='ogg')
            self.assertEqual(Path(output).suffix, '.mp3')
            self.assertEqual(Path(output).read_bytes(), b'fixture-mp3')
        self.assertEqual(calls[0][1]['reference_id'], 'b' * 32)
        self.assertEqual(calls[0][2], 'fixture-model')
        self.assertTrue(voice.voice_compatible)

    def test_failed_provider_does_not_create_success_artifact(self):
        voice = FishVoice(read_config=lambda key, default='': 'fixture' if key == 'FISH_API_KEY' else default,
                          fetch=lambda *args: b'')
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'reply.mp3'
            with self.assertRaises(ValueError):
                voice.synthesize('Halo', str(output))
            self.assertFalse(output.exists())

    def test_missing_key_is_unavailable_without_network(self):
        voice = FishVoice(read_config=lambda *args: None,
                          fetch=lambda *args: self.fail('network must not run'))
        self.assertFalse(voice.is_available())
        with self.assertRaises(ValueError):
            voice.synthesize('Halo', 'unused.mp3')
