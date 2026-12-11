"""Isolated WhatsApp mutation mirror regressions for Living Agent Batch 5.

Heartbeat, reflection and weekly review cases live in test_living_agent_batch5_*
alongside this suite so each component can also be run independently.
"""

import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.tools import execute
from test_heartbeat import _init_business_db


class BusinessMirrorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / 'bot.db'
        _init_business_db(self.db)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute('ALTER TABLE contacts ADD COLUMN updated_at INTEGER')
            conn.execute('CREATE UNIQUE INDEX contacts_fixture_name ON contacts(name)')
            conn.execute('CREATE TABLE vault_files (id INTEGER PRIMARY KEY, filename TEXT, '
                         'category TEXT, mimetype TEXT, filesize INTEGER, filepath TEXT, '
                         'summary TEXT, owner_id TEXT, created_at INTEGER, deleted_at INTEGER)')
        self.knowledge = self.root / 'knowledge'
        self.knowledge.mkdir()
        self.config = {'JOHN_DB_PATH': str(self.db), 'JOHN_OWNER_IDS': '15551230001',
                       'JOHN_KNOWLEDGE_ROOT': str(self.knowledge),
                       'JOHN_WHATSAPP_SESSION': str(self.root / 'session'),
                       'JOHN_VAULT_ROOT': str(self.root / 'vault'),
                       'JOHN_MEDIA_CACHE_ROOTS': str(self.root / 'media')}
        self.session = {'HERMES_SESSION_PLATFORM': 'whatsapp',
                        'HERMES_SESSION_CHAT_ID': '15551230001@s.whatsapp.net',
                        'HERMES_SESSION_USER_ID': '15551230001@s.whatsapp.net',
                        'HERMES_SESSION_CHAT_TYPE': 'dm'}

    def run_tool(self, name, args):
        return json.loads(execute(name, args, read_session=self.session.get,
                                  read_config=self.config.get))

    def test_note_save_and_contact_save_reach_memory_search_immediately(self):
        from john.memory_index import search_memory
        result = self.run_tool('john_notes', {'action': 'save', 'key': 'jadwal',
                                              'content': 'Spektrometer kalibrasi Jumat'})
        self.assertTrue(result['ok'], result)
        self.assertEqual(search_memory(self.knowledge, 'Spektrometer')[0]['path'], 'facts/jadwal.md')
        result = self.run_tool('john_contacts', {'action': 'save', 'name': 'Test Fixture',
                                                 'phone': '15551230003', 'notes': 'Astrofisika'})
        self.assertTrue(result['ok'], result)
        self.assertEqual(search_memory(self.knowledge, 'Astrofisika')[0]['path'],
                         'people/test_fixture.md')

    def test_only_successful_supported_mutations_trigger_sync(self):
        with patch('john.memory_index.sync_business_knowledge') as sync:
            note = self.run_tool('john_notes', {'action': 'save', 'key': 'fixture', 'content': 'Value'})
            self.assertTrue(note['ok'], note)
            self.assertEqual(sync.call_count, 1)
            self.assertIn('15551230001@s.whatsapp.net', sync.call_args.kwargs['owner_aliases_set'])
            self.assertTrue(self.run_tool('john_notes', {'action': 'list'})['ok'])
            self.assertTrue(self.run_tool('john_contacts', {'action': 'list'})['ok'])
            self.assertEqual(sync.call_count, 1)
            self.assertTrue(self.run_tool('john_notes', {'action': 'delete', 'id': note['result']['id']})['ok'])
            self.assertEqual(sync.call_count, 2)
            self.assertFalse(self.run_tool('john_notes', {'action': 'delete', 'id': note['result']['id']})['ok'])
            self.assertEqual(sync.call_count, 2)

    def test_sync_failure_does_not_undo_or_misreport_committed_mutations(self):
        with patch('john.memory_index.sync_business_knowledge', side_effect=OSError('fixture')) as sync:
            note = self.run_tool('john_notes', {'action': 'save', 'key': 'fixture', 'content': 'Retained'})
            self.assertTrue(note['ok'], note)
            contact = self.run_tool('john_contacts', {'action': 'save', 'name': 'Fixture', 'phone': '15551230004'})
            self.assertTrue(contact['ok'], contact)
            self.assertEqual(sync.call_count, 2)
        self.assertEqual(self.run_tool('john_notes', {'action': 'list'})['result'][0]['content'], 'Retained')

    def test_vault_save_triggers_sync_but_reads_do_not(self):
        media = self.root / 'media'
        media.mkdir()
        source = media / 'fixture.txt'
        source.write_text('Fixture evidence', encoding='utf-8')
        with patch('john.memory_index.sync_business_knowledge', side_effect=OSError('fixture')) as sync:
            result = self.run_tool('john_vault', {'action': 'save', 'path': str(source)})
            self.assertTrue(result['ok'], result)
            sync.assert_called_once()
            self.assertTrue(self.run_tool('john_vault', {'action': 'list'})['ok'])
            sync.assert_called_once()

    def test_missing_explicit_or_default_root_does_not_create_mirror(self):
        for configured in (str(self.root / 'missing'), ''):
            with self.subTest(configured=configured):
                self.config['JOHN_KNOWLEDGE_ROOT'] = configured
                missing_default = self.root / 'missing-default'
                with patch('john.knowledge.default_knowledge_root', return_value=missing_default), \
                        patch('john.memory_index.sync_business_knowledge') as sync:
                    result = self.run_tool('john_notes', {'action': 'save', 'key': 'fixture', 'content': 'Value'})
                    self.assertTrue(result['ok'], result)
                    sync.assert_not_called()
                self.assertFalse(missing_default.exists())
                self.assertFalse((self.root / 'missing').exists())

    def test_note_delete_removes_unchanged_mirror_from_search_and_graph(self):
        from john.memory_index import build_memory_graph, search_memory
        saved = self.run_tool('john_notes', {'action': 'save', 'key': 'fixture', 'content': 'Spektrometer'})
        self.assertTrue(saved['ok'], saved)
        self.assertEqual(search_memory(self.knowledge, 'Spektrometer')[0]['path'], 'facts/fixture.md')
        self.assertIn('facts/fixture.md', {item['id'] for item in build_memory_graph(self.knowledge)['nodes']})
        result = self.run_tool('john_notes', {'action': 'delete', 'id': saved['result']['id']})
        self.assertTrue(result['ok'], result)
        self.assertFalse((self.knowledge / 'facts' / 'fixture.md').exists())
        self.assertEqual(search_memory(self.knowledge, 'Spektrometer'), [])
        self.assertNotIn('facts/fixture.md', {item['id'] for item in build_memory_graph(self.knowledge)['nodes']})

    def test_delete_preserves_manual_edits_and_unknown_files(self):
        saved = self.run_tool('john_notes', {'action': 'save', 'key': 'fixture', 'content': 'Generated'})
        edited = self.knowledge / 'facts' / 'fixture.md'
        edited.write_text('# Owner manual edit\nRetained', encoding='utf-8')
        unknown = self.knowledge / 'facts' / 'unknown.md'
        unknown.write_text('# Unknown provenance\nRetained', encoding='utf-8')
        before = {path: path.read_bytes() for path in (edited, unknown)}
        result = self.run_tool('john_notes', {'action': 'delete', 'id': saved['result']['id']})
        self.assertTrue(result['ok'], result)
        self.assertEqual({path: path.read_bytes() for path in (edited, unknown)}, before)

    def test_owner_and_group_note_deletions_preserve_other_scopes(self):
        from john.memory_index import search_memory
        from john.knowledge import safe_chat_key
        owner = self.run_tool('john_notes', {'action': 'save', 'key': 'fixture', 'content': 'OwnerSpectrometer'})
        self.session.update(HERMES_SESSION_CHAT_ID='12345@g.us', HERMES_SESSION_CHAT_TYPE='group')
        group = self.run_tool('john_notes', {'action': 'save', 'key': 'fixture', 'content': 'GroupSpectrometer'})
        self.assertTrue(group['ok'], group)
        group_rel = f'group_notes/{safe_chat_key("12345@g.us")}__fixture.md'
        self.assertEqual(search_memory(self.knowledge, 'GroupSpectrometer')[0]['path'], group_rel)
        self.session.update(HERMES_SESSION_CHAT_ID='15551230001@s.whatsapp.net', HERMES_SESSION_CHAT_TYPE='dm')
        self.assertTrue(self.run_tool('john_notes', {'action': 'delete', 'id': owner['result']['id']})['ok'])
        self.assertTrue((self.knowledge / group_rel).exists())
        self.assertEqual(search_memory(self.knowledge, 'OwnerSpectrometer'), [])
        self.run_tool('john_notes', {'action': 'save', 'key': 'fixture', 'content': 'NewOwnerSpectrometer'})
        self.session.update(HERMES_SESSION_CHAT_ID='12345@g.us', HERMES_SESSION_CHAT_TYPE='group')
        self.assertTrue(self.run_tool('john_notes', {'action': 'delete', 'id': group['result']['id']})['ok'])
        self.assertFalse((self.knowledge / group_rel).exists())
        self.assertTrue((self.knowledge / 'facts' / 'fixture.md').exists())

    def test_missing_owner_aliases_or_notes_schema_cannot_prune_owner_facts(self):
        from john.memory_index import _prune_deleted_note_mirrors
        from john.store import Store
        saved = self.run_tool('john_notes', {'action': 'save', 'key': 'fixture', 'content': 'Protected'})
        self.assertTrue(saved['ok'], saved)
        path = self.knowledge / 'facts' / 'fixture.md'
        with closing(Store(self.db)) as store:
            with store.db:
                store.db.execute('DELETE FROM notes')
            self.assertEqual(_prune_deleted_note_mirrors(store, self.knowledge, set()), 0)
            self.assertTrue(path.exists())
            with store.db:
                store.db.execute('DROP TABLE notes')
            self.assertEqual(_prune_deleted_note_mirrors(store, self.knowledge, {'15551230001@s.whatsapp.net'}), 0)
            self.assertTrue(path.exists())


if __name__ == '__main__':
    unittest.main()
