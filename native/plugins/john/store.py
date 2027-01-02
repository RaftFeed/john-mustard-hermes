"""Existing-schema SQLite access. This module never drops or renames user data."""

from contextlib import nullcontext
from pathlib import Path
import re
import sqlite3
import time


def now_ms():
    return time.time_ns() // 1_000_000


def text(value, name, *, maximum=4000, empty=False):
    if not isinstance(value, str) or len(value) > maximum or (not empty and not value.strip()):
        raise ValueError(f'{name} harus teks, maksimal {maximum} karakter.')
    return value.strip()


def timestamp(value, name='Waktu', *, nullable=True):
    if value is None and nullable:
        return None
    if isinstance(value, str):
        from datetime import datetime
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError(f'{name} ISO harus menyertakan zona waktu, misalnya +07:00.')
        value = int(parsed.timestamp() * 1000)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 253402300800000:
        raise ValueError(f'{name} harus ISO dengan zona waktu atau Unix timestamp milidetik.')
    return value


def record_id(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError('ID harus bilangan bulat positif dari hasil tool sebelumnya.')
    return value


class Store:
    def __init__(self, db_path):
        uri = Path(db_path).resolve().as_uri() + '?mode=rw'
        self.db = sqlite3.connect(uri, uri=True, timeout=10)
        self.db.row_factory = sqlite3.Row
        self._chat_daily_log_ready = False
        try:
            self.db.execute('PRAGMA journal_mode=WAL')
            self.db.execute('PRAGMA busy_timeout=10000')
            tables = {row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {'todos', 'notes', 'reminders', 'bot_settings', 'logbook_books', 'logbook_entries'} <= tables:
                raise ValueError('Database John belum memiliki skema lama yang diperlukan.')
        except Exception:
            self.db.close()
            raise

    def ensure_wa_requests(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS wa_outbound_requests (
            request_id TEXT PRIMARY KEY, owner TEXT NOT NULL, origin TEXT UNIQUE NOT NULL,
            fingerprint TEXT NOT NULL, created INTEGER NOT NULL, claimed INTEGER,
            status TEXT NOT NULL CHECK(status IN ('pending_confirmation','cancelled','expired',
                'approved','sending','sent','failed','unknown')),
            jid TEXT, body TEXT
        )""")

    def close(self):
        self.db.close()

    @staticmethod
    def _scope(caller, *, include_shared=False):
        del include_shared  # Kept as no-op for signature compatibility.
        if not caller.aliases or len(caller.aliases) > 32 or caller.chat_id not in caller.aliases:
            raise PermissionError('Scope sesi tidak valid.')
        aliases_tuple = tuple(sorted(set(caller.aliases)))
        return f"chat_id IN ({','.join('?' for _ in aliases_tuple)})", aliases_tuple

    def _rows(self, sql, params=()):
        return [dict(row) for row in self.db.execute(sql, params)]

    def tasks(self, caller, *, target_date=None, include_done=True, include_deleted=False, assignee=None):
        clause, aliases = self._scope(caller, include_shared=False)
        filters, params = [], list(aliases)
        if not include_deleted:
            filters.append('deleted_at IS NULL')
        if not include_done:
            filters.append('done=0')
        if target_date is not None:
            start, end = local_day(target_date)
            filters.append('deadline>=? AND deadline<?')
            params.extend((start, end))
        if assignee is not None:
            filters.append('assignee=?')
            params.append(text(assignee, 'Penanggung jawab', maximum=200))
        where = ' AND '.join([clause, *filters])
        return self._rows(f'SELECT * FROM todos WHERE {where} '
                          'ORDER BY done, deadline IS NULL, deadline, created_at, id', params)

    def _mutation(self):
        # Calendar imports commit the business mutation and its mapping together.
        return nullcontext() if self.db.in_transaction else self.db

    def restore_task(self, caller, ident):
        clause, aliases = self._scope(caller, include_shared=False)
        with self._mutation():
            changed = self.db.execute(f'UPDATE todos SET deleted_at=NULL WHERE id=? AND {clause} '
                                      'AND deleted_at IS NOT NULL', (record_id(ident), *aliases))
            if changed.rowcount != 1:
                raise LookupError('Tugas terhapus tidak ditemukan dalam scope sesi ini.')
            return dict(self.db.execute('SELECT * FROM todos WHERE id=?', (ident,)).fetchone())

    def add_task(self, caller, task, *, deadline=None, tag=None, category='work', assignee='', description=''):
        self._scope(caller)
        task = text(task, 'Tugas')
        deadline = timestamp(deadline, 'Deadline')
        description = text(description, 'Deskripsi', maximum=16000, empty=True)
        assignee = text(assignee, 'Penanggung jawab', maximum=200, empty=True)
        category = text(category, 'Kategori', maximum=100)
        if tag is not None:
            tag = text(tag, 'Tag', maximum=200, empty=True)
        with self._mutation():
            cursor = self.db.execute('INSERT INTO todos(chat_id, task, deadline, tag, category, assignee, '
                                     'description, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                                     (caller.chat_id, task, deadline, tag, category, assignee, description, now_ms()))
            return dict(self.db.execute('SELECT * FROM todos WHERE id=?', (cursor.lastrowid,)).fetchone())

    def update_task(self, caller, ident, patch):
        ident = record_id(ident)
        allowed = {'task', 'deadline', 'tag', 'category', 'assignee', 'description', 'done', 'deleted_at'}
        if not isinstance(patch, dict) or not patch or patch.keys() - allowed:
            raise ValueError('Kolom pembaruan tugas tidak valid.')
        values = dict(patch)
        for key in values:
            if key in {'deadline', 'deleted_at'}:
                values[key] = timestamp(values[key], key)
            elif key == 'done':
                if not isinstance(values[key], (bool, int)) or values[key] not in (True, False, 0, 1):
                    raise ValueError('Status done tidak valid.')
                values[key] = int(values[key])
            elif key == 'tag' and values[key] is None:
                continue
            else:
                values[key] = text(values[key], key, maximum=16000 if key == 'description' else 4000,
                                   empty=key in {'description', 'assignee', 'tag'})
        if 'deadline' in values:
            values['reminded'] = 0
        clause, aliases = self._scope(caller, include_shared=False)
        with self._mutation():
            row = self.db.execute(f'SELECT id FROM todos WHERE id=? AND {clause} AND deleted_at IS NULL',
                                  (ident, *aliases)).fetchone()
            if row is None:
                raise LookupError('Tugas tidak ditemukan dalam scope sesi ini.')
            self.db.execute(f"UPDATE todos SET {','.join(key + '=?' for key in values)} WHERE id=? AND {clause}",
                             (*values.values(), ident, *aliases))
            return dict(self.db.execute('SELECT * FROM todos WHERE id=?', (ident,)).fetchone())

    def notes(self, caller, key=None):
        clause, aliases = self._scope(caller)
        if key is not None:
            return self._rows(f'SELECT * FROM notes WHERE {clause} AND key=? ORDER BY updated_at DESC, id DESC',
                              (*aliases, text(key, 'Judul', maximum=200)))
        return self._rows(f'SELECT * FROM notes WHERE {clause} ORDER BY updated_at DESC, id DESC', aliases)

    def save_note(self, caller, key, content):
        key, content = text(key, 'Judul', maximum=200), text(content, 'Catatan', maximum=16000)
        clause, aliases = self._scope(caller)
        with self.db:
            old = self.db.execute(f'SELECT id FROM notes WHERE {clause} AND key=? ORDER BY updated_at DESC LIMIT 1',
                                  (*aliases, key)).fetchone()
            if old:
                ident = old['id']
                self.db.execute('UPDATE notes SET content=?, updated_at=? WHERE id=?', (content, now_ms(), ident))
            else:
                ident = self.db.execute('INSERT INTO notes(chat_id,key,content,updated_at) VALUES (?,?,?,?)',
                                         (caller.chat_id, key, content, now_ms())).lastrowid
            return dict(self.db.execute('SELECT * FROM notes WHERE id=?', (ident,)).fetchone())

    def delete_note(self, caller, ident):
        clause, aliases = self._scope(caller)
        with self.db:
            cursor = self.db.execute(f'DELETE FROM notes WHERE id=? AND {clause}', (record_id(ident), *aliases))
            if cursor.rowcount != 1:
                raise LookupError('Catatan tidak ditemukan dalam scope sesi ini.')
        return {'id': ident, 'deleted': True}

    def contacts(self, caller):
        caller.require_owner()
        return self._rows('SELECT * FROM contacts ORDER BY name, id')

    def is_whitelisted_phone(self, digits):
        digits = re.sub(r'\D', '', str(digits or ''))
        if not digits:
            return False
        norm = '62' + digits[1:] if digits.startswith('0') else digits
        candidates = [norm, '+' + norm]
        if norm != digits:
            candidates.append(digits)
        if norm.startswith('62') and len(norm) > 2:
            candidates.append('0' + norm[2:])
        placeholders = ','.join('?' for _ in candidates)
        row = self.db.execute(f'SELECT id FROM contacts WHERE phone IN ({placeholders})', candidates).fetchone()
        return row is not None

    def save_contact(self, caller, name, phone, *, role='', notes='', relationship=''):
        caller.require_owner()
        name, phone = text(name, 'Nama', maximum=200), text(phone, 'Nomor', maximum=40)
        if not re.fullmatch(r'\+?\d{5,20}', phone):
            raise ValueError('Nomor kontak harus nomor telepon internasional.')
        role = text(role, 'Peran', maximum=200, empty=True)
        notes = text(notes, 'Catatan kontak', empty=True)
        relationship = text(relationship, 'Relasi', maximum=200, empty=True)
        with self.db:
            self.db.execute('INSERT INTO contacts(name,phone,role,notes,relationship,updated_at) VALUES (?,?,?,?,?,?) '
                             'ON CONFLICT(name) DO UPDATE SET phone=excluded.phone,role=excluded.role,'
                             'notes=excluded.notes,relationship=excluded.relationship,updated_at=excluded.updated_at',
                             (name, phone.lstrip('+'), role, notes, relationship, now_ms()))
            return dict(self.db.execute('SELECT * FROM contacts WHERE name=?', (name,)).fetchone())

    def reminders(self, caller):
        clause, aliases = self._scope(caller)
        return self._rows(f'SELECT * FROM reminders WHERE {clause} AND deleted_at IS NULL ORDER BY remind_at,id', aliases)

    def add_reminder(self, caller, message, remind_at, *, recurrence=None, task_type='reminder', event_at=None):
        self._scope(caller)
        message = text(message, 'Pengingat')
        remind_at = timestamp(remind_at, nullable=False)
        event_at = timestamp(event_at)
        if task_type not in {'reminder', 'acara', 'scheduled_action'}:
            raise ValueError('Jenis pengingat tidak valid.')
        if recurrence not in {None, 'daily', 'weekly', 'monthly', 'yearly'}:
            raise ValueError('Pengulangan tidak valid.')
        with self._mutation():
            ident = self.db.execute('INSERT INTO reminders(chat_id,message,remind_at,recurrence,task_type,event_at) '
                                    'VALUES (?,?,?,?,?,?)',
                                    (caller.chat_id, message, remind_at, recurrence, task_type, event_at)).lastrowid
            return dict(self.db.execute('SELECT * FROM reminders WHERE id=?', (ident,)).fetchone())

    def update_reminder(self, caller, ident, changes):
        allowed = {'message', 'remind_at', 'event_at', 'recurrence', 'status', 'deleted_at'}
        if not isinstance(changes, dict) or not changes or changes.keys() - allowed:
            raise ValueError('Kolom pembaruan agenda tidak valid.')
        values = dict(changes)
        for key, value in values.items():
            if key in {'remind_at', 'event_at', 'deleted_at'}:
                values[key] = timestamp(value, key, nullable=key != 'remind_at')
            elif key == 'message':
                values[key] = text(value, 'Agenda')
            elif key == 'recurrence' and value not in {None, 'daily', 'weekly', 'monthly', 'yearly'}:
                raise ValueError('Pengulangan tidak valid.')
            elif key == 'status' and value not in {'pending', 'completed'}:
                raise ValueError('Status agenda tidak valid.')
        clause, aliases = self._scope(caller, include_shared=False)
        with self._mutation():
            row = self.db.execute(f'SELECT * FROM reminders WHERE id=? AND {clause}',
                                  (record_id(ident), *aliases)).fetchone()
            if row is None:
                raise LookupError('Agenda tidak ditemukan dalam scope sesi ini.')
            self.db.execute(f"UPDATE reminders SET {','.join(key + '=?' for key in values)} WHERE id=? AND {clause}",
                            (*values.values(), ident, *aliases))
            return dict(self.db.execute('SELECT * FROM reminders WHERE id=?', (ident,)).fetchone())

    def get_setting(self, key, default=None):
        row = self.db.execute('SELECT value FROM bot_settings WHERE key=?', (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key, value):
        key, value = text(key, 'Setting', maximum=200), text(str(value), 'Nilai setting', maximum=16000, empty=True)
        with self.db:
            self.db.execute('INSERT INTO bot_settings(key,value,updated_at) VALUES (?,?,?) '
                             'ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
                             (key, value, now_ms()))

    def _ensure_chat_daily_log(self):
        if self._chat_daily_log_ready:
            return
        self.db.execute(
            'CREATE TABLE IF NOT EXISTS chat_daily_log ('
            'id INTEGER PRIMARY KEY AUTOINCREMENT, '
            'chat_id TEXT NOT NULL, '
            "chat_name TEXT NOT NULL DEFAULT '', "
            "chat_type TEXT NOT NULL DEFAULT 'group', "
            'date_wib TEXT NOT NULL, '
            'ts REAL NOT NULL, '
            'sender TEXT NOT NULL, '
            'body TEXT NOT NULL, '
            "message_id TEXT NOT NULL DEFAULT ''"
            ')'
        )
        self.db.execute(
            'CREATE UNIQUE INDEX IF NOT EXISTS idx_chat_daily_log_dedup '
            "ON chat_daily_log(chat_id, message_id) WHERE message_id != ''"
        )
        self.db.execute(
            'CREATE INDEX IF NOT EXISTS idx_chat_daily_log_date_chat '
            'ON chat_daily_log(date_wib, chat_id, ts)'
        )
        self._chat_daily_log_ready = True

    def append_chat_log(self, chat_id, *, chat_name='', chat_type='group', ts=None, sender='', body='', message_id=''):
        from datetime import datetime, timedelta, timezone
        cid = str(chat_id or '').strip()[:200]
        content = re.sub(r'\s+', ' ', str(body or '')).strip()[:500]
        if not cid or not content:
            return False
        ts_val = time.time() if ts is None else float(ts)
        date_wib = datetime.fromtimestamp(ts_val, timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        cname = re.sub(r'\s+', ' ', str(chat_name or '')).strip()[:120]
        ctype = str(chat_type or 'group').strip()[:20] or 'group'
        who = re.sub(r'\s+', ' ', str(sender or 'Anggota')).strip()[:80] or 'Anggota'
        mid = str(message_id or '').strip()[:200]
        with self.db:
            self._ensure_chat_daily_log()
            self.db.execute(
                'INSERT OR IGNORE INTO chat_daily_log '
                '(chat_id, chat_name, chat_type, date_wib, ts, sender, body, message_id) '
                'VALUES (?,?,?,?,?,?,?,?)',
                (cid, cname, ctype, date_wib, ts_val, who, content, mid),
            )
        return True

    def read_chat_logs_for_range(self, chat_id, date_from, date_to):
        """Read one chat, inclusive WIB calendar dates, oldest first."""
        from datetime import date
        cid = text(chat_id, 'chat_id', maximum=200)
        start, end = (date.fromisoformat(text(d, 'tanggal')).isoformat() for d in (date_from, date_to))
        if end < start:
            raise ValueError('Rentang tanggal terbalik.')
        self._ensure_chat_daily_log()
        return [dict(row) for row in self.db.execute(
            'SELECT chat_id, chat_name, chat_type, date_wib, ts, sender, body, message_id '
            'FROM chat_daily_log WHERE chat_id=? AND date_wib BETWEEN ? AND ? ORDER BY ts, id',
            (cid, start, end))]

    def read_chat_logs_for_date(self, date_wib):
        self._ensure_chat_daily_log()
        rows = self.db.execute(
            'SELECT chat_id, chat_name, chat_type, ts, sender, body '
            'FROM chat_daily_log WHERE date_wib=? ORDER BY ts ASC, id ASC',
            (str(date_wib),),
        ).fetchall()
        grouped = {}
        for row in rows:
            cid = row['chat_id']
            bucket = grouped.setdefault(cid, {
                'chat_id': cid,
                'chat_name': '',
                'chat_type': row['chat_type'] or 'group',
                'messages': [],
            })
            if row['chat_name']:
                bucket['chat_name'] = row['chat_name']
            if row['chat_type']:
                bucket['chat_type'] = row['chat_type']
            bucket['messages'].append({
                'ts': float(row['ts']),
                'sender': row['sender'],
                'body': row['body'],
            })
        return grouped

    def prune_chat_logs(self, before_date_wib):
        self._ensure_chat_daily_log()
        with self.db:
            cur = self.db.execute('DELETE FROM chat_daily_log WHERE date_wib < ?', (str(before_date_wib),))
            return cur.rowcount


def local_day(value):
    """An exact WIB calendar day; never SQLite host-local timezone assumptions."""
    from datetime import date, datetime, timedelta, timezone
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise ValueError('Tanggal harus YYYY-MM-DD.')
    start = datetime.combine(day, datetime.min.time(), timezone(timedelta(hours=7)))
    return int(start.timestamp() * 1000), int((start + timedelta(days=1)).timestamp() * 1000)
