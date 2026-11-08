from contextlib import closing
import csv
import io
import json
from pathlib import Path
import sqlite3
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.logbook import Logbook, COLUMNS
from john.identity import Caller
from john.store import Store
from john.vault import Vault
import test_store_compatibility as legacy


class LogbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        legacy.LegacyStoreTests.setUpClass()
        cls.addClassCleanup(legacy.LegacyStoreTests.doClassCleanups)

    def setUp(self):
        self.home = tempfile.TemporaryDirectory(prefix='john-logbook-')
        self.addCleanup(self.home.cleanup)
        root = Path(self.home.name)
        self.database = root / 'bot.db'
        with closing(sqlite3.connect(legacy.LegacyStoreTests.fixture)) as source, closing(sqlite3.connect(self.database)) as target:
            source.backup(target)
        self.store = Store(self.database)
        self.addCleanup(self.store.close)
        self.caller = Caller('90001@lid', ('90001@lid', '15551230001@c.us'), True)
        self.cache = root / 'cache'
        self.cache.mkdir()
        self.photo = self.cache / 'fixture.jpg'
        self.photo.write_bytes(b'\xff\xd8\xfffixture-original-evidence')
        self.vault = Vault(self.store, root / 'vault', [self.cache])
        self.logbook = Logbook(self.store, self.vault)

    def test_draft_persists_original_before_any_analysis_and_deduplicates(self):
        draft = self.logbook.draft(self.caller, self.photo, 'fixture-message')
        self.assertEqual(set(draft['missing']), set(COLUMNS) - {'file'})
        evidence = self.vault.get(self.caller, draft['vault_id'])
        self.assertEqual(Path(evidence['path']).read_bytes(), self.photo.read_bytes())
        self.assertEqual(self.logbook.draft(self.caller, self.photo, 'fixture-message')['id'], draft['id'])
        self.assertEqual(len(self.logbook.entries(self.caller)), 1)

    def test_books_preserve_selection_and_isolate_updates(self):
        row = self.logbook.draft(self.caller, self.photo, 'first')
        book = self.logbook.create_book(self.caller, 'Second book')
        self.assertEqual(self.logbook.entries(self.caller), [])
        with self.assertRaises(LookupError):
            self.logbook.update(self.caller, row['id'], {'keterangan': 'Wrong book'})
        self.assertEqual(self.logbook.active(self.caller)['id'], book['id'])
        self.logbook.select(self.caller, 1)
        self.assertEqual(self.logbook.entries(self.caller)[0]['id'], row['id'])

    def test_validation_and_revision(self):
        row = self.logbook.draft(self.caller, self.photo, 'first')
        for patch in [{'tanggal': '31/02/2026'}, {'mulai': '25:00'}, {'keterangan': 'x' * 4001},
                      {'mulai': '19:00', 'selesai': '18:00'}, {'invented_field': 'no'}]:
            with self.assertRaises(ValueError):
                self.logbook.update(self.caller, row['id'], patch)
        updated = self.logbook.update(self.caller, row['id'], {'tanggal': '30/10/2026', 'mulai': '18:00', 'selesai': '19:00',
                                                               'kategori': 'Makanan & Minuman', 'nominal': '25000'})
        self.assertEqual(updated['revision'], 2)
        self.assertEqual(updated['kategori'], 'Makanan & Minuman')
        self.assertEqual(updated['nominal'], '25000')
        self.assertNotIn('tanggal', updated['missing'])
        self.assertIn('lokasi', updated['missing'])

    def test_record_creates_manual_entry_with_category(self):
        entry = self.logbook.record(self.caller, {
            'tanggal': '2026-11-09',
            'mulai': '12:00:00',
            'tipe': 'pengeluaran',
            'keterangan': 'Ayam geprek',
            'kategori': 'Makanan & Minuman',
            'nominal': '15000',
            'berita': 'Nominal: Rp 15,000 | Ref: chat'
        })
        self.assertIsNotNone(entry['id'])
        self.assertEqual(entry['kategori'], 'Makanan & Minuman')
        self.assertEqual(entry['nominal'], '15000')
        self.assertEqual(entry['tipe'], 'pengeluaran')
        self.assertIn('manual', entry['source'])

    def test_export_has_exact_columns_original_evidence_and_formula_escaping(self):
        row = self.logbook.draft(self.caller, self.photo, 'first')
        with self.assertRaises(ValueError):
            self.logbook.export(self.caller, Path(self.home.name) / 'empty.tar.gz')
        self.logbook.update(self.caller, row['id'], {
            'tanggal': '30/10/2026', 'mulai': '18:00', 'selesai': '19:00', 'keterangan': '=formula',
            'tipe': 'Foto', 'lokasi': 'Fixture', 'berita': 'Kegiatan'})
        output = Path(self.home.name) / 'export.tar.gz'
        self.logbook.export(self.caller, output)
        with tarfile.open(output) as archive:
            rows = list(csv.reader(io.StringIO(archive.extractfile('data.csv').read().decode())))
            self.assertEqual(rows[0], list(COLUMNS))
            self.assertEqual(rows[1][3], "'=formula")
            self.assertEqual(archive.extractfile(rows[1][4]).read(), self.photo.read_bytes())

    def test_group_and_outside_cache_paths_are_denied(self):
        with self.assertRaises(PermissionError):
            self.logbook.draft(Caller('12345@g.us', ('12345@g.us',)), self.photo, 'group-message')
        outside = Path(self.home.name) / 'outside.jpg'
        outside.write_bytes(self.photo.read_bytes())
        with self.assertRaises(PermissionError):
            self.logbook.draft(self.caller, outside, 'outside-message')

    def test_stored_path_cannot_escape_vault(self):
        row = self.logbook.draft(self.caller, self.photo, 'first')
        self.store.db.execute('UPDATE vault_files SET filepath=? WHERE id=?', ('/etc/passwd', row['vault_id']))
        self.store.db.commit()
        with self.assertRaises(PermissionError):
            self.vault.get(self.caller, row['vault_id'])
