"""Graph relationships and optimistic Markdown editing use disposable knowledge."""
from pathlib import Path
import hashlib
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))


class MemoryGraphTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'knowledge'
        self.root.mkdir()

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
        return path

    def test_graph_extracts_real_links_and_replacement_direction_without_code(self):
        from john.memory_index import build_memory_graph
        self.write('facts/a.md', '# A\n[[b|B alias]] [[b]] [[a]]\n`[[inline-only]]`\n````md\n```\n[[code-only]]\n```\n````\n')
        self.write('facts/b.md', '# B\nB body')
        self.write('facts/old.md', '---\nstatus: superseded\nsuperseded_by: facts/b.md\n---\n# Old\nOld body')
        graph = build_memory_graph(self.root)
        self.assertEqual({n['id'] for n in graph['nodes']}, {'facts/a.md', 'facts/b.md'})
        self.assertEqual(graph['edges'], [{'source': 'facts/a.md', 'target': 'facts/b.md', 'kind': 'wikilink'}])
        self.assertEqual({n['degree'] for n in graph['nodes']}, {1})
        graph = build_memory_graph(self.root, include_superseded=True)
        self.assertIn({'source': 'facts/b.md', 'target': 'facts/old.md', 'kind': 'supersedes'}, graph['edges'])
        self.assertEqual(graph['total_docs'], 3)
        self.assertEqual(graph['folders']['facts'], 3)

    def test_graph_limits_nodes_and_edges_to_returned_endpoints(self):
        from john.memory_index import build_memory_graph
        for number in range(5):
            self.write(f'facts/{number}.md', f'# N{number}\n[[{(number + 1) % 5}]]')
        graph = build_memory_graph(self.root, max_nodes=2)
        self.assertEqual(len(graph['nodes']), 2)
        self.assertEqual(graph['total_docs'], 5)
        node_ids = {n['id'] for n in graph['nodes']}
        self.assertTrue(all(e['source'] in node_ids and e['target'] in node_ids for e in graph['edges']))

    def test_reader_returns_raw_revision_links_and_active_backlinks(self):
        from john.memory_index import read_note_with_backlinks
        raw = '---\r\nstatus: active\r\n---\r\n# Target\r\n[[missing|Unresolved]]\r\n'
        self.write('facts/target.md', raw)
        self.write('people/source.md', '# Source\nSee [[facts/target#section|Target alias]] and `[[target]]`.')
        self.write('facts/inactive.md', '---\nstatus: archived\n---\n[[target]]')
        note = read_note_with_backlinks(self.root, 'facts/target.md')
        self.assertEqual(note['content'], raw)
        self.assertEqual(note['revision'], hashlib.sha256(raw.encode('utf-8')).hexdigest())
        self.assertTrue(note['editable'])
        self.assertEqual(note['outgoing_links'][0], {'label': 'Unresolved', 'target': 'missing', 'target_path': '', 'exists': False})
        self.assertEqual([item['path'] for item in note['backlinks']], ['people/source.md'])
        self.assertLessEqual(len(note['backlinks'][0]['snippet']), 180)

    def test_same_folder_link_wins_and_ambiguous_global_link_stays_broken(self):
        from john.memory_index import read_note_with_backlinks
        self.write('facts/name.md', '# Shared\nFact')
        self.write('people/name.md', '# Shared\nPerson')
        self.write('facts/source.md', '# Source\n[[name]]')
        self.write('world/source.md', '# Source\n[[name]]')
        local = read_note_with_backlinks(self.root, 'facts/source.md')
        self.assertEqual(local['outgoing_links'][0]['target_path'], 'facts/name.md')
        global_note = read_note_with_backlinks(self.root, 'world/source.md')
        self.assertFalse(global_note['outgoing_links'][0]['exists'])

    def test_reader_editability_and_truncation_do_not_allow_tail_loss(self):
        from john.memory_index import read_note_with_backlinks, save_note_content
        for folder in ('chats', 'personal_chats', 'tools'):
            relative = f'{folder}/item.md'
            self.write(relative, '# Read only')
            self.assertFalse(read_note_with_backlinks(self.root, relative)['editable'])
            with self.assertRaises(PermissionError):
                save_note_content(self.root, relative, '# Changed')
        self.write('facts/large.md', '# Large\n' + 'x' * 51000)
        large = read_note_with_backlinks(self.root, 'facts/large.md')
        self.assertTrue(large['truncated'])
        self.assertFalse(large['editable'])
        self.assertEqual(len(large['content']), 50000)
        with self.assertRaises(PermissionError):
            save_note_content(self.root, 'facts/large.md', '# Tail lost', expected_revision=large['revision'])

    def test_save_uses_full_revision_atomic_write_and_refreshes_search(self):
        from john.memory_index import read_note_with_backlinks, save_note_content, search_memory
        path = self.write('facts/note.md', '# Sensor\nOld note')
        before = read_note_with_backlinks(self.root, 'facts/note.md')
        saved = save_note_content(self.root, 'facts/note.md', '# Sensor\r\nNew spectrometer note\r\n', expected_revision=before['revision'])
        self.assertNotEqual(saved['revision'], before['revision'])
        self.assertEqual(path.read_bytes(), b'# Sensor\r\nNew spectrometer note\r\n')
        self.assertEqual(search_memory(self.root, 'spectrometer')[0]['path'], 'facts/note.md')
        with self.assertRaisesRegex(ValueError, 'REVISION_CONFLICT'):
            save_note_content(self.root, 'facts/note.md', '# Stale replacement', expected_revision=before['revision'])
        self.assertIn(b'New spectrometer', path.read_bytes())
        self.assertFalse(path.with_suffix('.md.new').exists())

    def test_writes_refuse_frozen_missing_oversize_and_linked_paths(self):
        from john.memory_index import read_note_with_backlinks, save_note_content
        self.write('facts/SOUL.md', '# Frozen-name fixture')
        with patch('john.memory_index.frozen.check_write_allowed', side_effect=PermissionError('frozen')):
            with self.assertRaises(PermissionError):
                save_note_content(self.root, 'facts/SOUL.md', '# Changed')
        for relative in ('../secret.md', '/etc/passwd', '.memory_index.sqlite', 'facts/../secret.md', 'facts/read.txt'):
            with self.subTest(relative=relative), self.assertRaises((ValueError, PermissionError)):
                read_note_with_backlinks(self.root, relative)
        with self.assertRaises(LookupError):
            save_note_content(self.root, 'facts/missing.md', '# New')
        self.write('facts/small.md', '# Small')
        with self.assertRaises(ValueError):
            save_note_content(self.root, 'facts/small.md', 'é' * 26000)
        outside = Path(self.tmp.name) / 'outside.md'
        outside.write_text('# Private', encoding='utf-8')
        try:
            (self.root / 'facts' / 'linked.md').symlink_to(outside)
        except OSError:
            self.skipTest('Symlink creation unavailable')
        with self.assertRaises(PermissionError):
            read_note_with_backlinks(self.root, 'facts/linked.md')
        with self.assertRaises(PermissionError):
            save_note_content(self.root, 'facts/linked.md', '# Changed')

    def test_large_link_lists_keep_note_response_below_adapter_stdout_budget(self):
        import json
        from john.memory_index import read_note_with_backlinks
        self.write('facts/large-links.md', '# Large links\n' + '\n'.join(
            f'[[unresolved-{number}|Label {number}]]' for number in range(7000)))
        note = read_note_with_backlinks(self.root, 'facts/large-links.md')
        self.assertTrue(note['outgoing_links_truncated'])
        self.assertEqual(note['outgoing_links_total'], 7000)
        self.assertLess(len(note['outgoing_links']), 7000)
        self.assertLess(len(json.dumps(note, ensure_ascii=False).encode('utf-8')), 1400000)

    def test_unrelated_malformed_preference_cannot_break_note_read_or_save(self):
        from john.memory_index import read_note_with_backlinks, save_note_content
        self.write('facts/note.md', '# Sensor\nOriginal note')
        bad = self.write('preferences/bad.md', '')
        bad.write_bytes(b'\xff')
        note = read_note_with_backlinks(self.root, 'facts/note.md')
        self.assertEqual(note['content'], '# Sensor\nOriginal note')
        result = save_note_content(self.root, 'facts/note.md', '# Sensor\nUpdated safely',
                                   expected_revision=note['revision'])
        self.assertEqual(result['content'], '# Sensor\nUpdated safely')

    def test_active_preference_notes_are_counted_as_backlinks(self):
        from john.memory_index import read_note_with_backlinks
        self.write('facts/note.md', '# Sensor\nOriginal note')
        self.write('preferences/owner_comm.md', '# Preferences\nDiscuss [[facts/note]].')
        self.write('preferences/archived.md', '---\nstatus: archived\n---\n[[facts/note]]')
        note = read_note_with_backlinks(self.root, 'facts/note.md')
        self.assertEqual([item['path'] for item in note['backlinks']], ['preferences/owner_comm.md'])
        self.assertEqual(note['backlinks'][0]['folder'], 'preferences')


if __name__ == '__main__':
    unittest.main()
