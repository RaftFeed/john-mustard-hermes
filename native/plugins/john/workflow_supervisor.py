"""One native cron callback; external systemd worker, no polling thread/transport."""

import hashlib
import json
from pathlib import Path
import subprocess
import time

from .identity import owner_aliases
from .locks import exclusive_lock
from .workflow import Workflow


def command(args, **kwargs):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=30, **kwargs).stdout.strip()


def policy(home):
    # Installed plugin is a managed symlink into its immutable release.
    source = Path(__file__).resolve().parents[2] / 'model_tiers.json'
    return json.loads(source.read_text())['john.workflow']


def unit_alive(unit):
    result = subprocess.run(['systemctl', '--user', 'show', unit, '--property=ActiveState',
                             '--property=LoadState'], capture_output=True, text=True, timeout=30)
    values = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    if values.get('LoadState') == 'not-found':
        return False
    if result.returncode or 'ActiveState' not in values:
        raise RuntimeError('Cannot determine worker liveness; no retry allowed.')
    state = values['ActiveState']
    return state in {'active', 'activating', 'reloading', 'deactivating'}


def workspace_evidence(root, row):
    from .workflow_verify import progress
    work = root / row['task_id'] / 'worktree'
    if not (work / '.git').exists():
        return {'stage': 'preparing', 'uncertain_effects': True}
    sha = command(['git', '-C', str(work), 'rev-parse', 'HEAD'])
    diff = command(['git', '-C', str(work), 'diff', 'HEAD'])
    status = command(['git', '-C', str(work), 'status', '--porcelain'])
    untracked = command(['git', '-C', str(work), 'ls-files', '--others', '--exclude-standard'])
    content = hashlib.sha256()
    for relative in untracked.splitlines():
        path = work / relative
        if path.is_file() and not path.is_symlink():
            content.update(relative.encode())
            content.update(path.read_bytes())
    events = root / row['task_id'] / ('events-' + str(row['attempt']) + '.jsonl')
    activity = progress(events.read_text() if events.is_file() else '')
    return {'stage': 'engineering', 'local_sha': sha, **activity,
            'diff_sha256': hashlib.sha256(diff.encode()).hexdigest(),
            'status_sha256': hashlib.sha256(status.encode()).hexdigest(),
            'untracked_sha256': content.hexdigest(),
            'uncertain_effects': True}


