import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import self_update_gate as gate
import workflow_sandbox
from john import workflow_supervisor as supervisor


class GateTests(unittest.TestCase):
    def test_fresh_cron_interpreter_can_read_managed_code_without_operator_home(self):
        runtime = self.root / 'generation'
        python = runtime / 'venv/bin/python'
        workspace = runtime / 'workspace'
        for file in (python, workspace / 'agent/__init__.py', self.root / 'bin/node'):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        (self.root / 'launchers').mkdir()
        (self.root / 'launchers/receive-deploy-python').write_text(str(python))
        home = self.root / 'fixture'
        home.mkdir()
        args = workflow_sandbox.test_args(self.root, self.work, home, ['python', '-I'])
        index = args.index(str(workspace))
        self.assertEqual(args[index-1:index+2], ['--ro-bind', str(workspace), str(workspace)])
        self.assertNotIn(str(runtime), args)
        mounts = [args[i+1] for i, arg in enumerate(args) if arg in ('--bind', '--ro-bind', '--ro-bind-try')]
        self.assertNotIn(str(Path.home()), mounts)
        self.assertNotIn(str(Path.home() / '.ssh'), mounts)
        self.assertNotIn('--share-net', args)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / 'worktree'
        self.work.mkdir()
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('remote', 'add', 'origin', gate.REPOSITORY)
        self.base = self.commit('PROJECT_CONTEXT.md')
        (self.root / 'baseline.sha').write_text(self.base)
        gate.install(self.work, self.root / 'python')

    def test_autonomous_gate_accepts_control_plane_but_never_frozen(self):
        (self.root / 'autonomous').touch()
        self.commit('native/scripts/deploy_host.py')
        self.commit('native/plugins/john/workflow_scope.py')
        self.commit('native/plugins/john/agenda.py')
        sha = self.commit('.github/workflows/deploy-native.yml')
        with patch.object(gate, 'check_host_policy') as check:
            self.assertEqual(gate.validate(self.work), (self.base, sha))
            check.assert_called_once_with(self.work)
            self.commit('native/host/PERSONALITY.md')
            with self.assertRaises(RuntimeError):
                gate.validate(self.work)

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.work), *args], text=True).strip()

    def commit(self, path):
        file = self.work / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text('fixture')
        self.git('add', '--', path)
        self.git('commit', '-qm', 'Fixture')
        return self.git('rev-parse', 'HEAD')

    def test_no_approval_drift_wrong_candidate_or_branch_cannot_push(self):
        sha = self.commit('docs/notes.md')
        for approval, old, ref in [('', self.base, 'main'), ('a'*40, self.base, 'main'),
                                   (sha, 'c'*40, 'main'), (sha, self.base, 'codex/test')]:
            with self.subTest(approval=approval, old=old, ref=ref), patch.dict(os.environ, JOHN_APPROVED_SHA=approval), \
                    patch.object(gate, 'run_checks') as run, self.assertRaises(RuntimeError):
                gate.check(self.work, self.root, gate.REPOSITORY, [f'HEAD {sha} refs/heads/{ref} {old}'])
            run.assert_not_called()

    def test_protect_policy_and_require_new_regression(self):
        self.commit('native/plugins/john/example.py')
        with self.assertRaises(RuntimeError):
            gate.validate(self.work)
        sha = self.commit('native/tests/test_example.py')
        self.assertEqual(gate.validate(self.work), (self.base, sha))
        self.commit('native/host/PERSONALITY.md')
        with self.assertRaises(RuntimeError):
            gate.validate(self.work)

    def test_existing_tests_are_immutable(self):
        self.base = self.commit('native/tests/test_existing.py')
        (self.root / 'baseline.sha').write_text(self.base)
        (self.work / 'native/tests/test_existing.py').write_text('changed')
        self.git('commit', '-am', 'Edited assertion')
        self.commit('native/tests/test_new.py')
        with self.assertRaisesRegex(RuntimeError, 'existing tests'):
            gate.validate(self.work)

    def test_failed_pre_push_tests_stop_publication(self):
        sha = self.commit('docs/notes.md')
        update = [f'HEAD {sha} refs/heads/main {self.base}']
        for results in ([], [{'exit': 0}], [{'exit': 0}, {'exit': 1}]):
            with patch.dict(os.environ, JOHN_APPROVED_SHA=sha), \
                    patch.object(gate, 'run_checks', return_value=results), self.assertRaises(RuntimeError):
                gate.check(self.work, self.root, gate.REPOSITORY, update)

    def test_worker_and_publisher_cannot_change_approved_sha(self):
        sha = self.commit('docs/notes.md')
        with patch.dict(os.environ, JOHN_APPROVED_SHA=sha), \
                patch.object(gate, 'run_checks', return_value=[{'exit': 0}, {'exit': 0}]) as run:
            update = [f'HEAD {sha} refs/heads/main {self.base}']
            gate.check(self.work, self.root, gate.REPOSITORY, update)
            run.assert_called_once()
            (self.work / 'extra').touch()
            with self.assertRaises(RuntimeError):
                gate.check(self.work, self.root, gate.REPOSITORY, update)

    def test_lost_push_reply_is_never_replayed(self):
        row = {'task_id': 't_abcdef', 'evidence': '{}'}
        workflow = Mock()
        workflow.take_approval.return_value = row
        workflow.db.execute.return_value.fetchall.return_value = []
        with patch.object(supervisor, 'publish', side_effect=RuntimeError('uncertain')) as push:
            supervisor.release_tick(workflow, self.root, self.root)
            push.assert_called_once()
            workflow.publish_result.assert_called_once_with(row, {}, pushed=False)

    def test_only_approved_revision_reaches_publisher_and_needs_readback(self):
        sha = self.commit('docs/notes.md')
        proof = {'local_sha': sha, 'baseline_sha': self.base}
        row = {'task_id': self.root.name, 'origin': 'owner', 'steering': '[]', 'token': 'fixture',
               'evidence': json.dumps(proof)}
        with self.assertRaises(RuntimeError):
            supervisor.publish(self.root, self.root.parent, row)
        proof['john_audit'] = {'approved': True, 'binding': supervisor.approval_binding(row, proof)}
        row['evidence'] = json.dumps(proof)
        for healthy, remote, final, attempts in [(False, self.base, sha, 0), (True, sha, sha, 0),
                                                 (True, self.base, self.base, 1), (True, self.base, sha, 1)]:
            refs = [s + '\trefs/heads/main' for s in (remote, final)]
            with self.subTest(healthy=healthy, remote=remote, final=final), \
                    patch.object(supervisor, 'validate_candidate', return_value=[self.base, sha]), \
                    patch.object(supervisor, 'command'), \
                    patch.object(supervisor, 'policy', return_value={'publish_branch': 'main', 'test_timeout_seconds': 180}), \
                    patch('john.workflow_verify.release_healthy', return_value=healthy), \
                    patch('john.workflow_verify.git_environment', return_value={}), \
                    patch('john.workflow_verify.git', side_effect=refs), \
                    patch.object(supervisor.subprocess, 'run') as push:
                if attempts and final == sha:
                    self.assertEqual(supervisor.publish(self.root, self.root.parent, row),
                                     {'remote_main_sha': sha})
                else:
                    with self.assertRaises(RuntimeError):
                        supervisor.publish(self.root, self.root.parent, row)
                self.assertEqual(push.call_count, attempts)
                if attempts:
                    argv = push.call_args.args[0]
                    self.assertEqual(argv[-3:], ['push', gate.REPOSITORY, sha + ':refs/heads/main'])
                    self.assertEqual(push.call_args.kwargs['env']['JOHN_APPROVED_SHA'], sha)

    def test_main_candidate_verified_before_push_is_not_a_completed_release(self):
        from john.workflow_verify import verify
        sha = self.commit('docs/notes.md')
        def fake_git(work, *args):
            if args[0] == 'ls-remote':
                return self.base + '\trefs/heads/main'
            return gate.git(work, *args)
        with patch('john.workflow_verify.git', side_effect=fake_git), \
                patch('john.workflow_verify.run_checks', return_value=[{'exit': 0}, {'exit': 0}]):
            proof = verify(self.work, self.root, {'test_timeout_seconds': 180})
        self.assertEqual(proof['local_sha'], sha)
        self.assertEqual(proof['files'], ['docs/notes.md'])
        self.assertTrue(proof['candidate_verified'])
        self.assertFalse(proof['acceptance_verified'])

    def test_worker_can_never_inherit_push_authority(self):
        from john.workflow_supervisor import launch, policy
        home = self.root / 'home'
        settings = policy(home)
        row = dict(task_id=self.root.name, attempt=1, body='Example', steering='[]')
        def fake_command(argv, **kwargs):
            if argv[1:3] == ['models', '9router']:
                return settings['worker_models'][0]
            if 'get-url' in argv:
                return gate.REPOSITORY
            return ''
        with patch.object(supervisor, 'command', side_effect=fake_command) as cmd, \
                patch('john.workflow_verify.git_environment', return_value={'GIT_SSH_COMMAND': 'private'}), \
                patch.object(Path, 'is_file', return_value=True):
            launch(home, self.root.parent, row, settings)
        argv = cmd.call_args.args[0]
        self.assertIn(str(self.root / 'code/native/scripts/workflow_sandbox.py'), argv)
        self.assertNotIn('GIT_SSH_COMMAND', ' '.join(argv))
        self.assertNotIn('private', ' '.join(argv))
