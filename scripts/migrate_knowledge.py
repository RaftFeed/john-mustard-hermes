#!/usr/bin/env python3
"""Mirror John SQLite notes and contacts into the knowledge/ markdown tree.

SQLite stays authoritative. The markdown tree is the readable context layer
loaded into LLM turns. Run once to seed, or again to refresh.

    python scripts/migrate_knowledge.py --db-path /path/to/john.db
    python scripts/migrate_knowledge.py --db-path /path/to/john.db --dry-run
"""

import argparse
import os
import re
import sqlite3
import sys
from pathlib import Path

KNOWLEDGE_SUBDIRS = ('people', 'facts', 'preferences', 'tools', 'world', 'learned')


def sanitize_filename(name):
    """Convert a name/key to a safe, stable filename stem."""
    value = re.sub(r'[^\w\s-]', '', str(name).lower().strip())
    value = re.sub(r'\s+', '_', value)
    return value or 'unnamed'


def _columns(cursor, table):
    return {row[1] for row in cursor.execute(f'PRAGMA table_info({table})')}


def migrate_contacts(cursor, knowledge_dir, dry_run=False, skip_existing=False):
    """Mirror the contacts table into knowledge/people/*.md."""
    if 'contacts' not in {row[0] for row in cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}:
        print('  (no contacts table; skipped)')
        return 0
    columns = _columns(cursor, 'contacts')
    wanted = [c for c in ('name', 'phone', 'role', 'relationship', 'notes') if c in columns]
    if 'name' not in wanted:
        print('  (contacts table has no name column; skipped)')
        return 0
    rows = cursor.execute(f"SELECT {', '.join(wanted)} FROM contacts").fetchall()
    people_dir = knowledge_dir / 'people'
    count = 0
    for row in rows:
        record = dict(zip(wanted, row))
        name = str(record.get('name') or '').strip()
        if not name:
            continue
        lines = [f'# {name}', '']
        for label, key in (('Phone', 'phone'), ('Role', 'role'),
                           ('Relationship', 'relationship'), ('Notes', 'notes')):
            value = str(record.get(key) or '').strip()
            if value:
                lines.append(f'- {label}: {value}')
        path = people_dir / (sanitize_filename(name) + '.md')
        if skip_existing and path.exists():
            continue
        if dry_run:
            print(f'  Would create: {path}')
        else:
            path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
            print(f'  Created: {path}')
        count += 1
    return count


def migrate_notes(cursor, knowledge_dir, dry_run=False, owner_aliases=(), skip_existing=False):
    """Mirror scoped owner notes into knowledge/facts/*.md (avoiding cross-user mixing)."""
    tables = {row[0] for row in cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if 'notes' not in tables:
        print('  (no notes table; skipped)')
        return 0
    columns = _columns(cursor, 'notes')
    if not {'key', 'content'} <= columns:
        print('  (notes table lacks key/content; skipped)')
        return 0
    if owner_aliases and 'chat_id' in columns:
        placeholders = ','.join('?' for _ in owner_aliases)
        rows = cursor.execute(
            f'SELECT key, content, MAX(updated_at) FROM notes '
            f'WHERE key IS NOT NULL AND chat_id IN ({placeholders}) '
            f'GROUP BY key ORDER BY key',
            tuple(owner_aliases),
        ).fetchall()
    else:
        rows = cursor.execute(
            'SELECT key, content, MAX(updated_at) FROM notes '
            'WHERE key IS NOT NULL GROUP BY key ORDER BY key'
        ).fetchall()
    facts_dir = knowledge_dir / 'facts'
    count = 0
    for key, content, _updated in rows:
        if not key:
            continue
        path = facts_dir / (sanitize_filename(key) + '.md')
        if skip_existing and path.exists():
            continue
        body = f'# {key}\n\n{content or ""}\n'
        if dry_run:
            print(f'  Would create: {path}')
        else:
            path.write_text(body, encoding='utf-8')
            print(f'  Created: {path}')
        count += 1
    return count


def sync_knowledge(db_path, knowledge_dir, *, owner_ids='', dry_run=False, skip_existing=False):
    """Seed contacts and owner-scoped notes from SQLite into knowledge/."""
    database = Path(db_path)
    if not database.is_file():
        raise FileNotFoundError(f'database not found: {database}')
    target = Path(knowledge_dir)
    if not dry_run:
        for sub in KNOWLEDGE_SUBDIRS:
            (target / sub).mkdir(parents=True, exist_ok=True)
    owner_aliases = tuple(item.strip() for item in str(owner_ids or '').split(',') if item.strip())
    connection = sqlite3.connect(f'file:{database}?mode=ro', uri=True)
    try:
        cursor = connection.cursor()
        print('Migrating contacts -> knowledge/people/')
        contacts = migrate_contacts(cursor, target, dry_run, skip_existing=skip_existing)
        print('Migrating notes -> knowledge/facts/')
        notes = migrate_notes(cursor, target, dry_run, owner_aliases, skip_existing=skip_existing)
    finally:
        connection.close()
    return contacts, notes


def main(argv=None):
    parser = argparse.ArgumentParser(description='Mirror John SQLite data into knowledge/')
    parser.add_argument('--db-path', default=os.environ.get('JOHN_DB_PATH', ''),
                        help='Path to the John SQLite database')
    parser.add_argument('--knowledge-dir', default=os.environ.get('JOHN_KNOWLEDGE_ROOT', ''),
                        help='Target knowledge directory (defaults to repo knowledge/)')
    parser.add_argument('--owner-ids', default=os.environ.get('JOHN_OWNER_IDS', ''),
                        help='Comma-separated owner chat IDs/aliases to scope exported notes')
    parser.add_argument('--dry-run', action='store_true',
                        help='Print what would be created without writing')
    parser.add_argument('--skip-existing', action='store_true',
                        help='Keep existing markdown files untouched')
    args = parser.parse_args(argv)

    if not args.db_path:
        print('Error: --db-path or JOHN_DB_PATH required', file=sys.stderr)
        return 1
    knowledge_dir = Path(args.knowledge_dir) if args.knowledge_dir else Path(__file__).resolve().parents[1] / 'knowledge'
    try:
        contacts, notes = sync_knowledge(
            args.db_path, knowledge_dir,
            owner_ids=args.owner_ids, dry_run=args.dry_run, skip_existing=args.skip_existing,
        )
    except FileNotFoundError as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1

    print(f"{'Dry run complete' if args.dry_run else 'Done'}: "
          f'{contacts} contacts, {notes} notes.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
