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


def _init_workflow_db(wf_path):
    conn = sqlite3.connect(wf_path)
    conn.executescript('''
        CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT, body TEXT);
        CREATE TABLE john_workflow (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id TEXT, origin TEXT, request_key TEXT, state TEXT,
            stage TEXT, token TEXT, unit TEXT, evidence TEXT,
            steering TEXT, attempt INTEGER, fingerprint TEXT,
            stagnant INTEGER, updated REAL
        );
    ''')
    conn.commit()
    conn.close()


class HeartbeatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / 'john.db'
        self.wf_db = self.root / 'john-workflow.db'
        self.kroot = self.root / 'knowledge'
        for sub in ('people', 'facts', 'preferences', 'tools', 'world', 'learned', 'episodes'):
            (self.kroot / sub).mkdir(parents=True)
        _init_business_db(self.db)
        _init_workflow_db(self.wf_db)
        self.owner_chat = '628111@s.whatsapp.net'
        self.owner_aliases = (self.owner_chat, '628111', '628111@c.us')
        # 2026-11-30 14:00 WIB (active hours)
        self.now_dt = datetime(2026, 11, 30, 14, 0, tzinfo=WIB)
        self.now_ms = int(self.now_dt.timestamp() * 1000)
        self.now_sec = self.now_dt.timestamp()

    def tearDown(self):
        self.tmp.cleanup()

    def test_quiet_hours_boundaries(self):
        from john.heartbeat import is_quiet_hours
        self.assertTrue(is_quiet_hours(datetime(2026, 11, 30, 7, 59, tzinfo=WIB)))
        self.assertFalse(is_quiet_hours(datetime(2026, 11, 30, 8, 0, tzinfo=WIB)))
        self.assertFalse(is_quiet_hours(datetime(2026, 11, 30, 20, 59, tzinfo=WIB)))
        self.assertTrue(is_quiet_hours(datetime(2026, 11, 30, 21, 0, tzinfo=WIB)))
        self.assertTrue(is_quiet_hours(datetime(2026, 11, 30, 2, 0, tzinfo=WIB)))

    def test_validate_loopback_url_blocks_external_hosts(self):
        from john.heartbeat import _validate_loopback_url
        self.assertTrue(_validate_loopback_url('http://localhost:20128/v1/chat/completions'))
        self.assertTrue(_validate_loopback_url('http://127.0.0.1:20128/v1/chat/completions'))
        with self.assertRaises(ValueError):
            _validate_loopback_url('https://evil.example.com/v1/chat/completions')
        with self.assertRaises(ValueError):
            _validate_loopback_url('http://169.254.169.254/latest/meta-data/')

    def test_all_four_sensors_collect_only_scoped_actionable_signals(self):
        from john.heartbeat import collect_signals
        from john.store import Store

        conn = sqlite3.connect(self.db)
        # 1. Overdue & urgent todos (plus noise: done, far future, other user)
        conn.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                     (self.owner_chat, 'Submit proposal', self.now_ms - 3600_000))
        conn.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                     (self.owner_chat, 'Review PR', self.now_ms + 10 * 3600_000))
        conn.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                     (self.owner_chat, 'Far task', self.now_ms + 48 * 3600_000))
        conn.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,1)',
                     (self.owner_chat, 'Done task', self.now_ms - 1000))
        conn.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                     ('999@g.us', 'Group task', self.now_ms - 1000))
        # 2. Events: 4.5h ahead (should match 3-6h prep), 1.5h ahead (H-1 territory, skip), plain reminder (skip)
        conn.execute("INSERT INTO reminders(chat_id,message,event_at,task_type,status) VALUES (?,?,?,'acara','pending')",
                     (self.owner_chat, 'Rapat lab', self.now_ms + int(4.5 * 3600_000)))
        conn.execute("INSERT INTO reminders(chat_id,message,event_at,task_type,status) VALUES (?,?,?,'acara','pending')",
                     (self.owner_chat, 'Imminent', self.now_ms + int(1.5 * 3600_000)))
        conn.execute("INSERT INTO reminders(chat_id,message,event_at,task_type,status) VALUES (?,?,?,'reminder','pending')",
                     (self.owner_chat, 'Plain', self.now_ms + int(4.5 * 3600_000)))
        # 3. Logbook dirty + sync error
        conn.execute("INSERT INTO bot_settings(key,value,updated_at) VALUES ('logbook_dirty','1',1)")
        conn.execute("INSERT INTO bot_settings(key,value,updated_at) VALUES ('logbook_sync_error','Sheets 401',1)")
        # 4. Hygiene: 1 unsynced contact + 1 unsynced owner note
        conn.execute("INSERT INTO contacts(name,phone,role) VALUES ('Budi','628222','teman')")
        conn.execute("INSERT INTO notes(chat_id,key,content,updated_at) VALUES (?,'catatan_skripsi','bab 3',1)",
                     (self.owner_chat,))
        conn.commit()
        conn.close()

        # Bloated learned file (>30 bullets)
        bloated = '# Koreksi\n' + '\n'.join(f'- [2026-11-30 10:00 WIB] item {i}' for i in range(32)) + '\n'
        (self.kroot / 'learned' / 'rafid_corrections.md').write_text(bloated, encoding='utf-8')

        # Stalled workflow job
        wconn = sqlite3.connect(self.wf_db)
        wconn.execute("INSERT INTO tasks(id,title,body) VALUES ('t1','Fix deploy','body')")
        wconn.execute(
            "INSERT INTO john_workflow(task_id,origin,request_key,state,stage,stagnant,updated) "
            "VALUES ('t1',?, 'k1','blocked','engineering',1,?)",
            (self.owner_chat, self.now_sec - 100),
        )
        # Waiting for the owner's release is not a stall.
        wconn.execute("INSERT INTO tasks(id,title,body) VALUES ('t2','Retest','body')")
        wconn.execute(
            "INSERT INTO john_workflow(task_id,origin,request_key,state,stage,stagnant,updated) "
            "VALUES ('t2',?, 'k2','blocked','retest_pending',0,?)",
            (self.owner_chat, self.now_sec - 100),
        )
        wconn.commit()
        wconn.close()

        store = Store(self.db)
        try:
            signals = collect_signals(store, self.owner_aliases, now=self.now_ms,
                                      workflow_db=self.wf_db, knowledge_root=self.kroot)
        finally:
            store.close()

        kinds = [s['kind'] for s in signals]
        self.assertIn('todo_overdue', kinds)
        self.assertIn('todo_urgent', kinds)
        self.assertIn('event_prep', kinds)
        self.assertIn('logbook_dirty', kinds)
        self.assertIn('workflow_stalled', kinds)
        self.assertEqual([s['task_id'] for s in signals if s['kind'] == 'workflow_stalled'], ['t1'])
        self.assertIn('memory_hygiene', kinds)
        # Group task & done task excluded
        titles = [s.get('title', '') for s in signals]
        self.assertNotIn('Group task', titles)
        self.assertNotIn('Done task', titles)
        self.assertNotIn('Imminent', titles)

    def test_unfinished_workflow_digest_respects_delivery_windows(self):
        from contextlib import closing
        from unittest.mock import patch
        from john.heartbeat import run_heartbeat
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO bot_settings VALUES ('john_heartbeat_chat',?,1)", (self.owner_chat,))
        with closing(sqlite3.connect(self.wf_db)) as db, db:
            for index, (state, stage, age) in enumerate([
                ('blocked', 'private-token', 1), ('queued', '', 1900), ('running', '', 1),
                ('blocked', 'network_retry_pending', 1), ('blocked', 'retest_pending', 1900),
                ('awaiting_plan', '', 1), ('publishing', '', 1900), ('deploying', '', 1900),
                ('blocked', 'network_retry_pending', 200),
            ]):
                db.execute('INSERT INTO john_workflow(task_id,origin,state,stage,updated,evidence) VALUES (?,?,?,?,?,?)',
                           (f't_{index}', self.owner_chat, state, stage, self.now_sec-age,
                            json.dumps({'network_retry_at': self.now_sec-age+120, 'publish_error': 'private-token'})))
        sent = []
        def tick(hours):
            return run_heartbeat(self.db, self.owner_aliases, now=self.now_ms+hours*3600000,
                                 workflow_db=self.wf_db, knowledge_root=self.kroot,
                                 llm_call=lambda *_: self.fail('unexpected triage'),
                                 send_fn=lambda _, msg: sent.append(msg) or True)['status']
        with patch('john.heartbeat._owner_active_recently', return_value=True):
            self.assertEqual(tick(0), 'deferred_active_chat')
        self.assertEqual(tick(0), 'sent')
        for index in (0, 1, 4, 5, 6, 7, 8):
            self.assertIn(f't_{index}', sent[0])
        for text in ('private-token', 't_2', 't_3'):
            self.assertNotIn(text, sent[0])
        self.assertEqual(tick(1), 'sent')
        self.assertNotIn('t_0', sent[1])
        self.assertEqual(tick(2), 'quiet')
        self.assertEqual(tick(6), 'sent')
        self.assertEqual(tick(7), 'quiet_hours')

    def test_zero_signals_spends_zero_llm_calls(self):
        from john.heartbeat import run_heartbeat
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO bot_settings(key,value,updated_at) VALUES ('john_heartbeat_chat',?,1)",
                     (self.owner_chat,))
        conn.commit()
        conn.close()

        llm_calls = []
        sent = []
        res = run_heartbeat(
            self.db, self.owner_aliases, now=self.now_ms,
            knowledge_root=self.kroot, workflow_db=self.wf_db,
            llm_call=lambda s, u: llm_calls.append(u) or 'ping',
            send_fn=lambda t, m: sent.append((t, m)) or True,
        )
        self.assertEqual(res['status'], 'quiet')
        self.assertEqual(llm_calls, [])
        self.assertEqual(sent, [])

    def test_heartbeat_ok_suppresses_send_and_leaves_cooldown_clean(self):
        from john.heartbeat import run_heartbeat
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO bot_settings(key,value,updated_at) VALUES ('john_heartbeat_chat',?,1)",
                     (self.owner_chat,))
        conn.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                     (self.owner_chat, 'Minor task', self.now_ms - 1000))
        conn.commit()
        conn.close()

        sent = []
        res = run_heartbeat(
            self.db, self.owner_aliases, now=self.now_ms,
            knowledge_root=self.kroot, workflow_db=self.wf_db,
            llm_call=lambda s, u: 'HEARTBEAT_OK',
            send_fn=lambda t, m: sent.append((t, m)) or True,
        )
        self.assertEqual(res['status'], 'suppressed')
        self.assertEqual(sent, [])

    def test_send_updates_cooldown_sanitizes_em_dash_and_blocks_uncertain_replay(self):
        from john.heartbeat import run_heartbeat
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO bot_settings(key,value,updated_at) VALUES ('john_heartbeat_chat',?,1)",
                     (self.owner_chat,))
        conn.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                     (self.owner_chat, 'Submit laporan', self.now_ms - 5000))
        conn.commit()
        conn.close()

        sent = []
        res1 = run_heartbeat(
            self.db, self.owner_aliases, now=self.now_ms,
            knowledge_root=self.kroot, workflow_db=self.wf_db,
            llm_call=lambda s, u: 'Lord \u2014 Submit laporan udah lewat deadline, mau reschedule?',
            send_fn=lambda t, m: sent.append((t, m)) or True,
        )
        self.assertEqual(res1['status'], 'sent')
        self.assertEqual(len(sent), 1)
        self.assertNotIn('\u2014', sent[0][1])

        # 3 hours later: same overdue todo is still inside 12h cooldown -> 0 LLM calls
        llm_calls = []
        res2 = run_heartbeat(
            self.db, self.owner_aliases, now=self.now_ms + 3 * 3600_000,
            knowledge_root=self.kroot, workflow_db=self.wf_db,
            llm_call=lambda s, u: llm_calls.append(u) or 'ping',
            send_fn=lambda t, m: sent.append((t, m)) or True,
        )
        self.assertEqual(res2['status'], 'quiet')
        self.assertEqual(llm_calls, [])

        # Simulate failed/uncertain send on next day -> subsequent retry in same hour is blocked
        next_day_ms = self.now_ms + 24 * 3600_000
        res3 = run_heartbeat(
            self.db, self.owner_aliases, now=next_day_ms,
            knowledge_root=self.kroot, workflow_db=self.wf_db,
            llm_call=lambda s, u: 'Lord, masih lewat deadline.',
            send_fn=lambda t, m: False,
        )
        self.assertEqual(res3['status'], 'failed')
        res4 = run_heartbeat(
            self.db, self.owner_aliases, now=next_day_ms + 60_000,
            knowledge_root=self.kroot, workflow_db=self.wf_db,
            llm_call=lambda s, u: 'Lord, masih lewat deadline.',
            send_fn=lambda t, m: True,
        )
        self.assertEqual(res4['status'], 'blocked')
        self.assertEqual(res4['error'], 'SEND_OUTCOME_UNKNOWN')

    def test_tool_rejects_non_owner_and_groups(self):
        from john.heartbeat import execute_heartbeat
        from john.identity import Caller

        cfg = lambda k, d='': str(self.db) if k == 'JOHN_DB_PATH' else (str(self.kroot) if k == 'JOHN_KNOWLEDGE_ROOT' else d)
        non_owner = Caller(chat_id='628999@s.whatsapp.net', owner=False, aliases=('628999@s.whatsapp.net',))
        with self.assertRaises(PermissionError):
            execute_heartbeat('john_heartbeat', {'action': 'status'}, caller=non_owner, read_config=cfg)

        owner_in_group = Caller(chat_id='12345@g.us', owner=True, aliases=self.owner_aliases)
        with self.assertRaises(PermissionError):
            execute_heartbeat('john_heartbeat', {'action': 'check_now'}, caller=owner_in_group, read_config=cfg)

        owner_dm = Caller(chat_id=self.owner_chat, owner=True, aliases=self.owner_aliases)
        out = execute_heartbeat('john_heartbeat', {'action': 'check_now'}, caller=owner_dm, read_config=cfg)
        self.assertTrue(out['dry_run'])
        self.assertEqual(out['total_signals'], 0)

        # Also verify end-to-end tools.execute schema validation & owner routing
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
        raw = execute_tool('john_heartbeat', {'action': 'status'},
                           read_session=session.get, read_config=cfg_full)
        parsed = json.loads(raw)
        self.assertTrue(parsed['ok'])
        self.assertEqual(parsed['result']['schedule'], '0 8,11,14,17,20 * * *')

    def test_ambient_infra_deploy_commitments_and_evolution_sensors(self):
        from john.evolution import create_core_proposal, record_commitment, save_skill_draft
        from john.heartbeat import collect_signals
        from john.store import Store

        fake_home = self.root / 'install' / 'home' / 'profiles' / 'owner'
        fake_home.mkdir(parents=True)
        (fake_home / 'config.yaml').write_text(
            'model:\n  default: cx/gpt-6-luna\nauxiliary:\n  vision:\n    model: ag/gemini-3.8-flash\n',
            encoding='utf-8',
        )
        install_root = self.root / 'install'
        rel_file = install_root / 'active-release.json'
        rel_file.write_text(json.dumps({'sha': 'a' * 40}), encoding='utf-8')
        failed_log = install_root / f"tests-{'b' * 40}.log"
        failed_log.write_text('...\nFAIL: test_broken\nFAILED (failures=1)\n', encoding='utf-8')
        # Ensure log mtime is strictly newer than active-release.json
        import os
        os.utime(rel_file, (1000, 1000))
        os.utime(failed_log, (2000, 2000))

        # Due commitment (>18h old) + pending core proposal + skill draft
        record_commitment(
            self.kroot,
            'nanti malam gw kirim invoice ke vendor',
            now=int((self.now_dt - timedelta(hours=24)).timestamp() * 1000),
        )
        create_core_proposal(
            self.kroot,
            target_file='native/host/PERSONALITY.md',
            slug='jarvis-tone',
            evidence='e', rationale='r', suggested_change='s',
            now=self.now_ms,
        )
        save_skill_draft(self.kroot, slug='auto-audit', description='audit', instructions='step 1', now=self.now_ms)

        def fake_get(url, **_kw):
            if url.endswith('/v1/models'):
                return 200, {'data': [{'id': 'cx/gpt-6-luna'}]}  # ag/gemini-3.8-flash missing!
            if url.endswith('/health'):
                return 200, {'connected': True}
            return 404, {}

        fake_disk = lambda _p: type('Disk', (), {'total': 100, 'used': 90, 'free': 10})()

        store = Store(self.db)
        try:
            signals = collect_signals(
                store, self.owner_aliases, now=self.now_ms,
                workflow_db=self.wf_db, knowledge_root=self.kroot,
                home=fake_home, install_root=install_root,
                http_get=fake_get, disk_usage_fn=fake_disk,
            )
        finally:
            store.close()

        by_kind = {s['kind']: s for s in signals}
        self.assertIn('infra_health', by_kind)
        self.assertTrue(any('ag/gemini-3.8-flash' in i for i in by_kind['infra_health']['issues']))
        self.assertTrue(any('disk terpakai 90%' in i for i in by_kind['infra_health']['issues']))
        self.assertIn('deploy_failed', by_kind)
        self.assertEqual(by_kind['deploy_failed']['failed_sha'], 'bbbbbbb')
        self.assertIn('commitment_due', by_kind)
        self.assertIn('evolution_ready', by_kind)

    def test_half_hour_claim_slots_and_triage_error_type(self):
        from john.heartbeat import LLM_TIMEOUT_SECONDS, run_heartbeat
        self.assertGreaterEqual(LLM_TIMEOUT_SECONDS, 45)

        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO bot_settings(key,value,updated_at) VALUES ('john_heartbeat_chat',?,1)",
                     (self.owner_chat,))
        conn.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                     (self.owner_chat, 'Tugas 14:00', self.now_ms - 5000))
        conn.commit()
        conn.close()

        at_1400 = int(self.now_dt.replace(hour=14, minute=0, second=0).timestamp() * 1000)
        at_1405 = at_1400 + 5 * 60_000
        at_1430 = at_1400 + 30 * 60_000
        sent = []

        # First run at 14:00 fails -> logs error_type cleanly
        def raise_timeout(_sys, _usr):
            raise TimeoutError('slow upstream')

        fail_res = run_heartbeat(
            self.db, self.owner_aliases, now=at_1400,
            knowledge_root=self.kroot, workflow_db=self.wf_db,
            llm_call=raise_timeout,
            send_fn=lambda t, m: sent.append((t, m)) or True,
        )
        self.assertEqual(fail_res['status'], 'failed')
        self.assertEqual(fail_res['error'], 'TRIAGE_FAILED')
        self.assertEqual(fail_res['error_type'], 'TimeoutError')

        # Succeeds at 14:00 -> locks bucket 14-0, so 14:05 is already_sent
        ok_res = run_heartbeat(
            self.db, self.owner_aliases, now=at_1400,
            knowledge_root=self.kroot, workflow_db=self.wf_db,
            llm_call=lambda s, u: 'Lord, tugas 14:00 lewat deadline.',
            send_fn=lambda t, m: sent.append((t, m)) or True,
        )
        self.assertEqual(ok_res['status'], 'sent')

        conn = sqlite3.connect(self.db)
        conn.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                     (self.owner_chat, 'Tugas 14:30', at_1430 - 1000))
        conn.commit()
        conn.close()

        same_bucket = run_heartbeat(
            self.db, self.owner_aliases, now=at_1405,
            knowledge_root=self.kroot, workflow_db=self.wf_db,
            llm_call=lambda s, u: 'Should not run',
            send_fn=lambda t, m: sent.append((t, m)) or True,
        )
        self.assertEqual(same_bucket['status'], 'already_sent')

        # 14:30 enters bucket 14-1 -> allowed to notify for the new fresh signal
        next_bucket = run_heartbeat(
            self.db, self.owner_aliases, now=at_1430,
            knowledge_root=self.kroot, workflow_db=self.wf_db,
            llm_call=lambda s, u: 'Lord, ada tugas baru 14:30.',
            send_fn=lambda t, m: sent.append((t, m)) or True,
        )
        self.assertEqual(next_bucket['status'], 'sent')
        self.assertEqual(len(sent), 2)

    def test_check_now_with_sync_personal_wa_runs_triage_without_mutating_cooldowns(self):
        from john.personal_wa import PersonalWaStore
        from john.tools import execute as execute_tool
        from unittest.mock import patch

        session = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': self.owner_chat,
            'HERMES_SESSION_CHAT_TYPE': 'dm',
            'HERMES_SESSION_USER_ID': self.owner_chat,
        }
        pwa_dir = self.root / 'personal-wa'
        (pwa_dir / 'session').mkdir(parents=True)
        (pwa_dir / 'session' / 'creds.json').write_text('{"me":{"id":"628111"}}', encoding='utf-8')
        pwa = PersonalWaStore(pwa_dir / 'personal_wa.db')
        try:
            pwa.whitelist_add(chat_id='1203630111@g.us', chat_name='NoGirlDev', role_label='kampus')
            with pwa.db:
                pwa.db.execute(
                    '''INSERT INTO messages
                       (chat_id, message_id, sender_name, sender_jid, from_me, ts, body, quoted_body, media_kind, media_hint, processed_at)
                       VALUES (?, ?, ?, ?, 0, ?, ?, '', '', '', NULL)''',
                    ('1203630111@g.us', 'msg-check-1', 'Candra', '628222@s.whatsapp.net',
                     self.now_ms / 1000.0, 'Kumpul deadline berkas kapan ya?'),
                )
        finally:
            pwa.close()

        cfg = lambda k, d='': (
            str(self.db) if k == 'JOHN_DB_PATH'
            else str(self.kroot) if k == 'JOHN_KNOWLEDGE_ROOT'
            else self.owner_chat if k == 'JOHN_OWNER_IDS'
            else d
        )

        # Default check_now stays pure dry_run and does not touch personal_wa.db
        raw_dry = execute_tool('john_heartbeat', {'action': 'check_now'},
                               read_session=session.get, read_config=cfg)
        parsed_dry = json.loads(raw_dry)
        self.assertTrue(parsed_dry['ok'])
        self.assertTrue(parsed_dry['result']['dry_run'])
        self.assertNotIn('personal_wa_triage', parsed_dry['result'])

        # sync_personal_wa=True triages WA #1 first and surfaces resulting signals cleanly
        triage_stub = {
            'checked_chats': 1, 'processed_messages': 1,
            'auto_applied': 0, 'pending_added': 1, 'skipped': 0,
            'llm_calls': 1, 'actions': [], 'pending': [],
        }
        with patch('john.heartbeat._maybe_run_personal_wa_triage', return_value=triage_stub) as mock_triage:
            raw_sync = execute_tool('john_heartbeat', {'action': 'check_now', 'sync_personal_wa': True},
                                    read_session=session.get, read_config=cfg)
        parsed_sync = json.loads(raw_sync)
        self.assertTrue(parsed_sync['ok'])
        self.assertFalse(parsed_sync['result']['dry_run'])
        self.assertEqual(parsed_sync['result']['personal_wa_triage'], triage_stub)
        self.assertEqual(mock_triage.call_args.kwargs.get('caller_chat_id'), self.owner_chat)

    def test_upsert_heartbeat_job_uses_update_and_deduplicates(self):
        from john.heartbeat import JOB_NAME, SCRIPT_NAME, _upsert_heartbeat_job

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
                        {'id': 'j1', 'name': JOB_NAME},
                        {'id': 'j2', 'name': JOB_NAME},
                        {'id': 'other', 'name': 'john.other'},
                    ]
                })
            return json.dumps({'success': True})

        job_id = _upsert_heartbeat_job('*/30 8-20 * * *', 'j-old', SCRIPT_NAME, fake_dispatch)
        self.assertEqual(job_id, 'j1')
        self.assertEqual([c['action'] for c in calls], ['list', 'remove', 'update', 'resume'])
        self.assertEqual(calls[1]['job_id'], 'j2')
        self.assertEqual(calls[2], {
            'action': 'update',
            'job_id': 'j1',
            'schedule': '*/30 8-20 * * *',
            'script': SCRIPT_NAME,
            'deliver': 'local',
            'no_agent': True,
        })
        self.assertEqual(calls[3]['job_id'], 'j1')

    def test_resolve_secret_falls_back_to_profile_env(self):
        import os
        from unittest.mock import patch
        from john.heartbeat import _resolve_secret

        profile_dir = self.root / 'profile-owner'
        profile_dir.mkdir(parents=True)
        (profile_dir / '.env').write_text('OPENAI_API_KEY="sk-from-profile"\n', encoding='utf-8')

        hermes_dir = self.root / 'hermes-home'
        hermes_dir.mkdir(parents=True)
        (hermes_dir / '.env').write_text('OPENAI_API_KEY=sk-from-hermes-env\n', encoding='utf-8')

        empty_dir = self.root / 'empty-home'
        empty_dir.mkdir(parents=True)

        # Stripped subprocess environment: explicit home reads profile .env
        with patch.dict(os.environ, {'HERMES_HOME': str(hermes_dir)}, clear=True):
            self.assertEqual(_resolve_secret('OPENAI_API_KEY', '', home=profile_dir), 'sk-from-profile')
            # home=None falls back to HERMES_HOME/.env
            self.assertEqual(_resolve_secret('OPENAI_API_KEY', ''), 'sk-from-hermes-env')
            # Explicit home without .env does NOT leak HERMES_HOME/.env
            self.assertEqual(_resolve_secret('OPENAI_API_KEY', 'fallback', home=empty_dir), 'fallback')

        # os.environ takes precedence over .env
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-from-env', 'HERMES_HOME': str(hermes_dir)}, clear=True):
            self.assertEqual(_resolve_secret('OPENAI_API_KEY', '', home=profile_dir), 'sk-from-env')

    def test_runtime_workflow_db_path_unreachable_bridge_and_empty_notes_hygiene(self):
        from john.heartbeat import _scan_infra_health, _scan_memory_hygiene, run_heartbeat
        from john.store import Store

        fake_home = self.root / 'owner_home'
        (fake_home / 'runtime').mkdir(parents=True)
        wf_path = fake_home / 'runtime' / 'john-workflow.db'
        _init_workflow_db(wf_path)
        wconn = sqlite3.connect(wf_path)
        wconn.execute("INSERT INTO tasks(id,title,body) VALUES ('wf1','Fix bug','body')")
        wconn.execute(
            "INSERT INTO john_workflow(task_id,origin,request_key,state,stage,stagnant,updated) "
            "VALUES ('wf1', ?, 'rk1', 'blocked', 'dev', 1, ?)",
            (self.owner_chat, self.now_sec - 100),
        )
        wconn.commit()
        wconn.close()

        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO bot_settings(key,value,updated_at) VALUES ('john_heartbeat_chat',?,1)", (self.owner_chat,))
        conn.execute("INSERT INTO notes(chat_id,key,content,updated_at) VALUES (?,'empty_note','   ',1)", (self.owner_chat,))
        conn.commit()
        conn.close()

        # Empty-content notes must not trigger permanent memory_hygiene noise
        store = Store(self.db)
        try:
            self.assertEqual(_scan_memory_hygiene(store, self.owner_aliases, self.kroot, self.now_dt), [])
        finally:
            store.close()

        # run_heartbeat discovers home/runtime/john-workflow.db automatically
        sent = []
        res = run_heartbeat(
            self.db, self.owner_aliases, now=self.now_ms,
            home=fake_home, knowledge_root=self.kroot,
            llm_call=lambda s, u: 'Lord, workflow wf1 sedang blocked.',
            send_fn=lambda t, m: sent.append((t, m)) or True,
        )
        self.assertEqual(res['status'], 'sent')
        self.assertIn('workflow_stalled', res['signal_kinds'])

        # Unreachable WA bridge must report an infra issue rather than silently passing
        (fake_home / 'config.yaml').write_text('model:\n  default: cx/gpt-6-luna\n', encoding='utf-8')

        def bridge_down_get(url, **_kw):
            if url.endswith('/v1/models'):
                return 200, {'data': [{'id': 'cx/gpt-6-luna'}]}
            raise ConnectionRefusedError('bridge dead')

        infra = _scan_infra_health(
            fake_home,
            http_get=bridge_down_get,
            disk_usage_fn=lambda _p: type('Disk', (), {'total': 100, 'used': 10, 'free': 90})(),
        )
        self.assertEqual(len(infra), 1)
        self.assertIn('WhatsApp bridge tidak dapat dijangkau', infra[0]['issues'])

    def test_scan_events_projects_recurring_occurrences_and_respects_boundaries(self):
        from john.heartbeat import _scan_events
        from john.store import Store

        # self.now_dt = 2026-11-30 (Monday) 14:00 WIB -> window is (17:00, 20:00] WIB
        conn = sqlite3.connect(self.db)
        # 1. Weekly event originally 2 weeks ago on Monday 18:30 WIB -> projects to today 18:30 (+4.5h)
        weekly_orig = int(datetime(2026, 11, 16, 18, 30, tzinfo=WIB).timestamp() * 1000)
        conn.execute(
            "INSERT INTO reminders(chat_id,message,event_at,recurrence,task_type,status) "
            "VALUES (?,?,?,'weekly','acara','pending')",
            (self.owner_chat, 'Rapat Mingguan Senin', weekly_orig),
        )
        # 2. Legacy task_type='event' daily event originally 10 days ago at 19:00 WIB -> projects to today 19:00 (+5.0h)
        daily_orig = int(datetime(2026, 11, 20, 19, 0, tzinfo=WIB).timestamp() * 1000)
        conn.execute(
            "INSERT INTO reminders(chat_id,message,event_at,recurrence,task_type,status) "
            "VALUES (?,?,?,'daily','event','pending')",
            (self.owner_chat, 'Cek Rutin Harian', daily_orig),
        )
        # 3. Weekly event on Tuesday 18:30 -> must NOT match Monday
        tue_orig = int(datetime(2026, 11, 17, 18, 30, tzinfo=WIB).timestamp() * 1000)
        conn.execute(
            "INSERT INTO reminders(chat_id,message,event_at,recurrence,task_type,status) "
            "VALUES (?,?,?,'weekly','acara','pending')",
            (self.owner_chat, 'Rapat Selasa', tue_orig),
        )
        # 4. Future daily event starting tomorrow -> must NOT fire today before orig_dt.date()
        future_orig = int(datetime(2026, 12, 1, 18, 0, tzinfo=WIB).timestamp() * 1000)
        conn.execute(
            "INSERT INTO reminders(chat_id,message,event_at,recurrence,task_type,status) "
            "VALUES (?,?,?,'daily','acara','pending')",
            (self.owner_chat, 'Belum Mulai', future_orig),
        )
        # 5. Cross-midnight daily event at 01:00 WIB when checked at 21:00 WIB (+4.0h)
        midnight_orig = int(datetime(2026, 11, 20, 1, 0, tzinfo=WIB).timestamp() * 1000)
        conn.execute(
            "INSERT INTO reminders(chat_id,message,event_at,recurrence,task_type,status) "
            "VALUES (?,?,?,'daily','acara','pending')",
            (self.owner_chat, 'Sahur Rutin', midnight_orig),
        )
        conn.commit()
        conn.close()

        store = Store(self.db)
        try:
            sigs = _scan_events(store, self.owner_aliases, self.now_ms)
            titles = [s['title'] for s in sigs]
            self.assertEqual(titles, ['Rapat Mingguan Senin', 'Cek Rutin Harian'])
            self.assertEqual(sigs[0]['hours_until_start'], 4.5)
            self.assertEqual(sigs[1]['hours_until_start'], 5.0)
            self.assertIn('2026-11-30 18:30 WIB', sigs[0]['event_at_wib'])

            late_ms = int(datetime(2026, 11, 30, 21, 0, tzinfo=WIB).timestamp() * 1000)
            late_sigs = _scan_events(store, self.owner_aliases, late_ms)
            self.assertEqual([s['title'] for s in late_sigs], ['Sahur Rutin'])
            self.assertIn('2026-12-01 01:00 WIB', late_sigs[0]['event_at_wib'])
        finally:
            store.close()


if __name__ == '__main__':
    unittest.main()
