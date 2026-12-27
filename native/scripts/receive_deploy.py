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
import time


REPOSITORY = 'git@github.com:RaftFeed/john-mustard-hermes.git'
SHA = r'[0-9a-f]{40}'
SUPERSEDED_EXIT = 75  # Also handled by .github/workflows/deploy-native.yml.


class Superseded(RuntimeError):
    def __init__(self):
        super().__init__('Requested commit is no longer GitHub main. Start a fresh workflow run.')


def test_failures(root, commit, started, limit=20):
    """Summarize this run's failed tests without exposing the whole log."""
    log = root / f'tests-{commit}.log'
    if not log.is_file() or log.stat().st_mtime < started:
        return []
    text = log.read_text(encoding='utf-8', errors='replace')
    failures = []
    for block in re.split(r'^={70}$', text, flags=re.M)[1:]:
        header = re.match(r'\s*((?:ERROR|FAIL): .+)', block)
        if header:
            errors = re.findall(r'^[\w.]*(?:Error|Exception|Expired|Exit)\b.*', block, flags=re.M)
            failures.append([header[1][:300], *(line[:300] for line in errors[-1:])])
    lines = [line for failure in failures[:limit] for line in failure]
    if len(failures) > limit:
        lines.append(f'... and {len(failures) - limit} more')
    return lines + re.findall(r'^FAILED \(.+\)$', text, flags=re.M)[-1:]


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


def deploy_python(root):
    selection = root / 'launchers/receive-deploy-python'
    if not selection.is_file():
        raise RuntimeError('Configure the VPS Hermes dependency interpreter in launchers/receive-deploy-python.')
    python = Path(selection.read_text(encoding='utf-8').strip())
    if not python.is_absolute() or not python.is_file() or not os.access(python, os.X_OK):
        raise RuntimeError('The configured VPS Hermes dependency interpreter is unavailable.')
    return python


def check_deploy_python(root):
    try:
        subprocess.check_output([str(deploy_python(root)), '-I', '-c', 'import PIL, ruamel.yaml'],
                                stderr=subprocess.STDOUT, timeout=15)
    except subprocess.CalledProcessError as exc:
        raise RuntimeError('The configured interpreter lacks Hermes deployment test dependencies.') from exc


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
    python = deploy_python(root)
    env = git_environment(operator_home)
    with TemporaryDirectory(prefix='john-native-release-') as temporary:
        repo = Path(temporary) / 'repo'
        subprocess.run(['git', 'clone', '--depth=1', '--single-branch', '--branch', 'main',
                        REPOSITORY, str(repo)], check=True, env=env, timeout=90)
        head = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'],
                                       text=True, timeout=15).strip()
        if head != commit or main_commit(env) != commit:
            raise Superseded()
        subprocess.run([str(python), '-Es', str(repo / 'native/scripts/deploy_host.py'),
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
        raise Superseded()
    check_deploy_python(root)
    if operation == 'deploy':
        started = time.time()
        try:
            subprocess.run(['systemd-run', '--user', '--wait', '--collect',
                            '--property=RuntimeMaxSec=10min', sys.executable, '-I',
                            str(Path(__file__).resolve()), '--activate', commit], check=True)
        except subprocess.CalledProcessError as exc:
            if exc.returncode == SUPERSEDED_EXIT:
                raise Superseded() from exc
            for line in test_failures(root, commit, started):
                # The prefix keeps test output from being read as an Actions command.
                print('| ' + line, flush=True)
            raise
    active = active_commit(root)
    if operation == 'deploy' and active != commit:
        raise RuntimeError('Deployment returned without the requested healthy release.')
    print(json.dumps({'operation': operation, 'requested': commit, 'active': active, 'health': 'connected'}))


if __name__ == '__main__':
    try:
        run(sys.argv[1:], os.environ.get('SSH_ORIGINAL_COMMAND', ''), Path.home())
    except Superseded as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(SUPERSEDED_EXIT) from None
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from None
