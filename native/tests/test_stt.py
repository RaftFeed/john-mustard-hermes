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

    def test_local_settings_win_and_diagnostics_exclude_content(self):
        local = {'initial_prompt': 'nama privat', 'language': 'id'}
        with (patch('hermes_cli.config.load_config', return_value={'stt': {'local': local, 'prompt': 'global'}}),
              patch.object(stt, '_ffmpeg_path', return_value=None),
              patch.object(stt, '_load_model') as load,
              self.assertLogs(stt.logger, 'INFO') as logs):
            decode = load.return_value.transcribe
            decode.return_value = ([SimpleNamespace(text='isi privat')], None)
            result = stt.JohnWhisper().transcribe('voice.ogg', prompt='global', language='en',
                                                  task='translate', initial_prompt='other')
            self.assertEqual(result['transcript'], 'isi privat')
            self.assertEqual(decode.call_args.kwargs['initial_prompt'], 'nama privat')
            self.assertEqual(decode.call_args.kwargs['language'], 'id')
            self.assertEqual(decode.call_args.kwargs['task'], 'transcribe')
        self.assertNotIn('privat', str(logs.output))
        for field in ('provider=john-whisper', 'model=medium', 'language=id', 'task=transcribe',
                      'prompt_source=local', 'duration_ms='):
            self.assertIn(field, str(logs.output))

    def test_video_fallback_and_global_prompt(self):
        import tempfile
        from john import attachments
        with (tempfile.TemporaryDirectory() as folder,
              patch('hermes_cli.config.load_config', return_value={'stt': {'prompt': 'global'}}),
              patch.object(attachments, '_find_binary', return_value='ffmpeg'),
              patch.object(attachments.subprocess, 'run', return_value=SimpleNamespace(returncode=0)),
              patch.object(stt, '_ffmpeg_path', return_value=None),
              patch.object(stt, '_load_model') as load):
            Path(folder, 'audio.wav').write_bytes(bytes(2048))
            decode = load.return_value.transcribe
            decode.return_value = ([SimpleNamespace(text='pagi')], None)
            self.assertEqual(attachments._extract_video_transcript('video.mp4', folder), 'pagi')
            self.assertEqual(decode.call_args.kwargs['initial_prompt'], 'global')
            self.assertEqual(decode.call_args.kwargs['language'], 'id')

    def test_configured_language_and_blank_local_prompt(self):
        config = {'stt': {'local': {'language': 'ms', 'initial_prompt': '  '}, 'prompt': 'global'}}
        with (patch('hermes_cli.config.load_config', return_value=config),
              patch.object(stt, '_ffmpeg_path', return_value=None),
              patch.object(stt, '_load_model') as load):
            decode = load.return_value.transcribe
            decode.return_value = ([SimpleNamespace(text='pagi')], None)
            stt.JohnWhisper().transcribe('voice.ogg', language='en')
            self.assertEqual(decode.call_args.kwargs['language'], 'ms')
            self.assertEqual(decode.call_args.kwargs['initial_prompt'], 'global')
