"""John logbooks on the existing schema, independent of agent/model orchestration."""

import csv
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile

from .store import record_id, text, now_ms
from .vault import LIMIT

COLUMNS = ('tanggal', 'mulai', 'selesai', 'keterangan', 'file', 'tipe', 'lokasi', 'berita')
REQUIRED_FIELDS = tuple(field for field in COLUMNS if field != 'file')
OPTIONAL_FIELDS = ('kategori', 'nominal')
FIELDS = REQUIRED_FIELDS + OPTIONAL_FIELDS


def missing(data):
    return [field for field in REQUIRED_FIELDS if not str(data.get(field) or '').strip()]


def validate(data):
    for key, value in data.items():
        if key not in FIELDS:
            raise ValueError('Kolom logbook tidak dikenal.')
        text(value, key, maximum=4000, empty=True)
    if data.get('tanggal'):
        val = data['tanggal']
        if re.fullmatch(r'\d{2}/\d{2}/\d{4}', val):
            datetime.strptime(val, '%d/%m/%Y')
        elif re.fullmatch(r'\d{4}-\d{2}-\d{2}', val):
            datetime.strptime(val, '%Y-%m-%d')
        else:
            raise ValueError('Tanggal harus DD/MM/YYYY atau YYYY-MM-DD.')
    for key in ('mulai', 'selesai'):
        if data.get(key) and not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?', data[key]):
            raise ValueError('Jam harus HH:MM atau HH:MM:SS.')
    if data.get('mulai') and data.get('selesai') and data['selesai'] <= data['mulai']:
        raise ValueError('Jam selesai harus setelah mulai pada hari yang sama.')


def with_message(data, message, *, initial=True):
    if not message:
        return data
    data = dict(data)
    if initial and message.get('at') and not data.get('_message_at'):
        data['_message_at'] = message['at']
    history = list(data.get('_chat_log') or [])
    if not initial and '_chat_log' not in data:
        legacy = data.get('berita', '')
        if re.match(r'^Nominal\s*:', legacy, re.IGNORECASE):
            parts = re.split(r'\s*\|\s*Ref:\s*', legacy, maxsplit=1, flags=re.IGNORECASE)
            legacy = parts[1] if len(parts) == 2 else ''
        if legacy:
            history.append({'id': 'legacy', 'text': legacy})
    item = {'id': message.get('message_id', ''), 'text': message.get('text', '')}
    if item['id'] and not any(old['id'] == item['id'] for old in history):
        history.append(item)
    data['_chat_log'] = history
    return data


