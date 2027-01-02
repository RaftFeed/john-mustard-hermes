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
from john.workflow_scope import ALLOWED, BLOCKED_PREFIXES, autonomous_reason, is_test_path, review_reason
from john.workflow_verify import REPOSITORY, run_checks
import importlib.util

_SECRET_GUARD_SPEC = importlib.util.spec_from_file_location('john_secret_guard', Path(__file__).with_name('secret_guard.py'))
_SECRET_GUARD = importlib.util.module_from_spec(_SECRET_GUARD_SPEC)
_SECRET_GUARD_SPEC.loader.exec_module(_SECRET_GUARD)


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


def _planned_scope(work):
    path = Path(work).parent / 'planned-scope.json'
    if not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return set()
    return {item for item in data if isinstance(item, str)} if isinstance(data, list) else set()


def check_host_policy(work):
    if Path('/etc/john-native').exists() or Path('/usr/local/bin/john-admin').exists():
        subprocess.run(['/usr/bin/python3', '-I', '/usr/local/bin/john-admin', 'check', str(work)],
                       check=True, timeout=20, stdout=subprocess.DEVNULL)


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
    autonomous = (work.parent / 'autonomous').is_file()
    if autonomous:
        check_host_policy(work)
    if len(changes) % 2 or (not autonomous and len(changes) > 80):
        raise RuntimeError('Empty or invalid change.')
    planned = _planned_scope(work)
    code = regression = False
    for status, path in zip(changes[::2], changes[1::2]):
        if autonomous:
            if (status not in {'A', 'M', 'D'} or autonomous_reason(path)
                    or (status != 'D' and not git(work, '--literal-pathspecs', 'ls-tree', sha, '--', path)
                        .startswith(('100644 blob ', '100755 blob ')))):
                raise RuntimeError('Invalid or frozen repository entry: ' + path)
            continue
        if (status not in {'A', 'M'} or is_frozen(path) or review_reason(path) is not None
                or not git(work, 'ls-tree', sha, '--', path).startswith('100644 blob ')):
            raise RuntimeError('Requires separate owner review: ' + path)
        if path.startswith(('native/tests/', 'tests/')):
            if status == 'A':
                regression |= is_test_path(path)
            elif status == 'M' and is_test_path(path) and path in planned:
                regression = True
            else:
                raise RuntimeError('Keep existing tests intact: ' + path)
        elif path.endswith(('.py', '.js', '.mjs', '.html')):
            code = True
    if code and not regression:
        raise RuntimeError('Add a new regression test for this code change.')
    leaks = _SECRET_GUARD.blocking_findings(_SECRET_GUARD.scan_git_range(work, base, sha))
    if leaks:
        summary = ', '.join(sorted({f"{item['kind']}:{item['file']}:{item['line']}" for item in leaks[:5]}))
        raise RuntimeError('Secret or risky file detected in self-update diff: ' + summary)
    # A later deletion cannot sanitize a commit that will also be pushed.
    for revision in git(work, 'rev-list', base + '..' + sha).splitlines():
        if revision != sha and _SECRET_GUARD.blocking_findings(_SECRET_GUARD.scan_git_range(work, base, revision)):
            raise RuntimeError('Secret detected in intermediate candidate history.')
    return base, sha


def check(work, root, url, updates):
    if url != REPOSITORY or len(updates) != 1:
        raise RuntimeError('Invalid self-update destination.')
    _, sha, ref, old = updates[0].split()
    if sha != os.environ.get('JOHN_APPROVED_SHA'):
        raise RuntimeError('Missing approval, stale main or unexpected candidate.')
    base, valid_sha = validate(work)
    if valid_sha != sha:
        raise RuntimeError('Unexpected candidate SHA.')
    if ref != 'refs/heads/main' or old != base:
        raise RuntimeError('Missing approval, stale main or unexpected candidate.')
    timeout = json.loads((NATIVE / 'model_tiers.json').read_text())['john.workflow']['test_timeout_seconds']
    results = run_checks(work, root, timeout)
    if len(results) != 2 or any(result['exit'] for result in results):
        raise RuntimeError('Failed self-update tests.')
    if (base, sha) != validate(work):
        raise RuntimeError('Checkout changed during verification.')


if __name__ == '__main__':
    # INSTALL/releases/<sha>/native
    root = NATIVE.parents[2]
    if sys.argv[1] == 'install':
        install(Path(sys.argv[2]).resolve(), root / 'python')
    elif sys.argv[1] == 'validate':
        try:
            print(' '.join(validate(Path(sys.argv[2]).resolve())))
        except RuntimeError as exc:
            # Keep untrusted filenames on one line. Never emit a traceback.
            raise SystemExit(str(exc).replace('\n', '?').replace('\r', '?')) from None
        except (OSError, subprocess.TimeoutExpired):
            raise SystemExit('Validation temporarily unavailable.') from None
    elif sys.argv[1] == 'check':
        check(Path.cwd(), root, sys.argv[3], sys.stdin.read().splitlines())
    else:
        raise SystemExit('Expected install or check')
