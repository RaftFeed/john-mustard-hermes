import base64
import sys
import tempfile
import time
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))

from john.email_adapters import (
    GMAIL_READONLY_SCOPE,
    GmailApiAdapter,
    ImapAdapter,
    parse_ics_attachment,
)
from john.email_store import EmailStore


class EmailStoreAndAdapterTests(unittest.TestCase):
    def test_email_store_isolation_cursors_and_7day_purge(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = EmailStore(Path(tmp) / 'email.db')
            try:
                acc = store.upsert_account(label='ipb_campus', provider='imap', email_address='rafid@apps.ipb.ac.id')
                store.upsert_account(label='gmail_personal', provider='gmail_api', email_address='rafid@gmail.com')
                self.assertEqual(len(store.list_accounts()), 2)

                now_sec = time.time()
                old_ms = int((now_sec - 9 * 86400) * 1000)
                new_ms = int((now_sec - 1 * 86400) * 1000)
                old_row, inserted1 = store.insert_message(
                    account_id=acc['id'], message_id='m-old', subject='Old Mail',
                    received_at=old_ms, body_text='old body',
                )
                self.assertTrue(inserted1)
                store.insert_attachment(
                    message_row_id=old_row['id'], filename='old.pdf', kind='pdf', extracted_text='old text'
                )
                _, inserted2 = store.insert_message(
                    account_id=acc['id'], message_id='m-new', thread_id='t-1',
                    sender_name='Dosen', sender_email='dosen@apps.ipb.ac.id',
                    subject='New Meeting', received_at=new_ms, body_text='Meet link here',
                )
                self.assertTrue(inserted2)
                # Dedup on message_id
                _, inserted_dup = store.insert_message(
                    account_id=acc['id'], message_id='m-new', subject='Dup', received_at=new_ms
                )
                self.assertFalse(inserted_dup)

                store.set_cursor(acc['id'], 'primary_cursor', '12345')
                self.assertEqual(store.get_cursor(acc['id'], 'primary_cursor'), '12345')

                purge = store.purge_old_raw(retention_days=7, now_sec=now_sec)
                self.assertEqual(purge['deleted_messages'], 1)
                self.assertEqual(purge['deleted_attachments'], 1)
                self.assertEqual(len(store.search_local('New Meeting')), 1)
                self.assertEqual(len(store.search_local('Old Mail')), 0)
            finally:
                store.close()

    def test_gmail_api_adapter_readonly_delta_and_search(self):
        calls = []

        def fake_http(url, *, method='GET', headers=None, data=None, timeout=15):
            calls.append((method, url))
            if 'oauth2.googleapis.com/token' in url:
                return 200, {'access_token': 'tok-123'}
            if '/history?' in url:
                return 200, {
                    'historyId': '200',
                    'history': [{'messagesAdded': [{'message': {'id': 'gmsg-1'}}]}],
                }
            if '/messages/gmsg-1' in url:
                body_b64 = base64.urlsafe_b64encode(b'Meeting https://meet.google.com/aaa-bbbb-ccc').decode()
                return 200, {
                    'id': 'gmsg-1',
                    'threadId': 'gthr-1',
                    'labelIds': ['INBOX', 'CATEGORY_PERSONAL'],
                    'snippet': 'Meeting link',
                    'payload': {
                        'headers': [
                            {'name': 'From', 'value': 'Panitia <panitia@org.id>'},
                            {'name': 'Subject', 'value': 'Meeting X'},
                        ],
                        'mimeType': 'text/plain',
                        'body': {'data': body_b64},
                    },
                }
            if '/messages?' in url:
                return 200, {'messages': [{'id': 'gmsg-1'}]}
            if '/threads/gthr-1' in url:
                return 200, {'messages': [{'id': 'gmsg-1', 'threadId': 'gthr-1', 'payload': {'headers': []}}]}
            if '/profile' in url:
                return 200, {'emailAddress': 'rafid@gmail.com', 'historyId': '200'}
            raise AssertionError(f'Unexpected URL: {url}')

        adapter = GmailApiAdapter(
            client_id='cid', client_secret='csec', refresh_token='rtok',
            email_address='rafid@gmail.com', http_fn=fake_http,
        )
        health = adapter.health_check()
        self.assertTrue(health['read_only'])
        self.assertEqual(health['scope'], GMAIL_READONLY_SCOPE)

        delta = adapter.fetch_new(cursor='100')
        self.assertEqual(delta['next_cursor'], '200')
        self.assertEqual(len(delta['messages']), 1)
        self.assertEqual(delta['messages'][0]['subject'], 'Meeting X')

        found = adapter.search_live('Meeting X')
        self.assertEqual(len(found), 1)
        self.assertTrue(all(m in {'GET', 'POST'} for m, _ in calls))
        # Ensure only token refresh uses POST
        for method, url in calls:
            if method == 'POST':
                self.assertIn('oauth2.googleapis.com/token', url)

    def test_imap_adapter_strictly_examine_and_body_peek(self):
        recorded = []

        class FakeImap:
            def __init__(self, host, port):
                recorded.append(('connect', host, port))

            def login(self, user, pwd):
                recorded.append(('login', user))
                return 'OK', [b'ok']

            def select(self, mailbox, readonly=False):
                recorded.append(('select', mailbox, readonly))
                return 'OK', [b'1']

            def uid(self, cmd, *args):
                recorded.append(('uid', cmd, args))
                if cmd == 'SEARCH':
                    return 'OK', [b'42']
                if cmd == 'FETCH':
                    raw = (
                        b'From: Dosen <dosen@apps.ipb.ac.id>\r\n'
                        b'Subject: Info Kuliah\r\n'
                        b'Message-ID: <imap-42@ipb>\r\n'
                        b'\r\n'
                        b'Zoom: https://zoom.us/j/987654321\r\n'
                    )
                    return 'OK', [(b'42 (BODY[] {120})', raw)]
                return 'NO', []

            def noop(self):
                return 'OK', [b'']

            def logout(self):
                recorded.append(('logout',))

        adapter = ImapAdapter(
            host='imap.gmail.com', username='rafid@apps.ipb.ac.id', password='app-password',
            imap_factory=FakeImap,
        )
        res = adapter.fetch_new(cursor='')
        self.assertEqual(len(res['messages']), 1)
        self.assertEqual(res['next_cursor'], '42')
        # Verify EXAMINE (readonly=True) and BODY.PEEK[]
        select_calls = [c for c in recorded if c[0] == 'select']
        self.assertTrue(select_calls and all(c[2] is True for c in select_calls))
        fetch_calls = [c for c in recorded if c[0] == 'uid' and c[1] == 'FETCH']
        self.assertTrue(fetch_calls and all('BODY.PEEK[]' in str(c[2]) for c in fetch_calls))

    def test_parse_ics_attachment_converts_utc_to_wib(self):
        ics = (
            'BEGIN:VCALENDAR\r\n'
            'BEGIN:VEVENT\r\n'
            'UID:ev-1\r\n'
            'SUMMARY:Rapat Koordinasi\r\n'
            ' Organisasi\r\n'
            'DTSTART:20261223T030000Z\r\n'
            'DTEND:20261223T043000Z\r\n'
            'LOCATION:Ruang Sidang\r\n'
            'URL:https://meet.google.com/xyz-1234-abc\r\n'
            'STATUS:CANCELLED\r\n'
            'END:VEVENT\r\n'
            'END:VCALENDAR\r\n'
        )
        events = parse_ics_attachment(ics)
        self.assertEqual(len(events), 1)
        ev = events[0]
        self.assertEqual(ev['summary'], 'Rapat KoordinasiOrganisasi')
        self.assertEqual(ev['start_wib'], '2026-12-23T10:00:00+07:00')
        self.assertEqual(ev['end_wib'], '2026-12-23T11:30:00+07:00')
        self.assertTrue(ev['cancelled'])


if __name__ == '__main__':
    unittest.main()
