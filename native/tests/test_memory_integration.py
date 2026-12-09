"""Memory tools and background hygiene keep existing native authority boundaries."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import test_reflection as fixtures


class MemoryIntegrationTests(unittest.TestCase):
    setUp = fixtures.ReflectionTests.setUp
    tearDown = fixtures.ReflectionTests.tearDown

    def tool(self, args, *, user='628111', chat='628111@s.whatsapp.net', kind='dm'):
        from john.tools import execute
        session = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_USER_ID': user,
                   'HERMES_SESSION_CHAT_ID': chat, 'HERMES_SESSION_CHAT_TYPE': kind}
        config = {'JOHN_OWNER_IDS': '628111', 'JOHN_KNOWLEDGE_ROOT': str(self.kroot)}
        return json.loads(execute('john_memory', args, read_session=session.get, read_config=config.get))

    def note(self, relative, content):
        path = self.kroot / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        return path

    def test_memory_tool_owner_search_then_peek_needs_no_business_database(self):
        self.note('facts/sensor.md', '# Sensor\nEksperimen spektrometer jam 9.\n')
        found = self.tool({'action': 'search', 'query': 'spektrometer'})
        self.assertTrue(found['ok'], found)
        matches = found['result']['matches']
        self.assertEqual(matches[0]['path'], 'facts/sensor.md')
        self.assertLessEqual(len(matches[0]['snippet']), 180)
        peek = self.tool({'action': 'peek', 'path': matches[0]['path'], 'query': 'spektrometer'})
        self.assertTrue(peek['ok'])
        self.assertIn('jam 9', peek['result']['content'])
        for action in ('lint', 'reindex'):
            self.assertTrue(self.tool({'action': action})['ok'])

    def test_memory_tool_denies_group_and_nonowner_before_any_private_reads(self):
        for options in ({'user': '999111', 'chat': '999111@s.whatsapp.net'},
                        {'user': '628111', 'chat': '12345@g.us', 'kind': 'group'}):
            with self.subTest(options=options):
                result = self.tool({'action': 'search', 'query': 'private'}, **options)
                self.assertFalse(result['ok'])
                self.assertEqual(result['error_type'], 'PermissionError')
        self.assertFalse((self.kroot / '.memory_index.sqlite').exists())

    def test_memory_tool_manifest_and_schema_match(self):
        from john.schemas import SCHEMAS
        schema = next(s for s in SCHEMAS if s['name'] == 'john_memory')
        self.assertEqual(schema['parameters']['properties']['action']['enum'], ['search', 'peek', 'reindex', 'lint'])
        manifest = Path(__file__).parents[1] / 'plugins' / 'john' / 'plugin.yaml'
        self.assertIn('  - john_memory', manifest.read_text(encoding='utf-8'))

    def test_reflection_reports_compact_memory_health_without_failing_on_warnings(self):
        from john.reflection import run_reflection
        self.note('facts/research.md', '# Research\nLien [[missing-note]]\n')
        result = run_reflection(self.db, self.owner_aliases, now=self.now_ms,
            knowledge_root=self.kroot, state_db=self.state_db, llm_call=lambda _: '{}')
        self.assertNotEqual(result['status'], 'failed')
        self.assertGreaterEqual(result['memory_index']['total'], 1)
        self.assertEqual(result['memory_lint']['broken_links_count'], 1)
        self.assertNotIn('broken_links', result['memory_lint'])

    def test_reflection_index_failure_is_nonfatal_and_redacted(self):
        from john.reflection import run_reflection
        with patch('john.memory_index.ensure_index_fresh', side_effect=sqlite3.OperationalError('private database path')):
            result = run_reflection(self.db, self.owner_aliases, now=self.now_ms,
                knowledge_root=self.kroot, state_db=self.state_db, llm_call=lambda _: '{}')
        self.assertEqual(result['status'], 'idle')
        self.assertEqual(result['memory_index_error'], 'OperationalError')
        self.assertNotIn('private database path', str(result))

    def test_weekly_lint_issues_alone_are_actionable_but_clean_memory_stays_idle(self):
        from john.evolution import run_weekly_review
        captured = []
        from john.store import Store
        with closing(Store(self.db)) as store:
            clean = run_weekly_review(store, self.owner_aliases, self.kroot, now=self.now_ms,
                llm_call=lambda p: captured.append(p) or '- Report')
            self.assertEqual(clean['status'], 'idle')
            self.assertEqual(captured, [])
            self.note('facts/research.md', '# Research\n[[missing-note]]\n')
            result = run_weekly_review(store, self.owner_aliases, self.kroot, now=self.now_ms,
                llm_call=lambda p: captured.append(json.loads(p)) or '- Ada tautan rusak.')
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(captured[0]['memory_lint']['broken_links_count'], 1)

    def test_reflection_regeneration_preserves_owner_temporal_metadata(self):
        from john.reflection import run_reflection
        from john.memory_index import parse_frontmatter
        path = self.note('episodes/2026-11-30.md',
            '---\nstatus: archived\ncustom: keep\n---\n# Old\nOld memory\n')
        with closing(sqlite3.connect(self.state_db)) as conn:
            conn.execute("INSERT INTO sessions VALUES ('owner','whatsapp',?)", (self.now_dt.timestamp(),))
            conn.execute("INSERT INTO messages(session_id,role,content,timestamp) VALUES ('owner','user',?,?)",
                         ('Periksa pekerjaan sensor', self.now_dt.timestamp()))
            conn.commit()
        run_reflection(self.db, self.owner_aliases, now=self.now_ms,
            knowledge_root=self.kroot, state_db=self.state_db,
            llm_call=lambda _: json.dumps({'episode_bullets': ['New sensor memory']}))
        meta, body = parse_frontmatter(path.read_text(encoding='utf-8'))
        self.assertEqual(meta['status'], 'archived')
        self.assertEqual(meta['custom'], 'keep')
        self.assertIn('New sensor memory', body)

    def test_weekly_regeneration_preserves_superseded_review_metadata(self):
        from john.evolution import run_weekly_review
        from john.memory_index import parse_frontmatter
        from john.store import Store
        path = self.note('episodes/weekly-2026-W49.md',
            '---\nstatus: superseded\nsuperseded_by: facts/current.md\ncustom: keep\n---\n# Old review\nOld\n')
        self.note('episodes/2026-11-30.md', '# Day\nSensor progress')
        with closing(Store(self.db)) as store:
            result = run_weekly_review(store, self.owner_aliases, self.kroot, now=self.now_ms,
                llm_call=lambda _: '- New weekly progress')
        self.assertEqual(result['status'], 'completed')
        meta, body = parse_frontmatter(path.read_text(encoding='utf-8'))
        self.assertEqual(meta['status'], 'superseded')
        self.assertEqual(meta['superseded_by'], 'facts/current.md')
        self.assertEqual(meta['custom'], 'keep')
        self.assertIn('New weekly progress', body)

    def test_monday_heartbeat_does_not_deliver_inactive_weekly_review(self):
        from john.heartbeat import _scan_weekly_review
        self.note('episodes/weekly-2026-W48.md',
            '---\nstatus: archived\n---\n# Old review\nDo not deliver this review\n')
        self.assertEqual(_scan_weekly_review(self.kroot, self.now_dt), [])


if __name__ == '__main__':
    unittest.main()
