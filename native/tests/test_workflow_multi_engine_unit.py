"""Multi-engine supervisor unit tracking and hardened bwrap sandbox configuration."""

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from john.identity import Caller
from john.workflow import Workflow
from john import workflow_supervisor as supervisor
import workflow_sandbox as sandbox


def _connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, title TEXT, body TEXT)')
    return db


def _create_task(db, *, title, body, **kwargs):
    ident = 't_' + str(1 + db.execute('SELECT count(*) FROM tasks').fetchone()[0])
    db.execute('INSERT INTO tasks VALUES (?, ?, ?)', (ident, title, body))
    return ident


def _get_task(db, ident):
    return SimpleNamespace(**db.execute('SELECT * FROM tasks WHERE id=?', (ident,)).fetchone())


BOARD = {
    'hermes_cli': SimpleNamespace(kanban_db=SimpleNamespace(create_task=_create_task, get_task=_get_task)),
    'hermes_cli.kanban_db_connect': SimpleNamespace(connect=_connect),
}


class MultiEngineUnitTests(unittest.TestCase):
    def test_worker_unit_matches_engine_and_rejects_unknown(self):
        self.assertEqual(supervisor.worker_unit('codex', 't_abc_1', 1), 'john-codex-workflow-t-abc-1-1')
        self.assertEqual(supervisor.worker_unit('agy', 't_abc_1', 2), 'john-agy-workflow-t-abc-1-2')
        self.assertEqual(supervisor.worker_unit('opencode', 't_abc_1', 1), 'john-opencode-workflow-t-abc-1-1')
        with self.assertRaises(RuntimeError):
            supervisor.worker_unit('unknown', 't_abc', 1)

    def test_tick_persists_engine_matched_unit_and_checks_same_unit_on_next_tick(self):
        for engine, expected_prefix in [('codex', 'john-codex-workflow-'),
                                        ('agy', 'john-agy-workflow-'),
                                        ('opencode', 'john-opencode-workflow-')]:
            with self.subTest(engine=engine), tempfile.TemporaryDirectory() as tmp:
                home = Path(tmp) / 'owner'
                home.mkdir()
                owner = Caller('12345', ('12345',), True)
                with patch.dict(sys.modules, {
                    **BOARD,
                    'agent': SimpleNamespace(secret_scope=SimpleNamespace(get_secret=lambda k, d='': '12345')),
                    'agent.secret_scope': SimpleNamespace(get_secret=lambda k, d='': '12345'),
                }):
                    w = Workflow(home / 'runtime/john-workflow.db')
                    try:
                        job = w.enqueue(owner, 'req-1', 'Fix bug', 'Details')
                    finally:
                        w.close()
                    settings = {**supervisor.policy(home), 'worker_engine': engine}
                    checked_units = []
                    launched_units = []

                    def fake_launch(h, r, row, st):
                        unit = supervisor.worker_unit(st['worker_engine'], row['task_id'], row['attempt'])
                        launched_units.append(unit)
                        return unit

                    def fake_alive(unit):
                        checked_units.append(unit)
                        return True

                    with patch.object(supervisor, 'policy', return_value=settings), \
                            patch.object(supervisor, 'launch', side_effect=fake_launch), \
                            patch.object(supervisor, 'unit_alive', side_effect=fake_alive), \
                            patch.object(supervisor, 'workspace_evidence',
                                         return_value={'stage': 'engineering', 'uncertain_effects': True}):
                        self.assertEqual(supervisor.tick(home, '12345'), '')
                        # Second tick must poll the exact engine-specific unit persisted on tick 1.
                        self.assertEqual(supervisor.tick(home, '12345'), '')

                    expected_unit = expected_prefix + job['task_id'].replace('_', '-') + '-1'
                    self.assertEqual(launched_units, [expected_unit])
                    self.assertEqual(checked_units, [expected_unit])
                    w = Workflow(home / 'runtime/john-workflow.db')
                    try:
                        row = w.db.execute('SELECT unit, state FROM john_workflow WHERE task_id=?',
                                           (job['task_id'],)).fetchone()
                        self.assertEqual(row['unit'], expected_unit)
                        self.assertEqual(row['state'], 'running')
                    finally:
                        w.close()

    def test_recover_stops_persisted_codex_and_agy_units(self):
        for unit in ('john-codex-workflow-t-1-1', 'john-agy-workflow-t-1-1'):
            with self.subTest(unit=unit), tempfile.TemporaryDirectory() as tmp:
                home = Path(tmp) / 'owner'
                owner = Caller('12345', ('12345',), True)
                with patch.dict(sys.modules, BOARD):
                    w = Workflow(home / 'runtime/john-workflow.db')
                    try:
                        job = w.enqueue(owner, 'req', 'Fix', 'Body')
                        w.claim()
                        w.db.execute('UPDATE john_workflow SET unit=? WHERE task_id=?', (unit, job['task_id']))
                        w.db.commit()
                    finally:
                        w.close()
                    with patch.object(supervisor, 'unit_alive', side_effect=[True, False]), \
                            patch.object(supervisor, 'command') as stop_cmd:
                        supervisor.recover(home)
                    stop_cmd.assert_called_once_with(['systemctl', '--user', 'stop', unit])

    def test_launch_contract_references_worker_skills_git_log_and_tier2_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'home/profiles/owner'
            home.mkdir(parents=True)
            task = root / 't_skill1'
            (task / 'worktree').mkdir(parents=True)
            settings = {**supervisor.policy(root), 'worker_engine': 'codex'}
            row = {'task_id': 't_skill1', 'attempt': 1, 'body': 'Fix parser',
                   'evidence': '{}', 'steering': '[]'}
            calls = []

            def fake_cmd(argv, **kwargs):
                calls.append(argv)
                if 'get-url' in argv:
                    return 'git@github.com:RaftFeed/john-mustard-hermes.git'
                return ''

            with patch.object(supervisor, 'command', side_effect=fake_cmd), \
                    patch('john.workflow_verify.git_environment', return_value={}), \
                    patch.object(Path, 'is_file', return_value=True):
                unit = supervisor.launch(home, root, row, settings)

            self.assertEqual(unit, 'john-codex-workflow-t-skill1-1')
            self.assertIn('--unit=' + unit, calls[-1])
            prompt = (task / 'task.md').read_text(encoding='utf-8')
            self.assertIn('/tmp/home/.agents/skills/', prompt)
            self.assertIn('ponytail.md', prompt)
            for skill in (
                'build-error-resolver.md',
                'safe-refactoring.md',
                'api-and-interface-design.md',
                'frontend-design.md',
            ):
                self.assertIn(skill, prompt)
            self.assertIn('HERMES_SOURCE', prompt)
            self.assertIn('git log -n 5 -p', prompt)
            self.assertIn('PROJECT_CONTEXT.md', prompt)
            self.assertIn('Tier 2', prompt)

    def test_automatic_settle_writes_sanitized_revision_feedback_on_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'home/profiles/owner'
            home.mkdir(parents=True)
            owner = Caller('12345', ('12345',), True)
            with patch.dict(sys.modules, BOARD):
                w = Workflow(home / 'runtime/john-workflow.db')
                try:
                    job = w.enqueue(owner, 'retry-1', 'Fix test', 'Body')
                    row = w.claim()
                    task_dir = root / job['task_id']
                    task_dir.mkdir(parents=True, exist_ok=True)
                    (task_dir / 'verify-failure.log').write_text(
                        '[Hermes unittest] exit 1\n'
                        'Error at /home/secret/foo.py token=supersecret123\n'
                        'AssertionError: expected 1 got 2\n',
                        encoding='utf-8',
                    )
                    proof = {
                        'acceptance_verified': False,
                        'uncertain_effects': False,
                        'safe_local_retry': True,
                        'blocker': 'verification_tests_failed',
                        'tests': [{'argv': ['Hermes unittest'], 'exit': 1}],
                    }
                    with patch('john.workflow_verify.verify', return_value=proof):
                        supervisor.automatic_settle(w, home, root, row, {'max_attempts': 2})
                    state = w.owned(owner, job['task_id'])['state']
                    self.assertEqual(state, 'queued')
                    rev = (task_dir / 'revision.md').read_text(encoding='utf-8')
                    self.assertIn('verification_tests_failed', rev)
                    self.assertIn('Hermes unittest', rev)
                    self.assertIn('AssertionError: expected 1 got 2', rev)
                    self.assertNotIn('/home/secret', rev)
                    self.assertNotIn('supersecret123', rev)
                finally:
                    w.close()


