"""Safely commit and push John self-evolution changes to the ``evolution`` branch.

Enforces:
- Never pushes directly to ``main`` (target must be ``evolution`` or ``evolution-<slug>``).
- Never modifies the frozen file ``native/host/PERSONALITY.md``.
- Runs ``secret_guard`` on staged files and commit range before push.
- Rebase onto ``origin/evolution`` when available; falls back cleanly to a
  unique ``evolution-<timestamp>`` branch on conflict without force-pushing.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

SCRIPTS_DIR = Path(__file__).resolve().parent
NATIVE_DIR = SCRIPTS_DIR.parent
sys.path.insert(0, str(NATIVE_DIR / 'plugins'))
sys.path.insert(0, str(SCRIPTS_DIR))

from john.frozen import is_frozen  # noqa: E402
import secret_guard  # noqa: E402

_BRANCH_RE = re.compile(r'^evolution(?:-[a-zA-Z0-9._-]+|/[a-zA-Z0-9._-]+)?$')


def git_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base_env is None else base_env)
    env['GIT_TERMINAL_PROMPT'] = '0'
    if env.get('GIT_SSH_COMMAND'):
        return env
    key_raw = env.get('JOHN_GITHUB_SSH_KEY', '').strip()
    key = Path(key_raw).expanduser() if key_raw else (Path.home() / '.ssh/john-native-github')
    if key.is_file():
        ssh_cmd = [
            'ssh', '-i', str(key), '-o', 'IdentitiesOnly=yes',
            '-o', 'StrictHostKeyChecking=yes', '-o', 'BatchMode=yes',
        ]
        kh_raw = env.get('JOHN_GITHUB_KNOWN_HOSTS', '').strip()
        kh = (
            Path(kh_raw).expanduser()
            if kh_raw
            else (Path.home() / '.local/share/john-native/private/github_known_hosts')
        )
        if kh.is_file():
            ssh_cmd.extend(['-o', 'UserKnownHostsFile=' + str(kh)])
        env['GIT_SSH_COMMAND'] = shlex.join(ssh_cmd)
    return env


def _git(repo: Path, *args: str, env: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ['git', '-C', str(repo), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
        check=check,
    )


def _changed_files(repo: Path, *diff_args: str) -> list[str]:
    res = _git(repo, 'diff', '--no-renames', '--name-only', '-z', *diff_args)
    return [item for item in res.stdout.split('\0') if item]


def evolve_push(
    repo: Path,
    *,
    message: str = 'chore(evolution): autonomous update',
    branch: str = 'evolution',
    remote: str = 'origin',
    dry_run: bool = False,
) -> dict[str, object]:
    repo = Path(repo).resolve(strict=True)
    if branch == 'main' or not _BRANCH_RE.fullmatch(branch):
        raise ValueError(f'Refusing unsafe target branch: {branch!r} (expected evolution or evolution-<slug>).')

    env = git_env()
    # Check existing unstaged/staged changes before committing.
    status_out = _git(repo, 'status', '--porcelain', env=env).stdout
    has_dirty = bool(status_out.strip())

    # Check frozen files across working tree (and HEAD if clean).
    if has_dirty:
        _git(repo, 'add', '-A', env=env)
        staged_files = _changed_files(repo, '--cached')
        frozen_hits = [p for p in staged_files if is_frozen(p)]
        if frozen_hits:
            _git(repo, 'reset', 'HEAD', '--', *frozen_hits, env=env, check=False)
            raise PermissionError('Frozen file cannot be modified by self-evolution: ' + ', '.join(frozen_hits))
        leaks = secret_guard.blocking_findings(secret_guard.scan_git_staged(repo))
        if leaks:
            summary = ', '.join(sorted({f"{item['kind']}:{item['file']}" for item in leaks[:5]}))
            raise ValueError('Secret or risky file blocked by secret_guard: ' + summary)
        if not dry_run:
            _git(
                repo,
                '-c', 'user.name=John Mustard',
                '-c', 'user.email=john-evolution@localhost',
                'commit', '-m', message.strip() or 'chore(evolution): autonomous update',
                env=env,
            )
    else:
        staged_files = []

    # Always validate commit range against origin/main if available.
    base_check = _git(repo, 'rev-parse', '--verify', f'{remote}/main', env=env, check=False)
    if base_check.returncode == 0:
        base_ref = f'{remote}/main'
        range_files = _changed_files(repo, f'{base_ref}..HEAD')
        frozen_range = [p for p in range_files if is_frozen(p)]
        if frozen_range:
            raise PermissionError('Frozen file modified in commit range: ' + ', '.join(frozen_range))
        range_leaks = secret_guard.blocking_findings(secret_guard.scan_git_range(repo, base_ref, 'HEAD'))
        if range_leaks:
            summary = ', '.join(sorted({f"{item['kind']}:{item['file']}" for item in range_leaks[:5]}))
            raise ValueError('Secret or risky file in commit range blocked: ' + summary)
        reported_files = sorted(set(staged_files or range_files))
    else:
        reported_files = sorted(set(staged_files))

    sha = _git(repo, 'rev-parse', 'HEAD', env=env).stdout.strip()
    if dry_run:
        return {'ok': True, 'dry_run': True, 'branch': branch, 'sha': sha, 'files': reported_files}

    target_branch = branch
    ls = _git(repo, 'ls-remote', remote, f'refs/heads/{branch}', env=env, check=False)
    if ls.returncode == 0 and ls.stdout.strip():
        remote_tip = ls.stdout.split()[0]
        if re.fullmatch(r'[0-9a-f]{40}', remote_tip):
            fetch = _git(repo, 'fetch', remote, f'refs/heads/{branch}', env=env, check=False)
            if fetch.returncode == 0:
                is_anc = _git(repo, 'merge-base', '--is-ancestor', remote_tip, sha, env=env, check=False).returncode == 0
                if not is_anc:
                    rebase = _git(
                        repo,
                        '-c', 'user.name=John Mustard',
                        '-c', 'user.email=john-evolution@localhost',
                        'rebase', 'FETCH_HEAD',
                        env=env,
                        check=False,
                    )
                    if rebase.returncode == 0:
                        sha = _git(repo, 'rev-parse', 'HEAD', env=env).stdout.strip()
                    else:
                        _git(repo, 'rebase', '--abort', env=env, check=False)
                        target_branch = f'evolution-{int(time.time())}'

    _git(repo, 'push', remote, f'{sha}:refs/heads/{target_branch}', env=env)
    verify_ls = _git(repo, 'ls-remote', remote, f'refs/heads/{target_branch}', env=env)
    remote_sha = verify_ls.stdout.split()[0] if verify_ls.stdout.strip() else ''
    if remote_sha != sha:
        raise RuntimeError(f'Push verification mismatch for {target_branch}: expected {sha}, got {remote_sha}')

    return {
        'ok': True,
        'branch': target_branch,
        'sha': sha,
        'files': reported_files,
        'fallback_branch': target_branch != branch,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Commit and push John self-evolution changes safely.')
    parser.add_argument('--repo', default='.', help='Path to git checkout (default: current directory)')
    parser.add_argument('--message', '-m', default='chore(evolution): autonomous update', help='Commit message')
    parser.add_argument('--branch', default='evolution', help='Target branch (evolution or evolution-<slug>)')
    parser.add_argument('--remote', default='origin', help='Git remote name')
    parser.add_argument('--dry-run', action='store_true', help='Validate without committing or pushing')
    args = parser.parse_args(argv)
    try:
        result = evolve_push(
            Path(args.repo),
            message=args.message,
            branch=args.branch,
            remote=args.remote,
            dry_run=args.dry_run,
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
