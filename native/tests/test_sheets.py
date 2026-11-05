import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.sheets import GoogleClient, sync_logbooks
import test_logbook as logbook_tests


class GoogleClientTests(unittest.TestCase):
    def test_refresh_and_write_existing_book_use_fixed_hosts_and_raw_values(self):
        calls = []

        def request(method, url, body=None, headers=None):
            calls.append((method, url, body, headers))
            if url == 'https://oauth2.googleapis.com/token':
                return {'access_token': 'fixture-token'}
            if method == 'GET':
                return {'sheets': [{'properties': {'title': 'Existing tab', 'sheetId': 1,
                                                 'gridProperties': {'rowCount': 1000, 'columnCount': 10}}}]}
            return {}

        client = GoogleClient({'type': 'authorized_user', 'client_id': 'fixture', 'client_secret': 'fixture',
                               'refresh_token': 'fixture'}, request=request)
        client.write_sheet('fixture_sheet', [['=RAW fixture']], tab=None)
        self.assertEqual(calls[0][1], 'https://oauth2.googleapis.com/token')
        self.assertIn('valueInputOption=RAW', calls[-1][1])
        self.assertEqual(calls[-1][2]['values'], [['=RAW fixture']])

    def test_duplicate_provisioning_and_invalid_ids_are_rejected(self):
        client = GoogleClient({}, request=lambda *args, **kwargs: {'files': [{'id': 'a'}, {'id': 'b'}]})
        client._token = 'fixture'
        with self.assertRaises(ValueError):
            client.ensure_book({'id': 1, 'name': 'Fixture', 'spreadsheet_id': ''}, 'folder', 'instance:1')
        with self.assertRaises(ValueError):
            client.write_sheet('../outside', [['no']])


class SheetsSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        logbook_tests.LogbookTests.setUpClass()
        cls.addClassCleanup(logbook_tests.LogbookTests.doClassCleanups)

    setUp = logbook_tests.LogbookTests.setUp

    def test_sync_failure_retains_dirty_state(self):
        self.store.set_setting('logbook_dirty', '1')
        class BrokenClient:
            def write_sheet(self, *args, **kwargs):
                raise RuntimeError('synthetic HTTP 503')
        result = sync_logbooks(self.logbook, self.caller, BrokenClient(), sheet_id='fixture_sheet')
        self.assertFalse(result['synced'])
        self.assertEqual(self.store.get_setting('logbook_dirty'), '1')
        self.assertNotIn('503', self.store.get_setting('logbook_sync_error'))

    def test_revision_changed_during_sync_stays_dirty(self):
        row = self.logbook.draft(self.caller, self.photo, 'first')
        logbook, caller = self.logbook, self.caller
        class ChangingClient:
            def write_sheet(self, *args, **kwargs):
                logbook.update(caller, row['id'], {'keterangan': 'Changed during request'})
        result = sync_logbooks(self.logbook, self.caller, ChangingClient(), sheet_id='fixture_sheet')
        self.assertFalse(result['synced'])
        self.assertEqual(self.store.get_setting('logbook_dirty'), '1')

    def test_per_book_ids_and_snapshot_success_are_persisted(self):
        self.logbook.create_book(self.caller, 'Second book')
        written = []
        class Client:
            def ensure_subfolder(self, parent_folder, name):
                return f"subfolder_{name}"
            def ensure_book(self, book, folder, key):
                return f"fixture_sheet_{book['id']}"
            def write_sheet(self, ident, values, tab=None):
                written.append((ident, values))
        result = sync_logbooks(self.logbook, self.caller, Client(), folder_id='fixture_folder')
        self.assertTrue(result['synced'])
        self.assertEqual(len(written), 2)
        self.assertEqual(self.logbook.active(self.caller)['spreadsheet_id'], 'fixture_sheet_2')
        self.assertEqual(self.store.get_setting('logbook_dirty'), '0')