class SandboxHardeningTests(unittest.TestCase):
    def test_resolve_node_dir_dynamically_without_hardcoded_nvm_version(self):
        source_text = Path(sandbox.__file__).read_text(encoding='utf-8')
        self.assertNotIn('v22.23.3', source_text)
        with tempfile.TemporaryDirectory() as tmp:
            node_prefix = Path(tmp) / 'custom-node/v24.1.0'
            (node_prefix / 'bin').mkdir(parents=True)
            (node_prefix / 'bin/node').write_text('#!/bin/sh\n')
            codex_exe = node_prefix / 'bin/codex'
            codex_exe.write_text('#!/bin/sh\n')
            resolved = sandbox.resolve_node_dir(codex_exe)
            self.assertEqual(resolved, node_prefix.resolve())

    def test_codex_sandbox_uses_non_tmp_codex_home_dynamic_node_and_ro_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            fake_home = base / 'host-home'
            auth = fake_home / '.codex/auth.json'
            auth.parent.mkdir(parents=True)
            auth.write_text('{"token":"fixture"}')
            node_prefix = base / 'node-runtime/v24.0.0'
            (node_prefix / 'bin').mkdir(parents=True)
            (node_prefix / 'bin/node').write_text('node')
            codex_exe = node_prefix / 'bin/codex'
            codex_exe.write_text('codex')
            task = base / 't_1'
            work = task / 'worktree'
            (work / '.git').mkdir(parents=True)
            (task / 'task.md').write_text('prompt')
            (task / 'steering.json').write_text('[]')

            args, exec_argv, stdin_path = sandbox.build_worker_args(
                work, [str(codex_exe), 'exec', '-'], home_dir=fake_home,
            )
            self.assertEqual(stdin_path, task / 'task.md')
            self.assertEqual(exec_argv[0], str(codex_exe.resolve()))
            idx = args.index('CODEX_HOME')
            codex_home_val = args[idx + 1]
            self.assertFalse(codex_home_val.startswith('/tmp/'))
            self.assertEqual(codex_home_val, sandbox.SANDBOX_CODEX_HOME)
            self.assertTrue((task / 'codex-home').is_dir())
            self.assertIn(f'{sandbox.SANDBOX_CODEX_HOME}/auth.json', args)
            self.assertIn(str(node_prefix.resolve()), args)
            self.assertIn(sandbox.SANDBOX_SKILLS_AGENTS, args)
            self.assertIn(sandbox.SANDBOX_SKILLS_CODEX, args)
            self.assertIn(f'{sandbox.SANDBOX_CODEX_HOME}/skills/john-worker', args)
            # .git remains strictly read-only.
            git_idx = args.index(str(work / '.git'))
            self.assertEqual(args[git_idx - 1], '--ro-bind')

    def test_agy_sandbox_mounts_ro_gemini_writable_state_and_ro_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            fake_home = base / 'host-home'
            auth_tok = fake_home / '.gemini/antigravity-cli/antigravity-oauth-token-unified'
            auth_tok.parent.mkdir(parents=True)
            auth_tok.write_text('token-fixture')
            node_prefix = base / 'node-runtime/v24.0.0'
            (node_prefix / 'bin').mkdir(parents=True)
            (node_prefix / 'bin/node').write_text('node')
            agy_exe = node_prefix / 'bin/agy'
            agy_exe.write_text('agy')
            task = base / 't_2'
            work = task / 'worktree'
            (work / '.git').mkdir(parents=True)
            (task / 'task.md').write_text('prompt')
            (task / 'steering.json').write_text('[]')

            args, exec_argv, stdin_path = sandbox.build_worker_args(
                work, [str(agy_exe), '--model', 'gemini-helium-high', '-p=run'], home_dir=fake_home,
            )
            self.assertIsNone(stdin_path)
            self.assertEqual(exec_argv[0], str(agy_exe.resolve()))
            gemini_idx = args.index('/tmp/home/.gemini')
            self.assertEqual(args[gemini_idx - 2], '--bind')
            self.assertEqual(args[gemini_idx - 1], str(task / 'agy-gemini'))
            self.assertTrue((task / 'agy-gemini/antigravity-cli').is_dir())
            tok_dst = '/tmp/home/.gemini/antigravity-cli/antigravity-oauth-token-unified'
            tok_idx = args.index(tok_dst)
            self.assertEqual(args[tok_idx - 2], '--ro-bind')
            self.assertEqual(args[tok_idx - 1], str(auth_tok))
            self.assertNotIn(str(fake_home / '.gemini'), args)
            self.assertTrue((task / 'agy-state/cache').is_dir())
            self.assertTrue((task / 'agy-state/state').is_dir())
            self.assertIn(sandbox.SANDBOX_AGY_STATE, args)
            self.assertIn(sandbox.SANDBOX_SKILLS_AGENTS, args)
            git_idx = args.index(str(work / '.git'))
            self.assertEqual(args[git_idx - 1], '--ro-bind')

    def test_codex_binary_outside_node_dir_still_ro_binds_both_node_and_exe(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            fake_home = base / 'host-home'
            auth = fake_home / '.codex/auth.json'
            auth.parent.mkdir(parents=True)
            auth.write_text('{"token":"fixture"}')
            codex_exe = fake_home / '.local/bin/codex'
            codex_exe.parent.mkdir(parents=True)
            codex_exe.write_text('codex')
            install_root = base / 'install'
            (install_root / 'bin').mkdir(parents=True)
            (install_root / 'bin/node').write_text('node')
            task = base / 't_ext'
            work = task / 'worktree'
            (work / '.git').mkdir(parents=True)
            (task / 'task.md').write_text('prompt')
            (task / 'steering.json').write_text('[]')

            with patch.object(sandbox.shutil, 'which', return_value=None):
                args, exec_argv, _ = sandbox.build_worker_args(
                    work, [str(codex_exe), 'exec', '-'],
                    home_dir=fake_home, install_root=install_root,
                )
            resolved_exe = str(codex_exe.resolve())
            resolved_node = str(install_root.resolve())
            self.assertEqual(exec_argv[0], resolved_exe)
            # Both node_dir and standalone resolved_exe must be --ro-bind mounted.
            ro_binds = [
                (args[i + 1], args[i + 2])
                for i, arg in enumerate(args) if arg == '--ro-bind'
            ]
            self.assertIn((resolved_node, resolved_node), ro_binds)
            self.assertIn((resolved_exe, resolved_exe), ro_binds)
            self.assertNotIn(('/', '/'), ro_binds)

    def test_offline_test_args_mounts_codex_and_agy_empty_fixtures_without_host_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime = root / 'generation'
            python_exe = runtime / 'venv/bin/python'
            for path in (python_exe, root / 'bin/node', root / 'hermes-source/README.md'):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            (root / 'launchers').mkdir()
            (root / 'launchers/receive-deploy-python').write_text(str(python_exe))
            work = root / 'work'
            work.mkdir()
            home = root / 'test-home'
            home.mkdir()

            args = sandbox.test_args(root, work, home, ['python', '-I'])
            ro_binds = [
                (args[i + 1], args[i + 2])
                for i, arg in enumerate(args) if arg == '--ro-bind'
            ]
            fixture = str(home / 'empty-fixture')
            for expected_dest in (
                '/tmp/home/.local/bin/opencode',
                '/tmp/home/.local/bin/codex',
                '/tmp/home/.local/bin/agy',
                '/tmp/home/.codex/auth.json',
                '/tmp/home/.ssh/john-native-github',
            ):
                self.assertIn((fixture, expected_dest), ro_binds)
            sources = {src for src, _ in ro_binds}
            for forbidden in (
                str(Path.home()),
                str(Path.home() / '.ssh'),
                str(Path.home() / '.codex'),
                str(Path.home() / '.local/bin'),
            ):
                self.assertNotIn(forbidden, sources)
            self.assertNotIn('--share-net', args)

    def test_build_worker_args_mounts_pinned_python_workspace_and_hermes_source_ro(self):
        for exe_name in ('codex', 'agy'):
            with self.subTest(engine=exe_name), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                fake_home = base / 'host-home'
                if exe_name == 'codex':
                    auth = fake_home / '.codex/auth.json'
                    auth.parent.mkdir(parents=True)
                    auth.write_text('{"token":"fixture"}')
                else:
                    tok = fake_home / '.gemini/antigravity-cli/antigravity-oauth-token-unified'
                    tok.parent.mkdir(parents=True)
                    tok.write_text('fixture')
                node_prefix = base / 'node-runtime/v24.0.0'
                (node_prefix / 'bin').mkdir(parents=True)
                (node_prefix / 'bin/node').write_text('node')
                exe = node_prefix / f'bin/{exe_name}'
                exe.write_text(exe_name)

                install_root = base / 'install'
                py_env = install_root / 'gen/venv'
                py_exe = py_env / 'bin/python'
                py_exe.parent.mkdir(parents=True)
                py_exe.write_text('python')
                workspace = install_root / 'gen/workspace'
                (workspace / 'agent').mkdir(parents=True)
                (workspace / 'agent/__init__.py').write_text('')
                (install_root / 'launchers').mkdir(parents=True)
                (install_root / 'launchers/receive-deploy-python').write_text(str(py_exe))
                hermes_source = install_root / 'hermes-source'
                hermes_source.mkdir(parents=True)

                task = base / 't_w'
                work = task / 'worktree'
                (work / '.git').mkdir(parents=True)
                (task / 'task.md').write_text('prompt')
                (task / 'steering.json').write_text('[]')

                args, _, _ = sandbox.build_worker_args(
                    work, [str(exe), 'exec', '-'], home_dir=fake_home, install_root=install_root,
                )
                ro_binds = [(args[i + 1], args[i + 2]) for i, a in enumerate(args) if a == '--ro-bind']
                rw_binds = [(args[i + 1], args[i + 2]) for i, a in enumerate(args) if a == '--bind']
                self.assertIn((str(work), str(work)), rw_binds)
                self.assertIn((str(work / '.git'), str(work / '.git')), ro_binds)
                self.assertIn((str(py_env), str(py_env)), ro_binds)
                self.assertIn((str(workspace), str(workspace)), ro_binds)
                self.assertIn((str(hermes_source), str(hermes_source)), ro_binds)
                path_val = args[args.index('PATH') + 1]
                self.assertTrue(path_val.startswith(f'{py_exe.parent}:{node_prefix.resolve()}/bin:'))
                self.assertEqual(args[args.index('HERMES_SOURCE') + 1], str(hermes_source))
                self.assertEqual(args[args.index('PYTHONDONTWRITEBYTECODE') + 1], '1')


if __name__ == '__main__':
    unittest.main()
