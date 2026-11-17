"""Manual and deployment test entrypoints must not inherit production state."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import upstream

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from test_runtime import run_tests, test_environment


class NativeRuntimeTests(unittest.TestCase):
    def test_only_os_environment_survives(self):
        inherited = {'PATH': '/bin', 'HOME': '/host', 'HERMES_HOME': '/live',
                     'HERMES_PROFILE': 'owner', 'JOHN_DB_PATH': '/live/bot.db',
                     'JOHN_OWNER_IDS': 'synthetic', 'OPENAI_API_KEY': 'synthetic',
                     'WHATSAPP_BRIDGE_URL': 'http://live', 'UNKNOWN_SECRET': 'synthetic',
                     'TMPDIR': '/live/cache'}
        env = test_environment('/isolated', '/source', inherited)
        self.assertEqual(env, {'PATH': '/bin', 'HOME': '/host',
                              'HERMES_HOME': '/isolated', 'HERMES_SOURCE': '/source',
                              'TMPDIR': '/isolated', 'TMP': '/isolated', 'TEMP': '/isolated'})
        self.assertEqual(inherited['HERMES_HOME'], '/live')

    def test_fresh_process_cannot_overwrite_live_scripts_or_inherit_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            live = root / 'live'
            scripts = live / 'scripts'
            scripts.mkdir(parents=True)
            sentinel = scripts / 'john-briefing-digest.py'
            sentinel.write_text('production script')
            tests = root / 'repo/native/tests'
            tests.mkdir(parents=True)
            (tests / 'test_probe.py').write_text('''
import os, unittest
from hermes_constants import get_hermes_home
class Probe(unittest.TestCase):
    def test_isolation(self):
        home = get_hermes_home()
        self.assertEqual(str(home), os.environ['HERMES_HOME'])
        self.assertNotIn('JOHN_DB_PATH', os.environ)
        self.assertNotIn('OPENAI_API_KEY', os.environ)
        self.assertNotIn('HERMES_PROFILE', os.environ)
        scripts = home / 'scripts'
        scripts.mkdir(parents=True, exist_ok=True)
        (scripts / 'john-briefing-digest.py').write_text('test script')
''')
            with patch.dict(os.environ, {'HERMES_HOME': str(live),
                                         'HERMES_PROFILE': 'owner',
                                         'JOHN_DB_PATH': str(live / 'bot.db'),
                                         'OPENAI_API_KEY': 'synthetic'}):
                result = run_tests(root / 'repo', upstream.SOURCE, 'test_probe.py',
                                   capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(sentinel.read_text(), 'production script')
            self.assertFalse((live / 'bot.db').exists())
