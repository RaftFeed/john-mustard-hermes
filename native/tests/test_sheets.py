import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from john.sheets import GoogleClient, sync_logbooks, sync_user_finance, FINANCE_HEADERS
import install_sheets_retry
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


class RetryInstallerTests(unittest.TestCase):
    def test_retry_job_is_created_once_and_runs_the_sync_script(self):
        jobs = []

        def dispatch(_name, args):
            if args['action'] == 'list':
                return {'success': True, 'jobs': jobs}
            jobs.append({'name': args['name'], 'job_id': 'job-1', **args})
            return {'success': True, 'job_id': 'job-1'}

        with tempfile.TemporaryDirectory() as home:
            for _ in range(2):
                self.assertEqual(install_sheets_retry.install(home, '/hermes', dispatch=dispatch), 'job-1')
            script = (Path(home) / 'scripts' / jobs[0]['script']).read_text()
        self.assertEqual(len(jobs), 1)
        self.assertEqual((jobs[0]['schedule'], jobs[0]['no_agent'], jobs[0]['deliver']), ('*/5 * * * *', True, 'local'))
        self.assertIn("'/hermes'", script)
        self.assertIn('sync_sheets.py', script)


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
            def write_finance_summary(self, ident, values):
                pass
            def write_sheet(self, ident, values, tab=None):
                written.append((ident, values))
        result = sync_logbooks(self.logbook, self.caller, Client(), folder_id='fixture_folder')
        self.assertTrue(result['synced'])
        self.assertEqual(len(written), 2)
        self.assertEqual(self.logbook.active(self.caller)['spreadsheet_id'], 'fixture_sheet_2')
        self.assertEqual(self.store.get_setting('logbook_dirty'), '0')

    def test_sync_user_finance_includes_category_column_and_detection(self):
        written = []
        class FinanceClient:
            def ensure_subfolder(self, parent_folder, name):
                return f"subfolder_{name}"
            def ensure_finance_sheet(self, title, folder, key):
                return 'fixture_finance_sheet'
            def write_finance_summary(self, ident, values):
                pass
            def write_sheet(self, ident, values, tab=None):
                written.append((ident, values, tab))

        entries = [
            {
                'id': 1, 'tanggal': '2026-11-03', 'mulai': '12:00:00', 'tipe': 'pengeluaran',
                'keterangan': 'Ayam baput (Rp 18,000)', 'kategori': 'Makanan & Minuman',
                'nominal': '18000', 'berita': 'Ref chat'
            },
            {
                'id': 2, 'tanggal': '2026-11-04', 'mulai': '13:00:00', 'tipe': 'pengeluaran',
                'keterangan': 'Bensin pertalite', 'kategori': '',
                'nominal': '', 'berita': 'Nominal: Rp 30,000 | Ref: Pertalite verza'
            }
        ]

        url = sync_user_finance(self.store, self.caller, FinanceClient(), entries, folder_id='root_folder')
        self.assertIn('fixture_finance_sheet', url)
        self.assertEqual(len(written), 1)
        ident, values, tab = written[0]
        self.assertEqual(ident, 'fixture_finance_sheet')
        self.assertEqual(values[0], FINANCE_HEADERS)
        self.assertIn('Kategori', FINANCE_HEADERS)
        self.assertEqual(FINANCE_HEADERS[3], 'Kategori')

        # Row 1 has explicit category
        row1 = values[1]
        self.assertEqual(row1[2], 'pengeluaran')
        self.assertEqual(row1[3], 'Makanan & Minuman')
        self.assertEqual(row1[4], '18000')

        # Row 2 has auto-detected category from transport keywords & extracted nominal from berita
        row2 = values[2]
        self.assertEqual(row2[2], 'pengeluaran')
        self.assertEqual(row2[3], 'Transportasi')
        self.assertEqual(row2[4], 'Rp 30,000')

