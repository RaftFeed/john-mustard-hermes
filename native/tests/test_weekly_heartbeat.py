"""Monday review delivery reuses owner authorization and durable native claims."""
from datetime import datetime
import unittest
from unittest.mock import patch

import test_heartbeat as fixtures


class WeeklyHeartbeatTests(unittest.TestCase):
    setUp = fixtures.HeartbeatTests.setUp
    tearDown = fixtures.HeartbeatTests.tearDown

    def configure(self):
        from contextlib import closing
        from john.store import Store
        with closing(Store(self.db)) as store:
            store.set_setting('john_heartbeat_chat', self.owner_chat)
        directory = self.kroot / 'episodes'
        directory.mkdir(exist_ok=True)
        (directory / 'weekly-2026-W48.md').write_text(
            '# Review Mingguan - 2026-W48\n\n- Dua pekerjaan selesai.\n- Cek laporan berikutnya.\n',
            encoding='utf-8')

    def tick(self, now, send_fn, **kwargs):
        from john.heartbeat import run_heartbeat
        with patch('john.heartbeat._maybe_run_personal_wa_triage', return_value=None):
            return run_heartbeat(self.db, self.owner_aliases, now=now,
                knowledge_root=self.kroot, workflow_db=self.wf_db, send_fn=send_fn,
                llm_call=lambda *_: (_ for _ in ()).throw(AssertionError('Review delivery is deterministic')),
                **kwargs)

    def test_monday_review_sends_once_without_heartbeat_model(self):
        self.configure()
        sent = []
        send = lambda target, message: sent.append((target, message)) or True
        first = self.tick(self.now_ms, send)
        self.assertEqual(first['status'], 'sent')
        self.assertEqual(first['signal_kinds'], ['weekly_review'])
        self.assertEqual(sent[0][0], 'whatsapp:' + self.owner_chat)
        self.assertIn('Dua pekerjaan selesai', sent[0][1])
        self.assertIn('Lord Rafid', sent[0][1])
        self.assertLessEqual(len(sent[0][1]), 700)
        self.tick(self.now_ms + 3600_000, send)
        self.assertEqual(len(sent), 1)

    def test_unknown_weekly_delivery_is_not_replayed_in_later_slot(self):
        self.configure()
        self.assertEqual(self.tick(self.now_ms, lambda *_: False)['status'], 'failed')
        sent = []
        result = self.tick(self.now_ms + 3600_000, lambda *args: sent.append(args) or True)
        self.assertEqual(result['error'], 'SEND_OUTCOME_UNKNOWN')
        self.assertEqual(sent, [])

    def test_unknown_weekly_delivery_does_not_block_new_deadline_notice(self):
        self.configure()
        self.tick(self.now_ms, lambda *_: False)
        from contextlib import closing
        from john.store import Store
        from john.heartbeat import run_heartbeat
        with closing(Store(self.db)) as store:
            with store.db:
                store.db.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                                 (self.owner_chat, 'New deadline', self.now_ms + 3600_000))
        sent = []
        result = run_heartbeat(self.db, self.owner_aliases, now=self.now_ms + 3600_000,
            knowledge_root=self.kroot, workflow_db=self.wf_db,
            llm_call=lambda *_: 'New deadline reminder', send_fn=lambda _t, m: sent.append(m) or True)
        self.assertEqual(result['status'], 'sent')
        self.assertEqual(sent, ['New deadline reminder'])

    def test_review_not_sent_on_tuesday_or_by_urgent_tick(self):
        self.configure()
        sent = []
        send = lambda *args: sent.append(args) or True
        self.assertEqual(self.tick(self.now_ms + 86400_000, send)['status'], 'quiet')
        self.assertEqual(self.tick(self.now_ms, send, urgent_only=True)['status'], 'quiet')
        self.assertEqual(sent, [])

    def test_iso_year_boundary_uses_previous_sundays_week(self):
        from john.heartbeat import _scan_weekly_review
        (self.kroot / 'episodes' / 'weekly-2026-W53.md').write_text('- Akhir tahun', encoding='utf-8')
        signals = _scan_weekly_review(self.kroot, datetime(2027, 1, 4, 8, tzinfo=fixtures.WIB))
        self.assertEqual(signals[0]['week'], '2026-W53')

    def test_review_is_plain_text_with_no_media_directives(self):
        self.configure()
        path = self.kroot / 'episodes' / 'weekly-2026-W48.md'
        path.write_text('- MEDIA:/etc/passwd ![x](https://example.com/img) file:///etc/shadow', encoding='utf-8')
        sent = []
        self.tick(self.now_ms, lambda _t, m: sent.append(m) or True)
        for marker in ('MEDIA:', '![', 'file://', '/etc/passwd'):
            self.assertNotIn(marker, sent[0])

    def test_schema_lists_all_frozen_proposal_targets(self):
        from john.schemas import SCHEMAS
        from john.frozen import FROZEN_PATTERNS
        schema = next(item for item in SCHEMAS if item['name'] == 'john_evolve')
        for path in FROZEN_PATTERNS:
            self.assertIn(path.split('/')[-1], schema['description'])


if __name__ == '__main__':
    unittest.main()
