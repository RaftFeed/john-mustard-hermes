from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))

WIB = timezone(timedelta(hours=7))


def _init_business_db(db_path):
    conn = sqlite3.connect(db_path)
    conn.executescript('''
        CREATE TABLE todos (id INTEGER PRIMARY KEY, chat_id TEXT, task TEXT);
        CREATE TABLE notes (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT, key TEXT, content TEXT, updated_at INTEGER);
        CREATE TABLE reminders (id INTEGER PRIMARY KEY, chat_id TEXT, message TEXT);
        CREATE TABLE contacts (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, phone TEXT, role TEXT, relationship TEXT, notes TEXT);
        CREATE TABLE bot_settings (key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER);
        CREATE TABLE logbook_books (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE logbook_entries (id INTEGER PRIMARY KEY, book_id INTEGER);
    ''')
    conn.commit()
    conn.close()


def _init_state_db(state_path):
    conn = sqlite3.connect(state_path)
    conn.executescript('''
        CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, started_at REAL);
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT, role TEXT, content TEXT, timestamp REAL
        );
    ''')
    conn.commit()
    conn.close()


class ReflectionTests(unittest.TestCase):
    def test_chat_range_retention_and_link_privacy(self):
        from contextlib import closing
        from john.store import Store
        from john.reflection import summarize_active_chats
        from john.memory_index import search_memory, peek_memory

        url = 'https://docs.google.com/d/private?token=SECRET'
        cid = '123@g.us'
        with closing(Store(self.db)) as store:
            for day in (1, 5, 9):
                for chat in (cid, '456@g.us'):
                    store.append_chat_log(chat, ts=datetime(2026, 12, day, tzinfo=WIB).timestamp(),
                                          body='Agenda Nanochip ' + url)
            for text in ('Nanochip', 'ok'):
                store.append_chat_log(cid, ts=datetime(2026, 12, 9, tzinfo=WIB).timestamp(), body=text)

            def summarize(payload):
                self.assertIn('docs.google.com', payload)
                self.assertNotIn('SECRET', payload)
                return json.dumps({'bullets': ['Nanochip ' + url]})

            result = summarize_active_chats(store, self.kroot, '2026-12-09', llm_call=summarize)
            self.assertEqual(result['pruned_chat_logs'], 2)
            rows = store.read_chat_logs_for_range(cid, '2026-12-01', '2026-12-08')
            self.assertEqual([r['chat_id'] for r in rows], [cid])
            self.assertIn(url, rows[0]['body'])
        hit = search_memory(self.kroot, 'Nanochip', folders=['chats'])[0]
        self.assertEqual(hit['source_kind'], 'summary')
        note = peek_memory(self.kroot, hit['path'])
        self.assertEqual(note['source_kind'], 'summary')
        self.assertIn('docs.google.com', str(note))
        self.assertNotIn('SECRET', str(note))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / 'john.db'
        self.state_db = self.root / 'state.db'
        self.kroot = self.root / 'knowledge'
        for sub in ('people', 'facts', 'preferences', 'tools', 'world', 'learned', 'episodes'):
            (self.kroot / sub).mkdir(parents=True)
        _init_business_db(self.db)
        _init_state_db(self.state_db)
        self.owner_chat = '628111@s.whatsapp.net'
        self.owner_aliases = (self.owner_chat, '628111')
        self.now_dt = datetime(2026, 11, 30, 23, 30, tzinfo=WIB)
        self.now_ms = int(self.now_dt.timestamp() * 1000)

    def tearDown(self):
        self.tmp.cleanup()

    def test_idle_day_spends_zero_llm_calls(self):
        from john.reflection import run_reflection
        llm_calls = []
        res = run_reflection(
            self.db, self.owner_aliases, now=self.now_ms,
            knowledge_root=self.kroot, state_db=self.state_db,
            llm_call=lambda payload: llm_calls.append(payload) or '{}',
        )
        self.assertEqual(res['status'], 'idle')
        self.assertEqual(llm_calls, [])

    def test_deterministic_hygiene_seeds_missing_only_and_dedupes_bullets(self):
        from john.reflection import run_deterministic_hygiene
        from john.store import Store

        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO contacts(name,phone,role,relationship,notes) VALUES ('Rafid','628111','owner','self','Admin')")
        conn.execute("INSERT INTO contacts(name,phone,role,relationship,notes) VALUES ('Karimah','628222','family','sister','')")
        conn.execute("INSERT INTO notes(chat_id,key,content,updated_at) VALUES (?,'jadwal','Senin 08:00',10)", (self.owner_chat,))
        conn.execute("INSERT INTO notes(chat_id,key,content,updated_at) VALUES ('other@c.us','rahasia','private',20)")
        conn.commit()
        conn.close()

        # Pre-existing manual edit must be preserved
        (self.kroot / 'people' / 'rafid.md').write_text('# Rafid manual\n- Jangan ditimpa\n', encoding='utf-8')
        # Duplicate bullets in learned
        (self.kroot / 'learned' / 'rafid_corrections.md').write_text(
            '# Koreksi\n'
            '- [2026-11-30 10:00 WIB] Jangan pakai em dash\n'
            '- [2026-11-30 11:00 WIB] jangan pakai em dash\n'
            '- [2026-11-30 12:00 WIB] Jawaban singkat aja\n',
            encoding='utf-8',
        )

        store = Store(self.db)
        try:
            hygiene = run_deterministic_hygiene(store, self.kroot, owner_aliases_set=self.owner_aliases)
        finally:
            store.close()

        self.assertEqual(hygiene['seeded_contacts'], 1)
        self.assertEqual(hygiene['seeded_notes'], 1)
        self.assertEqual(hygiene['deduped_bullets'], 1)
        self.assertIn('Jangan ditimpa', (self.kroot / 'people' / 'rafid.md').read_text(encoding='utf-8'))
        self.assertTrue((self.kroot / 'people' / 'karimah.md').is_file())
        self.assertTrue((self.kroot / 'facts' / 'jadwal.md').is_file())
        self.assertFalse((self.kroot / 'facts' / 'rahasia.md').exists())

    def test_full_reflection_writes_episode_prunes_old_and_compacts_bloated(self):
        from john.reflection import run_reflection

        # Seed today's owner WhatsApp messages + yesterday's message + CLI message
        today_ts = datetime(2026, 11, 30, 15, 0, tzinfo=WIB).timestamp()
        yest_ts = datetime(2026, 11, 29, 15, 0, tzinfo=WIB).timestamp()
        sconn = sqlite3.connect(self.state_db)
        sconn.execute("INSERT INTO sessions(id,source,started_at) VALUES ('s1','whatsapp',?)", (today_ts,))
        sconn.execute("INSERT INTO sessions(id,source,started_at) VALUES ('s2','cli',?)", (today_ts,))
        sconn.execute("INSERT INTO messages(session_id,role,content,timestamp) VALUES ('s1','user','Kita upgrade John jadi living agent',?)", (today_ts,))
        sconn.execute("INSERT INTO messages(session_id,role,content,timestamp) VALUES ('s1','assistant','Siap Lord, pakai heartbeat dan refleksi malam.',?)", (today_ts + 5,))
        sconn.execute("INSERT INTO messages(session_id,role,content,timestamp) VALUES ('s1','user','Pesan kemarin',?)", (yest_ts,))
        sconn.execute("INSERT INTO messages(session_id,role,content,timestamp) VALUES ('s2','user','CLI noise',?)", (today_ts,))
        sconn.commit()
        sconn.close()

        # Seed 15 old episode files to verify 14-day retention pruning
        for day in range(1, 16):
            (self.kroot / 'episodes' / f'2026-11-{day:02d}.md').write_text(f'# Day {day}\n- old\n', encoding='utf-8')

        # Seed oversized learned file (>25 unique bullets)
        bloated = '# Koreksi - rafid\n' + '\n'.join(
            f'- [2026-11-30 10:{i:02d} WIB] aturan koreksi unik nomor {i}' for i in range(28)
        ) + '\n'
        (self.kroot / 'learned' / 'rafid_corrections.md').write_text(bloated, encoding='utf-8')

        captured = []

        def fake_llm(payload):
            captured.append(json.loads(payload))
            return json.dumps({
                'episode_bullets': [
                    'Merancang upgrade Living Agent \u2014 Slice 1 Heartbeat & Slice 2 Reflection.',
                    'Menetapkan jam aktif heartbeat 08:00-21:00 WIB setiap 3 jam.',
                ],
                'consolidated_corrections': ['Jawaban ringkas tanpa em dash', 'Cek fakta pakai web_search'],
                'consolidated_preferences': [],
            })

        res = run_reflection(
            self.db, self.owner_aliases, now=self.now_ms,
            knowledge_root=self.kroot, state_db=self.state_db, llm_call=fake_llm,
        )
        self.assertEqual(res['status'], 'completed')
        self.assertEqual(res['turns'], 2)
        self.assertTrue(res['episode_written'])
        self.assertEqual(res['pruned_episodes'], 2)  # 15 old + 1 new = 16 -> keep 14, prune 2
        self.assertIn('learned/rafid_corrections.md', res['compacted_files'])

        # Only today's WhatsApp turns reached LLM (no yesterday, no CLI)
        sent_texts = [t['text'] for t in captured[0]['owner_turns']]
        self.assertEqual(len(sent_texts), 2)
        self.assertNotIn('Pesan kemarin', ' '.join(sent_texts))
        self.assertNotIn('CLI noise', ' '.join(sent_texts))

        ep_file = self.kroot / 'episodes' / '2026-11-30.md'
        self.assertTrue(ep_file.is_file())
        ep_text = ep_file.read_text(encoding='utf-8')
        self.assertIn('Living Agent', ep_text)
        self.assertNotIn('\u2014', ep_text)

        compacted_text = (self.kroot / 'learned' / 'rafid_corrections.md').read_text(encoding='utf-8')
        self.assertIn('Jawaban ringkas tanpa em dash', compacted_text)
        self.assertEqual(len([l for l in compacted_text.splitlines() if l.startswith('- [')]), 2)

    def test_long_episode_preserves_decisions_and_only_owner_corrections(self):
        from contextlib import closing
        from unittest.mock import patch
        from john.knowledge import load_context
        from john.reflection import run_reflection

        decisions = [
            'Ringkas laporan tanpa tabel.', 'Uji impor CSV hari Senin.',
            'Simpan salinan sebelum migrasi.', 'Cantumkan zona waktu rapat.',
            'Periksa jumlah baris setelah impor.', 'Tunda rilis sampai audit selesai.',
            'Pisahkan biaya pengiriman dari harga barang.', 'Arsipkan hasil audit.',
        ]
        turns = [('user', 'Oke') if i % 2 == 0 else ('assistant', 'Siap') for i in range(63)]
        corrections = []
        for i, point in enumerate(decisions):
            index = i * 8
            if i in (0, 3, 6):
                corrections.append({'source_turn': index, 'note': point})
                turns[index] = ('user', 'Bukan gitu, ' + point)
            else:
                turns[index] = ('user', point)
        turns[61] = ('assistant', 'Bukan gitu, pakai format lain.')
        with closing(sqlite3.connect(self.state_db)) as conn:
            conn.execute("INSERT INTO sessions(id,source) VALUES ('s','whatsapp')")
            conn.executemany("INSERT INTO messages(session_id,role,content,timestamp) VALUES ('s',?,?,?)",
                             [(role, body, self.now_dt.timestamp() - 100 + i)
                              for i, (role, body) in enumerate(turns)])
            conn.commit()

        response = json.dumps({
            'episode_bullets': decisions[:2] + [decisions[0]] + decisions[2:],
            'new_corrections': corrections + [{'source_turn': 61, 'note': 'Pakai format lain.'}],
        })
        with patch.dict('os.environ', JOHN_LEARNING_ENABLED='1'):
            result = run_reflection(
                self.db, self.owner_aliases, home=self.root, now=self.now_ms,
                knowledge_root=self.kroot, state_db=self.state_db, llm_call=lambda _: response)
        self.assertEqual(result['turns'], 63)
        episode = (self.kroot / 'episodes' / '2026-11-30.md').read_text(encoding='utf-8')
        self.assertEqual(episode.splitlines()[1:], ['- ' + point for point in decisions])
        notes = (self.kroot / 'learned' / 'rafid_corrections.md').read_text(encoding='utf-8')
        for item in corrections:
            self.assertIn(item['note'], notes)
        self.assertNotIn('Pakai format lain', notes)
        restricted = load_context('other', ['audit', 'laporan'], knowledge_root=self.kroot,
                                  include_world=False, include_episodes=False)
        for point in decisions:
            self.assertNotIn(point, restricted)

    def test_episode_limit_respects_long_day_boundary_and_sparse_evidence(self):
        from unittest.mock import patch
        from john.reflection import distill_day

        points = [f'Keputusan {i}' for i in range(10)]
        for count, expected in ((48, 5), (49, 8)):
            turns = [{'role': 'user', 'text': 'Diskusi'}] * count
            with patch('john.reflection._call_reflection_llm',
                       return_value=json.dumps({'episode_bullets': points})) as call:
                result = distill_day('2026-11-30', turns, [], {})
            self.assertIn(f'{expected} poin berbeda', call.call_args.kwargs['system_prompt'])
            self.assertEqual(result['episode_bullets'], points[:expected])
        self.assertEqual(distill_day('2026-11-30', turns, [], {}, llm_call=lambda _: '{}')['episode_bullets'], [])

    def test_repeated_owner_patterns_survive_ten_long_days(self):
        from contextlib import closing
        from unittest.mock import patch
        from john.knowledge import load_context
        from john.reflection import run_reflection

        cases = [
            ('impor CSV', 'cocokkan jumlah baris'),
            ('migrasi', 'uji pemulihan cadangan'),
            ('rapat lintas zona', 'cantumkan waktu WIB'),
            ('rekonsiliasi', 'pisahkan ongkir'),
            ('rilis', 'tunggu hasil audit'),
            ('ekspor', 'periksa enkode UTF-8'),
            ('pengarsipan', 'hapus nomor kontak'),
            ('inventarisasi', 'hitung stok fisik'),
            ('penjadwalan', 'cek benturan agenda'),
            ('pelaporan', 'tampilkan selisih anggaran'),
        ]
        highlights = self.kroot / 'learned' / 'episode_highlights.md'
        expected = []
        with closing(sqlite3.connect(self.state_db)) as conn, patch.dict(
                'os.environ', JOHN_LEARNING_ENABLED='1'):
            for day, (topic, action) in enumerate(cases, 1):
                now = self.now_dt.replace(day=day)
                turns = ['Oke' if i % 2 == 0 else 'Siap' for i in range(70)]
                turns[4] = f'Untuk {topic} proyek A, {action}.'
                turns[62] = f'Proyek B juga perlu {topic}, {action}.'
                points = ['Rapat ditunda.', 'Anggaran disetujui.', 'Draf selesai.', 'Jadwal tetap.',
                          'Laporan dikirim.', 'Audit dimulai.', 'Arsip diperbarui.']
                turns[10:24:2] = points
                note = f'Saat {topic}, {action}.'
                index = 1 + day % 7
                points.insert(index, note)
                conn.execute("INSERT INTO sessions(id,source) VALUES (?, 'whatsapp')", (str(day),))
                conn.executemany("INSERT INTO messages(session_id,role,content,timestamp) VALUES (?,?,?,?)",
                                 [(str(day), 'user' if i % 2 == 0 else 'assistant', body,
                                   now.timestamp() - 100 + i) for i, body in enumerate(turns)])
                conn.commit()
                response = json.dumps({'episode_bullets': points,
                                       'pattern': {'bullet': index, 'source_turns': [4, 62]}})
                with patch('john.reflection._call_reflection_llm', return_value=response) as call:
                    result = run_reflection(self.db, self.owner_aliases, home=self.root,
                                            now=int(now.timestamp() * 1000), knowledge_root=self.kroot,
                                            state_db=self.state_db, weekly_llm_call=lambda _: '- Ulasan')
                self.assertEqual((result['turns'], result['episode_bullets']), (70, 8))
                expected.append(f'- Episode {now.date()}: {note}')
                self.assertIn(expected[-1], highlights.read_text())
                self.assertIn('pattern', call.call_args.kwargs['system_prompt'])
        self.assertEqual(highlights.read_text().splitlines()[1:], expected)
        restricted = load_context('other', ['rekonsiliasi'], knowledge_root=self.kroot,
                                  include_world=False, include_episodes=False)
        self.assertNotIn('pisahkan ongkir', restricted)

    def test_short_nights_prioritize_current_lessons_without_replaying_pruned_episodes(self):
        from contextlib import closing
        from unittest.mock import patch
        from john.reflection import run_reflection

        episodes = self.kroot / 'episodes'
        for day in range(1, 15):
            (episodes / f'2026-11-{day:02d}.md').write_text(f'# Arsip\n- Proyek lama {day}\n')
        with closing(sqlite3.connect(self.state_db)) as conn, patch.dict(
                'os.environ', JOHN_LEARNING_ENABLED='1'):
            conn.execute("INSERT INTO sessions(id,source) VALUES ('s','whatsapp')")
            for day in range(15, 25):
                now = self.now_dt.replace(day=day)
                lesson = f'Periksa stok batch {day} sebelum pengiriman.'
                points = ['Rapat ditunda.', 'Draf selesai.', 'Audit dimulai.', 'Harga tetap.', 'Arsip siap.']
                turns = [f'Cek stok batch {day} sebelum kirim ke A.', *points,
                         f'Sebelum kirim ke B, cek juga stok batch {day}.']
                conn.executemany("INSERT INTO messages(session_id,role,content,timestamp) VALUES ('s','user',?,?)",
                                 [(body, now.timestamp() - 60 + i) for i, body in enumerate(turns)])
                conn.commit()
                index = 5 if day % 2 else 2
                bullets = points.copy()
                bullets.insert(index, lesson)
                response = json.dumps({'episode_bullets': bullets,
                                       'pattern': {'bullet': index, 'source_turns': [0, 6]}})
                with patch('john.reflection._call_reflection_llm', return_value=response) as call:
                    result = run_reflection(self.db, self.owner_aliases, home=self.root,
                                            now=int(now.timestamp() * 1000), knowledge_root=self.kroot,
                                            state_db=self.state_db, weekly_llm_call=lambda _: '- Ulasan')
                self.assertEqual(result['pruned_episodes'], 1)
                self.assertNotIn('Proyek lama', call.call_args.args[0])
                saved = (episodes / f'{now.date()}.md').read_text()
                self.assertNotIn('Proyek lama', saved)
                self.assertEqual(saved.splitlines()[1:], [f'- {p}' for p in [lesson, *points[:4]]])
                self.assertIn('pattern', call.call_args.kwargs['system_prompt'])

    def test_pattern_requires_two_distinct_owner_turns_and_valid_point(self):
        from john.reflection import distill_day

        turns = [{'role': 'user', 'text': 'Cek stok.'}] * 69 + [{'role': 'assistant', 'text': 'Siap'}]
        turns[2] = {'role': 'user', 'text': 'Cek stok gudang kedua.'}
        points = ['Rapat ditunda.', 'Cek stok.']
        for index, sources in [(1, [0, 0]), (1, [0, 1]), (1, [0, 69]), (1, [-2, 0]), (1, [0, True]),
                               (1, None), (True, [0, 2]), (2, [0, 2]), (-1, [0, 2])]:
            response = json.dumps({'episode_bullets': points,
                                   'pattern': {'bullet': index, 'source_turns': sources}})
            result = distill_day('2026-11-30', turns, [], {}, llm_call=lambda _: response)
            self.assertEqual(result['episode_bullets'], points)

    def test_long_day_keeps_pruned_highlights_separate_from_owner_corrections(self):
        from contextlib import closing
        from unittest.mock import patch
        from john.reflection import run_reflection

        stamp = self.now_dt.timestamp() - 60
        with closing(sqlite3.connect(self.state_db)) as conn:
            conn.execute("INSERT INTO sessions(id,source) VALUES ('s','whatsapp')")
            conn.executemany("INSERT INTO messages(session_id,role,content,timestamp) VALUES ('s',?,?,?)",
                             [('user' if i % 2 == 0 else 'assistant', f'Diskusi proyek {i}', stamp + i)
                              for i in range(49)])
            conn.commit()
        episodes = self.kroot / 'episodes'
        for day in range(1, 16):
            (episodes / f'2026-11-{day:02d}.md').write_text(
                f'# Ringkasan Harian - 2026-11-{day:02d}\n- Keputusan {day} token=private\n- Detail lain\n',
                encoding='utf-8')
        calls = []
        with patch.dict('os.environ', JOHN_LEARNING_ENABLED='1'):
            result = run_reflection(
                self.db, self.owner_aliases, home=self.root, now=self.now_ms,
                knowledge_root=self.kroot, state_db=self.state_db,
                llm_call=lambda payload: calls.append(payload) or json.dumps({
                    'episode_bullets': ['Menetapkan jadwal proyek.']}),
            )
        self.assertEqual(result['turns'], 49)
        self.assertEqual(result['pruned_episodes'], 2)
        self.assertEqual(len(list(episodes.glob('*.md'))), 14)
        self.assertEqual(len(calls), 1)
        self.assertNotIn('Keputusan', calls[0])
        self.assertGreaterEqual(result['learned_notes'], 1)
        learned = self.kroot / 'learned'
        self.assertFalse((learned / 'rafid_corrections.md').exists())
        highlights = (learned / 'episode_highlights.md').read_text(encoding='utf-8')
        self.assertIn('Menetapkan jadwal proyek.', highlights)
        self.assertIn('2026-11-01', highlights)
        self.assertIn('Keputusan 1 ', highlights)
        self.assertIn('Keputusan 2 ', highlights)
        self.assertNotIn('Keputusan 3 ', highlights)
        self.assertNotIn('private', highlights)
        self.assertNotIn('Detail lain', highlights)

        from john.knowledge import load_context
        owner = load_context('rafid', ['keputusan'], knowledge_root=self.kroot, include_world=True)
        self.assertIn('Keputusan 1 ', owner)
        restricted = load_context('other', ['keputusan'], knowledge_root=self.kroot,
                                  include_world=False, include_episodes=False)
        self.assertNotIn('Keputusan', restricted)

    def test_disabled_learning_prunes_without_copying_episodes(self):
        from unittest.mock import patch
        from john.reflection import run_reflection

        for day in range(1, 16):
            (self.kroot / 'episodes' / f'2026-11-{day:02d}.md').write_text('- Keputusan privat\n')
        with patch.dict('os.environ', JOHN_LEARNING_ENABLED='0'):
            result = run_reflection(self.db, self.owner_aliases, home=self.root, now=self.now_ms,
                                    knowledge_root=self.kroot, state_db=self.state_db)
        self.assertEqual(result['pruned_episodes'], 1)
        self.assertEqual(result['learned_notes'], 0)
        self.assertFalse(list((self.kroot / 'learned').glob('*.md')))

    def test_highlights_skip_inactive_and_linked_sources_and_bound_repeated_runs(self):
        from john.reflection import _save_episode_highlights

        episodes = self.kroot / 'episodes'
        (episodes / '2026-10-01.md').write_text('---\nstatus: archived\n---\n- Arsip privat\n')
        other = self.root / 'other.md'
        other.write_text('- Data luar\n')
        (episodes / '2026-10-02.md').symlink_to(other)
        for day in range(1, 15):
            (episodes / f'2026-11-{day:02d}.md').write_text(f'- Keputusan {day}\n')
        self.assertIsNone(_save_episode_highlights(self.kroot, None))
        target = self.kroot / 'learned' / 'episode_highlights.md'
        target.write_text('# Manual\n' + ''.join(
            f'- Episode 2026-09-{day:02d}: Lama {day}\n' for day in range(1, 26)))
        self.assertEqual(_save_episode_highlights(self.kroot, '2026-11-14'), target)
        self.assertIsNone(_save_episode_highlights(self.kroot, '2026-11-14'))
        text = target.read_text()
        self.assertTrue(text.startswith('# Manual\n'))
        self.assertEqual(text.count('- Episode '), 25)
        self.assertNotIn('2026-09-01', text)
        self.assertEqual(text.count('Keputusan 14'), 1)

    def test_safe_write_rejects_disallowed_categories_and_path_escape(self):
        from john.reflection import _safe_write
        with self.assertRaises(PermissionError):
            _safe_write(self.kroot, 'people', 'rafid.md', 'hack')
        with self.assertRaises(PermissionError):
            _safe_write(self.kroot, 'facts', 'secret.md', 'hack')
        with self.assertRaises(ValueError):
            _safe_write(self.kroot, 'episodes', '../facts/escape.md', 'hack')

    def test_tool_rejects_non_owner_and_groups(self):
        from john.reflection import execute_reflection
        from john.identity import Caller
        cfg = lambda k, d='': str(self.db) if k == 'JOHN_DB_PATH' else (str(self.kroot) if k == 'JOHN_KNOWLEDGE_ROOT' else d)
        non_owner = Caller(chat_id='628999@s.whatsapp.net', owner=False, aliases=('628999@s.whatsapp.net',))
        with self.assertRaises(PermissionError):
            execute_reflection('john_reflection', {'action': 'status'}, caller=non_owner, read_config=cfg)
        owner_group = Caller(chat_id='12345@g.us', owner=True, aliases=self.owner_aliases)
        with self.assertRaises(PermissionError):
            execute_reflection('john_reflection', {'action': 'status'}, caller=owner_group, read_config=cfg)

        from john.tools import execute as execute_tool
        session = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': self.owner_chat,
            'HERMES_SESSION_CHAT_TYPE': 'dm',
            'HERMES_SESSION_USER_ID': self.owner_chat,
        }
        cfg_full = lambda k, d='': (
            str(self.db) if k == 'JOHN_DB_PATH'
            else str(self.kroot) if k == 'JOHN_KNOWLEDGE_ROOT'
            else self.owner_chat if k == 'JOHN_OWNER_IDS'
            else d
        )
        raw = execute_tool('john_reflection', {'action': 'status'},
                           read_session=session.get, read_config=cfg_full)
        parsed = json.loads(raw)
        self.assertTrue(parsed['ok'])
        self.assertEqual(parsed['result']['time_wib'], '23:50')

    def test_reflection_saves_skill_draft_frozen_proposal_and_sunday_weekly_review(self):
        from john.evolution import list_proposals, list_skill_drafts
        from john.reflection import run_reflection

        # 2026-11-29 is Sunday -> triggers weekly review too
        sunday_dt = datetime(2026, 11, 29, 23, 30, tzinfo=WIB)
        sunday_ms = int(sunday_dt.timestamp() * 1000)
        sconn = sqlite3.connect(self.state_db)
        sconn.execute("INSERT INTO sessions(id,source,started_at) VALUES ('s-sun','whatsapp',?)",
                      (sunday_dt.timestamp() - 3600,))
        sconn.execute("INSERT INTO messages(session_id,role,content,timestamp) VALUES ('s-sun','user','rekap mingguan ya',?)",
                      (sunday_dt.timestamp() - 1800,))
        sconn.commit()
        sconn.close()

        def fake_reflect(_payload):
            return json.dumps({
                'episode_bullets': ['Menutup minggu dengan evaluasi deploy.'],
                'consolidated_corrections': [],
                'consolidated_preferences': [],
                'skill_draft': {
                    'slug': 'deploy-check',
                    'description': 'Cek status rilis VPS',
                    'instructions': '1. Panggil john_runtime inspect',
                },
                'core_proposal': {
                    'target_file': 'native/host/PERSONALITY.md',
                    'slug': 'brief-ack',
                    'evidence': 'Owner minta konfirmasi lebih ringkas',
                    'rationale': 'Kurangi noise di WA',
                    'suggested_change': 'Batasi konfirmasi menjadi 1 kalimat',
                },
            })

        res = run_reflection(
            self.db, self.owner_aliases, now=sunday_ms,
            knowledge_root=self.kroot, state_db=self.state_db,
            llm_call=fake_reflect,
            weekly_llm_call=lambda _p: '- Minggu produktif, 1 proposal menunggu review owner.',
        )
        self.assertEqual(res['status'], 'completed')
        self.assertEqual(res['skill_draft_saved'], 'deploy-check')
        self.assertTrue(res['core_proposal_saved'])
        self.assertEqual(res['weekly_review_status'], 'completed')
        self.assertEqual(len(list_skill_drafts(self.kroot, status='draft')), 1)
        self.assertEqual(len(list_proposals(self.kroot, status='pending')), 1)
        self.assertTrue((self.kroot / 'episodes' / 'weekly-2026-W48.md').is_file())

    def test_per_chat_daily_summary_skips_owner_dm_and_trivial_chats_and_prunes(self):
        from john.knowledge import safe_chat_key
        from john.reflection import _safe_write, run_reflection
        from john.store import Store

        now_ts = datetime(2026, 12, 3, 23, 50, tzinfo=WIB).timestamp()
        now_ms = int(now_ts * 1000)
        group_id = '12345@g.us'
        small_group = '99999@g.us'

        # Pre-seed 15 old daily summaries for group_id and an old chat_daily_log row (>7 days old)
        gkey = safe_chat_key(group_id)
        gdir = self.kroot / 'chats' / gkey
        gdir.mkdir(parents=True, exist_ok=True)
        for day in range(1, 16):
            (gdir / f'2026-11-{day:02d}.md').write_text(f'# Day {day}\n- old\n', encoding='utf-8')

        store = Store(self.db)
        try:
            store.append_chat_log(
                group_id, chat_name='HS2R', chat_type='group',
                ts=datetime(2026, 11, 20, 10, 0, tzinfo=WIB).timestamp(),
                sender='Mami', body='pesan lama harus terhapus', message_id='old-log',
            )
            # Owner DM should be skipped by per-chat summarizer (handled by episodes)
            for i in range(4):
                store.append_chat_log(
                    self.owner_chat, chat_name='Rafid', chat_type='dm',
                    ts=now_ts - 600 + i, sender='Rafid', body=f'owner msg {i}', message_id=f'own-{i}',
                )
            # Small group (<3 msgs) should be skipped
            for i in range(2):
                store.append_chat_log(
                    small_group, chat_name='Sepi', chat_type='group',
                    ts=now_ts - 500 + i, sender='Teman', body=f'halo {i}', message_id=f'sm-{i}',
                )
            # Active group (>=3 msgs) should be summarized
            for i, msg in enumerate(['Besok kumpul jam 9 pagi', 'Bawa laptop masing-masing', 'Oke siap gw bawa']):
                store.append_chat_log(
                    group_id, chat_name='InformatIEEEon', chat_type='group',
                    ts=now_ts - 300 + i * 10, sender='Teman', body=msg, message_id=f'grp-{i}',
                )
        finally:
            store.close()

        # Verify _safe_write rejects multi-level escape inside chats
        with self.assertRaises(ValueError):
            _safe_write(self.kroot, 'chats', f'{gkey}/nested/bad.md', 'nope')

        captured_chat_payloads = []

        def fake_chat_llm(payload):
            captured_chat_payloads.append(json.loads(payload))
            return json.dumps({
                'bullets': ['Kumpul besok jam 09:00 WIB \u2014 bawa laptop masing-masing.'],
            })

        res = run_reflection(
            self.db, self.owner_aliases, now=now_ms,
            knowledge_root=self.kroot, state_db=self.state_db,
            llm_call=lambda _p: self.fail('owner DM had no turns today'),
            chat_llm_call=fake_chat_llm,
        )
        self.assertEqual(res['status'], 'completed')
        self.assertEqual(res['summarized_chats'], [gkey])
        self.assertEqual(len(captured_chat_payloads), 1)
        self.assertEqual(captured_chat_payloads[0]['chat_name'], 'InformatIEEEon')
        self.assertEqual(res['pruned_chat_summaries'], 2)
        self.assertEqual(res['pruned_chat_logs'], 1)

        summary_file = gdir / '2026-12-03.md'
        self.assertTrue(summary_file.is_file())
        content = summary_file.read_text(encoding='utf-8')
        self.assertIn('Kumpul besok jam 09:00 WIB', content)
        self.assertNotIn('\u2014', content)
        self.assertFalse((self.kroot / 'chats' / safe_chat_key(small_group)).exists())
        self.assertFalse((self.kroot / 'chats' / safe_chat_key(self.owner_chat)).exists())

    def test_multi_file_compaction_isolates_oversized_files_per_folder(self):
        from john.reflection import run_reflection

        for stem in ('rafid_corrections.md', 'mami_corrections.md'):
            lines = [f'# Koreksi {stem}'] + [
                f'- [2026-11-30 10:{i:02d} WIB] {stem} aturan {i}' for i in range(28)
            ]
            (self.kroot / 'learned' / stem).write_text('\n'.join(lines) + '\n', encoding='utf-8')

        for stem in ('rafid_comm.md', 'mami_comm.md'):
            lines = [f'# Pref {stem}'] + [
                f'- [2026-11-30 11:{i:02d} WIB] {stem} pref {i}' for i in range(28)
            ]
            (self.kroot / 'preferences' / stem).write_text('\n'.join(lines) + '\n', encoding='utf-8')

        seen_per_file = []

        def fake_llm(payload_raw):
            payload = json.loads(payload_raw)
            if 'file' in payload:
                seen_per_file.append(payload['file'])
                return json.dumps({'bullets': [f"ringkas khusus {payload['file']}"]})
            return json.dumps({
                'episode_bullets': ['Kompaksi multi file aman.'],
                'consolidated_corrections': ['MERGED_CORRECTIONS_DO_NOT_USE'],
                'consolidated_preferences': ['MERGED_PREFS_DO_NOT_USE'],
            })

        res = run_reflection(
            self.db, self.owner_aliases, now=self.now_ms,
            knowledge_root=self.kroot, state_db=self.state_db, llm_call=fake_llm,
        )
        self.assertEqual(res['status'], 'completed')
        self.assertEqual(
            sorted(seen_per_file),
            [
                'learned/mami_corrections.md',
                'learned/rafid_corrections.md',
                'preferences/mami_comm.md',
                'preferences/rafid_comm.md',
            ],
        )
        for folder, fname in (
            ('learned', 'rafid_corrections.md'),
            ('learned', 'mami_corrections.md'),
            ('preferences', 'rafid_comm.md'),
            ('preferences', 'mami_comm.md'),
        ):
            text = (self.kroot / folder / fname).read_text(encoding='utf-8')
            self.assertIn(f'ringkas khusus {folder}/{fname}', text)
            self.assertNotIn('MERGED_CORRECTIONS_DO_NOT_USE', text)
            self.assertNotIn('MERGED_PREFS_DO_NOT_USE', text)

    def test_multi_file_compaction_uses_consolidated_files_dict_without_extra_calls(self):
        from john.reflection import run_reflection

        for stem in ('a_corrections.md', 'b_corrections.md'):
            lines = [f'# {stem}'] + [f'- [2026-11-30 10:{i:02d} WIB] {stem} {i}' for i in range(28)]
            (self.kroot / 'learned' / stem).write_text('\n'.join(lines) + '\n', encoding='utf-8')

        calls = []

        def fake_llm(payload_raw):
            calls.append(json.loads(payload_raw))
            return json.dumps({
                'episode_bullets': [],
                'consolidated_corrections': ['IGNORED'],
                'consolidated_preferences': [],
                'consolidated_files': {
                    'learned/a_corrections.md': ['ringkas A'],
                    'learned/b_corrections.md': ['ringkas B'],
                },
            })

        res = run_reflection(
            self.db, self.owner_aliases, now=self.now_ms,
            knowledge_root=self.kroot, state_db=self.state_db, llm_call=fake_llm,
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(sorted(res['compacted_files']), ['learned/a_corrections.md', 'learned/b_corrections.md'])
        self.assertIn('ringkas A', (self.kroot / 'learned' / 'a_corrections.md').read_text(encoding='utf-8'))
        self.assertIn('ringkas B', (self.kroot / 'learned' / 'b_corrections.md').read_text(encoding='utf-8'))

    def test_sunday_runs_weekly_review_even_without_owner_work(self):
        from john.evolution import record_commitment
        from john.reflection import run_reflection

        # 2026-12-06 is Sunday, no owner turns or today_bullets
        sunday_dt = datetime(2026, 12, 6, 23, 50, tzinfo=WIB)
        sunday_ms = int(sunday_dt.timestamp() * 1000)
        record_commitment(self.kroot, 'besok gw kirim dokumen', now=sunday_ms - 3600_000)

        res = run_reflection(
            self.db, self.owner_aliases, now=sunday_ms,
            knowledge_root=self.kroot, state_db=self.state_db,
            llm_call=lambda _p: self.fail('no owner work -> distill_day must not run'),
            weekly_llm_call=lambda _p: '- Ada 1 komitmen terbuka minggu ini.',
        )
        self.assertEqual(res['status'], 'completed')
        self.assertEqual(res['weekly_review_status'], 'completed')
        self.assertTrue((self.kroot / 'episodes' / 'weekly-2026-W49.md').is_file())

    def test_distill_day_failure_still_runs_deterministic_cleanup_and_personal_wa_purge(self):
        from john.knowledge import safe_chat_key
        from john.personal_wa import PersonalWaStore
        from john.reflection import run_reflection
        from john.store import Store

        now_dt = datetime(2026, 12, 4, 23, 50, tzinfo=WIB)
        now_sec = now_dt.timestamp()
        now_ms_val = int(now_sec * 1000)

        # Seed owner turn so distill_day runs and fails
        sconn = sqlite3.connect(self.state_db)
        sconn.execute("INSERT INTO sessions(id,source,started_at) VALUES ('s1','whatsapp',?)", (now_sec - 600,))
        sconn.execute("INSERT INTO messages(session_id,role,content,timestamp) VALUES ('s1','user','hari ini bahas arsitektur',?)", (now_sec - 300,))
        sconn.commit()
        sconn.close()

        # Seed 16 old episodes (>14) and 16 old chat summaries (>14)
        for day in range(1, 17):
            (self.kroot / 'episodes' / f'2026-11-{day:02d}.md').write_text('# Old\n- old\n', encoding='utf-8')
        chat_dir = self.kroot / 'chats' / safe_chat_key('123@g.us')
        chat_dir.mkdir(parents=True, exist_ok=True)
        for day in range(1, 17):
            (chat_dir / f'2026-11-{day:02d}.md').write_text('# Old chat\n- old\n', encoding='utf-8')

        # Seed old chat_daily_log (>7 days)
        store = Store(self.db)
        try:
            store.append_chat_log(
                '123@g.us', chat_name='Grup', chat_type='group',
                ts=datetime(2026, 11, 20, 10, 0, tzinfo=WIB).timestamp(),
                sender='Teman', body='pesan lama', message_id='old-1',
            )
        finally:
            store.close()

        # Seed >7-day old message in personal_wa.db (isolated under self.root/personal-wa)
        pwa_dir = self.root / 'personal-wa'
        pwa = PersonalWaStore(pwa_dir / 'personal_wa.db')
        try:
            with pwa.db:
                pwa.db.execute(
                    '''INSERT INTO messages
                       (chat_id, message_id, sender_name, sender_jid, from_me, ts, body, quoted_body, media_kind, media_hint, processed_at)
                       VALUES ('999@s.whatsapp.net', 'stale-1', 'Budi', '999@s.whatsapp.net', 0, ?, 'lama 9 hari', '', '', '', ?)''',
                    (now_sec - 9 * 86400, now_sec - 9 * 86400),
                )
        finally:
            pwa.close()

        def failing_llm(_payload):
            raise RuntimeError('502 Bad Gateway')

        res = run_reflection(
            self.db, self.owner_aliases, now=now_ms_val,
            knowledge_root=self.kroot, state_db=self.state_db,
            personal_wa_dir=pwa_dir, llm_call=failing_llm,
        )
        self.assertEqual(res['status'], 'failed')
        self.assertEqual(res['error'], 'REFLECTION_LLM_FAILED')
        self.assertEqual(res['owner_llm_error'], 'REFLECTION_LLM_FAILED')
        self.assertEqual(res['pruned_episodes'], 2)
        self.assertEqual(res['pruned_chat_summaries'], 2)
        self.assertEqual(res['pruned_chat_logs'], 1)
        self.assertEqual(res['pruned_personal_messages'], 1)

    def test_upsert_reflection_job_uses_update_and_deduplicates(self):
        from john.reflection import JOB_NAME, SCRIPT_NAME, _upsert_reflection_job

        calls = []

        def fake_dispatch(tool, payload):
            self.assertEqual(tool, 'cronjob_manage')
            action = payload.get('action')
            if action in {'edit', 'create'}:
                raise AssertionError(f'unexpected cron action: {action}')
            calls.append(dict(payload))
            if action == 'list':
                return json.dumps({
                    'jobs': [
                        {'id': 'r1', 'name': JOB_NAME},
                        {'id': 'r2', 'name': JOB_NAME},
                        {'id': 'other', 'name': 'john.other'},
                    ]
                })
            return json.dumps({'success': True})

        job_id = _upsert_reflection_job('30 23 * * *', 'r-old', SCRIPT_NAME, fake_dispatch)
        self.assertEqual(job_id, 'r1')
        self.assertEqual([c['action'] for c in calls], ['list', 'remove', 'update', 'resume'])
        self.assertEqual(calls[1]['job_id'], 'r2')
        self.assertEqual(calls[2], {
            'action': 'update',
            'job_id': 'r1',
            'schedule': '30 23 * * *',
            'script': SCRIPT_NAME,
            'deliver': 'local',
            'no_agent': True,
        })
        self.assertEqual(calls[3]['job_id'], 'r1')

    def test_run_reflection_uses_profile_env_api_key_when_env_stripped(self):
        import os
        from unittest.mock import patch
        from john.reflection import run_reflection

        profile_dir = self.root / 'owner-profile'
        profile_dir.mkdir(parents=True)
        (profile_dir / '.env').write_text('OPENAI_API_KEY="sk-reflection-profile"\n', encoding='utf-8')

        conn = sqlite3.connect(self.state_db)
        conn.execute("INSERT INTO sessions(id, source) VALUES ('s1', 'whatsapp')")
        conn.execute("INSERT INTO messages(session_id, role, content, timestamp) VALUES ('s1', 'user', 'catat progres', ?)",
                     (self.now_ms,))
        conn.commit()
        conn.close()

        captured = {}

        def fake_distill(today_str, turns, today_bullets, oversized, **kwargs):
            captured['api_key'] = kwargs.get('api_key')
            return {
                'episode_bullets': ['Tes pakai .env profil.'],
                'consolidated_corrections': [],
                'consolidated_preferences': [],
                'consolidated_files': {},
                'skill_draft': None,
                'core_proposal': None,
            }

        with patch.dict(os.environ, {}, clear=True), patch('john.reflection.distill_day', side_effect=fake_distill):
            res = run_reflection(
                self.db, self.owner_aliases, now=self.now_ms,
                home=profile_dir, knowledge_root=self.kroot, state_db=self.state_db,
            )

        self.assertEqual(res['status'], 'completed')
        self.assertEqual(captured.get('api_key'), 'sk-reflection-profile')

    def test_call_reflection_llm_injects_json_word_and_rejects_empty_response(self):
        from unittest.mock import MagicMock, patch
        from john.reflection import _call_reflection_llm

        sent_bodies = []

        class _FakeResp:
            def __init__(self, payload):
                self._payload = payload

            def read(self, _n=-1):
                return json.dumps(self._payload).encode('utf-8')

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_open(req, timeout=0):
            sent_bodies.append(json.loads(req.data.decode('utf-8')))
            if len(sent_bodies) == 1:
                return _FakeResp({'choices': [{'message': {'content': '{"bullets": ["ok"]}'}}]})
            return _FakeResp({'choices': [{'message': {'content': ''}}]})

        fake_opener = MagicMock(open=fake_open)
        with patch('urllib.request.build_opener', return_value=fake_opener):
            out = _call_reflection_llm('{"messages": ["tes"]}')
            self.assertEqual(out, '{"bullets": ["ok"]}')
            self.assertIn('json', sent_bodies[0]['messages'][1]['content'].casefold())
            with self.assertRaises(ValueError):
                _call_reflection_llm('{"messages": ["tes"]}')

    def test_failed_chat_summaries_report_failure_and_post_midnight_targets_yesterday(self):
        from john.knowledge import load_context
        from john.reflection import prune_old_episodes, run_reflection
        from john.store import Store

        store = Store(self.db)
        try:
            for i in range(4):
                store.append_chat_log(
                    '12345@g.us', chat_name='InformatIEEEon', chat_type='group',
                    ts=datetime(2026, 12, 3, 18, i, tzinfo=WIB).timestamp(),
                    sender='Teman', body=f'diskusi proyek ke-{i}', message_id=f'f-{i}',
                )
        finally:
            store.close()

        # 1. Failing chat LLM must report failed status and failed_chats, never silent completed/idle
        dec3_ms = int(datetime(2026, 12, 3, 23, 50, tzinfo=WIB).timestamp() * 1000)
        fail_res = run_reflection(
            self.db, self.owner_aliases, now=dec3_ms,
            knowledge_root=self.kroot, state_db=self.state_db,
            chat_llm_call=lambda _p: (_ for _ in ()).throw(RuntimeError('HTTP 502')),
        )
        self.assertEqual(fail_res['status'], 'failed')
        self.assertEqual(len(fail_res['failed_chats']), 1)
        self.assertEqual(fail_res['failed_chats'][0]['error_type'], 'RuntimeError')

        # 2. Post-midnight run (00:15 WIB Dec 4) targets Dec 3 and summarizes it cleanly
        dec4_early_ms = int(datetime(2026, 12, 4, 0, 15, tzinfo=WIB).timestamp() * 1000)
        ok_res = run_reflection(
            self.db, self.owner_aliases, now=dec4_early_ms,
            knowledge_root=self.kroot, state_db=self.state_db,
            chat_llm_call=lambda _p: json.dumps({'bullets': ['Sepakat tes jawab masuk.']}),
        )
        self.assertEqual(ok_res['status'], 'completed')
        self.assertEqual(len(ok_res['summarized_chats']), 1)

        # 3. Weekly reviews are loaded into owner episode context and pruned beyond 8 weeks
        for wk in range(1, 11):
            (self.kroot / 'episodes' / f'weekly-2026-W{wk:02d}.md').write_text(
                f'# Review W{wk:02d}\n- highlight minggu {wk}\n', encoding='utf-8'
            )
        removed = prune_old_episodes(self.kroot)
        self.assertEqual(removed, 2)
        ctx = load_context('rafid', knowledge_root=self.kroot, include_episodes=True)
        self.assertIn('highlight minggu 10', ctx)
        self.assertNotIn('highlight minggu 1\n', ctx)


if __name__ == '__main__':
    unittest.main()
