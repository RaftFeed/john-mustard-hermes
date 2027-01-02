"""Bounded independent verifier for this John repository, never worker done text."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time
import urllib.request

REPOSITORY = 'git@github.com:RaftFeed/john-mustard-hermes.git'


def _load_test_runtime():
    path = Path(__file__).resolve().parents[2] / 'scripts/test_runtime.py'
    spec = importlib.util.spec_from_file_location('john_test_runtime', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git_environment():
    """Use existing intended-repository identity, without reading/copying keys."""
    key_env = os.environ.get('JOHN_GITHUB_SSH_KEY', '').strip()
    key = Path(key_env).expanduser() if key_env else (Path.home() / '.ssh/john-native-github')
    if not key.is_file():
        raise RuntimeError('Provisioned John GitHub identity unavailable.')
    ssh_cmd = [
        'ssh', '-i', str(key), '-o', 'IdentitiesOnly=yes', '-o',
        'StrictHostKeyChecking=yes', '-o', 'BatchMode=yes',
    ]
    known_hosts_env = os.environ.get('JOHN_GITHUB_KNOWN_HOSTS', '').strip()
    known_hosts = (
        Path(known_hosts_env).expanduser()
        if known_hosts_env
        else (Path.home() / '.local/share/john-native/private/github_known_hosts')
    )
    if known_hosts.is_file():
        ssh_cmd.extend(['-o', 'UserKnownHostsFile=' + str(known_hosts)])
    return {**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GIT_SSH_COMMAND': shlex.join(ssh_cmd)}


def systemd_environment():
    """John's process carries the desktop D-Bus address, which has no systemd manager.

    Without it, systemd tools use $XDG_RUNTIME_DIR/bus.
    """
    return {key: value for key, value in os.environ.items() if key != 'DBUS_SESSION_BUS_ADDRESS'}


class NetworkTransient(RuntimeError):
    """A Git read failed with a transient SSH diagnostic. Callers decide if retry is safe."""


def transient_remote_error(stderr):
    # Only the SSH diagnostic from the fixed remote, never worker/test output.
    first = stderr.strip().partition('\n')[0].rstrip()
    return bool(re.fullmatch(
        r'ssh: (?:Could not resolve hostname github\.com: (?:Temporary failure in name resolution|Name or service not known)'
        r'|connect to host github\.com port 22: (?:Connection timed out|Network is unreachable|No route to host))',
        first, re.I))


def run(argv, *, cwd=None, env=None, timeout=30):
    result = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, timeout=timeout)
    if (result.returncode and argv[:2] == ['git', '-C'] and argv[3:5] == ['ls-remote', REPOSITORY]
            and transient_remote_error(result.stderr.decode(errors='replace'))):
        raise NetworkTransient()
    return {'argv': argv, 'exit': result.returncode,
            'output_sha256': hashlib.sha256(result.stdout + result.stderr).hexdigest()}, result.stdout.decode(errors='replace').strip()


def test_run(argv, *, env, timeout):
    result = subprocess.run(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    return {'exit': result.returncode, 'output_sha256': hashlib.sha256(result.stdout).hexdigest()}, \
        result.stdout.decode(errors='replace')


def git(work, *args):
    receipt, output = run(['git', '-C', str(work), *args], env=git_environment())
    if receipt['exit']:
        raise RuntimeError('Independent Git read failed; effects uncertain.')
    return output


def progress(events, *, now=None):
    """Observe actual structured step/tool events, not generated progress prose.

    Successful reads/tests count as activity; repeated identical tool inputs and
    outputs do not indefinitely refresh progress. Overall runtime still bounds
    a worker emitting novel-but-useless events.
    """
    seen, latest, session = set(), 0, None
    for line in events.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        event_type = event.get('type')
        part = event.get('part', {})
        state = part.get('state', {})
        if event.get('sessionID'):
            session = event['sessionID']
        elif event_type == 'thread.started' and event.get('thread_id'):
            session = event['thread_id']
        elif event.get('conversation_id'):
            session = event['conversation_id']
        if event_type == 'tool_use' and state.get('status') == 'completed':
            content = [part.get('tool'), state.get('input'), state.get('output')]
        elif event_type == 'item.completed' and isinstance(event.get('item'), dict):
            item = event['item']
            item_type = item.get('type')
            if item_type in {'command_execution', 'file_change', 'mcp_tool_call', 'web_search'}:
                content = [item_type, item.get('command'), item.get('changes'), item.get('status')]
            else:
                continue
        elif event_type in {'step_finish', 'turn.completed'}:
            # Count first completed step only. Repeated empty reasoning turns
            # must not defeat watchdog; useful tool observations count above.
            content = ['first-completed-step']
        else:
            continue
        fingerprint = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
        stamp = event.get('timestamp', 0) / 1000
        if fingerprint not in seen:
            seen.add(fingerprint)
            latest = max(latest, stamp)
    return {'event_progress_at': latest, 'session_id': session, 'unique_observations': len(seen)}


def verify(work, home, settings, *, tests=True, events=None, not_before=None, rejected=False):
    """Read real Git state and run gates. Missing proof never becomes success."""
    work, home = Path(work), Path(home)
    if git(work, 'remote', 'get-url', 'origin') != REPOSITORY:
        raise RuntimeError('Unexpected verification repository.')
    sha = git(work, 'rev-parse', 'HEAD')
    base = (work.parent / 'baseline.sha').read_text().strip()
    not_before = max(not_before or 0, (work.parent / 'baseline.sha').stat().st_mtime)
    if not re.fullmatch('[a-f0-9]{40}', base):
        raise RuntimeError('Verified baseline missing.')
    git(work, 'merge-base', '--is-ancestor', base, sha)
    remote = git(work, 'ls-remote', REPOSITORY, 'refs/heads/main').split()
    if len(remote) != 2 or not re.fullmatch('[a-f0-9]{40}', remote[0]):
        raise RuntimeError('Cannot verify remote main.')
    dirty = bool(git(work, 'status', '--porcelain'))
    changed = git(work, 'diff', '--name-only', '--no-renames', '-z', base, sha).rstrip('\0').split('\0')
    changed = [name for name in changed if name]
    modified = git(work, 'diff', '--diff-filter=M', '--name-only', '--no-renames', '-z', base, sha).rstrip('\0').split('\0')
    from .workflow_scope import is_test_path
    modified_tests = [name for name in modified if name and is_test_path(name)]
    from .frozen import is_frozen
    frozen_changed = [name for name in changed if is_frozen(name)]
    if frozen_changed and not rejected:
        raise RuntimeError('Frozen file changed; self-update scope violated: ' +
                           ', '.join(frozen_changed))
    receipt = {'stage': 'independent_verification', 'local_sha': sha, 'remote_main_sha': remote[0],
               'baseline_sha': base, 'has_change': bool(changed) and sha != base,
               'dirty': dirty, 'tests': [], 'uncertain_effects': False, 'worker_stopped': True,
               'acceptance_verified': False, 'verified_at': time.time(),
               'modified_tests': modified_tests}
    # Only repository-local repairs with no committed external publication are
    # eligible for automatic alternate-model continuation. Read exact remote
    # branch too; a failed push response must never trigger blind replay.
    branch = git(work, 'branch', '--show-current')
    if branch != 'main' and not re.fullmatch(r'codex/t_[a-f0-9]+', branch):
        receipt['uncertain_effects'] = True
    remote_branch = [] if branch == 'main' else git(work, 'ls-remote', REPOSITORY, 'refs/heads/' + branch).split()
    receipt['remote_branch_sha'] = remote_branch[0] if remote_branch else None
    receipt['safe_local_retry'] = (not dirty and sha == base and remote[0] == base and not remote_branch and
                                   not receipt['uncertain_effects'])
    # Git-local continuation is not proof that a worker made no external
    # mutation. Only allow automatic retry when its observed completed tools
    # belong to the read-only analysis set. Any shell/write attempt is uncertain
    # until separately reconciled; completed commits can still auto-complete
    # through full verifier gates below.
    read_only = {'read', 'glob', 'grep', 'webfetch', 'websearch'}
    safe_tools = events is not None
    if events is not None:
        for line in events.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                safe_tools = False
                continue
            if (not isinstance(event, dict) or (event.get('type') == 'tool_use' and
                    (not isinstance(event.get('part'), dict) or event['part'].get('tool') not in read_only))):
                safe_tools = False
    receipt['safe_local_retry'] = receipt['safe_local_retry'] and safe_tools
    if rejected:
        # Inspect only. Never execute a rejected checkout or attest it for publication.
        clean = not git(work, 'status', '--porcelain') and git(work, 'rev-parse', 'HEAD') == sha
        receipt['uncertain_effects'] |= (not safe_tools or not events.strip()
                                         or remote != [base, 'refs/heads/main'] or bool(remote_branch))
        receipt.pop('modified_tests')
        receipt.update(candidate_verified=False, frozen=bool(frozen_changed),
                       safe_local_retry=bool(clean and not dirty and branch == 'main' and not frozen_changed
                                             and receipt['has_change'] and not receipt['uncertain_effects']
                                             and (work / '.git/john-hooks').is_dir()))
        return receipt
    if tests:
        root = home.parents[2] if home.name == 'owner' else home.parent
        receipt['tests'] = run_checks(work, root, settings['test_timeout_seconds'])
    # Tests may write tracked files; re-read, and never attest stale HEAD.
    clean = not git(work, 'status', '--porcelain') and git(work, 'rev-parse', 'HEAD') == sha
    # Gates can take minutes. A pre-test remote read is not current authority.
    passed = tests and len(receipt['tests']) == 2 and all(item['exit'] == 0 for item in receipt['tests'])
    try:
        final_remote = git(work, 'ls-remote', REPOSITORY, 'refs/heads/main').split()
    except NetworkTransient:
        if not passed or not clean or dirty or receipt['uncertain_effects']:
            raise RuntimeError('Verification failed before remote check.') from None
        raise
    if len(final_remote) != 2 or not re.fullmatch('[a-f0-9]{40}', final_remote[0]):
        raise RuntimeError('Cannot verify final remote main.')
    receipt['remote_main_sha'] = final_remote[0]
    if (branch == 'main' and not dirty and clean
            and remote[0] == base == final_remote[0]
            and not remote_branch and not receipt['uncertain_effects']
            and (work / '.git/john-hooks').is_dir() and not passed):
        receipt['safe_local_retry'] = True
    receipt['files'] = changed
    receipt['candidate_verified'] = bool(
        branch == 'main' and not dirty and clean and changed and passed and sha != base
        and remote[0] == base == final_remote[0] and not receipt['uncertain_effects'])
    runtime_change = any(name.startswith(('native/', 'dashboard/', 'skills/')) for name in changed)
    deployed = not runtime_change
    if runtime_change and final_remote[0] == sha:
        deployed = release_healthy(home, sha, not_before)
        receipt['deploy_verified'] = deployed
    receipt['acceptance_verified'] = bool(clean and changed and passed and final_remote[0] == sha and deployed)
    receipt['verification'] = 'independent subprocess exit status, Git SHA and official deployment ledger/health'
    if not clean:
        receipt['blocker'] = 'uncommitted_changes'
    elif not passed:
        receipt['blocker'] = 'verification_tests_failed'
    elif receipt['candidate_verified']:
        receipt['stage'] = 'review'
    elif final_remote[0] != sha:
        receipt['blocker'] = 'main_not_pushed'
    elif not deployed:
        receipt['blocker'] = 'official_deploy_not_verified'
    elif not changed:
        receipt['blocker'] = 'no_verified_change'
    return receipt


def release_healthy(home, sha, not_before=0):
    root = home.parents[2] if home.name == 'owner' else home.parent
    try:
        ledger = json.loads((root / 'active-release.json').read_text())
        healthy_ledger = json.loads((root / 'last-healthy-release.json').read_text())
        active, _ = run(['systemctl', '--user', 'is-active', '--quiet', 'john-native'], env=systemd_environment())
        with urllib.request.urlopen('http://127.0.0.1:3010/health', timeout=3) as response:
            health = json.load(response)
        return (ledger.get('sha') == sha == healthy_ledger.get('sha') and
                    ledger == healthy_ledger and
                    isinstance(ledger.get('time'), (int, float)) and
                    int(not_before) <= ledger['time'] <= time.time() and
                    (root / 'code').resolve() == root / 'releases' / sha and active['exit'] == 0 and
                    health.get('status') == 'connected' and
                    health.get('session') == str(root / 'home/platforms/whatsapp/session'))
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return False


def run_checks(work, root, timeout):
    if (work / '.git/john-hooks').exists() or (root / 'launchers/receive-deploy-python').exists():
        path = Path(__file__).resolve().parents[2] / 'scripts/workflow_sandbox.py'
        spec = importlib.util.spec_from_file_location('john_sandbox', path)
        sandbox = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sandbox)
        return sandbox.checks(work, root, timeout, _load_test_runtime(), test_run)
    # Standalone legacy operator fixtures without an installed release.

    test_python = root / 'private/tasks/workflow-test-env/bin/python'
    if not test_python.is_file():
        raise RuntimeError('Persistent John test environment unavailable.')
    runtime = _load_test_runtime()
    with tempfile.TemporaryDirectory(prefix='john-verify-tests-') as home:
        env = runtime.test_environment(home, root / 'hermes-source')
        env['PATH'] = os.pathsep.join([str(root / 'bin'), str(test_python.parent), env['PATH']])
        npm, _ = run([str(root / 'bin/npm'), 'test'], cwd=work, env=env, timeout=timeout)
        cmd = [str(root / 'python'), *runtime.test_command(root / 'hermes-source')[1:]]
        native, _ = run(cmd, cwd=work, env=env, timeout=timeout)
    return [npm, native]
