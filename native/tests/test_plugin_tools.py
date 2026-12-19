from contextlib import closing
import json
from pathlib import Path
import sqlite3
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

import upstream  # noqa: F401
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.tools import execute
import test_store_compatibility as legacy


class PluginToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        legacy.LegacyStoreTests.setUpClass()
        cls.addClassCleanup(legacy.LegacyStoreTests.doClassCleanups)

    def setUp(self):
        self.home = tempfile.TemporaryDirectory(prefix='john-tool-')
        self.addCleanup(self.home.cleanup)
        self.path = Path(self.home.name) / 'bot.db'
        with closing(sqlite3.connect(legacy.LegacyStoreTests.fixture)) as source, closing(sqlite3.connect(self.path)) as target:
            source.backup(target)
        self.config = {'JOHN_DB_PATH': str(self.path), 'JOHN_OWNER_IDS': '15551230001,90001@lid',
                       'JOHN_KNOWLEDGE_ROOT': str(Path(self.home.name) / 'knowledge')}
        self.session = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_ID': '90001@lid',
                        'HERMES_SESSION_USER_ID': '90001@lid', 'HERMES_SESSION_CHAT_TYPE': 'dm'}

    def run_tool(self, name, args):
        return json.loads(execute(name, args, read_session=self.session.get, read_config=self.config.get))

    @patch('john.quick_lists.now_ms', new=lambda: 1799999999999)
    def test_native_task_tool_commits_and_rereads(self):
        result = self.run_tool('john_tasks', {'action': 'add', 'task': 'Native task', 'deadline': 1800000000000})
        self.assertTrue(result['ok'])
        self.assertIsInstance(result['result']['id'], int)
        ident = result['result']['id']
        done = self.run_tool('john_tasks', {'action': 'update', 'id': ident, 'changes': {'done': True}})
        self.assertEqual(done['result']['done'], 1)
        self.assertIn(ident, [row['id'] for row in self.run_tool('john_tasks', {'action': 'list'})['result']])

    def test_model_cannot_override_scope_or_database(self):
        for forged in [{'action': 'list', 'owner': True}, {'action': 'list', 'chat_id': 'other'},
                       {'action': 'list', 'database': '/private/other.db'}]:
            self.assertFalse(self.run_tool('john_tasks', forged)['ok'])

    def test_group_cannot_call_private_contact_tool(self):
        self.session.update(HERMES_SESSION_CHAT_TYPE='group', HERMES_SESSION_CHAT_ID='12345@g.us')
        self.assertFalse(self.run_tool('john_contacts', {'action': 'list'})['ok'])
        self.assertEqual(self.run_tool('john_tasks', {'action': 'list'})['result'], [])

    def test_missing_session_does_not_open_database(self):
        self.session.clear()
        self.config['JOHN_DB_PATH'] = '/missing/private.db'
        result = self.run_tool('john_tasks', {'action': 'list'})
        self.assertFalse(result['ok'])
        self.assertEqual(result['error_type'], 'PermissionError')

    def test_no_success_on_failed_mutation(self):
        result = self.run_tool('john_tasks', {'action': 'update', 'id': 999999, 'changes': {'done': True}})
        self.assertFalse(result['ok'])
        self.assertNotIn('result', result)

    def test_note_and_contact_tools(self):
        note = self.run_tool('john_notes', {'action': 'save', 'key': 'native', 'content': 'Persisted'})
        self.assertEqual(note['result']['content'], 'Persisted')
        contact = self.run_tool('john_contacts', {'action': 'save', 'name': 'New fixture', 'phone': '+15551230003'})
        self.assertEqual(contact['result']['phone'], '15551230003')

    def test_agenda_reads_existing_reminders(self):
        rows = self.run_tool('john_agenda', {'action': 'list'})['result']
        self.assertEqual(rows[0]['message'], 'Existing reminder')

    def test_plugin_loads_and_dispatches_through_real_hermes_registry(self):
        from gateway.run import _profile_runtime_scope
        from gateway.session_context import set_session_vars, clear_session_vars
        from hermes_cli.plugins import get_plugin_manager
        from tools.registry import registry

        home = Path(self.home.name)
        shutil.copytree(Path(__file__).parents[1] / 'plugins/john', home / 'plugins/john')
        (home / 'config.yaml').write_text('plugins:\n  enabled: [john]\n', encoding='utf-8')
        with _profile_runtime_scope(home, prepared_secret_scope=self.config):
            manager = get_plugin_manager()
            try:
                manager.discover_and_load()
                self.assertIn('john_tasks', manager._plugin_tool_names)
                tokens = set_session_vars(platform='whatsapp', chat_id='90001@lid', user_id='90001@lid', chat_type='dm')
                try:
                    result = registry.dispatch('john_tasks', {'action': 'list'}, scope=manager.scope_key)
                finally:
                    clear_session_vars(tokens)
                self.assertTrue(json.loads(result)['ok'])
                self.assertEqual(json.loads(result)['result'][0]['task'], 'Existing task')
            finally:
                manager.unload()
