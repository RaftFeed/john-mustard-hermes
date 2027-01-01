from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from audit_session_search import audit


class SessionAuditTests(unittest.TestCase):
    def test_external_content_index_and_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'state.db'
            with self.assertRaises(sqlite3.Error):
                audit(path)
            self.assertFalse(path.exists())
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""
                    CREATE TABLE messages(id INTEGER PRIMARY KEY, content TEXT);
                    INSERT INTO messages VALUES (1,'PRIVATE'),(2,'PRIVATE');
                    CREATE VIRTUAL TABLE messages_fts USING fts5(content,content='messages',content_rowid='id');
                    INSERT INTO messages_fts(rowid,content) VALUES (1,'PRIVATE'),(3,'PRIVATE');
                """)
            original = path.read_bytes()
            report = audit(path)
            self.assertEqual(original, path.read_bytes())
            self.assertNotIn('PRIVATE', str(report))
            self.assertTrue(report['query_only'])
            self.assertTrue(report['fts5'])
            self.assertEqual(report['messages'], 2)
            index = report['indexes']['messages_fts']
            self.assertEqual(index['missing'], 1)
            self.assertEqual(index['orphan'], 1)
            self.assertEqual(index['triggers'], 0)
            self.assertFalse(report['indexes']['messages_fts_trigram']['present'])

    def test_missing_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'state.db'
            path.touch()
            self.assertIsNone(audit(path)['messages'])
