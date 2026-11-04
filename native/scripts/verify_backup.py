"""Verify a snapshot before using it for rollback. No source data is modified."""

import argparse
from contextlib import closing
import json
from pathlib import Path, PurePosixPath
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup import file_info


def verify_backup(directory):
    directory = Path(directory).resolve(strict=True)
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('version') != 1 or 'bot.db' not in manifest.get('files', {}):
        raise ValueError('Manifest backup tidak valid.')
    for relative, expected in manifest['files'].items():
        pure = PurePosixPath(relative)
        if pure.is_absolute() or '..' in pure.parts or '\\' in relative or ':' in relative:
            raise ValueError('Path manifest tidak aman.')
        target = directory / relative
        if target.is_symlink() or not target.resolve(strict=True).is_relative_to(directory):
            raise ValueError('Path backup berada di luar direktori backup.')
        if file_info(target) != expected:
            raise ValueError(f'Checksum atau ukuran backup tidak cocok: {relative}')
    uri = (directory / 'bot.db').as_uri() + '?mode=ro&immutable=1'
    with closing(sqlite3.connect(uri, uri=True)) as database:
        if database.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Database backup tidak valid.')
    return {'ok': True, 'files': len(manifest['files'])}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory')
    print(json.dumps(verify_backup(parser.parse_args().directory)))
