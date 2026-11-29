"""WhatsApp groups share one session across participants, with deploy rollback."""

from pathlib import Path
import sys
import tempfile
import unittest

import upstream
import hermes_yaml as yaml
from gateway.config import Platform
from gateway.session import SessionSource, build_session_key, is_shared_multi_user_session

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from group_sessions import apply


class GroupSessionTests(unittest.TestCase):
    def test_both_profiles_set_shared_group_sessions_with_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            for label in ('default', 'owner'):
                home = Path(directory) / label
                home.mkdir()
                path = home / 'config.yaml'
                original = 'gateway: {multiplex_profiles: true}\nmodel: {default: keep}\n'
                path.write_bytes(original.encode())
                backups = []
                apply(home, upstream.SOURCE, backups)
                self.assertEqual(backups, [(path, original.encode())])
                config = yaml.safe_load(path.read_text())
                self.assertEqual(config, {'gateway': {'multiplex_profiles': True, 'group_sessions_per_user': False},
                                          'model': {'default': 'keep'}})

    def test_shared_group_session_key_unifies_speakers_and_enables_attribution(self):
        rafid = SessionSource(platform=Platform.WHATSAPP, chat_id='hs2r@g.us',
                              chat_type='group', user_id='90001@lid', user_name='Rafid')
        mami = SessionSource(platform=Platform.WHATSAPP, chat_id='hs2r@g.us',
                             chat_type='group', user_id='90002@lid', user_name='Mami')
        self.assertEqual(
            build_session_key(rafid, group_sessions_per_user=False),
            build_session_key(mami, group_sessions_per_user=False),
        )
        self.assertTrue(is_shared_multi_user_session(mami, group_sessions_per_user=False))
