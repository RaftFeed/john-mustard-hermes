"""Dashboard memory actions use only disposable Markdown roots and safe error envelopes."""
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
import dashboard_native


class DashboardMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / 'home' / 'profiles' / 'owner'
        self.home.mkdir(parents=True)
        self.knowledge = self.root / 'knowledge'
        self.knowledge.mkdir()
        self.scope = patch.dict(sys.modules, {'agent.secret_scope': types.SimpleNamespace(
            get_secret=lambda key, default='': str(self.knowledge) if key == 'JOHN_KNOWLEDGE_ROOT' else default)})
        self.scope.start()
        self.addCleanup(self.scope.stop)

    def note(self, relative, text):
        path = self.knowledge / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def test_memory_actions_search_read_save_supersede_and_reindex(self):
        self.note('facts/sensor.md', '# Sensor\nSpektrometer lama\n')
        result = dashboard_native.main({'action': 'memory_search', 'query': 'spektrometer'}, self.home)
        self.assertEqual(result['matches'][0]['path'], 'facts/sensor.md')
        note = dashboard_native.main({'action': 'memory_note', 'path': 'facts/sensor.md'}, self.home)
        self.assertTrue(note['editable'])
        saved = dashboard_native.main({'action': 'memory_save', 'path': note['path'],
            'content': '# Sensor\nMikroskop baru\n', 'revision': note['revision']}, self.home)
        self.assertIn('Mikroskop', saved['content'])
        graph = dashboard_native.main({'action': 'memory_graph'}, self.home)
        self.assertEqual(graph['nodes'][0]['id'], note['path'])
        marked = dashboard_native.main({'action': 'memory_supersede', 'path': note['path']}, self.home)
        self.assertEqual(marked['status'], 'superseded')
        self.assertEqual(dashboard_native.main({'action': 'memory_reindex'}, self.home)['total'], 1)

    def test_safe_error_statuses_never_echo_paths_or_exception_details(self):
        expected = [(LookupError('/private/missing'), 404), (PermissionError('/private/denied'), 403),
                    (ValueError('/private/value'), 400), (ValueError('REVISION_CONFLICT'), 409),
                    (RuntimeError('/private/crash'), 503)]
        for error, status in expected:
            with self.subTest(status=status), patch.object(dashboard_native, 'main', side_effect=error):
                result = dashboard_native.response({'action': 'memory_note'}, self.home)
            self.assertFalse(result['ok'])
            self.assertEqual(result['error_status'], status)
            self.assertNotIn('/private', str(result))

    def test_missing_revision_and_readonly_supersede_are_rejected(self):
        self.note('facts/sensor.md', '# Sensor\nOriginal')
        self.note('chats/group/2026-12-09.md', '# Chat\nOriginal')
        for payload, status in [
            ({'action': 'memory_save', 'path': 'facts/sensor.md', 'content': 'New'}, 400),
            ({'action': 'memory_supersede', 'path': 'chats/group/2026-12-09.md'}, 403),
            ({'action': 'memory_note', 'path': '../secret.md'}, 400),
        ]:
            self.assertEqual(dashboard_native.response(payload, self.home)['error_status'], status)

    def test_owner_profile_falls_back_to_persistent_install_knowledge(self):
        with patch.dict(sys.modules, {'agent.secret_scope': types.SimpleNamespace(get_secret=lambda *_: '')}):
            self.assertEqual(dashboard_native._resolve_knowledge_root(self.home), self.knowledge)

    def test_memory_create_restore_delete_and_sync_actions(self):
        created = dashboard_native.main({
            'action': 'memory_create', 'folder': 'facts', 'slug': 'catatan-baru',
            'title': 'Catatan Baru', 'content': '# Catatan Baru\nIsi awal',
        }, self.home)
        self.assertEqual(created['path'], 'facts/catatan-baru.md')
        self.assertEqual(dashboard_native.response({
            'action': 'memory_create', 'folder': 'facts', 'slug': 'catatan-baru', 'content': '# Dup',
        }, self.home)['error_status'], 409)
        dashboard_native.main({'action': 'memory_supersede', 'path': created['path']}, self.home)
        restored = dashboard_native.main({'action': 'memory_restore', 'path': created['path']}, self.home)
        self.assertEqual(restored['status'], 'active')
        sync_res = dashboard_native.main({'action': 'memory_sync'}, self.home)
        self.assertEqual(sync_res['total'], 1)
        deleted = dashboard_native.main({
            'action': 'memory_delete', 'path': created['path'], 'revision': restored['revision'],
        }, self.home)
        self.assertEqual(deleted, {'deleted': 'facts/catatan-baru.md'})


if __name__ == '__main__':
    unittest.main()
