from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from backup import create_backup
from verify_backup import verify_backup


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory(prefix='john-backup-')
        self.addCleanup(self.home.cleanup)
        self.root = Path(self.home.name)
        self.db = self.root / 'bot.db'
        self.vault = self.root / 'vault'
        self.vault.mkdir()
        (self.vault / 'photo.jpg').write_bytes(b'original-evidence')
        self.connection = sqlite3.connect(self.db)
        self.addCleanup(self.connection.close)
        self.connection.execute('PRAGMA journal_mode=WAL')
        self.connection.execute('CREATE TABLE records(id INTEGER PRIMARY KEY, data TEXT)')
        self.connection.execute('INSERT INTO records(data) VALUES (?)', ('committed WAL row',))
        self.connection.commit()

    def test_backup_restores_wal_rows_and_evidence(self):
        target = self.root / 'backup'
        create_backup(self.db, self.vault, target)
        self.assertTrue(verify_backup(target)['ok'])
        with closing(sqlite3.connect(target / 'bot.db')) as restored:
            self.assertEqual(restored.execute('SELECT data FROM records').fetchone()[0], 'committed WAL row')
        self.assertEqual((target / 'vault/photo.jpg').read_bytes(), b'original-evidence')

    def test_changed_evidence_is_detected(self):
        target = self.root / 'backup'
        create_backup(self.db, self.vault, target)
        (target / 'vault/photo.jpg').write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            verify_backup(target)

    def test_nested_destination_and_existing_backup_are_rejected(self):
        with self.assertRaises(ValueError):
            create_backup(self.db, self.vault, self.vault / 'backup')
        target = self.root / 'backup'
        create_backup(self.db, self.vault, target)
        with self.assertRaises(FileExistsError):
            create_backup(self.db, self.vault, target)

    def test_manifest_cannot_escape_backup_root(self):
        target = self.root / 'backup'
        create_backup(self.db, self.vault, target)
        manifest = json.loads((target / 'manifest.json').read_text())
        manifest['files']['../escape'] = {'sha256': '0' * 64, 'size': 0}
        (target / 'manifest.json').write_text(json.dumps(manifest))
        with self.assertRaises(ValueError):
            verify_backup(target)
