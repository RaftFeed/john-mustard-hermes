"""Isolated SQLite store for read-only multi-account email cache (email.db).

Never opens bot.db. Enforces WAL mode, busy_timeout, parameterized SQL,
private file permissions (0o600 on POSIX), and 7-day rolling raw retention.
"""

import os
from pathlib import Path
import sqlite3
import time

from .email_privacy import clean_text
from .knowledge import default_knowledge_root

RAW_RETENTION_DAYS = 7


def _chmod_private(path, mode=0o600):
    if os.name == 'nt':
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _read_setting(read_config, key, default=''):
    if callable(read_config):
        val = read_config(key, '')
        return str(val).strip() if val else default
    try:
        from agent.secret_scope import get_secret
        val = (get_secret(key, '') or '').strip()
        if val:
            return val
    except Exception:
        pass
    val = (os.environ.get(key, '') or '').strip()
    return val if val else default


def resolve_email_config(read_config=None, *, install_root=None, knowledge_root=None, email_dir=None):
    """Resolve email data directory, DB path, and credentials directory outside Git."""
    raw_dir = str(email_dir or '').strip() or _read_setting(read_config, 'JOHN_EMAIL_DIR', '')
    if raw_dir:
        data_dir = Path(raw_dir).expanduser()
    elif install_root:
        data_dir = Path(install_root) / 'email'
    elif knowledge_root:
        data_dir = Path(knowledge_root).expanduser().parent / 'email'
    else:
        kroot = _read_setting(read_config, 'JOHN_KNOWLEDGE_ROOT', '')
        base = Path(kroot).expanduser().parent if kroot else default_knowledge_root(__file__).parent
        data_dir = base / 'email'

    raw_db = _read_setting(read_config, 'JOHN_EMAIL_DB', '')
    db_path = Path(raw_db).expanduser() if raw_db else (data_dir / 'email.db')
    secrets_dir = data_dir / 'accounts'
    return {
        'data_dir': data_dir,
        'db_path': db_path,
        'secrets_dir': secrets_dir,
    }


