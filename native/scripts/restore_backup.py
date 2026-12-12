"""Verify and restore a John Mustard backup snapshot with dry-run default."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup import LABEL_RE
from verify_backup import verify_backup


@contextmanager
def _open_verified_source(source):
    source_path = Path(source).resolve(strict=True)
    if source_path.is_dir():
        verified = verify_backup(source_path)
        yield source_path, verified
        return

    if source_path.is_file() and source_path.name.endswith('.tar.gz'):
        with tempfile.TemporaryDirectory(prefix='john-restore-extract-') as tmp_dir:
            tmp_root = Path(tmp_dir).resolve()
            with tarfile.open(source_path, 'r:gz') as tar:
                members = tar.getmembers()
                for member in members:
                    pure = PurePosixPath(member.name)
                    if pure.is_absolute() or '..' in pure.parts or '\\' in member.name or ':' in member.name:
                        raise ValueError(f'Path arsip tidak aman: {member.name}')
                    if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                        raise ValueError(f'Tipe entri arsip tidak diizinkan: {member.name}')
                for member in members:
                    dest = (tmp_root / member.name).resolve()
                    if not dest.is_relative_to(tmp_root):
                        raise ValueError(f'Entri arsip keluar dari root: {member.name}')
                    if member.isdir():
                        dest.mkdir(parents=True, exist_ok=True)
                    else:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        extracted = tar.extractfile(member)
                        if extracted is None:
                            raise ValueError(f'Gagal membaca entri arsip: {member.name}')
                        with extracted, dest.open('wb') as out:
                            shutil.copyfileobj(extracted, out)
                        dest.chmod(0o600)

            candidates = [tmp_root] + [p for p in tmp_root.iterdir() if p.is_dir()]
            backup_root = next((c for c in candidates if (c / 'manifest.json').is_file()), None)
            if backup_root is None:
                raise ValueError('Arsip tidak berisi manifest.json.')
            verified = verify_backup(backup_root)
            yield backup_root, verified
        return

    raise ValueError('Sumber restore harus berupa direktori backup atau arsip .tar.gz.')


def _atomic_copy_file(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.restore-', dir=str(dst.parent))
    tmp_path = Path(tmp_name)
    try:
        os.close(fd)
        shutil.copyfile(src, tmp_path)
        tmp_path.chmod(0o600)
        os.replace(tmp_path, dst)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _atomic_copy_dir(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix='.restore-dir-', dir=str(dst.parent)))
    old_dir = None
    try:
        shutil.copytree(src, staged, dirs_exist_ok=True)
        if dst.exists():
            old_dir = Path(tempfile.mkdtemp(prefix='.restore-old-', dir=str(dst.parent)))
            old_dir.rmdir()
            os.replace(dst, old_dir)
        os.replace(staged, dst)
        if old_dir is not None and old_dir.exists():
            shutil.rmtree(old_dir, ignore_errors=True)
    except Exception:
        if old_dir is not None and old_dir.exists() and not dst.exists():
            os.replace(old_dir, dst)
        shutil.rmtree(staged, ignore_errors=True)
        raise


def restore_backup(
    source,
    *,
    target_db,
    target_vault,
    target_knowledge=None,
    target_state_dbs=None,
    apply=False,
    force=False,
):
    target_db = Path(target_db).resolve()
    target_vault = Path(target_vault).resolve()
    target_knowledge = Path(target_knowledge).resolve() if target_knowledge is not None else None

    resolved_states = {}
    for label, raw_path in (target_state_dbs or {}).items():
        if not isinstance(label, str) or not LABEL_RE.fullmatch(label):
            raise ValueError(f'Label state DB tidak valid: {label}')
        resolved_states[label] = Path(raw_path).resolve()

    with _open_verified_source(source) as (backup_root, verified):
        actions = [
            {'component': 'bot.db', 'source': str(backup_root / 'bot.db'), 'target': str(target_db)},
            {'component': 'vault', 'source': str(backup_root / 'vault'), 'target': str(target_vault)},
        ]
        if target_knowledge is not None and (backup_root / 'knowledge').is_dir():
            actions.append({
                'component': 'knowledge',
                'source': str(backup_root / 'knowledge'),
                'target': str(target_knowledge),
            })
        for label, dst in sorted(resolved_states.items()):
            src_state = backup_root / 'state' / f'{label}.db'
            if not src_state.is_file():
                raise ValueError(f'State DB {label}.db tidak ada di dalam backup.')
            actions.append({'component': f'state:{label}', 'source': str(src_state), 'target': str(dst)})

        conflicts = [item['target'] for item in actions if Path(item['target']).exists()]
        if not apply:
            return {
                'ok': True,
                'applied': False,
                'dry_run': True,
                'verified': verified,
                'actions': actions,
                'conflicts': conflicts,
                'total_bytes': verified['total_bytes'],
            }

        if conflicts and not force:
            raise FileExistsError(f'Target sudah ada (gunakan --force untuk menimpa): {", ".join(conflicts)}')

        _atomic_copy_file(backup_root / 'bot.db', target_db)
        _atomic_copy_dir(backup_root / 'vault', target_vault)
        if target_knowledge is not None and (backup_root / 'knowledge').is_dir():
            _atomic_copy_dir(backup_root / 'knowledge', target_knowledge)
        for label, dst in sorted(resolved_states.items()):
            _atomic_copy_file(backup_root / 'state' / f'{label}.db', dst)

        return {
            'ok': True,
            'applied': True,
            'dry_run': False,
            'verified': verified,
            'actions': actions,
            'conflicts': conflicts,
            'total_bytes': verified['total_bytes'],
        }


def _parse_state_args(items):
    parsed = {}
    for item in items or []:
        if '=' not in item:
            raise ValueError(f'Format --target-state harus label=path: {item}')
        label, path = item.split('=', 1)
        parsed[label.strip()] = path.strip()
    return parsed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True)
    parser.add_argument('--target-db', required=True)
    parser.add_argument('--target-vault', required=True)
    parser.add_argument('--target-knowledge', default=None)
    parser.add_argument('--target-state', action='append', default=[])
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()
    print(json.dumps(restore_backup(
        args.source,
        target_db=args.target_db,
        target_vault=args.target_vault,
        target_knowledge=args.target_knowledge,
        target_state_dbs=_parse_state_args(args.target_state) or None,
        apply=args.apply,
        force=args.force,
    )))
