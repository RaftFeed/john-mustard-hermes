"""Install and run a pre-push check from the active release in a disposable clone."""

import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

NATIVE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NATIVE / 'plugins'))
from john.frozen import is_frozen
from john.workflow_verify import REPOSITORY, run_checks


def git(work, *args):
    return subprocess.check_output(['git', '-C', str(work), *args], timeout=30).decode().rstrip('\n')


def install(work, python):
    if not (work / '.git').is_dir() or git(work, 'remote', 'get-url', 'origin') != REPOSITORY:
        raise RuntimeError('Expected a dedicated John clone.')
    baseline = work.parent / 'baseline.sha'
    if not baseline.exists():
        baseline.write_text(git(work, 'rev-parse', 'origin/main') + '\n')
    hooks = work / '.git/john-hooks'
    hooks.mkdir(exist_ok=True)
    hook = hooks / 'pre-push'
    # Resolve the installation link at execution time, including resumed jobs.
    cmd = shlex.join([str(python), '-I', str(python.parent / 'code/native/scripts/self_update_gate.py'), 'check'])
    temporary = hook.with_suffix('.new')
    temporary.write_text('#!/bin/sh\nexec ' + cmd + ' "$@"\n', newline='\n')
    temporary.chmod(0o700)
    temporary.replace(hook)
    git(work, 'config', '--local', 'core.hooksPath', str(hooks))


def check(work, root, url, updates):
    base = (work.parent / 'baseline.sha').read_text().strip()
    if url != REPOSITORY or len(updates) != 1 or not re.fullmatch('[0-9a-f]{40}', base):
        raise RuntimeError('Invalid self-update destination or baseline.')
    _, sha, ref, old = updates[0].split()
    if ref == 'refs/heads/main':
        if old != base:
            raise RuntimeError('Remote main changed. Reconcile and retest in a fresh clone.')
    elif not re.fullmatch(r'refs/heads/codex/[\w.-]+', ref):
        raise RuntimeError('Unexpected self-update ref.')
    if sha == base or sha != git(work, 'rev-parse', 'HEAD') or git(work, 'status', '--porcelain'):
        raise RuntimeError('Push requires a clean, changed HEAD.')
    git(work, 'merge-base', '--is-ancestor', base, sha)
    changes = git(work, 'diff', '--no-renames', '--name-status', '-z', base, sha).rstrip('\0').split('\0')
    if len(changes) % 2:
        raise RuntimeError('Empty or invalid change.')
    code = regression = False
    for status, path in zip(changes[::2], changes[1::2]):
        if is_frozen(path) or path.startswith(('.github/', 'native/scripts/', 'native/plugins/john/workflow',
                                               'native/plugins/john/frozen.', 'skills/john-self-update/')) or path == 'package.json':
            raise RuntimeError('Requires separate owner review: ' + path)
        if path.startswith(('native/tests/', 'tests/')):
            if status != 'A':
                raise RuntimeError('Keep existing tests intact: ' + path)
            regression |= bool(re.fullmatch(r'native/tests/test_[\w]+\.py|tests/[^/]+\.test\.js', path))
        elif path.endswith(('.py', '.js', '.mjs')):
            code = True
    if code and not regression:
        raise RuntimeError('Add a new regression test for this code change.')
    timeout = json.loads((NATIVE / 'model_tiers.json').read_text())['john.workflow']['test_timeout_seconds']
    for result in run_checks(work, root, timeout):
        if result['exit']:
            raise RuntimeError('Failed self-update test: ' + result['argv'][0])
    if sha != git(work, 'rev-parse', 'HEAD') or git(work, 'status', '--porcelain'):
        raise RuntimeError('Checkout changed during verification.')


if __name__ == '__main__':
    # INSTALL/releases/<sha>/native
    root = NATIVE.parents[2]
    if sys.argv[1] == 'install':
        install(Path(sys.argv[2]).resolve(), root / 'python')
    elif sys.argv[1] == 'check':
        check(Path.cwd(), root, sys.argv[3], sys.stdin.read().splitlines())
    else:
        raise SystemExit('Expected install or check')
