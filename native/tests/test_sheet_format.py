import hashlib
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.sheets import (GoogleClient, FINANCE_HEADERS, SHEET_HEADERS, sync_user_finance,
                         message_time, chat_log, evidence_link)
from john.message_evidence import capture_message, current_message
import test_logbook as fixtures


class SheetFormatTests(unittest.TestCase):
    setUpClass = fixtures.LogbookTests.__dict__['setUpClass']
    setUp = fixtures.LogbookTests.setUp

    def test_message_metadata_is_immutable_and_raw_chat_wins_over_model_text(self):
        self.logbook.create_book(self.caller, 'Keuangan Pribadi')
        message = {'message_id': 'first', 'at': '2026-11-10T02:15:12+00:00', 'text': 'makan 18000'}
        row = self.logbook.record(self.caller, {'tanggal': '2026-11-10', 'tipe': 'pengeluaran',
                                              'keterangan': 'Makan', 'mulai': '12:00',
                                              'berita': 'Nominal: invented'}, message=message)
        self.assertEqual(message_time(row), '09:15:12')
        self.assertEqual(chat_log(row), 'makan 18000')
        self.assertNotIn('selesai', row['missing'])
        self.assertNotIn('lokasi', row['missing'])
        row = self.logbook.update(self.caller, row['id'], {'keterangan': 'Makan sore'},
                                  message={'message_id': 'correction', 'at': '2026-11-10T03:00:00+00:00',
                                           'text': 'koreksi: makan sore'})
        self.assertEqual(message_time(row), '09:15:12')
        self.assertEqual(chat_log(row), 'makan 18000\nkoreksi: makan sore')
        with self.assertRaises(ValueError):
            self.logbook.update(self.caller, row['id'], {'_message_at': 'fake'})
        self.assertEqual(evidence_link(None, self.caller, None, row, 'book', 'folder'), '')
        self.assertEqual(message_time({'mulai': '12:00'}), '')
        self.assertEqual(chat_log({'berita': 'Nominal: Rp 18,000 | Ref: makan 18'}), 'makan 18')

    def test_correction_of_old_entry_does_not_invent_original_message_time(self):
        row = self.logbook.record(self.caller, {'berita': 'Nominal: Rp 18 | Ref: original chat'})
        row = self.logbook.update(self.caller, row['id'], {'keterangan': 'Correction'}, message={
            'message_id': 'later', 'at': '2026-11-10T02:15:00+00:00', 'text': 'correction chat'})
        self.assertEqual(message_time(row), '')
        self.assertEqual(chat_log(row), 'original chat\ncorrection chat')

    def test_photo_link_uses_scoped_vault_and_private_files_folder(self):
        row = self.logbook.draft(self.caller, self.photo, 'photo-message')
        calls = []
        class Client:
            def ensure_subfolder(self, folder, name):
                calls.append((folder, name)); return 'private_files'
            def upload_evidence(self, folder, key, evidence):
                calls.append((folder, evidence['id']))
                return 'https://drive.google.com/file/d/photo_id/view'
        url = evidence_link(self.vault, self.caller, Client(), row, 'book', 'user_folder')
        self.assertIn('/photo_id/view', url)
        self.assertEqual(calls[0], ('user_folder', 'files'))
        self.assertEqual(calls[1], ('private_files', row['vault_id']))

    def test_message_capture_is_bound_to_authenticated_chat_user_and_message(self):
        source = SimpleNamespace(chat_id='alice', user_id='alice', chat_type='dm',
                                 platform=SimpleNamespace(value='whatsapp'))
        event = SimpleNamespace(source=source, internal=False, message_id='msg', raw_message={
            'body': 'original user caption', 'timestamp': 1794276912}, text='rewritten text',
            timestamp=datetime.now(timezone.utc))
        capture_message(event)
        session = {'HERMES_SESSION_CHAT_ID': 'alice', 'HERMES_SESSION_USER_ID': 'alice',
                   'HERMES_SESSION_MESSAGE_ID': 'msg'}
        result = current_message(session.get)
        self.assertEqual(result['text'], 'original user caption')
        self.assertEqual(result['at'], datetime.fromtimestamp(1794276912, timezone.utc).isoformat())
        session['HERMES_SESSION_CHAT_ID'] = 'bob'
        self.assertIsNone(current_message(session.get))

    def test_new_finance_headers_have_links_and_raw_chat_without_internal_columns(self):
        written = []
        class Client:
            def write_sheet(self, ident, rows, tab=None): written.append(rows)
            def write_finance_summary(self, ident, rows): written.append(rows)
        row = {'id': 1, 'source': '1:manual:legacy', 'vault_id': 1, 'tanggal': '2026-11-10',
               'nominal': '18000', '_message_at': '2026-11-10T02:15:12+00:00',
               '_chat_log': [{'id': '1', 'text': 'makan 18000'}]}
        sync_user_finance(self.store, self.caller, Client(), [row], folder_id='finance',
                          owner_folder_id='owner', book={'id': 1, 'spreadsheet_id': 'existing'})
        self.assertEqual(written[0][0], FINANCE_HEADERS)
        self.assertEqual(written[0][1][1], '09:15:12')
        self.assertEqual(written[0][1][6:], ['', 'makan 18000'])
        self.assertEqual(written[0], written[1])
        self.assertFalse(set(['mulai', 'selesai', 'lokasi', 'id', 'status']) & set(SHEET_HEADERS))

    def test_photo_upload_retries_metadata_only_file_and_verifies_bytes(self):
        payload = self.photo.read_bytes()
        checksum = hashlib.md5(payload, usedforsecurity=False).hexdigest()
        calls = []
        def request(method, url, body=None, headers=None):
            calls.append((method, url, body, headers))
            if method == 'GET': return {'files': [{'id': 'photo_id', 'size': '0'}]}
            if '/upload/' in url: return {'id': 'photo_id', 'size': str(len(payload)), 'md5Checksum': checksum}
            return {}
        client = GoogleClient({}, request=request); client._token = 'fixture'
        with patch.object(client, 'ensure_parent') as parent:
            link = client.upload_evidence('private_files', 'entry_key', {'path': str(self.photo), 'mimetype': 'image/jpeg'})
        upload = next(call for call in calls if '/upload/' in call[1])
        self.assertEqual(upload[0], 'PATCH')
        self.assertEqual(upload[2], payload)
        parent.assert_called_once_with('photo_id', 'private_files')
        self.assertIn('/photo_id/view', link)
        self.assertFalse(any('/permissions' in call[1] for call in calls))

    def test_sheet_rewrite_clears_removed_columns_and_stale_rows_using_raw_cells(self):
        calls = []
        def request(method, url, body=None, headers=None):
            calls.append((method, url, body))
            return {'sheets': [{'properties': {'title': 'Sheet1', 'sheetId': 0,
                'gridProperties': {'rowCount': 1000, 'columnCount': 10}}}]} if method == 'GET' else {}
        client = GoogleClient({}, request=request); client._token = 'fixture'
        client.write_sheet('sheet', [SHEET_HEADERS, ['date', 'time', '=raw chat', '', '', 'log']], tab=None)
        clear = next(body for _, url, body in calls if url.endswith('/values:batchClear'))
        self.assertIn("'Sheet1'!G:J", clear['ranges'])
        self.assertIn("'Sheet1'!A3:J", clear['ranges'])
        self.assertIn('valueInputOption=RAW', calls[-1][1])

    def test_legacy_summary_keeps_sheet_id_and_removes_old_header(self):
        from john.logbook import COLUMNS
        calls = []
        def request(method, url, body=None, headers=None):
            calls.append((method, url, body))
            if '/values/Sheet1' in url: return {'values': [list(COLUMNS) + ['id', 'status']]}
            return {'sheets': [{'properties': {'sheetId': 0, 'title': 'Sheet1'}}]} if method == 'GET' else {}
        client = GoogleClient({}, request=request); client._token = 'fixture'
        with patch.object(client, 'write_sheet') as write:
            client.write_finance_summary('sheet', [FINANCE_HEADERS])
        rename = next(body for method, _, body in calls if method == 'POST')
        self.assertEqual(rename['requests'][0]['updateSheetProperties']['properties'],
                         {'sheetId': 0, 'title': 'Ringkasan'})
        write.assert_called_once_with('sheet', [FINANCE_HEADERS], tab='Ringkasan')
