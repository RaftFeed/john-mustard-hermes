"""Disposable Markdown search index, temporal metadata and path boundary tests."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))


class MemoryIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'knowledge'
        self.root.mkdir()

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')
        return target

    def test_bm25_ranks_title_and_suffix_match_above_alphabetical_order(self):
        from john.memory_index import search_memory
        self.write('facts/a_misc.md', '# Catatan\nSempat menyebut jadwal sekali. ' + 'lain ' * 70)
        self.write('facts/z_jadwal.md', '# Jadwal kuliah\nJadwal kuliah Senin. Jadwal praktikum Selasa.')
        result = search_memory(self.root, 'jadwalnya')
        self.assertEqual(result[0]['path'], 'facts/z_jadwal.md')
        self.assertLessEqual(len(result[0]['snippet']), 180)
        self.assertLessEqual(result[0]['score'], result[1]['score'])

    def test_incremental_updates_deletes_and_persists_private_wal_index(self):
        from john.memory_index import ensure_index_fresh, search_memory, INDEX_FILENAME
        path = self.write('facts/sensor.md', '# Sensor\nSpektrometer lama')
        first = ensure_index_fresh(self.root)
        self.assertEqual(first, {'indexed': 1, 'updated': 0, 'removed': 0, 'total': 1})
        self.assertEqual(ensure_index_fresh(self.root)['updated'], 0)
        path.write_text('# Sensor\nMikroskop baru', encoding='utf-8')
        self.assertEqual(ensure_index_fresh(self.root)['updated'], 1)
        self.assertEqual(search_memory(self.root, 'mikroskop')[0]['path'], 'facts/sensor.md')
        self.assertEqual(search_memory(self.root, 'spektrometer'), [])
        index = self.root / INDEX_FILENAME
        with closing(sqlite3.connect(index)) as conn:
            self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
        if os.name != 'nt':
            self.assertEqual(index.stat().st_mode & 0o777, 0o600)
        path.unlink()
        self.assertEqual(ensure_index_fresh(self.root)['removed'], 1)
        self.assertEqual(search_memory(self.root, 'mikroskop'), [])
        with closing(sqlite3.connect(index)) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM docs_fts').fetchone()[0], 0)

    def test_corrupt_index_rebuilds_without_touching_markdown_or_similarly_named_file(self):
        from john.memory_index import search_memory, INDEX_FILENAME
        path = self.write('facts/sensor.md', '# Spektrometer\nKelas Senin')
        original = path.read_bytes()
        search_memory(self.root, 'spektrometer')
        (self.root / INDEX_FILENAME).write_bytes(b'corrupt')
        extra = self.root / (INDEX_FILENAME + '.keep')
        extra.write_bytes(b'owner data')
        self.assertEqual(search_memory(self.root, 'spektrometer')[0]['path'], 'facts/sensor.md')
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(extra.read_bytes(), b'owner data')

    def test_status_filter_and_mark_superseded_preserve_body_and_custom_metadata(self):
        from john.memory_index import search_memory, mark_superseded, parse_frontmatter
        body = '# Alamat\n\nJalan Lama\n'
        path = self.write('facts/alamat.md', '---\ncustom: "owner value"\nstatus: active\n---\n' + body)
        self.write('facts/new.md', '# Alamat baru\nJalan Baru')
        result = mark_superseded(self.root, 'facts/alamat.md', superseded_by='facts/new.md')
        self.assertEqual(result['status'], 'superseded')
        meta, actual_body = parse_frontmatter(path.read_text(encoding='utf-8'))
        self.assertEqual(actual_body, body)
        self.assertEqual(meta['custom'], 'owner value')
        self.assertEqual(meta['superseded_by'], 'facts/new.md')
        self.assertEqual(search_memory(self.root, 'Lama'), [])
        self.assertEqual(search_memory(self.root, 'Lama', include_superseded=True)[0]['status'], 'superseded')
        with patch('john.memory_index.frozen.check_write_allowed', side_effect=PermissionError('frozen')):
            with self.assertRaises(PermissionError):
                mark_superseded(self.root, 'facts/new.md')

    def test_flat_frontmatter_crlf_quotes_invalid_status_and_body_roundtrip(self):
        from john.memory_index import parse_frontmatter, render_frontmatter
        text = '---\r\n# comment\r\nstatus: "ARCHIVED"\r\ntitle: \'Heading: extra\'\r\ncustom: value\r\n---\r\n# Body\r\nText\r\n'
        meta, body = parse_frontmatter(text)
        self.assertEqual(meta['status'], 'archived')
        self.assertEqual(meta['title'], 'Heading: extra')
        self.assertEqual(body, '# Body\r\nText\r\n')
        self.assertEqual(parse_frontmatter(render_frontmatter(meta, body))[1], body)
        self.assertEqual(parse_frontmatter('---\nstatus: weird\n---\n# Hello')[0]['status'], 'active')
        self.assertEqual(parse_frontmatter('---\nstatus: archived\nno end')[1], '---\nstatus: archived\nno end')

    def test_queries_never_expose_fts_syntax_and_suffixes_are_not_substrings(self):
        from john.memory_index import search_memory, normalize_stem_tokens, _build_fts_query
        self.write('facts/api.md', '# API\nKunci API dan jadwal kuliah')
        self.write('people/papi.md', '# Papi\nTapi lupa')
        for query in ('C++ "unclosed quote foo:bar OR (test)', '"', '---', '*', 'NOT AND OR', 'api:foo'):
            with self.subTest(query=query):
                self.assertIsInstance(search_memory(self.root, query), list)
        self.assertEqual([r['path'] for r in search_memory(self.root, 'api')], ['facts/api.md'])
        self.assertIn('jadwal', normalize_stem_tokens('jadwalnya jadwalnya'))
        self.assertIn('"jadwal"', _build_fts_query('jadwalnya'))

    def test_folder_and_chat_filters_apply_inside_query_before_limit(self):
        from john.memory_index import search_memory
        self.write('chats/group_a/2026-12-09.md', '# Rapat\nRapat A')
        self.write('chats/group_b/2026-12-09.md', '# Rapat\nRapat B')
        self.write('facts/rapat.md', '# Rapat\nPrivate owner facts')
        results = search_memory(self.root, 'rapat', folders=('chats',), chat_key='group_a', limit=1)
        self.assertEqual([r['path'] for r in results], ['chats/group_a/2026-12-09.md'])
        with self.assertRaises(ValueError):
            search_memory(self.root, 'rapat', folders=('preferences',))
        self.assertEqual(search_memory(self.root, 'rapat', folders=()), [])

    def test_peek_excerpt_and_path_guards(self):
        from john.memory_index import peek_memory
        self.write('facts/sensor.md', '# Sensor\n' + 'x' * 1400 + '\nSpektrometer jam 9\n')
        result = peek_memory(self.root, 'facts/sensor.md', query='spektrometernya', max_chars=300)
        self.assertIn('Spektrometer jam 9', result['content'])
        self.assertTrue(result['truncated'])
        self.assertLessEqual(len(result['content']), 300)
        for path in ('../secret.md', '/etc/passwd', '.memory_index.sqlite', 'facts/.hidden.md', 'facts/x.txt', 'C:\\secret.md', ''):
            with self.subTest(path=path), self.assertRaises((ValueError, PermissionError)):
                peek_memory(self.root, path)
        with self.assertRaises(LookupError):
            peek_memory(self.root, 'facts/missing.md')

    def test_symlinks_are_rejected_for_sources_and_cache_files(self):
        from john.memory_index import peek_memory, search_memory, INDEX_FILENAME
        outside = Path(self.tmp.name) / 'outside.md'
        outside.write_text('# Secret\nprivate', encoding='utf-8')
        (self.root / 'facts').mkdir()
        link = self.root / 'facts' / 'linked.md'
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest('OS does not allow symlink creation')
        with self.assertRaises(PermissionError):
            peek_memory(self.root, 'facts/linked.md')
        self.assertEqual(search_memory(self.root, 'private'), [])
        (self.root / INDEX_FILENAME).unlink()
        (self.root / INDEX_FILENAME).symlink_to(outside)
        with self.assertRaises(PermissionError):
            search_memory(self.root, 'private')
        self.assertEqual(outside.read_text(encoding='utf-8'), '# Secret\nprivate')

    def test_lint_ignores_fenced_links_and_reports_bounded_issues(self):
        from john.memory_index import lint_memory
        self.write('facts/person.md', '# Same title\n[[missing-note]] [[people/person|Known]]\n```md\n[[code-only]]\n```\n')
        self.write('people/person.md', '# Same title\n[[facts/person#Heading]]')
        self.write('preferences/u_comm.md', '# Style\n' + '\n'.join(f'- [date] item {i}' for i in range(26)))
        self.write('world/old.md', '---\nstatus: superseded\n---\n# Old')
        lint = lint_memory(self.root)
        self.assertEqual(lint['broken_links_count'], 1)
        self.assertEqual(lint['broken_links'][0]['target'], 'missing-note')
        self.assertGreaterEqual(lint['duplicate_stems_count'], 1)
        self.assertEqual(lint['oversized_count'], 1)
        self.assertEqual(lint['oversized_files'][0]['path'], 'preferences/u_comm.md')
        self.assertEqual(lint['superseded_count'], 1)
        for name in ('broken_links', 'duplicate_stems', 'oversized_files'):
            self.assertLessEqual(len(lint[name]), 15)

    def test_owner_tool_boundary_and_default_root(self):
        from john.memory_index import execute_memory
        from john.identity import Caller
        for caller in (Caller('other@lid', ('other@lid',), False), Caller('group@g.us', ('group@g.us',), True)):
            with self.assertRaises(PermissionError):
                execute_memory('john_memory', {'action': 'lint'}, caller=caller, read_config={}.get)
        caller = Caller('owner@lid', ('owner@lid',), True)
        with patch('john.memory_index.default_knowledge_root', return_value=self.root):
            result = execute_memory('john_memory', {'action': 'reindex'}, caller=caller, read_config={}.get)
        self.assertEqual(result['total'], 0)
        with self.assertRaises(ValueError):
            execute_memory('john_memory', {'action': 'search', 'query': ' '}, caller=caller, read_config={}.get)

    def test_cache_busy_failure_never_deletes_healthy_cache(self):
        from john.memory_index import ensure_index_fresh, INDEX_FILENAME
        self.write('facts/test.md', '# Sensor\nA')
        ensure_index_fresh(self.root)
        cache = self.root / INDEX_FILENAME
        original = cache.read_bytes()
        with patch('john.memory_index.sqlite3.connect', side_effect=sqlite3.OperationalError('database is locked')):
            with self.assertRaises(sqlite3.OperationalError):
                ensure_index_fresh(self.root)
        self.assertEqual(cache.read_bytes(), original)

    def test_missing_derived_table_recovers_all_unchanged_sources(self):
        from john.memory_index import search_memory, INDEX_FILENAME
        self.write('facts/test.md', '# Spektrometer\nkelas')
        search_memory(self.root, 'spektrometer')
        with closing(sqlite3.connect(self.root / INDEX_FILENAME)) as conn:
            conn.execute('DROP TABLE docs_fts')
            conn.commit()
        self.assertEqual(search_memory(self.root, 'spektrometer')[0]['path'], 'facts/test.md')

    @unittest.skipIf(os.name == 'nt', 'POSIX mode assertion')
    def test_index_is_private_before_any_document_sync(self):
        from john import memory_index
        self.write('facts/test.md', '# Secret\nPrivate data')
        sync = memory_index._sync
        modes = []
        def inspect(conn, root, force):
            for path in memory_index._cache_paths(root):
                if path.exists():
                    modes.append(path.stat().st_mode & 0o777)
            return sync(conn, root, force)
        with patch('john.memory_index._sync', side_effect=inspect):
            memory_index.ensure_index_fresh(self.root)
        self.assertTrue(modes)
        self.assertEqual(set(modes), {0o600})

    def test_explicit_dot_component_is_rejected(self):
        from john.memory_index import peek_memory
        self.write('facts/test.md', '# Test')
        with self.assertRaises(ValueError):
            peek_memory(self.root, 'facts/./test.md')

    def test_control_characters_cannot_be_paths_or_metadata_targets(self):
        from john.memory_index import _safe_rel_path, mark_superseded
        self.write('facts/test.md', '# Test')
        for path in ('facts/new\nname.md', 'facts/new\tname.md', 'facts/new\x00name.md'):
            with self.subTest(path=repr(path)), self.assertRaises(ValueError):
                _safe_rel_path(self.root, path)
            with self.assertRaises(ValueError):
                mark_superseded(self.root, 'facts/test.md', superseded_by=path)

    def test_crlf_body_is_unchanged_when_status_is_updated(self):
        from john.memory_index import mark_superseded, parse_frontmatter
        body = '# Original\r\n\r\nOwner text\r\n'
        path = self.write('facts/test.md', '# Placeholder')
        path.write_bytes(('---\r\ncustom: owner\r\n---\r\n' + body).encode('utf-8'))
        mark_superseded(self.root, 'facts/test.md')
        actual = path.read_bytes().decode('utf-8')
        self.assertEqual(parse_frontmatter(actual)[1], body)

    def test_longer_code_fence_does_not_close_on_shorter_example_fence(self):
        from john.memory_index import lint_memory
        self.write('facts/code.md', '# Example\n````markdown\n```\n[[not-a-link]]\n```\n````\n[[actually-broken]]\n')
        result = lint_memory(self.root)
        self.assertEqual([item['target'] for item in result['broken_links']], ['actually-broken'])

    def test_recursive_scan_excludes_linked_directories_and_hidden_notes(self):
        from john.memory_index import search_memory
        self.write('facts/nested/real.md', '# Spectrometer\nAllowed')
        self.write('facts/.hidden/secret.md', '# Spectrometer\nHidden')
        outside = Path(self.tmp.name) / 'external'
        outside.mkdir()
        (outside / 'secret.md').write_text('# Spectrometer\nExternal', encoding='utf-8')
        try:
            (self.root / 'facts' / 'linked').symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest('OS does not allow symlink creation')
        self.assertEqual([r['path'] for r in search_memory(self.root, 'spectrometer')], ['facts/nested/real.md'])

    def test_quoted_comment_status_is_respected_and_render_cannot_inject_fields(self):
        from john.memory_index import parse_frontmatter, render_frontmatter, mark_superseded
        meta, body = parse_frontmatter('---\nstatus: "superseded" # owner comment\n---\nBody\n')
        self.assertEqual(meta['status'], 'superseded')
        output = render_frontmatter({'status': 'active', 'title': 'T\nstatus: archived'}, body)
        self.assertEqual(parse_frontmatter(output)[0]['status'], 'active')
        self.write('facts/test.md', '# Test')
        with self.assertRaises(ValueError):
            mark_superseded(self.root, 'facts/test.md', superseded_by='facts/new.md\nstatus: active')

    def test_reference_folders_are_searched_only_by_name_and_stay_out_of_graph_and_lint(self):
        from john.memory_index import build_memory_graph, lint_memory, search_memory
        self.write('facts/sensor.md', '# Sensor\nSpektrometer')
        self.write('reels/card.md', '---\ntitle: "Spektrometer reel"\nstatus: active\n---\nSpektrometer [[hilang]]')
        self.write('omaigoto/Trade Journal/a & b.md', '# Spektrometer\n![[gambar.png]]')
        self.assertEqual([r['path'] for r in search_memory(self.root, 'spektrometer')], ['facts/sensor.md'])
        self.assertEqual([r['path'] for r in search_memory(self.root, 'spektrometer', folders=['reels'])], ['reels/card.md'])
        self.assertEqual([r['path'] for r in search_memory(self.root, 'spektrometer', folders=['omaigoto'])],
                         ['omaigoto/Trade Journal/a & b.md'])
        self.assertEqual([n['id'] for n in build_memory_graph(self.root)['nodes']], ['facts/sensor.md'])
        self.assertEqual(lint_memory(self.root)['broken_links_count'], 0)


    def test_overlapping_reads_wait_for_the_index_instead_of_failing(self):
        from john.locks import exclusive_lock
        from john.memory_index import LOCK_FILENAME, read_note_with_backlinks
        self.write('facts/sensor.md', '# Sensor\nSpektrometer')
        held, release = threading.Event(), threading.Event()

        def hold():
            with exclusive_lock(self.root / LOCK_FILENAME):
                held.set()
                release.wait(5)

        holder = threading.Thread(target=hold)
        holder.start()
        self.assertTrue(held.wait(5))
        with self.assertRaises(BlockingIOError):  # Other locks still refuse at once.
            with exclusive_lock(self.root / LOCK_FILENAME):
                pass
        timer = threading.Timer(0.2, release.set)
        timer.start()
        try:
            self.assertEqual(read_note_with_backlinks(self.root, 'facts/sensor.md')['path'], 'facts/sensor.md')
        finally:
            release.set()
            holder.join()
            timer.join()


if __name__ == '__main__':
    unittest.main()
