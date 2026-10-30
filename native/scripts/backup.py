"""Create a private SQLite snapshot and evidence copy; never overwrite a backup."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3


def file_info(path):
    digest = hashlib.sha256()
    size = 0
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            size += len(chunk)
            digest.update(chunk)
    return {'sha256': digest.hexdigest(), 'size': size}


def create_backup(database, vault, destination):
    database = Path(database).resolve(strict=True)
    vault = Path(vault).resolve(strict=True)
    destination = Path(destination).resolve()
    if destination == vault or destination.is_relative_to(vault) or destination == database.parent:
        raise ValueError('Tujuan backup harus terpisah dari data sumber.')
    if not vault.is_dir() or not database.is_file():
        raise ValueError('Sumber backup tidak valid.')
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    snapshot = destination / 'bot.db'
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as source:
        with closing(sqlite3.connect(snapshot)) as target:
            source.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Snapshot database tidak valid.')
    snapshot.chmod(0o600)
    files = {'bot.db': file_info(snapshot)}
    (destination / 'vault').mkdir(mode=0o700)
    for original in sorted(vault.rglob('*')):
        if original.is_symlink():
            raise ValueError('Vault mengandung symlink; backup dibatalkan.')
        if original.is_dir():
            continue
        if not original.is_file() or not original.resolve().is_relative_to(vault):
            raise ValueError('Berkas Vault tidak valid.')
        relative = original.relative_to(vault)
        copied = destination / 'vault' / relative
        copied.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        shutil.copyfile(original, copied)
        copied.chmod(0o600)
        files[copied.relative_to(destination).as_posix()] = file_info(copied)
    manifest = destination / 'manifest.json'
    manifest.write_text(json.dumps({'version': 1, 'files': files}, indent=2), encoding='utf-8')
    manifest.chmod(0o600)
    return {'files': len(files), 'destination': str(destination)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True)
    parser.add_argument('--vault', required=True)
    parser.add_argument('--destination', required=True)
    args = parser.parse_args()
    print(json.dumps(create_backup(args.database, args.vault, args.destination)))
