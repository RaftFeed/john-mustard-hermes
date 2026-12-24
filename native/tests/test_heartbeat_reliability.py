from datetime import datetime
import json
import unittest
from unittest.mock import patch

import test_heartbeat as fixtures


class HeartbeatReliabilityTests(unittest.TestCase):
    setUp = fixtures.HeartbeatTests.setUp
    tearDown = fixtures.HeartbeatTests.tearDown

    def configure(self):
        with self._store() as store:
            store.set_setting('john_heartbeat_chat', self.owner_chat)

    def _store(self):
        from contextlib import closing
        from john.store import Store
        return closing(Store(self.db))

    def alert(self, title='Link kelas', *, age_hours=0, detail='https://meet.google.com/abc-defg-hij kode ASAH99'):
        from john.personal_wa_triage import ensure_personal_wa_bot_tables
        with self._store() as store:
            ensure_personal_wa_bot_tables(store.db)
            with store.db:
                return store.db.execute(
                    '''INSERT INTO personal_wa_alerts
                       (source_chat_id,source_chat_name,sender_name,title,detail,status,created_at)
                       VALUES ('123@g.us','Kampus','Dosen',?,?,'unread',?)''',
                    (title, detail, self.now_ms - age_hours * 3600_000),
                ).lastrowid

    def tick(self, **kwargs):
        from john.heartbeat import run_heartbeat
        return run_heartbeat(self.db, self.owner_aliases, knowledge_root=self.kroot,
                             workflow_db=self.wf_db, **kwargs)

    def test_both_ticks_wait_for_the_other_heartbeat_lock(self):
        from contextlib import ExitStack
        from john.locks import exclusive_lock

        self.configure()
        for urgent in (False, True):
            with self.subTest(urgent=urgent), ExitStack() as holder:
                holder.enter_context(exclusive_lock(self.db.with_suffix('.heartbeat.lock')))
                with patch('john.heartbeat.time.sleep', side_effect=lambda _: holder.close()) as wait:
                    result = self.tick(now=self.now_ms, urgent_only=urgent)
                wait.assert_called_once()
                self.assertEqual(result['status'], 'quiet')

    def test_heartbeat_lock_timeout_and_body_errors_do_not_replay(self):
        from john.heartbeat import _heartbeat_lock
        from john.locks import exclusive_lock

        path = self.db.with_suffix('.heartbeat.lock')
        with exclusive_lock(path), self.assertRaises(BlockingIOError):
            with _heartbeat_lock(path, timeout=0):
                self.fail('must not enter an occupied lock')
        with self.assertRaisesRegex(BlockingIOError, 'inside'):
            with _heartbeat_lock(path):
                raise BlockingIOError('inside')
        with exclusive_lock(path):
            pass

    @patch.dict('os.environ')
    def test_info_alerts_default_to_snapshot_only_without_blocking_todo_or_event(self):
        import os
        from john.email_triage import ensure_email_bot_tables
        from john.heartbeat import execute_heartbeat
        from john.identity import Caller

        os.environ.pop('JOHN_HEARTBEAT_INFO_ALERTS', None)
        self.configure()
        self.alert()
        with self._store() as store:
            ensure_email_bot_tables(store.db)
            with store.db:
                store.db.execute("""
                    INSERT INTO email_alerts (account_label, source_message_id, sender_name, sender_email,
                        title, detail, source_snippet, confidence, status, created_at)
                    VALUES ('campus', 'msg1', 'Dosen', 'a@example.com', 'Info', 'Detail', 'Info', 0.9, 'unread', ?)
                """, (self.now_ms,))

        sent = []
        def send(target, message):
            sent.append(message)
            return True

        for urgent in (False, True):
            result = self.tick(now=self.now_ms, urgent_only=urgent, send_fn=send)
            self.assertEqual(result['status'], 'quiet')
        self.assertEqual(sent, [])

        owner = Caller(chat_id=self.owner_chat, owner=True, aliases=self.owner_aliases)
        config = {'JOHN_DB_PATH': str(self.db), 'JOHN_KNOWLEDGE_ROOT': str(self.kroot)}
        with patch('john.heartbeat.now_ms', return_value=self.now_ms):
            snapshot = execute_heartbeat('john_heartbeat', {'action': 'check_now'},
                                         caller=owner, read_config=config.get)
        self.assertEqual({s['kind'] for s in snapshot['signals']}, {'personal_wa_alert', 'email_alert'})

        with self._store() as store:
            with store.db:
                store.db.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                                 (self.owner_chat, 'Revisi', self.now_ms + 3600_000))
                store.db.execute("""INSERT INTO reminders(chat_id,message,event_at,task_type,status)
                                    VALUES (?,?,?,'acara','pending')""",
                                 (self.owner_chat, 'Seminar', self.now_ms + 4 * 3600_000))
        result = self.tick(now=self.now_ms, llm_call=lambda _s, _u: 'Revisi dan Seminar', send_fn=send)
        self.assertEqual(result['status'], 'sent')
        self.assertEqual(result['signal_kinds'], ['event_prep', 'todo_urgent'])
        self.assertEqual(sent, ['Revisi dan Seminar'])

    def test_suppressed_fingerprint_waits_two_hours_but_new_signal_is_fresh(self):
        self.configure()
        with self._store() as store:
            with store.db:
                store.db.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                                 (self.owner_chat, 'Minor task', self.now_ms - 1000))
        calls = []
        def quiet(_s, _u):
            calls.append(1)
            return 'HEARTBEAT_OK'
        self.assertEqual(self.tick(now=self.now_ms, llm_call=quiet)['status'], 'suppressed')
        self.assertEqual(self.tick(now=self.now_ms + 1800_000, llm_call=quiet)['status'], 'quiet')
        self.assertEqual(len(calls), 1)
        with self._store() as store:
            with store.db:
                store.db.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                                 (self.owner_chat, 'Different task', self.now_ms - 1000))
        self.assertEqual(self.tick(now=self.now_ms + 1900_000, llm_call=quiet)['status'], 'suppressed')
        self.assertEqual(self.tick(now=self.now_ms + 7200_000, llm_call=quiet)['status'], 'suppressed')
        self.assertEqual(len(calls), 3)
        with self._store() as store:
            self.assertEqual(json.loads(store.get_setting('john_heartbeat_cooldowns', '{}')), {})

    def test_morning_scan_keeps_overnight_alerts(self):
        from john.personal_wa_triage import scan_personal_wa_alerts
        self.alert(age_hours=11)
        self.alert(title='Expired alert', age_hours=15)
        with self._store() as store:
            alerts = scan_personal_wa_alerts(store, now_ts=self.now_ms)
        self.assertEqual(len(alerts), 1)
        self.assertEqual([i['title'] for i in alerts[0]['items']], ['Link kelas'])

    @patch.dict('os.environ', JOHN_HEARTBEAT_INFO_ALERTS='true')
    def test_alert_delivered_verbatim_despite_heartbeat_suppression_or_error(self):
        self.configure()
        for title, reply in [('Link kelas', lambda _s, _u: 'HEARTBEAT_OK'),
                             ('Absen baru', lambda _s, _u: (_ for _ in ()).throw(ValueError('offline')))]:
            ident = self.alert(title=title)
            sent = []
            res = self.tick(now=self.now_ms, llm_call=reply,
                            send_fn=lambda target, message: sent.append((target, message)) or True)
            self.assertEqual(res['status'], 'sent')
            self.assertEqual(sent[0][0], 'whatsapp:' + self.owner_chat)
            self.assertIn('https://meet.google.com/abc-defg-hij kode ASAH99', sent[0][1])
            self.assertIn('Lord Rafid', sent[0][1])
            with self._store() as store:
                self.assertEqual(store.db.execute('SELECT status FROM personal_wa_alerts WHERE id=?',
                                                 (ident,)).fetchone()[0], 'sent')

    @patch.dict('os.environ', JOHN_HEARTBEAT_INFO_ALERTS='true')
    def test_alert_send_does_not_acknowledge_other_unshown_alerts(self):
        self.configure()
        ids = [self.alert(title='Kelas ' + str(i), detail='x' * 300 + ' https://example.com/absen') for i in range(5)]
        sent = []
        self.assertEqual(self.tick(now=self.now_ms, llm_call=lambda _s, _u: 'HEARTBEAT_OK',
                                   send_fn=lambda _t, m: sent.append(m) or True)['status'], 'sent')
        self.assertLessEqual(len(sent[0]), 700)
        self.assertIn('https://example.com/absen', sent[0])
        with self._store() as store:
            self.assertEqual(store.db.execute("SELECT COUNT(*) FROM personal_wa_alerts WHERE status='sent'").fetchone()[0], 1)
            self.assertEqual(store.db.execute("SELECT COUNT(*) FROM personal_wa_alerts WHERE status='unread'").fetchone()[0], 4)

    @patch.dict('os.environ', JOHN_HEARTBEAT_INFO_ALERTS='true')
    def test_unknown_alert_never_replays_in_later_slot_but_new_alert_can_send(self):
        self.configure()
        ident = self.alert()
        self.assertEqual(self.tick(now=self.now_ms, llm_call=lambda _s, _u: 'ping',
                                   send_fn=lambda _t, _m: False)['status'], 'failed')
        sent = []
        blocked = self.tick(now=self.now_ms + 3600_000, llm_call=lambda _s, _u: 'ping',
                            send_fn=lambda _t, m: sent.append(m) or True)
        self.assertEqual(blocked['status'], 'blocked')
        self.assertEqual(sent, [])
        self.alert(title='Info baru')
        self.assertEqual(self.tick(now=self.now_ms + 3600_000, llm_call=lambda _s, _u: 'ping',
                                   send_fn=lambda _t, m: sent.append(m) or True)['status'], 'sent')
        with self._store() as store:
            self.assertEqual(store.db.execute('SELECT status FROM personal_wa_alerts WHERE id=?', (ident,)).fetchone()[0], 'unread')

    def test_old_claims_pruned_without_touching_recent_claims_or_other_settings(self):
        self.configure()
        with self._store() as store:
            with store.db:
                store.db.executemany('INSERT INTO bot_settings(key,value,updated_at) VALUES (?,?,?)', [
                    ('john_heartbeat_claim:2026-11-27-14-0', '{"sent":true}', self.now_ms - 3 * 86400_000),
                    ('john_heartbeat_claim:2026-11-30-13-0', '{"claiming":true}', self.now_ms - 3600_000),
                    ('other_claim:old', 'private', 1),
                ])
        self.tick(now=self.now_ms, llm_call=lambda _s, _u: 'HEARTBEAT_OK')
        with self._store() as store:
            self.assertIsNone(store.get_setting('john_heartbeat_claim:2026-11-27-14-0'))
            self.assertIsNotNone(store.get_setting('john_heartbeat_claim:2026-11-30-13-0'))
            self.assertEqual(store.get_setting('other_claim:old'), 'private')

    @patch.dict('os.environ', JOHN_HEARTBEAT_INFO_ALERTS='true')
    def test_unknown_alert_does_not_block_unrelated_deadline(self):
        self.configure()
        self.alert()
        self.tick(now=self.now_ms, send_fn=lambda _t, _m: False)
        with self._store() as store:
            with store.db:
                store.db.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                                 (self.owner_chat, 'New deadline', self.now_ms + 3600_000))
        sent = []
        result = self.tick(now=self.now_ms + 3600_000, llm_call=lambda _s, _u: 'New deadline reminder',
                           send_fn=lambda _t, m: sent.append(m) or True)
        self.assertEqual(result['status'], 'sent')
        self.assertEqual(sent, ['New deadline reminder'])

    def test_alert_fields_remain_plain_text_and_preserve_web_urls(self):
        from john.heartbeat import _render_alert
        marker = 'MEDIA:https://example.com/photo.png'
        result = _render_alert({'items': [{
            'chat': marker, 'sender': 'file:///etc/passwd',
            'title': '![x](https://example.com/image.png)',
            'detail': marker + ' /etc/passwd C:\\private\\secret.txt https://meet.google.com/abc-defg-hij kode ABC99',
        }]})
        for directive in ('MEDIA:', 'file://', '![', '/etc/passwd', 'C:\\private'):
            self.assertNotIn(directive, result)
        self.assertIn('https://meet.google.com/abc-defg-hij kode ABC99', result)

    @patch.dict('os.environ', JOHN_HEARTBEAT_INFO_ALERTS='true')
    def test_urgent_tick_only_delivers_alerts_and_runs_at_seven(self):
        self.configure()
        self.now_ms = int(datetime(2026, 11, 30, 7, 5, tzinfo=fixtures.WIB).timestamp() * 1000)
        self.alert()
        sent = []
        with patch('john.heartbeat.collect_signals', side_effect=AssertionError('Urgent tick must not scan generic sensors')):
            res = self.tick(now=self.now_ms, urgent_only=True,
                            llm_call=lambda _s, _u: (_ for _ in ()).throw(AssertionError('No heartbeat model')),
                            send_fn=lambda _t, m: sent.append(m) or True)
        self.assertEqual(res['status'], 'sent')
        self.assertEqual(len(sent), 1)

    @patch.dict('os.environ', JOHN_HEARTBEAT_INFO_ALERTS='true')
    def test_urgent_backlog_ignores_ordinary_rows_and_honors_debounce(self):
        from contextlib import closing
        from john.personal_wa import PersonalWaStore
        self.configure()
        pwa_dir = self.root / 'personal-wa'
        (pwa_dir / 'session').mkdir(parents=True)
        (pwa_dir / 'session' / 'creds.json').write_text('{}', encoding='utf-8')
        with closing(PersonalWaStore(pwa_dir / 'personal_wa.db')) as pwa:
            pwa.whitelist_add(chat_id='12345@g.us', chat_name='Kampus')
            with pwa.db:
                pwa.db.executemany('INSERT INTO messages(chat_id,message_id,ts,body) VALUES (?,?,?,?)',
                                   [('12345@g.us', f'quiet-{i}', self.now_sec - 500, 'Halo semuanya') for i in range(35)])
                pwa.db.execute('INSERT INTO messages(chat_id,message_id,ts,body) VALUES (?,?,?,?)',
                               ('12345@g.us', 'urgent-1', self.now_sec - 30, 'Link absen https://example.com/absen kode ABC99'))
        calls = []
        def extractor(_s, payload):
            messages = json.loads(payload)['messages']
            calls.append([m['message_id'] for m in messages])
            return json.dumps({'candidates': [{'action': 'notify_owner', 'confidence': 0.95,
                                              'source_message_id': 'urgent-1', 'title': 'Link absen kelas',
                                              'description': 'https://example.com/absen kode ABC99'}]})
        sent = []
        self.assertEqual(self.tick(now=self.now_ms, urgent_only=True, llm_call=extractor)['status'], 'quiet')
        self.assertEqual(calls, [])
        res = self.tick(now=self.now_ms + 120_000, urgent_only=True, llm_call=extractor,
                        send_fn=lambda _t, m: sent.append(m) or True)
        self.assertEqual(res['status'], 'sent')
        self.assertEqual(calls, [['urgent-1']])
        self.assertIn('https://example.com/absen kode ABC99', sent[0])
        with closing(PersonalWaStore(pwa_dir / 'personal_wa.db')) as pwa:
            self.assertEqual(pwa.db.execute("SELECT COUNT(*) FROM messages WHERE processed_at IS NULL").fetchone()[0], 35)

    @patch.dict('os.environ', JOHN_HEARTBEAT_INFO_ALERTS='true')
    def test_urgent_tick_respects_pause_owner_and_quiet_boundaries(self):
        self.configure()
        self.alert()
        with self._store() as store:
            store.set_setting('john_heartbeat_paused', '1')
        self.assertEqual(self.tick(now=self.now_ms, urgent_only=True)['status'], 'paused')
        with self._store() as store:
            store.set_setting('john_heartbeat_paused', '0')
        quiet = int(datetime(2026, 11, 30, 21, tzinfo=fixtures.WIB).timestamp() * 1000)
        with patch('john.heartbeat._maybe_run_personal_wa_triage', side_effect=AssertionError('No quiet-hour work')):
            self.assertEqual(self.tick(now=quiet, urgent_only=True)['status'], 'quiet_hours')
        with self._store() as store:
            store.set_setting('john_heartbeat_chat', '999@g.us')
        self.assertEqual(self.tick(now=self.now_ms, urgent_only=True)['error'], 'OWNER_NOT_AUTHORIZED')


if __name__ == '__main__':
    unittest.main()
