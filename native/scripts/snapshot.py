"""Local snapshot of John's data before each deploy, and a restore drill.

Snapshots stay on this machine with private permissions. Credentials and the
WhatsApp session are left out on purpose, so they never exist twice.
"""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup import create_backup  # noqa: E402
from restore_backup import restore_backup  # noqa: E402
from verify_backup import verify_backup  # noqa: E402

KEEP = 7
NAME = re.compile(r'\d{8}T\d{6}Z-[0-9a-z-]{1,40}')


def read_env(path):
    values = {}
    if path.is_file():
        for line in path.read_text(encoding='utf-8').splitlines():
            key, separator, raw = line.strip().partition('=')
            if separator and not key.startswith('#'):
                try:
                    values[key.strip()] = str(json.loads(raw))
                except ValueError:
                    values[key.strip()] = raw.strip('\'"')
    return values


def state_databases(root):
    owner = root / 'home/profiles/owner'
    found = {'default-sessions': root / 'home/state.db', 'owner-sessions': owner / 'state.db',
             'workflow': owner / 'runtime/john-workflow.db', 'kanban': root / 'home/kanban.db',
             'personal-wa': root / 'personal-wa/personal_wa.db', 'email': root / 'email/email.db'}
    return {label: path for label, path in found.items() if path.is_file() and path.stat().st_size}


def documents(root):
    """Schedules, settings and the skills that exist nowhere else."""
    found = {}
    for label, home in (('default', root / 'home'), ('owner', root / 'home/profiles/owner')):
        for name in ('cron/jobs.json', 'config.yaml'):
            if (home / name).is_file():
                found[f'{label}/{name}'] = home / name
    skills = root / 'home/profiles/owner/skills'
    if not skills.is_dir():
        return found
    manifest = skills / '.bundled_manifest'
    bundled = {line.partition(':')[0].strip() for line in manifest.read_text(encoding='utf-8').splitlines()
               } if manifest.is_file() else set()
    for entry in sorted(skills.rglob('SKILL.md')):  # rglob does not enter linked release skills
        skill = entry.parent
        relative = skill.relative_to(skills)
        if skill.name in bundled or skill.is_symlink() or relative.parts[0].startswith('.'):
            continue
        for path in sorted(skill.rglob('*')):
            if path.is_file() and not path.is_symlink() and '__pycache__' not in path.parts:
                found['skills/' + path.relative_to(skills).as_posix()] = path
    return found


def snapshots(root):
    directory = root / 'backups/snapshots'
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.iterdir()
                  if path.is_dir() and not path.is_symlink() and NAME.fullmatch(path.name))


def take_snapshot(root, label, *, keep=KEEP):
    """Create, verify, then prune. An unverified copy never replaces an older one."""
    root = Path(root).resolve(strict=True)
    env = {**read_env(root / 'home/.env'), **read_env(root / 'home/profiles/owner/.env')}
    directory = root / 'backups/snapshots'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.chmod(0o700)
    label = re.sub(r'[^0-9a-z-]', '-', label.lower())[:40] or 'manual'
    destination = directory / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + label)
    knowledge = root / 'knowledge'
    try:
        create_backup(env['JOHN_DB_PATH'], env['JOHN_VAULT_ROOT'], destination,
                      knowledge=knowledge if knowledge.is_dir() else None,
                      state_dbs=state_databases(root), documents=documents(root))
        verify_backup(destination)
    except Exception:
        if NAME.fullmatch(destination.name):
            shutil.rmtree(destination, ignore_errors=True)
        raise
    for old in snapshots(root)[:-keep]:
        shutil.rmtree(old)
    return destination


def _rows(path):
    with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro&immutable=1', uri=True)) as database:
        names = [row[0] for row in database.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND sql NOT LIKE 'CREATE VIRTUAL%'")]
        return {name: database.execute('SELECT count(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0]
                for name in names}


def drill(snapshot):
    """Restore into a temporary directory and compare every table and file count."""
    snapshot = Path(snapshot).resolve(strict=True)
    states = sorted(path.stem for path in (snapshot / 'state').glob('*.db')) if (snapshot / 'state').is_dir() else []
    with tempfile.TemporaryDirectory(prefix='john-restore-drill-') as temporary:
        target = Path(temporary)
        restore_backup(snapshot, target_db=target / 'bot.db', target_vault=target / 'vault',
                       target_knowledge=target / 'knowledge',
                       target_state_dbs={name: target / f'{name}.db' for name in states}, apply=True)
        pairs = [(snapshot / 'bot.db', target / 'bot.db'),
                 *((snapshot / f'state/{name}.db', target / f'{name}.db') for name in states)]
        rows = 0
        for source, restored in pairs:
            expected = _rows(source)
            if not expected or _rows(restored) != expected:
                raise ValueError(f'Isi hasil pemulihan berbeda: {source.name}')
            rows += sum(expected.values())
        for name in ('vault', 'knowledge'):
            if (snapshot / name).is_dir():
                before, after = (sum(path.is_file() for path in (base / name).rglob('*')) for base in (snapshot, target))
                if before != after:
                    raise ValueError(f'Jumlah berkas hasil pemulihan berbeda: {name}')
    return {'ok': True, 'snapshot': snapshot.name, 'databases': len(pairs), 'rows': rows}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--label', default='manual')
    parser.add_argument('--drill', action='store_true', help='restore the newest snapshot into a temporary directory')
    args = parser.parse_args()
    if args.drill:
        print(json.dumps(drill(snapshots(args.root.resolve(strict=True))[-1])))
    else:
        print(json.dumps({'snapshot': str(take_snapshot(args.root, args.label))}))
