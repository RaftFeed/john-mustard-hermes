import sqlite3
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))

from john.email_store import EmailStore
from john.identity import Caller
from john.proactive import (
    DEFAULT_FOLLOW_UP_SECONDS,
    answer_prompt,
    collect_proactive_signals,
    detect_cross_source_conflicts,
    dismiss_prompt,
    due_for_followup,
    ensure_proactive_tables,
    execute_proactive,
    list_open_prompts,
    pick_followup_phrase,
    record_prompt,
    render_owner_dm_proactive_context,
    scan_pending_confirmations,
    snooze_prompt,
)
from john.store import Store, now_ms


class ProactiveEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.bot_db = self.root / 'bot.db'
        conn = sqlite3.connect(self.bot_db)
        conn.executescript('''
            CREATE TABLE todos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT, task TEXT, deadline INTEGER, tag TEXT,
                category TEXT, assignee TEXT, description TEXT,
                done INTEGER DEFAULT 0, reminded INTEGER DEFAULT 0,
                deleted_at INTEGER, created_at INTEGER
            );
            CREATE TABLE notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT, key TEXT, content TEXT, updated_at INTEGER
            );
            CREATE TABLE reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT, message TEXT, remind_at INTEGER, event_at INTEGER,
                task_type TEXT, status TEXT DEFAULT 'pending',
                recurrence TEXT, deleted_at INTEGER
            );
            CREATE TABLE contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT, phone TEXT, role TEXT, relationship TEXT, notes TEXT
            );
            CREATE TABLE bot_settings (
                key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER
            );
            CREATE TABLE logbook_books (id INTEGER PRIMARY KEY, name TEXT, spreadsheet_id TEXT);
            CREATE TABLE logbook_entries (id INTEGER PRIMARY KEY, book_id INTEGER);
        ''')
        conn.commit()
        conn.close()
        self.store = Store(str(self.bot_db))
        ensure_proactive_tables(self.store.db)
        self.owner_id = '6281234567890@s.whatsapp.net'
        self.owner = Caller(
            chat_id=self.owner_id,
            aliases=(self.owner_id,),
            owner=True,
        )

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_pending_wa_summary_keeps_id_internal(self):
        from john.personal_wa_triage import ensure_personal_wa_bot_tables

        ensure_personal_wa_bot_tables(self.store.db)
        self.store.db.execute(
            "INSERT INTO personal_wa_pending "
            "(id, source_chat_id, source_chat_name, source_snippet, proposed_action_json, created_at) "
            "VALUES (23, 'group@g.us', 'Tim (Asah)', 'Logbook udah?', '{}', ?)",
            (now_ms(),),
        )
        signal, = scan_pending_confirmations(self.store)
        self.assertEqual(signal['summary'], 'Tim (Asah): Logbook udah?')
        self.assertEqual(signal['ref_ids'], {'personal_wa_pending_id': 23})
        self.assertEqual(signal['fingerprint'], 'proactive:wa_pending:23')

        self.store.db.execute("UPDATE personal_wa_pending SET source_chat_name = '' WHERE id = 23")
        unnamed, = scan_pending_confirmations(self.store)
        self.assertEqual(unnamed['summary'], 'WhatsApp: Logbook udah?')

    def test_prompt_lifecycle_and_4_to_6h_followup(self):
        base = now_ms()
        pid = record_prompt(
            self.store,
            source_kind='overdue_check',
            ref_ids={'todo_id': 7},
            summary="tugas 'Makalah'",
            now_ts=base,
            followup_seconds=DEFAULT_FOLLOW_UP_SECONDS,
        )
        self.assertEqual(len(list_open_prompts(self.store)), 1)
        self.assertEqual(due_for_followup(self.store, now_ts=base + 3600 * 1000), [])
        due = due_for_followup(self.store, now_ts=base + 5 * 3600 * 1000 + 1000)
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0]['id'], pid)

        ctx = render_owner_dm_proactive_context(self.store)
        self.assertIn(f'prompt_id={pid}', ctx)

        snooze_prompt(self.store, pid, minutes=120, now_ts=base)
        self.assertEqual(list_open_prompts(self.store), [])
        self.assertEqual(len(list_open_prompts(self.store, include_snoozed=True)), 1)

        answer_prompt(self.store, pid, note='udah beres')
        self.assertEqual(list_open_prompts(self.store, include_snoozed=True), [])

        pid2 = record_prompt(self.store, source_kind='open_loop', summary='topik riset', now_ts=base)
        dismiss_prompt(self.store, pid2)
        self.assertEqual(list_open_prompts(self.store), [])

    def test_resolved_checkin_is_not_asked_again(self):
        now = now_ms()
        self.store.db.execute(
            'INSERT INTO todos(chat_id, task, done, created_at) VALUES(?, ?, 0, ?)',
            ('owner-fixture', 'Repasta laptop', now - 3 * 86400_000))
        self.store.db.commit()

        def asked(at=now):
            return [s for s in collect_proactive_signals(self.store, ['owner-fixture'], now_ts=at)
                    if s.get('source_kind') == 'undated_todo']

        item, = asked()
        ident = record_prompt(self.store, source_kind='undated_todo', ref_ids=item['ref_ids'],
                              summary=item['summary'], fingerprint=item['fingerprint'], now_ts=now)
        self.assertEqual(len(asked()), 1)
        snooze_prompt(self.store, ident, minutes=60, now_ts=now)
        self.assertEqual(asked(), [])
        self.assertTrue(asked(now + 61 * 60_000))
        answer_prompt(self.store, ident)
        self.assertEqual(asked(now + 30 * 86400_000), [])

    def test_followup_variation_has_no_em_or_en_dash(self):
        p0 = pick_followup_phrase(0, 'overdue_check', 'tugas X')
        p1 = pick_followup_phrase(1, 'overdue_check', 'tugas X')
        self.assertNotEqual(p0, p1)
        self.assertNotIn('\u2014', p0 + p1)
        self.assertNotIn('\u2013', p0 + p1)
        self.assertIn('Lord Rafid', p0)

    def test_cross_source_conflict_and_meeting_link_gap(self):
        base = now_ms()
        with self.store.db:
            self.store.db.execute(
                "INSERT INTO reminders (chat_id, message, remind_at, event_at, task_type, status) "
                "VALUES (?, 'Rapat Bem', ?, ?, 'event', 'pending')",
                (self.owner_id, base + 3600 * 1000, base + 7200 * 1000),
            )
            self.store.db.execute(
                "INSERT INTO reminders (chat_id, message, remind_at, event_at, task_type, status) "
                "VALUES (?, 'Diskusi Skripsi', ?, ?, 'event', 'pending')",
                (self.owner_id, base + 3600 * 1000, base + 7200 * 1000 + 10 * 60 * 1000),
            )
        email_store = EmailStore(self.root / 'email.db')
        try:
            acc = email_store.upsert_account(label='ipb_campus', provider='imap', email_address='rafid@apps.ipb.ac.id')
            email_store.insert_message(
                account_id=acc['id'],
                message_id='m-skripsi-1',
                subject='Link Diskusi Skripsi',
                body_text='Silakan gabung di https://meet.google.com/skr-ipsi-123',
                received_at=base,
            )
            conflicts = detect_cross_source_conflicts(
                self.store, (self.owner_id,), email_store=email_store, now_ts=base
            )
            fps = [c['fingerprint'] for c in conflicts]
            self.assertTrue(any(fp.startswith('proactive:clash:') for fp in fps))
            self.assertTrue(any(fp.startswith('proactive:gap_link:') for fp in fps))
        finally:
            email_store.close()

    def test_collect_signals_and_owner_dm_tool_guard(self):
        base = now_ms()
        with self.store.db:
            self.store.db.execute(
                "INSERT INTO todos (chat_id, task, done, created_at, deadline) VALUES (?, 'Submit Lab', 0, ?, ?)",
                (self.owner_id, base - 2 * 86400 * 1000, base - 3600 * 1000),
            )
        sigs = collect_proactive_signals(self.store, (self.owner_id,), now_ts=base)
        self.assertTrue(any(s.get('source_kind') == 'overdue_check' for s in sigs))

        group_caller = Caller(
            chat_id='9999@g.us',
            aliases=(self.owner_id,),
            owner=True,
        )
        with self.assertRaises(PermissionError):
            execute_proactive(
                'john_proactive',
                {'action': 'list_open'},
                caller=group_caller,
                read_config=lambda k, d='': str(self.bot_db) if k == 'JOHN_DB_PATH' else d,
            )

    def test_scan_open_loops_uses_evolution_due_commitments(self):
        from unittest.mock import patch
        fake_due = [{'id': 'cm-1', 'text': 'Kirim draft ke dosen', 'created_wib': '2026-12-20 10:00 WIB', 'stale': False}]
        with patch('john.evolution.due_commitments', return_value=fake_due):
            sigs = collect_proactive_signals(
                self.store, (self.owner_id,), knowledge_root=self.root / 'knowledge', now_ts=now_ms()
            )
        self.assertTrue(any('Kirim draft ke dosen' in s.get('summary', '') for s in sigs))

    def test_heartbeat_followup_bumps_existing_prompt_without_duplicate(self):
        from datetime import datetime, timedelta, timezone
        from john.heartbeat import run_heartbeat

        wib = timezone(timedelta(hours=7))
        now_dt = datetime(2026, 12, 22, 15, 0, tzinfo=wib)
        now_ms_val = int(now_dt.timestamp() * 1000)

        self.store.set_setting('john_heartbeat_chat', self.owner_id)
        self.store.set_setting('owner_ids_cache', self.owner_id)

        orig_id = record_prompt(
            self.store,
            source_kind='overdue_check',
            ref_ids={'todo_id': 42},
            summary="tugas 'Makalah'",
            fingerprint='proactive:overdue:42',
            now_ts=now_ms_val - 6 * 3600 * 1000,
        )
        old_row = self.store.db.execute(
            'SELECT ask_count, follow_up_after FROM proactive_prompts WHERE id = ?', (orig_id,)
        ).fetchone()

        sent = []
        res = run_heartbeat(
            str(self.bot_db),
            (self.owner_id,),
            now=now_ms_val,
            home=self.root / 'home',
            knowledge_root=self.root / 'knowledge',
            llm_call=lambda s, u: '{"decision":"notify","message":"Lord Rafid, cek tugas Makalah?"}',
            send_fn=lambda target, msg: (sent.append((target, msg)) or True),
            urgent_only=False,
        )
        self.assertEqual(res['status'], 'sent')
        all_rows = self.store.db.execute('SELECT * FROM proactive_prompts').fetchall()
        self.assertEqual(len(all_rows), 1)
        updated = all_rows[0]
        self.assertEqual(updated['id'], orig_id)
        self.assertEqual(updated['ask_count'], old_row['ask_count'] + 1)
        self.assertGreater(updated['follow_up_after'], now_ms_val)
        self.assertIn('"todo_id": 42', updated['ref_ids_json'])

    @patch.dict('os.environ', JOHN_HEARTBEAT_INFO_ALERTS='true')
    def test_heartbeat_urgent_email_alert_and_records_proactive_prompts(self):
        from datetime import datetime, timedelta, timezone
        from john.email_triage import ensure_email_bot_tables
        from john.heartbeat import run_heartbeat

        wib = timezone(timedelta(hours=7))
        now_dt = datetime(2026, 12, 22, 10, 0, tzinfo=wib)
        now_ms_val = int(now_dt.timestamp() * 1000)

        ensure_email_bot_tables(self.store.db)
        self.store.set_setting('john_heartbeat_chat', self.owner_id)
        self.store.set_setting('owner_ids_cache', self.owner_id)

        with self.store.db:
            cur = self.store.db.execute(
                "INSERT INTO email_alerts (account_label, source_message_id, sender_name, sender_email, "
                "title, detail, source_snippet, confidence, status, created_at) "
                "VALUES ('ipb_campus', 'em-u1', 'Dosen', 'dosen@apps.ipb.ac.id', "
                "'Kelas Pindah', 'Zoom https://zoom.us/j/111222', 'Kelas pindah', 0.9, 'unread', ?)",
                (now_ms_val - 60_000,),
            )
            alert_id = int(cur.lastrowid)

        sent = []
        urgent_res = run_heartbeat(
            str(self.bot_db),
            (self.owner_id,),
            now=now_ms_val,
            home=self.root / 'home',
            knowledge_root=self.root / 'knowledge',
            send_fn=lambda target, msg: (sent.append((target, msg)) or True),
            urgent_only=True,
        )
        self.assertEqual(urgent_res['status'], 'sent')
        self.assertEqual(len(sent), 1)
        self.assertIn('Kelas Pindah', sent[0][1])
        row = self.store.db.execute('SELECT status FROM email_alerts WHERE id = ?', (alert_id,)).fetchone()
        self.assertEqual(row['status'], 'sent')

        # Ordinary heartbeat should record proactive_prompts when delivering proactive_* signals
        with self.store.db:
            self.store.db.execute(
                "INSERT INTO todos (chat_id, task, done, created_at, deadline) VALUES (?, 'Revisi Bab 2', 0, ?, ?)",
                (self.owner_id, now_ms_val - 2 * 86400 * 1000, now_ms_val - 3600 * 1000),
            )
        ord_res = run_heartbeat(
            str(self.bot_db),
            (self.owner_id,),
            now=now_ms_val + 60_000,
            home=self.root / 'home',
            knowledge_root=self.root / 'knowledge',
            llm_call=lambda s, u: '{"decision":"notify","message":"Lord Rafid, cek Revisi Bab 2 udah beres?"}',
            send_fn=lambda target, msg: (sent.append((target, msg)) or True),
            urgent_only=False,
        )
        self.assertEqual(ord_res['status'], 'sent')
        open_prompts = list_open_prompts(self.store)
        self.assertTrue(len(open_prompts) >= 1)
        self.assertTrue(any('Revisi Bab 2' in p['summary'] for p in open_prompts))

    def test_collect_signals_deduplicates_overdue_todo_while_keeping_net_new_proactive(self):
        from john.heartbeat import collect_signals

        base = now_ms()
        with self.store.db:
            cur = self.store.db.execute(
                "INSERT INTO todos (chat_id, task, done, created_at, deadline) VALUES (?, 'Overdue A', 0, ?, ?)",
                (self.owner_id, base - 2 * 86400 * 1000, base - 3600 * 1000),
            )
            overdue_id = int(cur.lastrowid)
            cur = self.store.db.execute(
                "INSERT INTO todos (chat_id, task, done, created_at, deadline) VALUES (?, 'Undated B', 0, ?, NULL)",
                (self.owner_id, base - 2 * 86400 * 1000),
            )
            undated_id = int(cur.lastrowid)

        sigs = collect_signals(
            self.store,
            (self.owner_id,),
            now=base,
            home=self.root / 'home',
            knowledge_root=self.root / 'knowledge',
        )
        overdue_primary = [s for s in sigs if s.get('kind') == 'todo_overdue' and s.get('id') == overdue_id]
        overdue_dup = [
            s for s in sigs
            if s.get('kind') == 'proactive_checkin'
            and s.get('source_kind') == 'overdue_check'
            and (s.get('ref_ids') or {}).get('todo_id') == overdue_id
        ]
        undated_proactive = [
            s for s in sigs
            if s.get('kind') == 'proactive_checkin'
            and s.get('source_kind') == 'undated_todo'
            and (s.get('ref_ids') or {}).get('todo_id') == undated_id
        ]
        self.assertEqual(len(overdue_primary), 1)
        self.assertEqual(overdue_dup, [])
        self.assertEqual(len(undated_proactive), 1)


if __name__ == '__main__':
    unittest.main()
