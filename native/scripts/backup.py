"""Create a private SQLite snapshot and evidence copy; never overwrite a backup."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tarfile

EXCLUDED_EXACT = {
    '.memory_index.sqlite',
    '.memory_index.sqlite-wal',
    '.memory_index.sqlite-shm',
    '.env',
}
EXCLUDED_KEYWORDS = ('secret', 'token', 'credential', 'oauth')
LABEL_RE = re.compile(r'^[a-zA-Z0-9_-]{1,40}$')


def is_excluded_backup_file(path):
    """Return True if path is a disposable cache or sensitive secret/token file."""
    name = Path(path).name.casefold()
    if name in EXCLUDED_EXACT or name.startswith('.env.'):
        return True
    return any(keyword in name for keyword in EXCLUDED_KEYWORDS)


def file_info(path):
    digest = hashlib.sha256()
    size = 0
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            size += len(chunk)
            digest.update(chunk)
    return {'sha256': digest.hexdigest(), 'size': size}


def _snapshot_sqlite(source_db, target_db, label='database'):
    with closing(sqlite3.connect(source_db.as_uri() + '?mode=ro', uri=True)) as source:
        with closing(sqlite3.connect(target_db)) as target:
            source.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError(f'Snapshot {label} tidak valid.')
    target_db.chmod(0o600)


def _copy_tree(source_root, dest_root, backup_root, files, *, skip_excluded=False, label='direktori'):
    dest_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for original in sorted(source_root.rglob('*')):
        if original.is_symlink():
            raise ValueError(f'{label} mengandung symlink; backup dibatalkan.')
        if original.is_dir():
            continue
        if skip_excluded and is_excluded_backup_file(original):
            continue
        if not original.is_file() or not original.resolve().is_relative_to(source_root):
            raise ValueError(f'Berkas {label} tidak valid.')
        relative = original.relative_to(source_root)
        copied = dest_root / relative
        copied.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        shutil.copyfile(original, copied)
        copied.chmod(0o600)
        files[copied.relative_to(backup_root).as_posix()] = file_info(copied)


def create_backup(database, vault, destination, *, knowledge=None, state_dbs=None, documents=None, archive=False):
    database = Path(database).resolve(strict=True)
    vault = Path(vault).resolve(strict=True)
    destination = Path(destination).resolve()
    if destination == vault or destination.is_relative_to(vault) or destination == database.parent:
        raise ValueError('Tujuan backup harus terpisah dari data sumber.')
    if not vault.is_dir() or not database.is_file():
        raise ValueError('Sumber backup tidak valid.')

    knowledge_root = None
    if knowledge is not None:
        knowledge_root = Path(knowledge).resolve(strict=True)
        if not knowledge_root.is_dir():
            raise ValueError('Direktori knowledge tidak valid.')
        if destination == knowledge_root or destination.is_relative_to(knowledge_root):
            raise ValueError('Tujuan backup harus terpisah dari knowledge.')

    resolved_states = {}
    for label, raw_path in (state_dbs or {}).items():
        if not isinstance(label, str) or not LABEL_RE.fullmatch(label):
            raise ValueError(f'Label state DB tidak valid: {label}')
        state_path = Path(raw_path).resolve(strict=True)
        if not state_path.is_file():
            raise ValueError(f'State DB tidak ditemukan: {label}')
        if destination == state_path.parent:
            raise ValueError('Tujuan backup harus terpisah dari state DB.')
        resolved_states[label] = state_path

    archive_path = Path(str(destination) + '.tar.gz') if archive else None
    if archive_path is not None and archive_path.exists():
        raise FileExistsError(f'Arsip backup sudah ada: {archive_path}')

    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    snapshot = destination / 'bot.db'
    _snapshot_sqlite(database, snapshot, label='database')
    files = {'bot.db': file_info(snapshot)}
    _copy_tree(vault, destination / 'vault', destination, files, skip_excluded=False, label='Vault')

    is_v2 = knowledge_root is not None or bool(resolved_states) or bool(documents) or archive
    components = ['bot.db', 'vault']

    if knowledge_root is not None:
        _copy_tree(knowledge_root, destination / 'knowledge', destination, files, skip_excluded=True, label='knowledge')
        components.append('knowledge')

    if resolved_states:
        state_dir = destination / 'state'
        state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        for label in sorted(resolved_states):
            target_state = state_dir / f'{label}.db'
            _snapshot_sqlite(resolved_states[label], target_state, label=f'state:{label}')
            files[target_state.relative_to(destination).as_posix()] = file_info(target_state)
        components.append('state')

    if documents:
        # Files without a database: cron jobs, settings and skills John wrote.
        for relative, original in sorted(documents.items()):
            if is_excluded_backup_file(original):
                continue
            copied = (destination / 'documents' / relative).resolve()
            if not copied.is_relative_to(destination / 'documents'):
                raise ValueError(f'Path dokumen tidak aman: {relative}')
            copied.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copyfile(original, copied)
            copied.chmod(0o600)
            files[copied.relative_to(destination).as_posix()] = file_info(copied)
        components.append('documents')

    manifest = destination / 'manifest.json'
    if is_v2:
        manifest_data = {
            'version': 2,
            'created_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'components': components,
            'files': files,
        }
    else:
        manifest_data = {'version': 1, 'files': files}

    manifest.write_text(json.dumps(manifest_data, indent=2), encoding='utf-8')
    manifest.chmod(0o600)

    total_bytes = sum(item['size'] for item in files.values())
    result = {'files': len(files), 'destination': str(destination)}
    if is_v2:
        result['version'] = 2
        result['total_bytes'] = total_bytes
        result['created_at'] = manifest_data['created_at']
        result['components'] = components

    if archive_path is not None:
        with tarfile.open(archive_path, 'w:gz') as tar:
            tar.add(manifest, arcname=f'{destination.name}/manifest.json', recursive=False)
            for rel_posix in sorted(files):
                tar.add(destination / rel_posix, arcname=f'{destination.name}/{rel_posix}', recursive=False)
        archive_path.chmod(0o600)
        result['archive'] = str(archive_path)
        result['archive_sha256'] = file_info(archive_path)['sha256']

    return result


def _parse_state_args(items):
    parsed = {}
    for item in items or []:
        if '=' not in item:
            raise ValueError(f'Format --state-db harus label=path: {item}')
        label, path = item.split('=', 1)
        parsed[label.strip()] = path.strip()
    return parsed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True)
    parser.add_argument('--vault', required=True)
    parser.add_argument('--destination', required=True)
    parser.add_argument('--knowledge', default=None)
    parser.add_argument('--state-db', action='append', default=[])
    parser.add_argument('--archive', action='store_true')
    args = parser.parse_args()
    state_dbs = _parse_state_args(args.state_db) or None
    print(json.dumps(create_backup(
        args.database,
        args.vault,
        args.destination,
        knowledge=args.knowledge,
        state_dbs=state_dbs,
        archive=args.archive,
    )))
