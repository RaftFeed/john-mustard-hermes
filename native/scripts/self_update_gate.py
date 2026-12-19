"""Install and run a pre-push check from the active release in a disposable clone."""

import json
import os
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


def validate(work):
    base = (work.parent / 'baseline.sha').read_text().strip()
    if (not re.fullmatch('[0-9a-f]{40}', base) or git(work, 'remote', 'get-url', 'origin') != REPOSITORY
            or git(work, 'branch', '--show-current') != 'main'):
        raise RuntimeError('Invalid self-update repository or baseline.')
    sha = git(work, 'rev-parse', 'HEAD')
    if sha == base or git(work, 'status', '--porcelain'):
        raise RuntimeError('Push requires a clean, changed HEAD.')
    git(work, 'merge-base', '--is-ancestor', base, sha)
    changes = git(work, 'diff', '--no-renames', '--name-status', '-z', base, sha).rstrip('\0').split('\0')
    if len(changes) % 2 or len(changes) > 80:
        raise RuntimeError('Empty or invalid change.')
    code = regression = False
    for status, path in zip(changes[::2], changes[1::2]):
        if (status not in {'A', 'M'} or is_frozen(path) or
                not re.fullmatch(r'(?:native/plugins/john/[a-z][a-z0-9_]*\.py|native/tests/test_\w+\.py|'
                                 r'tests/[\w.-]+\.test\.js|dashboard/[\w.-]+\.(?:js|css|html)|'
                                 r'docs/[\w/-]+\.md|PROJECT_CONTEXT\.md|FEATURES\.md)', path)
                or path.startswith(('native/plugins/john/workflow', 'native/plugins/john/frozen.',
                                    'native/plugins/john/identity.', 'native/plugins/john/wa_hooks.',
                                    'native/plugins/john/local_machine.', 'native/plugins/john/store.',
                                    'native/plugins/john/inbound.', 'native/plugins/john/tools.',
                                    'native/plugins/john/schemas.', 'native/plugins/john/pending_action.',
                                    'native/plugins/john/locks.', 'docs/AI_RULES.'))
                or not git(work, 'ls-tree', sha, '--', path).startswith('100644 blob ')):
            raise RuntimeError('Requires separate owner review: ' + path)
        if path.startswith(('native/tests/', 'tests/')):
            if status != 'A':
                raise RuntimeError('Keep existing tests intact: ' + path)
            regression |= bool(re.fullmatch(r'native/tests/test_[\w]+\.py|tests/[^/]+\.test\.js', path))
        elif path.endswith(('.py', '.js', '.mjs', '.html')):
            code = True
    if code and not regression:
        raise RuntimeError('Add a new regression test for this code change.')
    return base, sha


def check(work, root, url, updates):
    if url != REPOSITORY or len(updates) != 1:
        raise RuntimeError('Invalid self-update destination.')
    _, sha, ref, old = updates[0].split()
    if (ref != 'refs/heads/main' or sha != os.environ.get('JOHN_APPROVED_SHA')
            or (old, sha) != validate(work)):
        raise RuntimeError('Missing approval, stale main or unexpected candidate.')
    timeout = json.loads((NATIVE / 'model_tiers.json').read_text())['john.workflow']['test_timeout_seconds']
    results = run_checks(work, root, timeout)
    if len(results) != 2 or any(result['exit'] for result in results):
        raise RuntimeError('Failed self-update tests.')
    if (old, sha) != validate(work):
        raise RuntimeError('Checkout changed during verification.')


if __name__ == '__main__':
    # INSTALL/releases/<sha>/native
    root = NATIVE.parents[2]
    if sys.argv[1] == 'install':
        install(Path(sys.argv[2]).resolve(), root / 'python')
    elif sys.argv[1] == 'validate':
        print(' '.join(validate(Path(sys.argv[2]).resolve())))
    elif sys.argv[1] == 'check':
        check(Path.cwd(), root, sys.argv[3], sys.stdin.read().splitlines())
    else:
        raise SystemExit('Expected install or check')
