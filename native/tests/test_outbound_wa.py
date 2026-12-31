from contextlib import closing
import json
import sqlite3
from unittest.mock import patch

from test_outbound_wa_inbound import WASetup, wa
from john.permission_gate import classify


class OutboundTests(WASetup):
    def test_direct_claim_and_redaction(self):
        self.assertEqual([f.kind for f in classify('john_send_wa', self.args)], ['pesan'])
        self.disabled.return_value = {'pesan'}
        self.dm()
        result = self.tool()
        self.assertEqual(result['result']['status'], 'sent')
        self.assertEqual(self.tool(), result)
        self.dm(mid='b')
        self.assertEqual(self.tool(), result)
        self.opener.assert_called_once()
        request = self.opener.call_args.args[0]
        self.assertEqual(request.full_url, 'http://127.0.0.1:3010/send')
        self.assertEqual(json.loads(request.data), {'chatId': '6281234567890@s.whatsapp.net', 'message': 'halo'})
        self.assertLessEqual(self.opener.call_args.kwargs['timeout'], 10)
        with closing(sqlite3.connect(self.path)) as db, db:
            audit = str(db.execute('SELECT * FROM wa_outbound_requests').fetchone())
        for secret in ('halo', '6281234567890', '90001@lid'):
            self.assertNotIn(secret, audit)

    def test_invalid_targets_and_content(self):
        self.dm()
        for target in ('08123;123', '628888888888', '123@lid', 'status@broadcast', ['6281234567890']):
            self.assertFalse(self.tool(recipient=target)['ok'])
        for message in ('', 'x'*4097, '[NO_REPLY]', 'halo @all', 'hai [Pesan otomatis John yang sudah terkirim.'):
            self.assertFalse(self.tool(message=message)['ok'])
        self.assertFalse(self.tool(recipient_type='group', recipient='123@newsletter')['ok'])
        self.assertEqual(self.tool(recipient_type='group', recipient='123@g.us')['result']['recipient'], '123@g.us')

    def test_exact_contact(self):
        self.dm()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO contacts(updated_at,name,phone) VALUES (1,'Test Person','081234567890')")
        self.assertFalse(self.tool(recipient_type='contact', recipient='test')['ok'])
        self.assertEqual(self.tool(recipient_type='contact', recipient='TEST   person')['result']['recipient'],
                         '6281234567890@s.whatsapp.net')
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO contacts(updated_at,name,phone) VALUES (1,'Test  Person','081234567899')")
        self.assertFalse(self.tool(recipient_type='contact', recipient='test person')['ok'])

    def test_cancel_expire_and_capacity(self):
        with patch.object(wa.time, 'time', return_value=1000):
            for i in range(5):
                self.dm(mid=str(i))
                code = self.tool(action='prepare', message=str(i))['result']['request_id']
            self.dm(mid='six')
            self.assertFalse(self.tool()['ok'])
            self.assertIn('cancelled', self.dm('batal WA ' + code, 'cancel')['reply'])
            self.dm(mid='seven')
            code = self.tool()['result']['request_id']
        self.assertIn('expired', self.dm('kirim WA ' + code, 'late')['reply'])
        self.opener.assert_not_called()

    def test_suppression_timeout_rate_and_no_retry(self):
        self.disabled.return_value = {'pesan'}
        self.response.read.return_value = b'{"success":true,"suppressed":true}'
        for i, expected in enumerate(('failed', 'unknown', 'unknown', 'failed')):
            if i:
                self.opener.side_effect = TimeoutError('secret')
            self.dm(f'kirim WA 081234567890: {i}', str(i))
            for _ in range(2):
                self.assertEqual(self.tool(message=str(i))['result']['status'], expected)
        self.assertEqual(self.opener.call_count, 3)

    def test_concurrent_sends_claim_once(self):
        from concurrent.futures import ThreadPoolExecutor
        self.disabled.return_value = {'pesan'}
        self.dm()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.tool()['result'], range(2)))
        self.assertEqual(len({r['request_id'] for r in results}), 1)
        self.assertIn('sent', {r['status'] for r in results})
        self.opener.assert_called_once()

    def test_hourly_limit(self):
        self.disabled.return_value = {'pesan'}
        for i in range(21):
            with patch.object(wa.time, 'time', return_value=10000 + i*61):
                self.dm(f'kirim WA 081234567890: {i}', str(i))
                result = self.tool(message=str(i))
                self.assertEqual(result['result']['status'], 'sent' if i < 20 else 'failed')
        self.assertEqual(self.opener.call_count, 20)

    def test_lid_requires_reciprocal_mapping_and_rejects_self(self):
        self.config['JOHN_WHATSAPP_SESSION'] = str(self.path.parent)
        self.dm()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO contacts(updated_at,name,phone) VALUES (1,'Lid Person','12345@lid')")
        reverse = self.path.parent / 'lid-mapping-12345_reverse.json'
        reverse.write_text('"6281234567890"')
        self.assertFalse(self.tool(recipient_type='contact', recipient='Lid Person')['ok'])
        (self.path.parent / 'lid-mapping-6281234567890.json').write_text('"12345"')
        self.dm(botIds=['12345@lid'])
        self.assertFalse(self.tool()['ok'])
        self.dm()
        preview = self.tool(recipient_type='contact', recipient='Lid Person')['result']
        self.assertEqual(preview['recipient'], '6281234567890@s.whatsapp.net')
        self.assertEqual(self.tool(dict(action='status', request_id=preview['request_id']))['result']['status'],
                         'pending_confirmation')
        self.opener.assert_not_called()

    def test_redirect_and_proxy_disabled(self):
        self.dm()
        self.disabled.return_value = {'pesan'}
        self.assertTrue(self.tool()['result']['sent'])
        proxy, redirect = wa.urllib.request.build_opener.call_args.args
        self.assertEqual(proxy.proxies, {})
        self.assertIsNone(redirect.redirect_request(None, None, 302, '', {}, 'https://example.invalid'))

    def test_dm_does_not_consult_group_classifier(self):
        self.disabled.return_value = {'pesan'}
        with patch.object(wa.wa_intent, 'matches') as model:
            self.dm('John kirim ke wa 081234567890 : halo')
            self.assertEqual(self.tool()['result']['status'], 'pending_confirmation')
            model.assert_not_called()
        self.opener.assert_not_called()

    def test_owner_reply_and_capitalized_command(self):
        self.disabled.return_value = {'pesan'}
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO contacts(updated_at,name,phone) VALUES (1,'Razita','081234567890')")
        self.dm('Kirim WA Razita: halo')
        self.assertTrue(self.tool(recipient_type='contact', recipient='Razita')['result']['sent'])
        self.dm('Kirim ke Razita', 'b', hasQuotedMessage=True, quotedMessageId='orig',
                quotedParticipant='90001@lid', quotedText='pagi')
        self.assertTrue(self.tool(recipient_type='contact', recipient='Razita', message='pagi')['result']['sent'])
        self.assertEqual(self.opener.call_count, 2)

    def test_only_matching_pending_is_promoted_by_fresh_instruction(self):
        self.disabled.return_value = {'pesan'}
        self.dm()
        draft = self.tool(action='prepare')['result']
        self.assertEqual(self.tool()['result']['status'], 'pending_confirmation')
        self.opener.assert_not_called()
        self.dm('Kirim ke 081234567890', 'b')
        result = self.tool()['result']
        self.assertEqual(result['request_id'], draft['request_id'])
        self.assertTrue(result['sent'])
        self.assertEqual(self.tool()['result'], result)
        self.opener.assert_called_once()

    def test_repeat_full_command_claims_draft_once(self):
        self.disabled.return_value = {'pesan'}
        self.dm()
        draft = self.tool(action='prepare')['result']
        self.dm(mid='b')
        self.assertTrue(self.tool()['result']['sent'])
        self.assertIn('sent', self.dm('kirim WA ' + draft['request_id'], 'c')['reply'])
        self.opener.assert_called_once()

    def test_short_repeat_cannot_choose_between_drafts(self):
        self.disabled.return_value = {'pesan'}
        for message in ('halo', 'pagi'):
            self.dm(mid=message)
            self.assertEqual(self.tool(action='prepare', message=message)['result']['status'], 'pending_confirmation')
        self.dm('Kirim ke 081234567890', 'next')
        self.assertFalse(self.tool()['ok'])
        self.opener.assert_not_called()