class Logbook:
    def __init__(self, store, vault):
        self.store, self.vault = store, vault

    def _dirty(self):
        self.store.db.execute('INSERT INTO bot_settings(key,value,updated_at) VALUES (?,?,?) '
                              'ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
                              ('logbook_dirty', '1', now_ms()))

    @staticmethod
    def _finance_book_names(caller):
        seen = []
        for ident in (caller.chat_id, *(caller.aliases or ())):
            if ident:
                name = f'Keuangan - {ident}'
                if name not in seen:
                    seen.append(name)
        return seen

    def books(self, caller):
        if not caller.owner:
            names = self._finance_book_names(caller)
            placeholders = ','.join('?' for _ in names)
            return self.store._rows(f'SELECT * FROM logbook_books WHERE name IN ({placeholders}) ORDER BY id', names)
        return self.store._rows('SELECT * FROM logbook_books ORDER BY id')

    def active(self, caller):
        if not caller.owner:
            names = self._finance_book_names(caller)
            placeholders = ','.join('?' for _ in names)
            row = self.store.db.execute(
                f'SELECT * FROM logbook_books WHERE name IN ({placeholders}) ORDER BY id LIMIT 1',
                names,
            ).fetchone()
            if row is None:
                return self.create_book(caller, f'Keuangan - {caller.chat_id}')
            return dict(row)
        ident = int(self.store.get_setting('logbook_active', '1'))
        row = self.store.db.execute('SELECT * FROM logbook_books WHERE id=?', (ident,)).fetchone()
        if row is None:
            raise LookupError('Logbook aktif tidak ditemukan.')
        return dict(row)

    def select(self, caller, ident):
        caller.require_owner()
        if self.store.db.execute('SELECT id FROM logbook_books WHERE id=?', (record_id(ident),)).fetchone() is None:
            raise LookupError('Logbook tidak ditemukan.')
        self.store.set_setting('logbook_active', str(ident))
        return self.active(caller)

    def create_book(self, caller, name):
        if not caller.owner:
            name = f"Keuangan - {caller.chat_id}"
        else:
            name = text(name, 'Nama logbook', maximum=80)
        with self.store.db:
            self.store.db.execute('INSERT OR IGNORE INTO logbook_books(name) VALUES (?)', (name,))
            ident = self.store.db.execute('SELECT id FROM logbook_books WHERE name=?', (name,)).fetchone()[0]
            self._dirty()
        if not caller.owner:
            row = self.store.db.execute('SELECT * FROM logbook_books WHERE id=?', (ident,)).fetchone()
            return dict(row)
        return self.select(caller, ident)

    def entries(self, caller, book_id=None):
        ident = self.active(caller)['id'] if book_id is None else record_id(book_id)
        if not caller.owner:
            active_id = self.active(caller)['id']
            if ident != active_id:
                raise PermissionError('Tidak dapat mengakses buku orang lain.')
        book = self.store.db.execute('SELECT name FROM logbook_books WHERE id=?', (ident,)).fetchone()
        required = ('tanggal', 'keterangan', 'tipe') if book and 'keuangan' in book[0].lower() else REQUIRED_FIELDS
        result = []
        for row in self.store._rows('SELECT * FROM logbook_entries WHERE book_id=? ORDER BY id', (ident,)):
            data = json.loads(row.pop('data'))
            result.append({**row, **data, 'missing': [field for field in required if not str(data.get(field) or '').strip()]})
        return result

    def draft(self, caller, source_path, message_id, *, message=None):
        if caller.chat_id.endswith('@g.us'):
            raise PermissionError('Fitur logbook dan keuangan hanya tersedia di DM.')
        message_id = text(message_id, 'ID pesan', maximum=1000)
        source_path = Path(source_path).resolve(strict=True)
        if source_path.stat().st_size > LIMIT:
            raise ValueError('Bukti melebihi 40 MB.')
        # Read through the vault allowlist before hashing untrusted paths.
        if not any(source_path.is_relative_to(root) for root in self.vault.cache_roots):
            raise PermissionError('Bukti harus berasal dari cache media yang diizinkan.')
        data = source_path.read_bytes()
        book_id = self.active(caller)['id']
        keys = [f'{book_id}:' + hashlib.sha256(alias.encode() + message_id.encode() + data).hexdigest()
                for alias in caller.aliases]
        with self.store.db:
            self.store.db.execute('BEGIN IMMEDIATE')
            existing = self.store.db.execute(f"SELECT id FROM logbook_entries WHERE source IN ({','.join('?' for _ in keys)})",
                                              keys).fetchone()
            if existing:
                ident = existing[0]
            else:
                evidence = self.vault.ingest(caller, source_path)
                if evidence['mimetype'] not in {'image/jpeg', 'image/png', 'application/pdf'}:
                    Path(evidence['path']).unlink(missing_ok=True)
                    raise ValueError('Bukti logbook harus JPG, PNG, atau PDF.')
                canonical_key = f'{book_id}:' + hashlib.sha256(caller.chat_id.encode() + message_id.encode() + data).hexdigest()
                ident = self.store.db.execute('INSERT INTO logbook_entries(source,book_id,vault_id,data) VALUES (?,?,?,?)',
                                               (canonical_key, book_id, evidence['id'],
                                                json.dumps(with_message({field: '' for field in FIELDS}, message)))).lastrowid
            self._dirty()
        return next(row for row in self.entries(caller) if row['id'] == ident)

    def record(self, caller, patch, *, message=None):
        if caller.chat_id.endswith('@g.us'):
            raise PermissionError('Fitur logbook dan keuangan hanya tersedia di DM.')
        if not isinstance(patch, dict) or not patch or patch.keys() - set(FIELDS):
            raise ValueError('Kolom pembaruan logbook tidak valid.')
        book_id = self.active(caller)['id']
        data = {field: '' for field in FIELDS}
        data.update(patch)
        validate(data)
        data = with_message(data, message)
        canonical_key = f"{book_id}:manual:{now_ms()}:{caller.chat_id}"
        with self.store.db:
            ident = self.store.db.execute(
                'INSERT INTO logbook_entries(source,book_id,vault_id,data) VALUES (?,?,?,?)',
                (canonical_key, book_id, 1, json.dumps(data, ensure_ascii=False))).lastrowid
            self._dirty()
        return next(row for row in self.entries(caller) if row['id'] == ident)

    def update(self, caller, ident, patch, *, message=None):
        ident = record_id(ident)
        if not isinstance(patch, dict) or not patch or patch.keys() - set(FIELDS):
            raise ValueError('Kolom pembaruan logbook tidak valid.')
        book_id = self.active(caller)['id']
        with self.store.db:
            row = self.store.db.execute('SELECT data FROM logbook_entries WHERE id=? AND book_id=?',
                                         (ident, book_id)).fetchone()
            if row is None:
                raise LookupError('Entri tidak ditemukan dalam logbook aktif.')
            data = {**json.loads(row[0]), **patch}
            validate({key: value for key, value in data.items() if not key.startswith('_')})
            data = with_message(data, message, initial=False)
            self.store.db.execute('UPDATE logbook_entries SET data=?,revision=revision+1 WHERE id=? AND book_id=?',
                                  (json.dumps(data, ensure_ascii=False), ident, book_id))
            self._dirty()
        return next(row for row in self.entries(caller) if row['id'] == ident)

    def export(self, caller, destination):
        caller.require_owner()
        rows = [row for row in self.entries(caller) if not missing(row) and ':manual:' not in row.get('source', '')]
        if not rows:
            raise ValueError('Belum ada entri lengkap untuk diekspor.')
        buffer = io.StringIO(newline='')
        writer = csv.writer(buffer, lineterminator='\r\n')
        writer.writerow(COLUMNS)
        attachments = []
        total = 0
        for row in rows:
            evidence = self.vault.get(caller, row['vault_id'])
            extension = {'image/jpeg': '.jpg', 'image/png': '.png', 'application/pdf': '.pdf'}.get(evidence['mimetype'])
            if not extension:
                raise ValueError('Jenis bukti tidak didukung.')
            archive_name = f"files/{row['id']}{extension}"
            values = [archive_name if key == 'file' else row[key] for key in COLUMNS]
            writer.writerow(["'" + value if re.match(r'^\s*[=+@-]', value) else value for value in values])
            path = Path(evidence['path'])
            total += path.stat().st_size
            if total > LIMIT:
                raise ValueError('Ekspor melebihi 40 MB.')
            attachments.append((archive_name, path))
        payload = buffer.getvalue().encode('utf-8')
        if total + len(payload) > LIMIT:
            raise ValueError('Ekspor melebihi 40 MB.')
        destination = Path(destination)
        # Exclusive output prevents a model-requested export overwriting existing evidence.
        with destination.open('xb') as stream, tarfile.open(fileobj=stream, mode='w:gz') as archive:
            info = tarfile.TarInfo('data.csv')
            info.size, info.mode = len(payload), 0o600
            archive.addfile(info, io.BytesIO(payload))
            for name, path in attachments:
                archive.add(path, arcname=name, recursive=False)
        destination.chmod(0o600)
        return {'entries': len(rows), 'path': str(destination)}
