"""Snapshots before deploy and the restore drill. Runs without Hermes."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import snapshot  # noqa: E402


def database(path, rows=3):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE items (id INTEGER)')
        db.executemany('INSERT INTO items VALUES (?)', [(n,) for n in range(rows)])


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / 'john-native'
        business = self.root.parent / 'business'
        database(business / 'bot.db')
        (business / 'vault').mkdir()
        (business / 'vault/a.pdf').write_bytes(b'pdf')
        owner = self.root / 'home/profiles/owner'
        database(owner / 'state.db', 5)
        (self.root / 'knowledge/people').mkdir(parents=True)
        (self.root / 'knowledge/people/x.md').write_text('x', encoding='utf-8')
        (owner / 'cron').mkdir()
        (owner / 'cron/jobs.json').write_text('{"jobs": []}', encoding='utf-8')
        (owner / '.env').write_text(''.join(f'{key}={json.dumps(str(value))}\n' for key, value in {
            'JOHN_DB_PATH': business / 'bot.db', 'JOHN_VAULT_ROOT': business / 'vault',
            'OPENAI_API_KEY': 'fixture-private-value'}.items()), encoding='utf-8')
        for name in ('web/mine', 'bundled-one'):
            (owner / 'skills' / name).mkdir(parents=True)
            (owner / 'skills' / name / 'SKILL.md').write_text('skill', encoding='utf-8')
        (owner / 'skills/web/mine/token.json').write_text('fixture-private-value', encoding='utf-8')
        (owner / 'skills/.bundled_manifest').write_text('bundled-one:abc\n', encoding='utf-8')

    def test_snapshot_restores_with_the_same_rows(self):
        taken = snapshot.take_snapshot(self.root, 'ABC def')
        result = snapshot.drill(taken)
        self.assertEqual((result['databases'], result['rows']), (2, 8))
        self.assertTrue((taken / 'documents/skills/web/mine/SKILL.md').is_file())
        self.assertTrue((taken / 'documents/owner/cron/jobs.json').is_file())
        self.assertFalse((taken / 'documents/skills/bundled-one').exists())

    def test_credentials_are_not_copied(self):
        taken = snapshot.take_snapshot(self.root, 'x')
        for path in taken.rglob('*'):
            if path.is_file():
                self.assertNotIn(b'fixture-private-value', path.read_bytes(), path.name)

    def test_seven_newest_remain_and_other_backups_are_untouched(self):
        directory = self.root / 'backups/snapshots'
        for day in range(1, 10):
            (directory / f'202601{day:02}T000000Z-old').mkdir(parents=True)
        (directory / 'keep-me').mkdir()
        (self.root / 'backups/20261104-115735').mkdir()
        taken = snapshot.take_snapshot(self.root, 'new')
        names = [path.name for path in snapshot.snapshots(self.root)]
        self.assertEqual((len(names), names[0], names[-1]), (7, '20260104T000000Z-old', taken.name))
        self.assertTrue((directory / 'keep-me').is_dir() and (self.root / 'backups/20261104-115735').is_dir())

    def test_failed_snapshot_keeps_the_older_ones(self):
        first = snapshot.take_snapshot(self.root, 'first')
        with patch.object(snapshot, 'verify_backup', side_effect=ValueError('rusak')):
            with self.assertRaises(ValueError):
                snapshot.take_snapshot(self.root, 'second', keep=1)
        self.assertEqual(snapshot.snapshots(self.root), [first])

    def test_drill_detects_damage(self):
        taken = snapshot.take_snapshot(self.root, 'x')
        (taken / 'vault/a.pdf').write_bytes(b'bad')
        with self.assertRaises(ValueError):
            snapshot.drill(taken)


if __name__ == '__main__':
    unittest.main()
