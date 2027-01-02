import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import upstream
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.workflow_supervisor import launch, policy, automatic_settle
from john.workflow_verify import progress, verify, git_environment
from john.workflow import Workflow
from john.identity import Caller


class VerificationTests(unittest.TestCase):
    def test_settle_commits_board_title_as_one_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            w = Workflow(home / 'workflow.db')
            self.addCleanup(w.close)
            w.enqueue(Caller('12345', ('12345',), True), 'request',
                      '  Perbaiki\n `agenda`\x00\t$(date)  ', 'Local changes')
            row = w.claim()
            task = home / row['task_id']
            (task / 'worktree' / '.git').mkdir(parents=True)
            (task / f"worker-ok-{row['attempt']}").touch()
            (task / 'started-steering.json').write_text(row['steering'])
            with patch('john.workflow_supervisor.command', return_value='changed') as command, \
                    patch('john.workflow_supervisor._sync_planned_scope', side_effect=AssertionError('stop')):
                with self.assertRaisesRegex(AssertionError, 'stop'):
                    automatic_settle(w, home, home, row, {})
            self.assertEqual(command.call_args.args[0][-3:],
                             ['commit', '-m', 'fix(john): Perbaiki agenda $(date) ' + row['task_id']])

    def test_commit_message_sanitizes_and_bounds_title(self):
        from john.workflow_supervisor import _commit_message
        for title in (None, 42, '', ' \r\n`\x07\u202e'):
            self.assertEqual(_commit_message(title, 't_12345678'),
                             'fix(john): prepare owner request t_12345678')
        self.assertEqual(_commit_message('feat(wa)!: Rilis [skip ci] token=abc', 't_12345678'),
                         'feat(wa)!: Rilis [redacted] t_12345678')
        self.assertEqual(_commit_message('a' * 200, 't_12345678'),
                         'fix(john): ' + 'a' * 50 + ' t_12345678')

    def test_operator_finish_rejects_worker_written_done_receipt(self):
        import importlib.util
        script = Path(__file__).parents[1] / 'scripts/workflow_operator.py'
        spec = importlib.util.spec_from_file_location('workflow_operator_fixture', script)
        operator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(operator)
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / 'runtime').mkdir()
            w = Workflow(home / 'runtime/john-workflow.db')
            w.enqueue(Caller('12345', ('12345',), True), 'request', 'Fixture', 'Local changes')
            row = w.claim()
            w.observe(row['task_id'], row['token'], {'uncertain_effects': True}, alive=False,
                      max_attempts=2, stagnant_limit=3)
            w.close()
            receipt = home / 'done.json'
            receipt.write_text(json.dumps({'uncertain_effects': False,
                'acceptance_verified': True, 'verification': 'worker says done'}))
            with patch.object(sys, 'argv', ['workflow_operator', '--home', str(home), '--id',
                      row['task_id'], '--evidence', str(receipt), '--finish']), \
                    patch.dict('os.environ', {'JOHN_HERMES_SOURCE': str(upstream.SOURCE)}), \
                    patch('john.workflow_verify.verify', return_value={'acceptance_verified': False,
                        'uncertain_effects': False, 'worker_stopped': True}) as verifier:
                with self.assertRaises(ValueError):
                    operator.main()
                verifier.assert_called_once()
            w = Workflow(home / 'runtime/john-workflow.db')
            self.addCleanup(w.close)
            self.assertNotEqual(w.db.execute('SELECT state FROM john_workflow').fetchone()[0], 'completed')
            w.close()

    def test_launch_positional_message_precedes_greedy_file_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task = root / 't_123abc'
            (task / 'worktree').mkdir(parents=True)
            settings = {**policy(root), 'worker_engine': 'opencode'}
            row = {'task_id': 't_123abc', 'attempt': 1, 'body': 'Fixture instructions',
                   'evidence': '{}', 'steering': '[]'}
            calls = []
            def command(argv, **kwargs):
                calls.append(argv)
                if argv[1:3] == ['models', '9router']:
                    return '\n'.join(settings['worker_models'])
                if 'get-url' in argv:
                    return 'git@github.com:RaftFeed/john-mustard-hermes.git'
                return ''
            (root / '.local/bin').mkdir(parents=True)
            (root / '.local/bin/opencode').touch()
            (root / '.ssh').mkdir()
            (root / '.ssh/john-native-github').touch()
            with patch.object(Path, 'home', return_value=root), patch(
                    'john.workflow_supervisor.command', side_effect=command):
                launch(root, root, row, settings)
            argv = calls[-1]
            run = argv.index('run')
            self.assertEqual(argv[run + 1], 'Implement attached owner task and record verified evidence.')
            self.assertEqual(argv[-2:], ['--file', str(task / 'task.md')])
            self.assertIn('--setenv=GIT_TERMINAL_PROMPT=0', argv)
            self.assertTrue(any('StandardOutput=append:' in arg for arg in argv))
            self.assertIn('.john-worker-skills/INDEX.md', (task / 'task.md').read_text())
            repo = root / 'other'
            (repo / '.git').mkdir(parents=True)
            row.update(engine='opencode', repo_mode='vps_repo', repo_path=str(repo), test_cmd='npm test')
            with patch.object(Path, 'home', return_value=root), patch(
                    'john.workflow_supervisor.command', side_effect=command), patch(
                    'john.workflow_audit._git', side_effect=[str(repo), 'a' * 40]):
                launch(root, root, row, policy(root))
            self.assertIn('--vps-worker', calls[-1])
            self.assertIn('run', calls[-1])
            self.assertEqual(calls[-1][calls[-1].index('--dir') + 1], str(repo))
            self.assertIn('.john-worker-skills/INDEX.md', (task / 'task.md').read_text())

    def test_structured_read_and_test_progress_but_duplicate_not_progress(self):
        def event(stamp, tool, output):
            return json.dumps({'type': 'tool_use', 'timestamp': stamp * 1000, 'sessionID': 'fixture',
                'part': {'tool': tool, 'state': {'status': 'completed', 'input': {'filePath': 'x'}, 'output': output}}})
        events = '\n'.join([event(100, 'read', 'source'), event(200, 'bash', 'tests passed'),
                            event(300, 'read', 'source')])
        result = progress(events)
        self.assertEqual(result['event_progress_at'], 200)
        self.assertEqual(result['unique_observations'], 2)
        self.assertEqual(result['session_id'], 'fixture')
        self.assertEqual(progress(json.dumps({'type': 'text', 'timestamp': 999999, 'part': {'text': 'done'}}))['event_progress_at'], 0)

    def test_automatic_completion_requires_independent_verifier(self):
        self.enterContext(patch('john.workflow_audit.audit', return_value={
            'approved': True, 'digest': 'a' * 64, 'summary': 'OK', 'model': 'fixture'}))
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            w = Workflow(home / 'workflow.db')
            self.addCleanup(w.close)
            w.enqueue(Caller('12345', ('12345',), True), 'request', 'Fixture', 'Local changes')
            row = w.claim()
            with patch('john.workflow_verify.verify', return_value={'acceptance_verified': True,
                       'uncertain_effects': False, 'verification': 'independent subprocesses'}):
                automatic_settle(w, home, home, row, {'max_attempts': 2})
            state = w.db.execute('SELECT state FROM john_workflow').fetchone()[0]
            self.assertEqual(state, 'completed')
            w.close()

    def test_safe_alternate_retry_and_unknown_effect_block(self):
        for safe in [False, True]:
            with self.subTest(safe=safe), tempfile.TemporaryDirectory() as tmp:
                home = Path(tmp)
                w = Workflow(home / 'workflow.db')
                try:
                    w.enqueue(Caller('12345', ('12345',), True), 'request', 'Fixture', 'Local changes')
                    row = w.claim()
                    with patch('john.workflow_verify.verify', return_value={'acceptance_verified': False,
                               'uncertain_effects': not safe, 'safe_local_retry': safe,
                               'blocker': 'verification_tests_failed'}):
                        automatic_settle(w, home, home, row, {'max_attempts': 2})
                    self.assertEqual(w.db.execute('SELECT state FROM john_workflow').fetchone()[0],
                                     'queued' if safe else 'blocked')
                finally:
                    w.close()

    def test_real_subprocess_exit_status_and_sha_not_worker_text(self):
        from john.workflow_verify import run
        receipt, output = run([sys.executable, '-c', 'print("done");raise SystemExit(7)'])
        self.assertEqual(receipt['exit'], 7)
        self.assertEqual(output, 'done')
        self.assertEqual(len(receipt['output_sha256']), 64)

    def test_independent_verifier_requires_matching_remote_and_test_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'home/profiles/owner'
            home.mkdir(parents=True)
            work = root / 'task/worktree'
            work.mkdir(parents=True)
            base, sha = 'a' * 40, 'b' * 40
            (work.parent / 'baseline.sha').write_text(base)
            python = root / 'private/tasks/workflow-test-env/bin/python'
            python.parent.mkdir(parents=True)
            python.touch()
            for exit_code, remote, expected in [(0, sha, True), (7, sha, False), (0, base, False)]:
                def git_result(work, *args):
                    if args[:2] == ('remote', 'get-url'):
                        return 'git@github.com:RaftFeed/john-mustard-hermes.git'
                    if args == ('rev-parse', 'HEAD'):
                        return sha
                    if args[:1] == ('ls-remote',):
                        return remote + '\trefs/heads/main' if args[-1] == 'refs/heads/main' else ''
                    if args[:2] == ('branch', '--show-current'):
                        return 'codex/t_123abc'
                    if args[:2] == ('diff', '--name-only'):
                        return 'src/example.js'
                    return ''
                with self.subTest(exit=exit_code, remote=remote), \
                        patch('john.workflow_verify.git', side_effect=git_result), \
                        patch('john.workflow_verify.run', return_value=({'exit': exit_code, 'output_sha256': 'fixture'}, '')):
                    result = verify(work, home, {'test_timeout_seconds': 180}, events='')
                self.assertEqual(result['acceptance_verified'], expected)
                self.assertEqual(len(result['tests']), 2)

    def test_stale_deploy_ledger_and_remote_drift_cannot_finish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'home/profiles/owner'
            home.mkdir(parents=True)
            work = root / 'task/worktree'
            work.mkdir(parents=True)
            base, sha = 'a' * 40, 'b' * 40
            (work.parent / 'baseline.sha').write_text(base)
            python = root / 'private/tasks/workflow-test-env/bin/python'
            python.parent.mkdir(parents=True)
            python.touch()
            release = root / 'releases' / sha
            release.mkdir(parents=True)
            (root / 'code').symlink_to(release)
            boundary = time.time()
            for stale, drift, expected in [(False, False, True), (True, False, False), (False, True, False)]:
                ledger = {'sha': sha, 'time': int(boundary) - 60 if stale else time.time()}
                for name in ['active-release.json', 'last-healthy-release.json']:
                    (root / name).write_text(json.dumps(ledger))
                reads = []
                def git_result(work, *args):
                    if args[:2] == ('remote', 'get-url'):
                        return 'git@github.com:RaftFeed/john-mustard-hermes.git'
                    if args == ('rev-parse', 'HEAD'):
                        return sha
                    if args[:1] == ('ls-remote',):
                        if args[-1] != 'refs/heads/main':
                            return ''
                        reads.append(1)
                        return (base if drift and len(reads) > 1 else sha) + '\trefs/heads/main'
                    if args[:2] == ('branch', '--show-current'):
                        return 'codex/t_123abc'
                    if args[:2] == ('diff', '--name-only'):
                        return 'native/example.py'
                    return ''
                health = unittest.mock.MagicMock()
                health.__enter__.return_value.read.return_value = json.dumps({
                    'status': 'connected', 'session': str(root / 'home/platforms/whatsapp/session')}).encode()
                with self.subTest(stale=stale, drift=drift), \
                        patch('john.workflow_verify.git', side_effect=git_result), \
                        patch('john.workflow_verify.run', return_value=({'exit': 0}, '')), \
                        patch('john.workflow_verify.urllib.request.urlopen', return_value=health):
                    result = verify(work, home, {'test_timeout_seconds': 180},
                                    not_before=boundary, events='{"type":"text","part":{"text":"done"}}')
                self.assertEqual(result['acceptance_verified'], expected)

    def test_native_tests_use_isolated_temp_hermes_home(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'home/profiles/owner'
            home.mkdir(parents=True)
            work = root / 'task/worktree'
            work.mkdir(parents=True)
            base, sha = 'a' * 40, 'b' * 40
            (work.parent / 'baseline.sha').write_text(base)
            python = root / 'private/tasks/workflow-test-env/bin/python'
            python.parent.mkdir(parents=True)
            python.touch()

            def git_result(work, *args):
                if args[:2] == ('remote', 'get-url'):
                    return 'git@github.com:RaftFeed/john-mustard-hermes.git'
                if args == ('rev-parse', 'HEAD'):
                    return sha
                if args[:1] == ('ls-remote',):
                    return sha + '\trefs/heads/main' if args[-1] == 'refs/heads/main' else ''
                if args[:2] == ('branch', '--show-current'):
                    return 'codex/t_123abc'
                if args[:2] == ('diff', '--name-only'):
                    return 'src/example.js'
                return ''

            recorded = []

            def fake_run(argv, *, cwd=None, env=None, timeout=30):
                hermes_home = (env or {}).get('HERMES_HOME')
                recorded.append({
                    'argv': argv,
                    'env': dict(env or {}),
                    'hermes_home_exists_during_run': Path(hermes_home).is_dir() if hermes_home else False,
                })
                return {'exit': 0, 'output_sha256': 'fixture'}, ''

            with patch.dict(os.environ, {
                        'OPENAI_API_KEY': 'secret-fixture',
                        'JOHN_DB_PATH': str(root / 'home/bot.db'),
                        'HERMES_PROFILE': 'owner',
                    }), \
                    patch('john.workflow_verify.git_environment', return_value=dict(os.environ)), \
                    patch('john.workflow_verify.git', side_effect=git_result), \
                    patch('john.workflow_verify.run', side_effect=fake_run):
                result = verify(work, home, {'test_timeout_seconds': 180}, events='')

            self.assertTrue(result['acceptance_verified'])
            self.assertEqual(len(recorded), 2)
            native_call = recorded[1]
            self.assertEqual(native_call['argv'][0], str(root / 'python'))
            self.assertIn('-I', native_call['argv'])
            native_env = native_call['env']
            test_home = Path(native_env['HERMES_HOME'])
            self.assertNotEqual(test_home, root / 'home')
            self.assertFalse(test_home.is_relative_to(root / 'home'))
            self.assertTrue(test_home.name.startswith('john-verify-tests-'))
            self.assertTrue(native_call['hermes_home_exists_during_run'])
            self.assertFalse(test_home.exists())
            self.assertEqual(native_env['TMPDIR'], str(test_home))
            self.assertEqual(native_env['HERMES_SOURCE'], str(root / 'hermes-source'))
            for leaked in ('OPENAI_API_KEY', 'JOHN_DB_PATH', 'HERMES_PROFILE'):
                self.assertNotIn(leaked, native_env)

    def test_rejected_candidate_needs_remote_and_effect_proof(self):
        from john.workflow_verify import REPOSITORY
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / 'worktree'
            (work / '.git/john-hooks').mkdir(parents=True)
            base, sha = 'a' * 40, 'b' * 40
            (work.parent / 'baseline.sha').write_text(base)
            for remote, events, safe in [(base, '{}', True), (sha, '{}', False), (base, None, False),
                                         (base, '{"type":"tool_use","part":{"tool":"bash"}}', False)]:
                def lookup(work, *args):
                    return {'remote': REPOSITORY, 'rev-parse': sha, 'branch': 'main',
                            'ls-remote': remote + ' refs/heads/main', 'diff': 'docs/update.md'}.get(args[0], '')

                with patch('john.workflow_verify.git', side_effect=lookup), patch('john.workflow_verify.run_checks') as checks:
                    result = verify(work, work.parent, {}, events=events, rejected=True)
                self.assertEqual(result['safe_local_retry'], safe)
                self.assertEqual(result['uncertain_effects'], not safe)
                self.assertFalse(result['candidate_verified'])
                checks.assert_not_called()