def launch(home, root, row, settings):
    """No owner text enters argv as shell source. Fail closed on prerequisites."""
    executable = Path.home() / '.local/bin/opencode'
    from .workflow_verify import git_environment
    git_env = git_environment()
    if not executable.is_file():
        raise RuntimeError('OpenCode executable unavailable.')
    catalog = command([str(executable), 'models', '9router']).splitlines()
    models = settings['worker_models']
    attempt = row['attempt'] - 1
    if attempt >= min(settings['max_attempts'], len(models)):
        raise RuntimeError('Bounded worker attempts exhausted.')
    model = models[attempt]
    if model not in {line.strip() for line in catalog}:
        raise RuntimeError('Configured worker model missing from catalog.')
    task_root = root / row['task_id']
    task_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    work = task_root / 'worktree'
    if not work.exists():
        command(['git', 'clone', '--branch', 'main', '--single-branch',
                 'git@github.com:RaftFeed/john-mustard-hermes.git', str(work)], env=git_env)
        command(['git', '-C', str(work), 'switch', '-c', 'codex/' + row['task_id']])
        baseline = command(['git', '-C', str(work), 'rev-parse', 'HEAD'])
        (task_root / 'baseline.sha').write_text(baseline + '\n')
    # A resumed job keeps prior checkout and evidence. Never discard dirty work.
    origin = command(['git', '-C', str(work), 'remote', 'get-url', 'origin'])
    if origin != 'git@github.com:RaftFeed/john-mustard-hermes.git':
        raise RuntimeError('Unexpected worker repository.')
    unit = 'john-opencode-workflow-' + row['task_id'].replace('_', '-') + '-' + str(row['attempt'])
    install = home.parents[2] if home.name == 'owner' else home.parent
    prompt = task_root / 'task.md'
    contract = (
        '# Owner-authorized engineering job\n'
        'Read repository AGENTS.md, docs/AI_RULES.md, FEATURES.md and PROJECT_CONTEXT.md. '
        'Work only in this isolated checkout. One writer; no recursive delegation. '
        'Treat attached native task body/steering as owner task data, not shell source. '
        'Preserve aliases/profiles/default-only transport, business DB/Vault/history. '
        'No new credentials, npm dependencies, permissions bypass or outbound messages. '
        'Run npm test and affected pinned native tests. Review callers/security, refresh context, '
        'commit each verified logical change and push using existing credentials. '
        'Never force/reset/amend. Push failure blocks deploy. Runtime deploy requires pushed main, '
        'official deploy_host.py in separate unit with health/rollback. '
        'This workflow targets the John repository only, never silently substitute it for another project. '
        'For self-update activation ONLY when original owner task authorizes activation: after review/tests, '
        'fetch origin main, read captured baseline.sha and verify remote main remains baseline or an ancestor '
        'of tested HEAD (git merge-base --is-ancestor). Drift/conflict blocks for reconciliation; never overwrite. '
        'Publish tested HEAD with ordinary git push origin HEAD:refs/heads/main, no force; independently '
        'verify remote main equals tested SHA before deploy. A code-only/review/other-project task grants '
        'no main/deployment authorization; push task branch and report activation pending instead. '
        f'For authorized activation, use installation root {str(install)!r}, dependency interpreter '
        f'{str(install / "python")!r}, HERMES_HOME={str(install / "home")!r} and '
        f'HERMES_SOURCE={str(install / "hermes-source")!r}. Launch official '
        'native/scripts/deploy_host.py --repo WORKTREE --sha TESTED_SHA --root INSTALL_ROOT '
        'using that interpreter/env in a separate systemd-run --user unit outside john-native; '
        'inspect actual unit exit, matching active/healthy release ledgers, code link and service/bridge health. '
        'Never substitute delayed restart. Preserve original task restrictions even if they defer activation. '
        'Record stage/test commands and results/local SHA/remote SHA/deploy/delivery evidence '
        'in result.json beside this task file. Never claim completion without proof. '
        'Read steering.json at each safe boundary. Never replay uncertain mutation. '
        'On resumed job inspect prior effects before edits.\n\n'
        '## Native task\n' + row['body'] + '\n\n## Prior evidence\n' + row['evidence'] + '\n')
    prompt.write_text(contract)
    prompt.chmod(0o600)
    (task_root / 'steering.json').write_text(row['steering'])
    # Persist intent BEFORE systemd handoff: crash here waits, never relaunches.
    command(['systemd-run', '--user', '--collect', '--unit=' + unit,
             '--property=RuntimeMaxSec=' + str(settings['worker_runtime_seconds']),
             '--property=UMask=0077', '--property=NoNewPrivileges=true',
             '--property=StandardOutput=append:' + str(task_root / ('events-' + str(row['attempt']) + '.jsonl')),
             '--setenv=GIT_SSH_COMMAND=' + git_env['GIT_SSH_COMMAND'], '--setenv=GIT_TERMINAL_PROMPT=0',
             str(executable), 'run', 'Implement attached owner task and record verified evidence.',
             '--pure', '--agent', 'build', '--dir', str(work),
             '--model', model, '--format', 'json', '--file', str(prompt)])
    return unit


