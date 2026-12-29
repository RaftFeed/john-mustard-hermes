import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import upstream
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john import stt


class JohnWhisperTests(unittest.TestCase):
    def test_explicitly_transcribes_indonesian_by_default(self):
        with (patch.object(stt, '_local_settings', return_value=('medium', None, None)),
              patch.object(stt, '_ffmpeg_path', return_value=None),
              patch.object(stt, '_load_model') as load_model):
            transcribe = load_model.return_value.transcribe
            transcribe.return_value = ([SimpleNamespace(text='Selamat pagi')], None)
            result = stt.JohnWhisper().transcribe('voice.ogg')

        self.assertTrue(result['success'])
        transcribe.assert_called_once()
        self.assertEqual(transcribe.call_args.kwargs['language'], 'id')
        self.assertEqual(transcribe.call_args.kwargs['task'], 'transcribe')