class MovedFolderTests(unittest.TestCase):
    setUpClass = SheetsSyncTests.__dict__['setUpClass']
    setUp = SheetsSyncTests.setUp
    def test_explicit_folders_reuse_moved_book_ids_without_provisioning(self):
        finance = self.logbook.create_book(self.caller, 'Keuangan Pribadi')
        with self.store.db:
            self.store.db.execute("UPDATE logbook_books SET spreadsheet_id='moved_' || id")
        writes = []
        class Client:
            def ensure_subfolder(self, parent, name):
                if name != 'files' or parent not in {'rafid_folder', 'rafid_finance'}:
                    raise AssertionError('Must not recreate the old folder hierarchy')
                return 'private_files'
            def ensure_parent(self, ident, folder):
                if folder != 'rafid_finance':
                    raise AssertionError('Wrong finance user folder')
            def ensure_finance_sheet(self, *args):
                raise AssertionError('Must reuse the existing finance file')
            def ensure_book(self, book, folder, key):
                if folder != 'rafid_folder':
                    raise AssertionError('Wrong logbook target')
                return book['spreadsheet_id']
            def write_finance_summary(self, ident, values):
                pass
            def write_sheet(self, ident, values, tab=None):
                writes.append((ident, tab))
        result = sync_logbooks(self.logbook, self.caller, Client(), folder_id='root',
                               owner_folder_id='rafid_folder', finance_folder_id='finance_folder', finance_owner_folder_id='rafid_finance')
        self.assertTrue(result['synced'])
        self.assertIn(('moved_1', None), writes)
        self.assertTrue(any(ident == f"moved_{finance['id']}" and tab is not None for ident, tab in writes))
        self.assertEqual(self.store.get_setting('logbook_dirty'), '0')

    def test_finance_existing_id_and_logbook_date_keep_the_correct_month(self):
        writes = []
        class Client:
            def write_finance_summary(self, ident, values):
                pass
            def write_sheet(self, ident, values, tab=None):
                writes.append((ident, tab, values))
        url = sync_user_finance(self.store, self.caller, Client(),
                               [{'tanggal': '08/09/2026', 'nominal': 12000}],
                               folder_id='finance_folder', book={'id': 1, 'spreadsheet_id': 'moved_sheet'},
                               owner_folder_id='rafid_finance')
        self.assertIn('/moved_sheet/', url)
        self.assertEqual(writes[0][1], 'September')
        self.assertEqual(writes[0][2][1][4], '12000')


class FinanceFolderIsolationTests(unittest.TestCase):
    def test_each_dm_uses_its_own_folder_and_book(self):
        from john.identity import Caller
        folders, writes, moves = [], [], []
        class Client:
            def ensure_subfolder(self, parent, name):
                folders.append((parent, name))
                return name
            def ensure_parent(self, ident, folder):
                moves.append((ident, folder))
            def write_finance_summary(self, ident, values):
                pass
            def write_sheet(self, ident, rows, tab=None):
                writes.append(ident)
        for number in ['10001', '10002']:
            caller = Caller(number + '@s.whatsapp.net', (), False)
            book = {'id': int(number), 'name': 'Keuangan - ' + caller.chat_id,
                    'spreadsheet_id': 'sheet_' + number}
            sync_user_finance(None, caller, Client(), [], folder_id='finance_root', book=book, relocate=True)
        self.assertEqual(len(set(name for _, name in folders)), 2)
        self.assertEqual(writes, ['sheet_10001', 'sheet_10002'])
        self.assertEqual(moves, [('sheet_10001', folders[0][1]), ('sheet_10002', folders[1][1])])

    def test_move_verifies_parent_without_changing_permissions(self):
        calls = []
        def request(method, url, body=None, headers=None):
            calls.append((method, url))
            return {'parents': ['old_folder' if method == 'GET' else 'user_folder']}
        client = GoogleClient({}, request=request)
        client._token = 'fixture'
        client.ensure_parent('existing_sheet', 'user_folder')
        self.assertEqual(calls[1][0], 'PATCH')
        self.assertIn('addParents=user_folder', calls[1][1])
        self.assertIn('removeParents=old_folder', calls[1][1])
        self.assertTrue(all('/permissions' not in url for _, url in calls))

    def test_new_finance_sheet_does_not_enable_public_link_sharing(self):
        calls = []
        def request(method, url, body=None, headers=None):
            calls.append((method, url, body))
            return {'files': []} if method == 'GET' else {'id': 'new_private_sheet'}
        client = GoogleClient({}, request=request)
        client._token = 'fixture'
        self.assertEqual(client.ensure_finance_sheet('Finance', 'user_folder', 'user_key'), 'new_private_sheet')
        self.assertTrue(all('/permissions' not in url for _, url, _ in calls))


