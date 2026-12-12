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

    def test_v2_backup_includes_knowledge_state_archive_and_excludes_secrets(self):
        from restore_backup import restore_backup

        knowledge = self.root / 'knowledge'
        (knowledge / 'facts').mkdir(parents=True)
        (knowledge / 'facts' / 'note.md').write_text('# Fact\nHello\n', encoding='utf-8')
        (knowledge / '.memory_index.sqlite').write_bytes(b'cache-db')
        (knowledge / '.env').write_text('API_KEY=secret', encoding='utf-8')
        (knowledge / 'oauth_token.json').write_text('{"token":"x"}', encoding='utf-8')

        owner_state = self.root / 'owner_state.db'
        with closing(sqlite3.connect(owner_state)) as state_conn:
            state_conn.execute('CREATE TABLE sessions(id TEXT PRIMARY KEY)')
            state_conn.execute('INSERT INTO sessions(id) VALUES (?)', ('sess-1',))
            state_conn.commit()

        target = self.root / 'backup-v2'
        result = create_backup(
            self.db,
            self.vault,
            target,
            knowledge=knowledge,
            state_dbs={'owner': owner_state},
            archive=True,
        )
        self.assertEqual(result['version'], 2)
        self.assertTrue(Path(result['archive']).is_file())
        verified = verify_backup(target)
        self.assertEqual(verified['version'], 2)
        self.assertTrue((target / 'knowledge/facts/note.md').is_file())
        self.assertFalse((target / 'knowledge/.memory_index.sqlite').exists())
        self.assertFalse((target / 'knowledge/.env').exists())
        self.assertFalse((target / 'knowledge/oauth_token.json').exists())

        # Tampered state DB is detected
        (target / 'state/owner.db').write_bytes(b'corrupted-state')
        with self.assertRaises(ValueError):
            verify_backup(target)

        # Dry-run and apply restore from clean v2 archive
        target2 = self.root / 'backup-v2-clean'
        res2 = create_backup(
            self.db,
            self.vault,
            target2,
            knowledge=knowledge,
            state_dbs={'owner': owner_state},
            archive=True,
        )
        restore_root = self.root / 'restored'
        dry = restore_backup(
            res2['archive'],
            target_db=restore_root / 'bot.db',
            target_vault=restore_root / 'vault',
            target_knowledge=restore_root / 'knowledge',
            target_state_dbs={'owner': restore_root / 'owner_state.db'},
            apply=False,
        )
        self.assertTrue(dry['dry_run'])
        self.assertFalse((restore_root / 'bot.db').exists())

        applied = restore_backup(
            res2['archive'],
            target_db=restore_root / 'bot.db',
            target_vault=restore_root / 'vault',
            target_knowledge=restore_root / 'knowledge',
            target_state_dbs={'owner': restore_root / 'owner_state.db'},
            apply=True,
        )
        self.assertTrue(applied['applied'])
        self.assertEqual((restore_root / 'knowledge/facts/note.md').read_text(encoding='utf-8'), '# Fact\nHello\n')
        with closing(sqlite3.connect(restore_root / 'owner_state.db')) as restored_state:
            self.assertEqual(restored_state.execute('SELECT id FROM sessions').fetchone()[0], 'sess-1')

        # Overwrite protection when force=False
        with self.assertRaises(FileExistsError):
            restore_backup(
                res2['archive'],
                target_db=restore_root / 'bot.db',
                target_vault=restore_root / 'vault',
                apply=True,
                force=False,
            )

    def test_dashboard_native_backup_operations(self):
        import os
        import dashboard_native

        backup_dir = self.root / 'backups'
        knowledge = self.root / 'knowledge'
        (knowledge / 'facts').mkdir(parents=True)
        (knowledge / 'facts' / 'a.md').write_text('# A\n', encoding='utf-8')
        home = self.root / 'home' / 'profiles' / 'owner'
        home.mkdir(parents=True)
        with closing(sqlite3.connect(home / 'state.db')) as conn:
            conn.execute('CREATE TABLE sessions(id TEXT PRIMARY KEY)')
            conn.commit()

        prev = {k: os.environ.get(k) for k in ('JOHN_BACKUP_DIR', 'JOHN_DB_PATH', 'JOHN_VAULT_PATH', 'JOHN_KNOWLEDGE_ROOT')}
        os.environ['JOHN_BACKUP_DIR'] = str(backup_dir)
        os.environ['JOHN_DB_PATH'] = str(self.db)
        os.environ['JOHN_VAULT_PATH'] = str(self.vault)
        os.environ['JOHN_KNOWLEDGE_ROOT'] = str(knowledge)
        try:
            empty_list = dashboard_native.response({'action': 'backup_list'}, home)
            self.assertTrue(empty_list['ok'])
            self.assertEqual(empty_list['result']['backups'], [])

            created = dashboard_native.response({'action': 'backup_create'}, home)
            self.assertTrue(created['ok'])
            backup_id = created['result']['id']
            self.assertTrue(created['result']['verified'])

            listed = dashboard_native.response({'action': 'backup_list'}, home)
            self.assertTrue(listed['ok'])
            self.assertEqual(len(listed['result']['backups']), 1)
            self.assertEqual(listed['result']['backups'][0]['id'], backup_id)

            archived = dashboard_native.response({'action': 'backup_archive', 'id': backup_id}, home)
            self.assertTrue(archived['ok'])
            self.assertTrue(Path(archived['result']['file']).is_file())
        finally:
            for k, v in prev.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
