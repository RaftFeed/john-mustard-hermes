"""Idempotent VPS migration helper for the autonomous Jarvis refactor.

Operator usage (non-root):
    python3 native/scripts/apply_vps_jarvis.py --fix-ssh --cancel-task t_58e57801 --print-root-commands
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
import time


SSH_BLOCK_MARKER = '# john-native-github-routing'


def ensure_github_ssh_config(ssh_dir: Path, *, dry_run: bool = False) -> dict[str, object]:
    config_path = ssh_dir / 'config'
    key_path = ssh_dir / 'john-native-github'
    if not key_path.is_file():
        return {'ok': False, 'error': f'Key not found: {key_path}'}

    existing = config_path.read_text(encoding='utf-8') if config_path.is_file() else ''
    if SSH_BLOCK_MARKER in existing:
        return {'ok': True, 'changed': False, 'path': str(config_path)}

    block = (
        f'{SSH_BLOCK_MARKER}\n'
        'Host github.com\n'
        '  HostName github.com\n'
        '  User git\n'
        f'  IdentityFile {key_path}\n'
        '  IdentitiesOnly yes\n'
        '  StrictHostKeyChecking accept-new\n'
        '# /john-native-github-routing\n\n'
    )
    updated = block + existing
    if not dry_run:
        ssh_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        if config_path.is_file():
            backup = ssh_dir / f'config.bak.{int(time.time())}'
            backup.write_text(existing, encoding='utf-8')
            backup.chmod(0o600)
        config_path.write_text(updated, encoding='utf-8')
        config_path.chmod(0o600)
    return {'ok': True, 'changed': True, 'path': str(config_path)}


def ensure_workspaces(home: Path, *, dry_run: bool = False) -> list[str]:
    created = []
    for name in ('projects', 'john-workspace'):
        target = home / name
        if not target.exists():
            if not dry_run:
                target.mkdir(parents=True, mode=0o700, exist_ok=True)
            created.append(str(target))
    return created


def cancel_blocked_task(db_path: Path, task_id: str, *, dry_run: bool = False) -> dict[str, object]:
    if not db_path.is_file():
        return {'ok': False, 'error': f'Workflow DB not found: {db_path}'}
    if dry_run:
        return {'ok': True, 'dry_run': True, 'task_id': task_id}
    conn = sqlite3.connect(db_path, timeout=10)
    try:
        cur = conn.execute(
            "UPDATE john_workflow SET state='cancelled', stage='operator_cancelled', updated=? "
            "WHERE task_id=? AND state IN ('blocked', 'interrupted', 'awaiting_approval', 'awaiting_plan')",
            (time.time(), task_id),
        )
        conn.commit()
        return {'ok': True, 'updated_rows': cur.rowcount, 'task_id': task_id}
    finally:
        conn.close()


def root_commands_text() -> str:
    return (
        '# Run as root on the VPS from a verified checkout of john-mustard-hermes:\n'
        'set -eu\n'
        'rm -f /etc/john-native/frozen/native/host/SECRETARY_RULES.md \\\n'
        '      /etc/john-native/frozen/native/host/SOUL.md \\\n'
        '      /etc/john-native/frozen/native/plugins/john/agenda.py \\\n'
        '      /etc/john-native/frozen/native/plugins/john/jobs.py \\\n'
        '      /etc/john-native/frozen/native/plugins/john/quick_lists.py\n'
        'install -o root -g root -m 0555 native/admin/john_admin.py /usr/local/bin/john-admin\n'
        '# Then as the unprivileged John user:\n'
        'cp ~/.local/share/john-native/home/profiles/owner/OWNER_SOUL.md \\\n'
        '   ~/.local/share/john-native/home/profiles/owner/SOUL.md\n'
        'install -Dm644 native/host/john-watchdog.service ~/.config/systemd/user/john-watchdog.service\n'
        'systemctl --user daemon-reload && /usr/local/bin/john-admin verify\n'
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Apply operator-side VPS Jarvis migration steps.')
    parser.add_argument('--fix-ssh', action='store_true', help='Route Host github.com to john-native-github')
    parser.add_argument('--cancel-task', default='', help='Cancel a stuck blocked workflow task ID (e.g. t_58e57801)')
    parser.add_argument('--print-root-commands', action='store_true', help='Print root commands to update john-admin')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)

    home = Path.home()
    report: dict[str, object] = {'workspaces_created': ensure_workspaces(home, dry_run=args.dry_run)}
    if args.fix_ssh:
        report['ssh_config'] = ensure_github_ssh_config(home / '.ssh', dry_run=args.dry_run)
    if args.cancel_task:
        db = home / '.local/share/john-native/home/profiles/owner/runtime/john-workflow.db'
        report['cancel_task'] = cancel_blocked_task(db, args.cancel_task, dry_run=args.dry_run)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.print_root_commands:
        print('\n' + root_commands_text())
    return 0


if __name__ == '__main__':
    sys.exit(main())