class FinanceSharingTests(unittest.TestCase):
    setUpClass = SheetsSyncTests.__dict__['setUpClass']
    setUp = SheetsSyncTests.setUp

    def test_email_reader_is_verified_and_repeated_request_is_idempotent(self):
        calls = []
        permission = {'id': 'perm', 'type': 'user', 'role': 'reader', 'emailAddress': 'user@example.com'}
        def request(method, url, body=None, headers=None):
            calls.append((method, url, body))
            if method == 'GET':
                return {'permissions': [] if len(calls) == 1 else [permission]}
            return permission
        client = GoogleClient({}, request=request)
        client._token = 'fixture'
        client.share_reader('own_folder', 'user@example.com')
        client.share_reader('own_folder', 'user@example.com')
        posts = [body for method, _, body in calls if method == 'POST']
        self.assertEqual(posts, [{'type': 'user', 'role': 'reader', 'emailAddress': 'user@example.com'}])
        with self.assertRaises(ValueError):
            client.share_reader('own_folder', 'user@example.com\nother@example.com')

    def test_dm_sharing_ignores_foreign_id_and_only_shares_own_folder(self):
        from john.identity import Caller
        from john.tools import dispatch
        from unittest.mock import patch
        caller = Caller('10001@s.whatsapp.net', (), False)
        book = self.logbook.active(caller)
        with self.store.db:
            self.store.db.execute("UPDATE logbook_books SET spreadsheet_id='own_sheet' WHERE id=?", (book['id'],))
        credentials = Path(self.home.name) / 'fixture-credential.json'
        credentials.write_text('{}')
        config = {'JOHN_VAULT_ROOT': str(Path(self.home.name) / 'vault'), 'LOGBOOK_GOOGLE_CREDENTIALS': str(credentials),
                  'FINANCE_FOLDER_ID': 'finance_root'}
        calls = []
        class Client:
            def __init__(self, credentials): pass
            def ensure_subfolder(self, parent, name):
                self_name = 'Keuangan - 10001_s_whatsapp_net'
                if name != self_name: raise AssertionError('Foreign user folder')
                return 'own_folder'
            def ensure_parent(self, ident, target): calls.append(('move', ident, target))
            def share_reader(self, target, email):
                calls.append(('share', target, email))
                return {'role': 'reader'}
        with patch('john.sheets.GoogleClient', Client):
            result = dispatch(self.store, caller, 'john_logbook',
                              {'action': 'share', 'id': 99999, 'email': 'user@example.com'}, config.get, {}.get)
        self.assertTrue(result['shared'])
        self.assertEqual(calls, [('move', 'own_sheet', 'own_folder'), ('share', 'own_folder', 'user@example.com')])
        link = dispatch(self.store, caller, 'john_logbook', {'action': 'link'}, config.get, {}.get)
        self.assertIn('/own_sheet/', link['url'])

    def test_group_sharing_is_rejected_before_google_calls(self):
        from john.identity import Caller
        from john.tools import dispatch
        caller = Caller('123@g.us', (), False)
        book = self.logbook.active(caller)
        with self.store.db:
            self.store.db.execute("UPDATE logbook_books SET spreadsheet_id='group_sheet' WHERE id=?", (book['id'],))
        with self.assertRaises(PermissionError):
            dispatch(self.store, caller, 'john_logbook', {'action': 'share', 'email': 'user@example.com'},
                     {'JOHN_VAULT_ROOT': str(Path(self.home.name) / 'vault')}.get, {}.get)
