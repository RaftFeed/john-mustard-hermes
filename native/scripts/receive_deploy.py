#!/usr/bin/env python3
"""Forced-command SSH receiver for manual GitHub Actions releases."""

import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory


REPOSITORY = 'git@github.com:RaftFeed/john-mustard-hermes.git'
SHA = r'[0-9a-f]{40}'


def git_environment(operator_home):
    key = operator_home / '.ssh/john-native-github'
    if not key.is_file():
        raise RuntimeError('Native John GitHub identity is missing on the VPS.')
    return {**os.environ, 'GIT_TERMINAL_PROMPT': '0',
            'GIT_SSH_COMMAND': shlex.join(['ssh', '-i', str(key), '-o', 'IdentitiesOnly=yes',
                                         '-o', 'StrictHostKeyChecking=yes', '-o', 'BatchMode=yes',
                                         '-o', 'ConnectTimeout=15'])}


def main_commit(env):
    output = subprocess.check_output(['git', 'ls-remote', '--exit-code', REPOSITORY, 'refs/heads/main'],
                                     env=env, text=True, timeout=45)
    commit, ref = output.strip().split('\t')
    if ref != 'refs/heads/main' or not re.fullmatch(SHA, commit):
        raise RuntimeError('GitHub main did not resolve to a commit.')
    return commit


def active_commit(root):
    active, healthy = (json.loads((root / file).read_text(encoding='utf-8'))
                       for file in ('active-release.json', 'last-healthy-release.json'))
    commit = active['sha']
    if (not re.fullmatch(SHA, commit) or healthy['sha'] != commit
            or (root / 'code').resolve(strict=True) != root / 'releases' / commit):
        raise RuntimeError('Active native release ledgers and code link disagree.')
    sys.path.insert(0, str(root / 'code/native/scripts'))
    try:
        from deploy_host import healthy as service_healthy
        if not service_healthy(root):
            raise RuntimeError('John native service or WhatsApp bridge is unhealthy.')
    finally:
        sys.path.pop(0)
    return commit


def activate(root, operator_home, commit):
    env = git_environment(operator_home)
    with TemporaryDirectory(prefix='john-native-release-') as temporary:
        repo = Path(temporary) / 'repo'
        subprocess.run(['git', 'clone', '--depth=1', '--single-branch', '--branch', 'main',
                        REPOSITORY, str(repo)], check=True, env=env, timeout=90)
        head = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'],
                                       text=True, timeout=15).strip()
        if head != commit or main_commit(env) != commit:
            raise RuntimeError('Requested commit is no longer GitHub main. Start a fresh workflow run.')
        subprocess.run([str(root / 'python'), '-Es', str(repo / 'native/scripts/deploy_host.py'),
                        '--repo', str(repo), '--sha', commit, '--root', str(root)], check=True)


def run(argv, original, operator_home):
    root = (operator_home / '.local/share/john-native').resolve()
    if not original and len(argv) == 2 and argv[0] == '--activate' and re.fullmatch(SHA, argv[1]):
        activate(root, operator_home, argv[1])
        return

    requested = re.fullmatch(rf'john-native-(check|deploy) ({SHA})', original)
    if argv or not requested:
        raise ValueError('Allowed commands are john-native-check and john-native-deploy with a full SHA.')
    operation, commit = requested.groups()
    if main_commit(git_environment(operator_home)) != commit:
        raise RuntimeError('Requested commit is no longer GitHub main. Start a fresh workflow run.')
    if operation == 'deploy':
        subprocess.run(['systemd-run', '--user', '--wait', '--collect',
                        '--property=RuntimeMaxSec=10min', str(root / 'python'), '-I',
                        str(Path(__file__).resolve()), '--activate', commit], check=True)
    active = active_commit(root)
    if operation == 'deploy' and active != commit:
        raise RuntimeError('Deployment returned without the requested healthy release.')
    print(json.dumps({'operation': operation, 'requested': commit, 'active': active, 'health': 'connected'}))


if __name__ == '__main__':
    try:
        run(sys.argv[1:], os.environ.get('SSH_ORIGINAL_COMMAND', ''), Path.home())
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from None
