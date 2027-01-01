"""Read-only Hermes session index diagnostics. Report ID coverage, never message text."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3


def audit(path):
    uri = Path(path).resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        db.execute('PRAGMA query_only = ON')
        db.execute('PRAGMA trusted_schema = OFF')
        db.execute('BEGIN')

        def scalar(sql):
            return db.execute(sql).fetchone()[0]

        schema = {name: sql or '' for name, sql in db.execute(
            "SELECT name,sql FROM sqlite_schema WHERE type IN ('table','view','trigger')")}
        columns = {r[1] for r in db.execute('PRAGMA table_info(messages)')}
        report = {
            'query_only': bool(scalar('PRAGMA query_only')),
            'fts5': bool(scalar("SELECT count(*) FROM pragma_module_list WHERE name='fts5'")),
            'sessions_present': 'sessions' in schema,
            'messages': scalar('SELECT count(*) FROM messages') if columns else None,
            'message_schema_ok': {'id', 'session_id', 'role', 'content', 'timestamp'} <= columns,
            'indexes': {},
        }
        for name in ('messages_fts', 'messages_fts_trigram', 'messages_fts_cjk'):
            info = report['indexes'][name] = {'present': name in schema}
            if name not in schema:
                continue
            info['fts5'] = 'using fts5' in schema[name].lower()
            info['triggers'] = sum(f'{name}_{event}' in schema for event in ('insert', 'update', 'delete'))
            # External-content FTS tables mirror source rows on SELECT even if the index is empty.
            shadow = name + '_docsize'
            source = name + '_src' if name + '_src' in schema else 'messages'
            info['source'] = source
            if shadow not in schema or 'id' not in columns:
                info['coverage_available'] = False
                continue
            try:
                info['indexed'] = scalar(f'SELECT count(*) FROM {shadow}')
                for key, left, right in [('missing', source, shadow), ('orphan', shadow, source)]:
                    info[key] = scalar(f'SELECT count(*) FROM (SELECT id FROM {left} EXCEPT SELECT id FROM {right})')
                info['coverage_available'] = True
            except sqlite3.Error:
                info['coverage_available'] = False
        return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('state_db', type=Path)
    try:
        print(json.dumps(audit(parser.parse_args().state_db), sort_keys=True))
    except (OSError, sqlite3.Error):
        parser.exit(1, 'Cannot audit state database.\n')
