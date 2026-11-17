"""Self-repair diagnostics preserve owner admission and never execute deliveries."""

import json
from pathlib import Path
from unittest.mock import patch

from test_briefing import BriefingTestBase
from john.briefing import _install_digest_script
from john.runtime import briefing_binding
from john.tools import execute


class RuntimeDiagnosticsTests(BriefingTestBase):
    def test_detects_fixture_overwrite_and_reads_current_scope_without_secret_values(self):
        self.store.set_setting('john_briefing_chat', self.caller.chat_id)
        stale = self.root / 'scratch.db'
        _install_digest_script(self.root, str(stale), ('test-owner@lid',))
        config = {'JOHN_OWNER_IDS': '15551230001,90001@lid', 'JOHN_DB_PATH': str(self.path),
                  'OPENAI_API_KEY': 'synthetic-do-not-return'}
        session = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_TYPE': 'dm',
                   'HERMES_SESSION_CHAT_ID': self.caller.chat_id,
                   'HERMES_SESSION_USER_ID': self.caller.chat_id}
        with patch('hermes_cli.config.load_config_readonly', return_value={
                'agent': {'max_turns': 96, 'auto_recovery_cycles': 0,
                          'disabled_toolsets': ['delegation']}}):
            raw = execute('john_runtime', {'action': 'inspect'},
                          read_session=session.get, read_config=config.get)
        result = json.loads(raw)
        self.assertTrue(result['ok'])
        binding = result['result']['briefing_script']
        self.assertFalse(binding['database_matches'])
        self.assertFalse(binding['target_captured'])
        self.assertTrue(binding['target_currently_authorized'])
        self.assertTrue(result['result']['execution']['delegation_disabled'])
        self.assertNotIn('synthetic-do-not-return', raw)
        self.assertNotIn(config['JOHN_OWNER_IDS'], raw)
        self.assertFalse(stale.exists())

    def test_good_binding_does_not_run_script_or_create_claims(self):
        self.store.set_setting('john_briefing_chat', self.caller.chat_id)
        _install_digest_script(self.root, str(self.path), self.caller.aliases)
        with patch('john.briefing._digest_main', side_effect=AssertionError('Must not execute')):
            result = briefing_binding(self.root, str(self.path), self.caller.aliases)
        self.assertTrue(result['database_matches'])
        self.assertTrue(result['target_captured'])
        self.assertEqual(self.store.db.execute(
            "SELECT count(*) FROM bot_settings WHERE key LIKE 'john_briefing_claim:%'").fetchone()[0], 0)

    def test_non_owner_group_cron_and_forged_path_are_rejected_before_inspection(self):
        config = {'JOHN_OWNER_IDS': '15551230001,90001@lid'}
        for session, args in [
            ({'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_TYPE': 'dm',
              'HERMES_SESSION_CHAT_ID': '15559999999@s.whatsapp.net',
              'HERMES_SESSION_USER_ID': '15559999999@s.whatsapp.net'}, {'action': 'inspect'}),
            ({'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_TYPE': 'group',
              'HERMES_SESSION_CHAT_ID': '123@g.us',
              'HERMES_SESSION_USER_ID': '90001@lid'}, {'action': 'inspect'}),
            ({}, {'action': 'inspect'}),
            ({}, {'action': 'inspect', 'path': '/private'}),
        ]:
            with self.subTest(session=session), patch('john.runtime.inspect_runtime') as inspect:
                result = json.loads(execute('john_runtime', args,
                                           read_session=session.get, read_config=config.get))
                self.assertFalse(result['ok'])
                inspect.assert_not_called()