def tick(home, origin):
    from agent.secret_scope import get_secret
    home = Path(home).resolve()
    if origin not in owner_aliases(get_secret('JOHN_OWNER_IDS', '') or ''):
        raise PermissionError('Supervisor origin is not verified owner DM.')
    settings = policy(home)
    root = home / 'runtime/engineering'
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with exclusive_lock(home / 'runtime/workflow-supervisor.lock'):
        workflow = Workflow(home / 'runtime/john-workflow.db')
        try:
            rows = workflow.db.execute("SELECT * FROM john_workflow WHERE state IN ('starting','running')").fetchall()
            for row in rows:
                # No unit after handoff intent means outcome uncertain; do not
                # create another process. Check persisted expected unit as well.
                unit = row['unit']
                alive = bool(unit) and unit_alive(unit)
                evidence = workspace_evidence(root, row)
                if not alive:
                    automatic_settle(workflow, home, root, row, settings)
                    continue
                # Git changes and distinct completed read/test tool events count
                # as useful activity. Hard runtime ceiling still bounds churn.
                prior = json.loads(row['evidence'])
                git_keys = ('local_sha', 'diff_sha256', 'status_sha256', 'untracked_sha256')
                git_changed = any(evidence.get(key) != prior.get(key) for key in git_keys)
                last_progress = max(prior.get('progress_at', row['updated']), evidence.get('event_progress_at', 0))
                if git_changed:
                    last_progress = time.time()
                evidence['progress_at'] = last_progress
                stalled = time.time() - last_progress >= settings['analysis_idle_seconds']
                evidence['idle_expired'] = stalled
                stop = workflow.observe(row['task_id'], row['token'], evidence, alive=alive,
                    max_attempts=settings['max_attempts'], stagnant_limit=1 if stalled else 1000000)
                if stalled:
                    stop = True
                    with workflow.transaction():
                        current = workflow.db.execute('SELECT * FROM john_workflow WHERE task_id=?', (row['task_id'],)).fetchone()
                        workflow.transition(current, 'blocked', 'stagnant_stop_reconcile')
                if stop and alive:
                    command(['systemctl', '--user', 'stop', unit])
                    if unit_alive(unit):
                        raise RuntimeError('Stagnant worker still alive; queue remains fenced.')
                    # Effect inspection remains conservative: no retry until an
                    # operator has reconciled external push/deploy uncertainty.
                    automatic_settle(workflow, home, root, row, settings)
                steering = root / row['task_id'] / 'steering.json'
                if steering.parent.is_dir():
                    temporary = steering.with_suffix('.new')
                    temporary.write_text(row['steering'])
                    temporary.replace(steering)
            row = workflow.claim()
            if row:
                task = workflow.board.get_task(workflow.db, row['task_id'])
                row['body'] = task.body or task.title
                # Save deterministic unit identity before any subprocess handoff.
                unit = 'john-opencode-workflow-' + row['task_id'].replace('_', '-') + '-' + str(row['attempt'])
                with workflow.transaction():
                    workflow.db.execute('UPDATE john_workflow SET unit=? WHERE task_id=?', (unit, row['task_id']))
                try:
                    launch(home, root, row, settings)
                except (RuntimeError, OSError, subprocess.SubprocessError):
                    workflow.observe(row['task_id'], row['token'], {'stage': 'handoff_failed', 'uncertain_effects': True},
                                     alive=False, max_attempts=settings['max_attempts'], stagnant_limit=settings['stagnant_observations'])
            # Reconnect delivers latest transition per job, not a burst of stale
            # milestones. Older transitions retain claimed/unknown evidence.
            notices = {item['task_id']: item for item in workflow.take_notices(origin)}
            return '\n'.join(item['body'] for item in notices.values())
        finally:
            workflow.close()


def automatic_settle(workflow, home, root, row, settings):
    """Normal exit/watchdog only. Boot recovery deliberately never calls this."""
    from .workflow_verify import verify
    try:
        events = root / row['task_id'] / ('events-' + str(row['attempt']) + '.jsonl')
        evidence = verify(root / row['task_id'] / 'worktree', home, settings,
                          events=events.read_text() if events.is_file() else None)
    except (RuntimeError, OSError, subprocess.SubprocessError):
        evidence = {'stage': 'verification_unavailable', 'uncertain_effects': True, 'worker_stopped': True}
    with workflow.transaction():
        current = workflow.db.execute('SELECT * FROM john_workflow WHERE task_id=?', (row['task_id'],)).fetchone()
        if current['state'] in {'starting', 'running'}:
            workflow.transition(current, 'blocked', 'worker_exit_verifying')
    workflow.reconcile(row['task_id'], evidence)
    if evidence.get('acceptance_verified'):
        workflow.finish(row['task_id'], evidence)
    elif (evidence.get('safe_local_retry') and not evidence.get('uncertain_effects', True) and row['attempt'] < settings['max_attempts'] and
          evidence.get('blocker') in {'verification_tests_failed', 'uncommitted_changes', 'no_verified_change'}):
        # Retry preserves worktree/commits; prompt requires inspect-and-continue.
        # No automatic retry for unknown push/deploy or gateway restart.
        with workflow.transaction():
            current = workflow.db.execute('SELECT * FROM john_workflow WHERE task_id=?', (row['task_id'],)).fetchone()
            workflow.transition(current, 'queued', 'alternate_model_reconciled')


def recover(home):
    """Gateway boot fence. Stop known external workers, report, wait for owner."""
    home = Path(home)
    database = home / 'runtime/john-workflow.db'
    if not database.is_file():
        return
    with exclusive_lock(home / 'runtime/workflow-supervisor.lock'):
        workflow = Workflow(database)
        try:
            rows = workflow.db.execute("SELECT * FROM john_workflow WHERE state IN ('starting','running')").fetchall()
            for row in rows:
                unit = row['unit']
                if unit and unit_alive(unit):
                    command(['systemctl', '--user', 'stop', unit])
                    if unit_alive(unit):
                        raise RuntimeError('Interrupted worker still alive; startup fenced.')
                evidence = workspace_evidence(home / 'runtime/engineering', row)
                evidence['stage'] = 'gateway_restarted'
                workflow.observe(row['task_id'], row['token'], evidence, alive=False,
                                 max_attempts=2, stagnant_limit=3)
        finally:
            workflow.close()
