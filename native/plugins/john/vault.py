"""Immutable evidence copies with explicit cache and vault containment."""

from contextlib import nullcontext
import mimetypes
from pathlib import Path
import uuid

from .store import now_ms, record_id


LIMIT = 40 * 1024 * 1024


class Vault:
    def __init__(self, store, root, cache_roots=(), legacy_roots=('/app/vault',)):
        self.store = store
        self.root = Path(root).resolve()
        self.cache_roots = tuple(Path(path).resolve() for path in cache_roots)
        self.legacy_roots = tuple(str(path).rstrip('/') for path in legacy_roots)

    def list(self, caller):
        caller.require_owner()
        return self.store._rows('SELECT id,filename,category,mimetype,filesize,summary,created_at '
                                'FROM vault_files WHERE deleted_at IS NULL ORDER BY id DESC LIMIT 200')

    def path(self, stored):
        value = str(stored).replace('\\', '/')
        candidate = Path(stored)
        if value.startswith('vault/'):
            candidate = self.root / value[len('vault/'):]
        elif not candidate.is_absolute():
            raise PermissionError('Path Vault lama tidak dikenali.')
        else:
            for legacy in self.legacy_roots:
                if value.startswith(legacy + '/'):
                    candidate = self.root / value[len(legacy) + 1:]
                    break
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(self.root) or not resolved.is_file():
            raise PermissionError('Bukti berada di luar Vault.')
        return resolved

    def get(self, caller, ident):
        if not caller.owner:
            owners = tuple(dict.fromkeys(a for a in (caller.chat_id, *(caller.aliases or ())) if a))
            placeholders = ','.join('?' for _ in owners)
            row = self.store.db.execute(
                f'SELECT * FROM vault_files WHERE id=? AND owner_id IN ({placeholders}) AND deleted_at IS NULL',
                (record_id(ident), *owners),
            ).fetchone()
        else:
            row = self.store.db.execute('SELECT * FROM vault_files WHERE id=? AND deleted_at IS NULL',
                                        (record_id(ident),)).fetchone()
        if row is None:
            raise LookupError('Berkas tidak ditemukan.')
        result = dict(row)
        result.pop('embedding', None)
        result['path'] = str(self.path(row['filepath']))
        return result

    def ingest(self, caller, source):
        source = Path(source).resolve(strict=True)
        if not any(source.is_relative_to(root) for root in self.cache_roots) or not source.is_file():
            raise PermissionError('Bukti harus berasal dari cache media yang diizinkan.')
        if source.stat().st_size > LIMIT:
            raise ValueError('Bukti melebihi 40 MB.')
        data = source.read_bytes()
        if len(data) > LIMIT:
            raise ValueError('Bukti melebihi 40 MB.')
        mime = mimetypes.guess_type(source.name)[0] or 'application/octet-stream'
        if data.startswith(b'\xff\xd8\xff'):
            mime, extension = 'image/jpeg', '.jpg'
        elif data.startswith(b'\x89PNG\r\n\x1a\n'):
            mime, extension = 'image/png', '.png'
        elif data.startswith(b'%PDF-'):
            mime, extension = 'application/pdf', '.pdf'
        else:
            extension = source.suffix[:12]
            if mime in {'image/jpeg', 'image/png', 'application/pdf'}:
                raise ValueError('Isi bukti tidak cocok dengan jenis berkas.')
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        output = self.root / (uuid.uuid4().hex + extension)
        with output.open('xb') as stream:
            stream.write(data)
        output.chmod(0o600)
        try:
            transaction = nullcontext() if self.store.db.in_transaction else self.store.db
            with transaction:
                ident = self.store.db.execute('INSERT INTO vault_files(owner_id,filename,filepath,mimetype,filesize,'
                                              'summary,created_at) VALUES (?,?,?,?,?,?,?)',
                                              (caller.chat_id, source.name, str(output), mime, len(data), '', now_ms())).lastrowid
                return self.get(caller, ident)
        except Exception:
            output.unlink(missing_ok=True)
            raise
