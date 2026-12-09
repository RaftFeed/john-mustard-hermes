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

    def test_create_restore_delete_and_preferences_in_graph(self):
        from john.memory_index import (build_memory_graph, create_note_content, delete_note_content,
                                       mark_superseded, restore_note_active, search_memory)
        self.write('preferences/owner_comm.md', '# Gaya Bicara\nSingkat')
        created = create_note_content(self.root, 'facts', 'lab-rpl', '# Lab RPL\nJadwal baru')
        self.assertEqual(created['path'], 'facts/lab-rpl.md')
        self.assertEqual(search_memory(self.root, 'Jadwal')[0]['path'], 'facts/lab-rpl.md')
        with self.assertRaisesRegex(ValueError, 'NOTE_EXISTS'):
            create_note_content(self.root, 'facts', 'lab-rpl', '# Dup')
        with self.assertRaises(PermissionError):
            create_note_content(self.root, 'chats', 'forbidden', '# No')
        mark_superseded(self.root, 'facts/lab-rpl.md')
        graph_active = build_memory_graph(self.root)
        self.assertEqual({n['id'] for n in graph_active['nodes']}, {'preferences/owner_comm.md'})
        restored = restore_note_active(self.root, 'facts/lab-rpl.md')
        self.assertEqual(restored['status'], 'active')
        self.assertEqual(search_memory(self.root, 'Jadwal')[0]['path'], 'facts/lab-rpl.md')
        with self.assertRaisesRegex(ValueError, 'REVISION_CONFLICT'):
            delete_note_content(self.root, 'facts/lab-rpl.md', expected_revision='0' * 64)
        deleted = delete_note_content(self.root, 'facts/lab-rpl.md', expected_revision=restored['revision'])
        self.assertEqual(deleted, {'deleted': 'facts/lab-rpl.md'})
        self.assertFalse((self.root / 'facts/lab-rpl.md').exists())

    def test_sync_business_knowledge_mirrors_contacts_owner_group_notes_and_vault(self):
        import sqlite3
        from john.memory_index import search_memory, sync_business_knowledge
        from john.store import Store
        db_path = Path(self.tmp.name) / 'bot.db'
        conn = sqlite3.connect(db_path)
        conn.executescript('''
            CREATE TABLE todos (id INTEGER PRIMARY KEY, chat_id TEXT, task TEXT, deadline INTEGER, tag TEXT, category TEXT, assignee TEXT, description TEXT, done INTEGER DEFAULT 0, deleted_at INTEGER, created_at INTEGER);
            CREATE TABLE notes (id INTEGER PRIMARY KEY, chat_id TEXT, key TEXT, content TEXT, updated_at INTEGER);
            CREATE TABLE reminders (id INTEGER PRIMARY KEY, chat_id TEXT, message TEXT, remind_at INTEGER, recurrence TEXT, task_type TEXT, event_at INTEGER, status TEXT DEFAULT 'pending', deleted_at INTEGER);
            CREATE TABLE bot_settings (key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER);
            CREATE TABLE logbook_books (id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE logbook_entries (id INTEGER PRIMARY KEY, book_id INTEGER);
            CREATE TABLE contacts (id INTEGER PRIMARY KEY, name TEXT UNIQUE, phone TEXT, role TEXT, notes TEXT, relationship TEXT, updated_at INTEGER);
            CREATE TABLE vault_files (id INTEGER PRIMARY KEY, filename TEXT, category TEXT, mimetype TEXT, filesize INTEGER, filepath TEXT, summary TEXT, owner_id TEXT, created_at INTEGER, deleted_at INTEGER);
        ''')
        conn.execute("INSERT INTO contacts(name, phone, role, relationship, notes, updated_at) VALUES ('Mami', '628111', 'Ibu', 'Keluarga', 'Hangat', 1000)")
        conn.execute("INSERT INTO notes(chat_id, key, content, updated_at) VALUES ('62852@s.whatsapp.net', 'paralel_kuliah', 'KOM1314 K3', 2000)")
        conn.execute("INSERT INTO notes(chat_id, key, content, updated_at) VALUES ('120363@g.us', 'aturan_balas_tes', 'Jawab masuk', 3000)")
        conn.execute("INSERT INTO vault_files(id, filename, category, mimetype, filesize, filepath, summary, owner_id, created_at) VALUES (7, 'icodmi.pdf', 'documents', 'application/pdf', 1024, 'vault/7.pdf', 'Rundown ICoDMI Bogor', '62852@s.whatsapp.net', 4000)")
        conn.commit()
        conn.close()
        store = Store(db_path)
        try:
            res = sync_business_knowledge(store, self.root, owner_aliases_set={'62852@s.whatsapp.net'})
        finally:
            store.close()
        self.assertEqual(res['synced_contacts'], 1)
        self.assertEqual(res['synced_owner_notes'], 1)
        self.assertEqual(res['synced_group_notes'], 1)
        self.assertEqual(res['synced_vault'], 1)
        self.assertEqual(search_memory(self.root, 'KOM1314')[0]['folder'], 'facts')
        self.assertEqual(search_memory(self.root, 'Jawab')[0]['folder'], 'group_notes')
        self.assertEqual(search_memory(self.root, 'ICoDMI')[0]['folder'], 'vault')

    def test_inferred_edges_connect_mentions_same_chat_and_shared_topics(self):
        from john.memory_index import build_memory_graph
        self.write('people/karimah.md', '# Karimah\nAgribisnis IPB')
        self.write('facts/jadwal_uas.md', '# Jadwal UAS\nKarimah ujian AGRI33H')
        self.write('chats/group_a/2026-12-08.md', '# Ringkasan\nBahasan awal')
        self.write('chats/group_a/2026-12-09.md', '# Ringkasan\nLanjutan rapat')
        self.write('world/alpha.md', '# Alpha\nSpektrometer inframerah kalibrasi laboratorium')
        self.write('world/beta.md', '# Beta\nKalibrasi spektrometer laboratorium berjalan')
        strict = build_memory_graph(self.root)
        self.assertEqual(strict['edges'], [])
        inferred = build_memory_graph(self.root, include_inferred=True)
        kinds = {(e['source'], e['target'], e['kind']) for e in inferred['edges']}
        self.assertIn(('facts/jadwal_uas.md', 'people/karimah.md', 'mention'), kinds)
        self.assertIn(('chats/group_a/2026-12-08.md', 'chats/group_a/2026-12-09.md', 'same_chat'), kinds)
        topic_pairs = {(e['source'], e['target']) for e in inferred['edges'] if e['kind'] == 'topic'}
        self.assertTrue(('world/alpha.md', 'world/beta.md') in topic_pairs or ('world/beta.md', 'world/alpha.md') in topic_pairs)


if __name__ == '__main__':
    unittest.main()
