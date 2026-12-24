"""Isolated Batch 5 proactivity regressions; no live profile or business data."""
from contextlib import closing
from datetime import timedelta, timezone
import json
import sqlite3
import unittest
from unittest.mock import patch

import test_heartbeat as fixtures


class Batch5HeartbeatTests(unittest.TestCase):
    setUp = fixtures.HeartbeatTests.setUp
    tearDown = fixtures.HeartbeatTests.tearDown

    def configure(self, *, todo=True):
        from john.store import Store
        with closing(Store(self.db)) as store:
            store.set_setting('john_heartbeat_chat', self.owner_chat)
            if todo:
                with store.db:
                    store.db.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                                     (self.owner_chat, 'Submit laporan', self.now_ms - 1000))

    def activity(self, timestamp, *, source='whatsapp'):
        with closing(sqlite3.connect(self.root / 'state.db')) as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, source TEXT);
                CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, session_id TEXT, timestamp);
            ''')
            with conn:
                conn.execute('INSERT OR REPLACE INTO sessions VALUES (?,?)', (source, source))
                conn.execute('INSERT INTO messages(session_id,timestamp) VALUES (?,?)', (source, timestamp))

    def tick(self, **kwargs):
        from john.heartbeat import run_heartbeat
        with patch('john.heartbeat._maybe_run_personal_wa_triage', return_value=None):
            return run_heartbeat(self.db, self.owner_aliases, now=self.now_ms,
                                 home=self.root, knowledge_root=self.kroot,
                                 workflow_db=self.wf_db, **kwargs)

    def test_recent_activity_defers_before_llm_claim_or_cooldown(self):
        from john.store import Store
        self.configure()
        self.activity(self.now_sec - 120)
        with patch('john.heartbeat.triage_signals') as triage:
            result = self.tick(send_fn=lambda *_: self.fail('Must defer sending'))
        self.assertEqual(result, {'status': 'deferred_active_chat', 'fresh_signals': 1})
        triage.assert_not_called()
        with closing(Store(self.db)) as store:
            self.assertEqual(json.loads(store.get_setting('john_heartbeat_cooldowns', '{}')), {})
            self.assertEqual(json.loads(store.get_setting('john_heartbeat_suppressed', '{}')), {})
            self.assertEqual(store.db.execute("SELECT COUNT(*) FROM bot_settings WHERE key LIKE 'john_heartbeat_claim:%'").fetchone()[0], 0)

    def test_activity_timestamp_formats_and_boundaries(self):
        from john.heartbeat import _owner_active_recently
        recent = self.now_dt.astimezone(timezone.utc) - timedelta(seconds=600)
        for timestamp in (recent.timestamp(), int(recent.timestamp() * 1000),
                          recent.isoformat(), recent.replace(tzinfo=None).isoformat()):
            with self.subTest(timestamp=timestamp):
                self.activity(timestamp)
                self.assertTrue(_owner_active_recently(self.root, self.now_sec))
        with closing(sqlite3.connect(self.root / 'state.db')) as conn:
            with conn:
                conn.execute('DELETE FROM messages')
        self.activity(self.now_sec - 601)
        self.assertFalse(_owner_active_recently(self.root, self.now_sec))
        self.activity(self.now_sec + 1)
        self.assertFalse(_owner_active_recently(self.root, self.now_sec))

    def test_missing_corrupt_or_non_whatsapp_state_does_not_defer(self):
        from john.heartbeat import _owner_active_recently
        self.assertFalse(_owner_active_recently(self.root, self.now_sec))
        self.assertFalse((self.root / 'state.db').exists())
        self.activity(self.now_sec, source='cli')
        self.assertFalse(_owner_active_recently(self.root, self.now_sec))
        (self.root / 'state.db').write_bytes(b'broken database')
        self.assertFalse(_owner_active_recently(self.root, self.now_sec))

    @patch.dict('os.environ', JOHN_HEARTBEAT_INFO_ALERTS='true')
    def test_personal_alert_bypasses_recent_activity(self):
        from john.store import Store
        from john.personal_wa_triage import ensure_personal_wa_bot_tables
        self.configure()
        self.activity(self.now_sec)
        with closing(Store(self.db)) as store:
            ensure_personal_wa_bot_tables(store.db)
            with store.db:
                store.db.execute('''INSERT INTO personal_wa_alerts
                    (source_chat_id,source_chat_name,sender_name,title,detail,status,created_at)
                    VALUES ('123@g.us','Kampus','Dosen','Absen','https://example.com/absen','unread',?)''',
                    (self.now_ms,))
        sent = []
        result = self.tick(send_fn=lambda *_: sent.append(1) or True,
                           llm_call=lambda *_: self.fail('Alert must bypass generic triage'))
        self.assertEqual(result['status'], 'sent')
        self.assertEqual(result['signal_kinds'], ['personal_wa_alert'])
        self.assertEqual(sent, [1])

    def test_monday_weekly_review_bypasses_recent_activity(self):
        self.configure()
        self.activity(self.now_sec)
        (self.kroot / 'episodes' / 'weekly-2026-W48.md').write_text('- Laporan mingguan', encoding='utf-8')
        result = self.tick(send_fn=lambda *_: True,
                           llm_call=lambda *_: self.fail('Weekly review must bypass generic triage'))
        self.assertEqual(result['status'], 'sent')
        self.assertEqual(result['signal_kinds'], ['weekly_review'])

    def test_fatigue_backoff_legacy_entries_and_operational_ttl(self):
        from john.heartbeat import filter_fresh_signals
        signals = [{'kind': kind, 'fingerprint': kind} for kind in
                   ('todo_overdue', 'memory_hygiene', 'infra_health', 'commitment_due', 'todo_urgent')]
        cooldowns = {s['kind']: {'ts': self.now_sec - 25 * 3600, 'count': 3} for s in signals}
        fresh, pruned = filter_fresh_signals(signals, cooldowns, now_sec=self.now_sec)
        self.assertEqual([s['kind'] for s in fresh], ['infra_health'])
        self.assertEqual(pruned, cooldowns)
        legacy = {'todo_overdue': self.now_sec - 13 * 3600}
        fresh, pruned = filter_fresh_signals(signals[:1], legacy, now_sec=self.now_sec)
        self.assertEqual(fresh, signals[:1])
        self.assertEqual(pruned, legacy)

    def test_fatigue_cap_and_retention(self):
        from john.heartbeat import filter_fresh_signals
        signals = [{'kind': 'commitment_due', 'fingerprint': 'commitment'},
                   {'kind': 'memory_hygiene', 'fingerprint': 'hygiene'}]
        entries = {'commitment': {'ts': self.now_sec - 73 * 3600, 'count': 10**5},
                   'hygiene': {'ts': self.now_sec - 49 * 3600, 'count': 10**5},
                   'old': {'ts': self.now_sec - 8 * 86400, 'count': 3}}
        fresh, pruned = filter_fresh_signals(signals, entries, now_sec=self.now_sec)
        self.assertEqual(fresh, signals)
        self.assertNotIn('old', pruned)

    def test_success_increments_count_but_failed_send_does_not(self):
        from john.store import Store
        self.configure()
        result = self.tick(send_fn=lambda *_: True, llm_call=lambda *_: 'Cek laporan, Lord Rafid.')
        self.assertEqual(result['status'], 'sent')
        with closing(Store(self.db)) as store:
            first = json.loads(store.get_setting('john_heartbeat_cooldowns'))['todo:1:overdue']
        self.assertEqual(first, {'ts': self.now_sec, 'count': 1})
        self.now_ms += 86400_000
        result = self.tick(send_fn=lambda *_: True, llm_call=lambda *_: 'Cek lagi.')
        self.assertEqual(result['status'], 'sent')
        with closing(Store(self.db)) as store:
            second = json.loads(store.get_setting('john_heartbeat_cooldowns'))['todo:1:overdue']
        self.assertEqual(second['count'], 2)
        self.now_ms += 86400_000
        result = self.tick(send_fn=lambda *_: False, llm_call=lambda *_: 'Cek lagi.')
        self.assertEqual(result['status'], 'failed')
        with closing(Store(self.db)) as store:
            self.assertEqual(json.loads(store.get_setting('john_heartbeat_cooldowns'))['todo:1:overdue'], second)

    def test_chronic_hygiene_fingerprint_survives_midnight_but_changes_with_issue(self):
        from john.store import Store
        from john.heartbeat import _scan_memory_hygiene
        with closing(Store(self.db)) as store:
            with store.db:
                store.db.execute("INSERT INTO contacts(name) VALUES ('Budi')")
            today = _scan_memory_hygiene(store, self.owner_aliases, self.kroot, self.now_dt)
            tomorrow = _scan_memory_hygiene(store, self.owner_aliases, self.kroot, self.now_dt + timedelta(days=1))
            self.assertEqual(today[0]['fingerprint'], tomorrow[0]['fingerprint'])
            with store.db:
                store.db.execute("INSERT INTO contacts(name) VALUES ('Andi')")
            changed = _scan_memory_hygiene(store, self.owner_aliases, self.kroot, self.now_dt)
            self.assertNotEqual(today[0]['fingerprint'], changed[0]['fingerprint'])

    def test_cron_entrypoint_accepts_deferred_status(self):
        from john.heartbeat import _heartbeat_main
        with patch('john.shared_delivery.install'), patch('john.heartbeat._ensure_urgent_job'), \
                patch('john.heartbeat.run_heartbeat', return_value={'status': 'deferred_active_chat'}):
            self.assertEqual(_heartbeat_main(self.db, self.owner_aliases)['status'], 'deferred_active_chat')

    def test_force_bypasses_recent_activity_deferral(self):
        self.configure()
        self.activity(self.now_sec - 60)
        result = self.tick(force=True, send_fn=lambda *_: True, llm_call=lambda *_: 'Cek laporan, Lord Rafid.')
        self.assertEqual(result['status'], 'sent')


if __name__ == '__main__':
    unittest.main()