class EmailStore:
    """Isolated store for email.db (never opens bot.db)."""

    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        _chmod_private(self.db_path.parent, 0o700)
        self.db = sqlite3.connect(str(self.db_path), timeout=10)
        self.db.row_factory = sqlite3.Row
        _chmod_private(self.db_path, 0o600)
        try:
            self.db.execute('PRAGMA journal_mode=WAL')
            self.db.execute('PRAGMA busy_timeout=5000')
            self.db.execute('PRAGMA foreign_keys=ON')
            self.db.executescript('''
                CREATE TABLE IF NOT EXISTS email_accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    label TEXT NOT NULL UNIQUE,
                    provider TEXT NOT NULL,
                    email_address TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_sync_at INTEGER,
                    last_error TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS email_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id INTEGER NOT NULL,
                    message_id TEXT NOT NULL UNIQUE,
                    thread_id TEXT NOT NULL DEFAULT '',
                    sender_name TEXT NOT NULL DEFAULT '',
                    sender_email TEXT NOT NULL DEFAULT '',
                    subject TEXT NOT NULL DEFAULT '',
                    received_at INTEGER NOT NULL,
                    body_text TEXT NOT NULL DEFAULT '',
                    snippet TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'primary',
                    has_attachments INTEGER NOT NULL DEFAULT 0,
                    processed_at INTEGER,
                    FOREIGN KEY (account_id) REFERENCES email_accounts(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS email_attachments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_row_id INTEGER NOT NULL,
                    filename TEXT NOT NULL DEFAULT '',
                    mime_type TEXT NOT NULL DEFAULT '',
                    file_size INTEGER NOT NULL DEFAULT 0,
                    kind TEXT NOT NULL DEFAULT 'other',
                    extracted_text TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at INTEGER NOT NULL,
                    FOREIGN KEY (message_row_id) REFERENCES email_messages(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS email_sync_state (
                    account_id INTEGER NOT NULL,
                    cursor_key TEXT NOT NULL,
                    cursor_value TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY (account_id, cursor_key),
                    FOREIGN KEY (account_id) REFERENCES email_accounts(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_email_messages_unprocessed
                    ON email_messages(processed_at, received_at);
                CREATE INDEX IF NOT EXISTS idx_email_messages_account_ts
                    ON email_messages(account_id, received_at);
                CREATE INDEX IF NOT EXISTS idx_email_messages_thread
                    ON email_messages(thread_id, received_at);
            ''')
            self.db.commit()
        except Exception:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def upsert_account(self, *, label, provider, email_address, enabled=True):
        clean_label = clean_text(label, 64).casefold().replace(' ', '_')
        clean_provider = clean_text(provider, 32).casefold()
        clean_email = clean_text(email_address, 200).casefold()
        if not clean_label or not clean_provider or not clean_email:
            raise ValueError('label, provider, dan email_address wajib diisi.')
        with self.db:
            self.db.execute(
                '''INSERT INTO email_accounts (label, provider, email_address, enabled)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(label) DO UPDATE SET
                     provider = excluded.provider,
                     email_address = excluded.email_address,
                     enabled = excluded.enabled''',
                (clean_label, clean_provider, clean_email, 1 if enabled else 0),
            )
            row = self.db.execute(
                'SELECT * FROM email_accounts WHERE label = ?', (clean_label,)
            ).fetchone()
        return dict(row)

    def list_accounts(self, *, enabled_only=False):
        sql = 'SELECT * FROM email_accounts'
        if enabled_only:
            sql += ' WHERE enabled = 1'
        sql += ' ORDER BY id ASC'
        return [dict(r) for r in self.db.execute(sql).fetchall()]

    def get_account(self, label_or_id):
        if isinstance(label_or_id, int):
            row = self.db.execute('SELECT * FROM email_accounts WHERE id = ?', (label_or_id,)).fetchone()
        else:
            row = self.db.execute(
                'SELECT * FROM email_accounts WHERE label = ?',
                (clean_text(label_or_id, 64).casefold().replace(' ', '_'),),
            ).fetchone()
        return dict(row) if row else None

    def update_account_sync(self, account_id, *, last_sync_at=None, last_error=''):
        ts = int(last_sync_at) if last_sync_at is not None else int(time.time() * 1000)
        with self.db:
            self.db.execute(
                'UPDATE email_accounts SET last_sync_at = ?, last_error = ? WHERE id = ?',
                (ts, clean_text(last_error, 240), int(account_id)),
            )

    def get_cursor(self, account_id, cursor_key='history_id'):
        row = self.db.execute(
            'SELECT cursor_value FROM email_sync_state WHERE account_id = ? AND cursor_key = ?',
            (int(account_id), str(cursor_key)),
        ).fetchone()
        return str(row[0]) if row else ''

    def set_cursor(self, account_id, cursor_key, cursor_value):
        now = int(time.time() * 1000)
        with self.db:
            self.db.execute(
                '''INSERT INTO email_sync_state (account_id, cursor_key, cursor_value, updated_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(account_id, cursor_key) DO UPDATE SET
                     cursor_value = excluded.cursor_value,
                     updated_at = excluded.updated_at''',
                (int(account_id), str(cursor_key), str(cursor_value or ''), now),
            )

    def insert_message(self, *, account_id, message_id, thread_id='', sender_name='',
                       sender_email='', subject='', received_at=None, body_text='',
                       snippet='', category='primary', has_attachments=False):
        ts = int(received_at) if received_at is not None else int(time.time() * 1000)
        clean_mid = str(message_id or '').strip()
        if not clean_mid:
            raise ValueError('message_id email wajib diisi.')
        with self.db:
            cur = self.db.execute(
                '''INSERT OR IGNORE INTO email_messages
                   (account_id, message_id, thread_id, sender_name, sender_email,
                    subject, received_at, body_text, snippet, category, has_attachments)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (
                    int(account_id),
                    clean_mid,
                    str(thread_id or '').strip(),
                    clean_text(sender_name, 140),
                    clean_text(sender_email, 200).casefold(),
                    clean_text(subject, 300),
                    ts,
                    str(body_text or '')[:12000],
                    clean_text(snippet, 300),
                    clean_text(category or 'primary', 32).casefold(),
                    1 if has_attachments else 0,
                ),
            )
            inserted = cur.rowcount == 1
            row = self.db.execute(
                'SELECT * FROM email_messages WHERE message_id = ?', (clean_mid,)
            ).fetchone()
        return dict(row), inserted

    def get_message_by_id(self, message_id):
        row = self.db.execute(
            '''SELECT m.*, a.label AS account_label, a.provider AS provider, a.email_address AS account_email
               FROM email_messages m
               JOIN email_accounts a ON a.id = m.account_id
               WHERE m.message_id = ?''',
            (str(message_id or '').strip(),),
        ).fetchone()
        return dict(row) if row else None

    def list_unprocessed_messages(self, *, account_id=None, limit=30):
        safe_limit = max(1, min(100, int(limit or 30)))
        if account_id is not None:
            rows = self.db.execute(
                '''SELECT m.*, a.label AS account_label, a.provider AS provider
                   FROM email_messages m
                   JOIN email_accounts a ON a.id = m.account_id
                   WHERE m.processed_at IS NULL AND m.account_id = ?
                   ORDER BY m.received_at ASC, m.id ASC LIMIT ?''',
                (int(account_id), safe_limit),
            ).fetchall()
        else:
            rows = self.db.execute(
                '''SELECT m.*, a.label AS account_label, a.provider AS provider
                   FROM email_messages m
                   JOIN email_accounts a ON a.id = m.account_id
                   WHERE m.processed_at IS NULL
                   ORDER BY m.received_at ASC, m.id ASC LIMIT ?''',
                (safe_limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_messages_processed(self, message_row_ids, *, processed_at=None):
        ids = [int(i) for i in (message_row_ids or []) if int(i) > 0]
        if not ids:
            return 0
        ts = int(processed_at) if processed_at is not None else int(time.time() * 1000)
        placeholders = ','.join('?' for _ in ids)
        with self.db:
            cur = self.db.execute(
                f'UPDATE email_messages SET processed_at = ? WHERE id IN ({placeholders})',
                (ts, *ids),
            )
            return cur.rowcount

    def insert_attachment(self, *, message_row_id, filename='', mime_type='',
                          file_size=0, kind='other', extracted_text='', status='pending'):
        now = int(time.time() * 1000)
        with self.db:
            cur = self.db.execute(
                '''INSERT INTO email_attachments
                   (message_row_id, filename, mime_type, file_size, kind, extracted_text, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                (
                    int(message_row_id),
                    clean_text(filename, 200),
                    clean_text(mime_type, 100),
                    max(0, int(file_size or 0)),
                    clean_text(kind, 32),
                    str(extracted_text or '')[:4000],
                    clean_text(status, 32),
                    now,
                ),
            )
            return int(cur.lastrowid)

    def list_attachments(self, message_row_id):
        rows = self.db.execute(
            'SELECT * FROM email_attachments WHERE message_row_id = ? ORDER BY id ASC',
            (int(message_row_id),),
        ).fetchall()
        return [dict(r) for r in rows]

    def search_local(self, query='', *, account_label='', limit=10):
        safe_limit = max(1, min(50, int(limit or 10)))
        q = str(query or '').strip()
        params = []
        where = ['1=1']
        if account_label:
            where.append('a.label = ?')
            params.append(clean_text(account_label, 64).casefold().replace(' ', '_'))
        if q:
            like = f'%{q}%'
            where.append('(m.subject LIKE ? OR m.sender_name LIKE ? OR m.sender_email LIKE ? OR m.body_text LIKE ? OR m.snippet LIKE ?)')
            params.extend([like, like, like, like, like])
        params.append(safe_limit)
        sql = (
            'SELECT m.*, a.label AS account_label, a.provider AS provider, a.email_address AS account_email '
            'FROM email_messages m '
            'JOIN email_accounts a ON a.id = m.account_id '
            f'WHERE {" AND ".join(where)} '
            'ORDER BY m.received_at DESC, m.id DESC LIMIT ?'
        )
        return [dict(r) for r in self.db.execute(sql, tuple(params)).fetchall()]

    def get_thread_local(self, thread_id):
        tid = str(thread_id or '').strip()
        if not tid:
            return []
        rows = self.db.execute(
            '''SELECT m.*, a.label AS account_label, a.provider AS provider, a.email_address AS account_email
               FROM email_messages m
               JOIN email_accounts a ON a.id = m.account_id
               WHERE m.thread_id = ?
               ORDER BY m.received_at ASC, m.id ASC''',
            (tid,),
        ).fetchall()
        return [dict(r) for r in rows]

    def list_messages_since(self, since_ms, *, account_id=None, limit=200):
        safe_limit = max(1, min(500, int(limit or 200)))
        if account_id is not None:
            rows = self.db.execute(
                '''SELECT m.*, a.label AS account_label, a.provider AS provider
                   FROM email_messages m
                   JOIN email_accounts a ON a.id = m.account_id
                   WHERE m.received_at >= ? AND m.account_id = ?
                   ORDER BY m.received_at ASC LIMIT ?''',
                (int(since_ms), int(account_id), safe_limit),
            ).fetchall()
        else:
            rows = self.db.execute(
                '''SELECT m.*, a.label AS account_label, a.provider AS provider
                   FROM email_messages m
                   JOIN email_accounts a ON a.id = m.account_id
                   WHERE m.received_at >= ?
                   ORDER BY m.received_at ASC LIMIT ?''',
                (int(since_ms), safe_limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def purge_old_raw(self, *, retention_days=RAW_RETENTION_DAYS, now_sec=None):
        """Purge raw email bodies, attachment text, and expired message rows older than retention_days."""
        cutoff_ms = int(((now_sec if now_sec is not None else time.time()) - retention_days * 86400) * 1000)
        with self.db:
            att_cur = self.db.execute(
                '''DELETE FROM email_attachments
                   WHERE message_row_id IN (SELECT id FROM email_messages WHERE received_at < ?)''',
                (cutoff_ms,),
            )
            msg_cur = self.db.execute(
                'DELETE FROM email_messages WHERE received_at < ?',
                (cutoff_ms,),
            )
        return {
            'deleted_messages': int(msg_cur.rowcount or 0),
            'deleted_attachments': int(att_cur.rowcount or 0),
            'cutoff_ms': cutoff_ms,
        }

    def stats(self):
        accounts = self.db.execute('SELECT COUNT(*) FROM email_accounts WHERE enabled = 1').fetchone()[0]
        messages = self.db.execute('SELECT COUNT(*) FROM email_messages').fetchone()[0]
        unprocessed = self.db.execute('SELECT COUNT(*) FROM email_messages WHERE processed_at IS NULL').fetchone()[0]
        attachments = self.db.execute('SELECT COUNT(*) FROM email_attachments').fetchone()[0]
        return {
            'account_count': int(accounts),
            'message_count': int(messages),
            'unprocessed_count': int(unprocessed),
            'attachment_count': int(attachments),
        }
