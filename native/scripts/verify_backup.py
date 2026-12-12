"""Verify a snapshot before using it for rollback. No source data is modified."""

import argparse
from contextlib import closing
import json
from pathlib import Path, PurePosixPath
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup import file_info, is_excluded_backup_file


def _integrity_ok(sqlite_file, label='Database'):
    uri = sqlite_file.as_uri() + '?mode=ro&immutable=1'
    with closing(sqlite3.connect(uri, uri=True)) as database:
        if database.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError(f'{label} backup tidak valid.')


def verify_backup(directory):
    directory = Path(directory).resolve(strict=True)
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    version = manifest.get('version')
    files = manifest.get('files')
    if version not in {1, 2} or not isinstance(files, dict) or 'bot.db' not in files:
        raise ValueError('Manifest backup tidak valid.')

    state_files = []
    for relative, expected in files.items():
        pure = PurePosixPath(relative)
        if pure.is_absolute() or '..' in pure.parts or '\\' in relative or ':' in relative:
            raise ValueError('Path manifest tidak aman.')
        if is_excluded_backup_file(pure.name):
            raise ValueError(f'Manifest mengandung berkas terlarang: {relative}')
        target = directory / relative
        if target.is_symlink() or not target.resolve(strict=True).is_relative_to(directory):
            raise ValueError('Path backup berada di luar direktori backup.')
        if file_info(target) != expected:
            raise ValueError(f'Checksum atau ukuran backup tidak cocok: {relative}')
        if len(pure.parts) == 2 and pure.parts[0] == 'state' and pure.name.endswith('.db'):
            state_files.append((pure.name, target))

    _integrity_ok(directory / 'bot.db', 'Database')
    for name, state_path in state_files:
        _integrity_ok(state_path, f'State DB {name}')

    total_bytes = sum(item.get('size', 0) for item in files.values())
    return {'ok': True, 'version': version, 'files': len(files), 'total_bytes': total_bytes}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory')
    print(json.dumps(verify_backup(parser.parse_args().directory)))
