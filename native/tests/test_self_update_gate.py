import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path[:0] = [str(Path(__file__).parents[1] / 'scripts'), str(Path(__file__).parent)]
import self_update_gate as gate
import workflow_sandbox
from john import workflow_supervisor as supervisor
from test_workflow_plan import BOARD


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
                                   (sha, 'c'*40, 'main'), (sha, self.base, 'codex/test'),
                                   (sha, self.base, 'evolution')]:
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


class SystemdBusTests(unittest.TestCase):
    def test_systemd_calls_never_use_the_desktop_bus(self):
        seen = []

        def fake_run(argv, **kwargs):
            seen.append((argv[0], kwargs.get('env')))
            return Mock(returncode=0, stdout='LoadState=loaded\nActiveState=active\n', stderr='')

        desktop = {'DBUS_SESSION_BUS_ADDRESS': 'unix:abstract=/tmp/desktop', 'XDG_RUNTIME_DIR': '/run/user/1001'}
        with patch.dict(os.environ, desktop), patch.object(subprocess, 'run', side_effect=fake_run):
            supervisor.command(['systemd-run', '--user', '--unit=fixture', 'true'])
            supervisor.command(['systemctl', '--user', 'stop', 'fixture'])
            self.assertTrue(supervisor.unit_alive('fixture'))
            supervisor.command(['git', 'status'])
        self.assertEqual([name for name, _ in seen], ['systemd-run', 'systemctl', 'systemctl', 'git'])
        for name, env in seen[:3]:
            self.assertIsNotNone(env, name)
            self.assertNotIn('DBUS_SESSION_BUS_ADDRESS', env)
            self.assertEqual(env['XDG_RUNTIME_DIR'], '/run/user/1001')
        self.assertIsNone(seen[3][1])

    def test_release_health_never_uses_the_desktop_bus(self):
        from john import workflow_verify as verify
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(os.environ, {'DBUS_SESSION_BUS_ADDRESS': 'unix:abstract=/tmp/desktop'}), \
                patch.object(verify, 'run', return_value=({'exit': 3}, '')) as run, \
                patch.object(verify.urllib.request, 'urlopen', side_effect=OSError):
            root = Path(tmp)
            for name in ('active-release.json', 'last-healthy-release.json'):
                (root / name).write_text('{}')
            self.assertFalse(verify.release_healthy(root / 'home', 'a' * 40))
        self.assertNotIn('DBUS_SESSION_BUS_ADDRESS', run.call_args.kwargs['env'])


class MainReleaseLineTests(unittest.TestCase):
    """The owner and John both push to main. Uses real Git with a local remote."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.remote = self.root / 'remote.git'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(self.remote)], check=True)
        self.enterContext(patch('john.workflow_verify.REPOSITORY', str(self.remote)))
        self.enterContext(patch('john.workflow_verify.git_environment', return_value=dict(os.environ)))
        self.owner = self.root / 'owner'
        self.clone(self.owner)
        self.write(self.owner, 'PROJECT_CONTEXT.md', 'start\n')
        self.write(self.owner, 'app.py', 'value = 1\n')
        self.write(self.owner, 'native/tests/test_app.py', 'assert 1\nassert 2\n')
        self.base = self.save(self.owner, push=True)
        self.task = self.root / 'engineering/t_1'
        self.task.mkdir(parents=True)
        self.work = self.task / 'worktree'
        self.clone(self.work)
        (self.task / 'baseline.sha').write_text(self.base + '\n')

    def clone(self, path):
        subprocess.run(['git', 'clone', '-q', '-c', 'core.autocrlf=false', str(self.remote), str(path)], check=True, capture_output=True)
        for key, value in (('user.name', 'Fixture'), ('user.email', 'test@example.invalid')):
            self.git(path, 'config', key, value)
        self.git(path, 'checkout', '-q', '-B', 'main')

    def git(self, path, *args):
        return subprocess.check_output(['git', '-C', str(path), *args], text=True).strip()

    def write(self, path, name, text):
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text, newline='\n')

    def save(self, path, push=False):
        self.git(path, 'add', '-A')
        self.git(path, 'commit', '-qm', 'Fixture')
        if push:
            self.git(path, 'push', '-q', 'origin', 'main')
        return self.git(path, 'rev-parse', 'HEAD')

    def remote_main(self):
        return self.git(self.remote, 'rev-parse', 'refs/heads/main')

    def baseline(self):
        return (self.task / 'baseline.sha').read_text().strip()

    def test_policy_publishes_to_main(self):
        self.assertEqual(supervisor.policy(self.root)['publish_branch'], 'main')

    def test_rebase_moves_candidate_and_baseline(self):
        self.write(self.work, 'john.py', 'john = 1\n')
        self.save(self.work)
        self.write(self.owner, 'laptop.py', 'owner = 1\n')
        pushed = self.save(self.owner, push=True)
        self.assertTrue(supervisor.rebase_onto_main(self.task))
        self.assertEqual(self.baseline(), pushed)
        self.assertTrue((self.work / 'john.py').is_file() and (self.work / 'laptop.py').is_file())
        self.assertEqual(self.remote_main(), pushed)

    def test_rebase_conflict_keeps_candidate(self):
        self.write(self.work, 'app.py', 'value = "john"\n')
        candidate = self.save(self.work)
        self.write(self.owner, 'app.py', 'value = "owner"\n')
        pushed = self.save(self.owner, push=True)
        self.assertFalse(supervisor.rebase_onto_main(self.task))
        self.assertEqual(self.git(self.work, 'rev-parse', 'HEAD'), candidate)
        self.assertEqual(self.git(self.work, 'status', '--porcelain'), '')
        self.assertFalse((self.work / '.git/rebase-merge').exists())
        self.assertEqual(self.baseline(), self.base)
        self.assertEqual(self.remote_main(), pushed)

    def test_context_file_conflict_keeps_main_and_the_code_change(self):
        self.write(self.work, 'PROJECT_CONTEXT.md', 'john\n')
        self.write(self.work, 'john.py', 'john = 1\n')
        self.save(self.work)
        self.write(self.work, 'PROJECT_CONTEXT.md', 'john again\n')
        self.save(self.work)
        self.write(self.owner, 'PROJECT_CONTEXT.md', 'owner\n')
        pushed = self.save(self.owner, push=True)
        self.assertTrue(supervisor.rebase_onto_main(self.task))
        self.assertEqual((self.work / 'PROJECT_CONTEXT.md').read_text(), 'owner\n')
        self.assertTrue((self.work / 'john.py').is_file())
        self.assertEqual(self.git(self.work, 'status', '--porcelain'), '')
        self.assertEqual(self.baseline(), pushed)

    def test_coverage_rules_for_autonomous_changes(self):
        def problem():
            return supervisor.missing_test_coverage(self.work, self.base, self.save(self.work))
        self.write(self.work, 'docs/notes.md', 'x\n')
        self.assertIsNone(problem())
        self.write(self.work, 'app.py', 'value = 2\n')
        self.assertIn('regression test', problem())
        self.write(self.work, 'native/tests/test_new.py', 'assert 3\n')
        self.assertIsNone(problem())
        self.write(self.work, 'native/tests/test_app.py', 'assert 1\n')
        self.assertIn('native/tests/test_app.py', problem())
        (self.work / 'native/tests/test_app.py').unlink()
        self.assertIn('native/tests/test_app.py', problem())

    def notices(self, workflow):
        return supervisor.owner_notices(workflow, self.root, workflow.db.execute(
            'SELECT origin FROM john_workflow').fetchone()[0], 2)

    def job(self, autonomous=True):
        """An audited autonomous candidate, stopped and approved."""
        from john.workflow import Workflow
        from john.identity import Caller
        self.enterContext(patch.dict(sys.modules, BOARD))
        workflow = Workflow(self.root / 'workflow.db')
        self.addCleanup(workflow.close)
        self.caller = Caller('12345', ('12345',), True)
        ident = workflow.enqueue(self.caller, 'k', 'Fix', 'Body',
                                 judge=False, autonomous=autonomous)['task_id']
        self.task.rename(self.task.with_name(ident))
        self.task = self.task.with_name(ident)
        self.work = self.task / 'worktree'
        row = workflow.claim()
        (self.task / f"worker-ok-{row['attempt']}").touch()
        (self.task / 'started-steering.json').write_text(row['steering'])
        self.write(self.work, 'docs/john.md', 'john\n')
        return workflow, ident, row

    def settle(self, workflow, row):
        supervisor.automatic_settle(workflow, self.root, self.task.parent, row, supervisor.policy(self.root))

    def passing(self, before=None):
        """Everything around Git passes. `before` runs while the tests would run."""
        def checks(*args, **kwargs):
            if before:
                before()
            return [{'exit': 0, 'argv': ['a']}, {'exit': 0, 'argv': ['b']}]
        self.enterContext(patch.object(supervisor, 'validate_candidate'))
        # The real digest covers both revisions, so every candidate gets its own.
        self.enterContext(patch('john.workflow_audit.audit', side_effect=lambda home, root, row, proof, plan: {
            'approved': True, 'summary': 'ok', 'digest': proof['local_sha']}))
        return self.enterContext(patch('john.workflow_verify.run_checks', side_effect=checks))

    def owner_push(self, name):
        self.write(self.owner, name, 'owner\n')
        return self.save(self.owner, push=True)

    def state(self, workflow, ident):
        row = workflow.db.execute('SELECT * FROM john_workflow WHERE task_id=?', (ident,)).fetchone()
        return row['state'], row['stage']

    def test_owner_push_while_worker_edits_is_rebased_before_tests(self):
        workflow, ident, row = self.job()
        pushed = self.owner_push('docs/owner.md')
        checks = self.passing()
        self.settle(workflow, row)
        self.assertEqual(self.state(workflow, ident), ('approved', 'john_audited'))
        self.assertEqual(self.baseline(), pushed)
        checks.assert_called_once()

    def test_owner_push_during_tests_retests_the_new_candidate(self):
        workflow, ident, row = self.job()
        pushes = []
        checks = self.passing(lambda: pushes or pushes.append(self.owner_push('docs/owner.md')))
        self.settle(workflow, row)
        self.assertEqual(self.state(workflow, ident), ('blocked', 'retest_pending'))
        self.assertEqual(self.notices(workflow), '')
        # The owner's release restarts John, so the retest waits until it is live.
        with patch('john.workflow_verify.release_healthy', return_value=False):
            supervisor.release_tick(workflow, self.root, self.task.parent)
        self.assertEqual(checks.call_count, 1)
        with patch('john.workflow_verify.release_healthy', return_value=True), \
                patch.object(supervisor, 'publish', return_value={'remote_main_sha': 'x'}):
            supervisor.run_retests(workflow, self.root, self.task.parent)
        self.assertEqual(self.state(workflow, ident), ('approved', 'john_audited'))
        self.assertEqual(self.baseline(), pushes[0])
        self.assertEqual(checks.call_count, 2)
        self.assertEqual(self.notices(workflow), '')

    def test_conflict_with_owner_blocks_without_testing_or_pushing(self):
        workflow, ident, row = self.job()
        self.write(self.work, 'app.py', 'value = "john"\n')
        self.write(self.owner, 'app.py', 'value = "owner"\n')
        pushed = self.save(self.owner, push=True)
        checks = self.passing()
        self.settle(workflow, row)
        self.assertEqual(self.state(workflow, ident), ('blocked', 'rebase_conflict'))
        checks.assert_not_called()
        self.assertEqual(self.remote_main(), pushed)

    def test_untested_code_goes_back_to_the_worker_with_the_reason(self):
        workflow, ident, row = self.job()
        self.write(self.work, 'app.py', 'value = 2\n')
        self.passing()
        self.settle(workflow, row)
        self.assertEqual(self.state(workflow, ident)[0], 'queued')
        self.assertIn('regression test', (self.task / 'revision.md').read_text())

    def test_drift_reverifies_at_most_twice(self):
        workflow, ident, row = self.job()
        self.passing()
        self.settle(workflow, row)
        pushes = []

        def drift(*args):
            pushes.append(self.owner_push(f'docs/owner{len(pushes)}.md'))
            raise supervisor.PrePushError('main_drifted', 'moved')

        with patch.object(supervisor, 'publish', side_effect=drift), \
                patch.object(supervisor, 'release_pending', return_value=False), \
                patch('john.workflow_verify.release_healthy', return_value=True), \
                patch.object(supervisor, 'automatic_settle', wraps=supervisor.automatic_settle) as settle:
            sent = []
            for _ in range(5):
                supervisor.release_tick(workflow, self.root, self.task.parent)
                sent.append(self.notices(workflow))
            self.assertEqual(settle.call_count, 2)
        self.assertEqual(self.remote_main(), pushes[-1])
        # Silent while recovering, then exactly one message.
        self.assertEqual([bool(text) for text in sent], [False, False, True, False, False])
        self.assertEqual(self.state(workflow, ident), ('blocked', 'publish_failed'))

        self.assertEqual(self.evidence(workflow)['publish_error_code'], 'main_drifted')

    def publishing(self, during_push):
        """A real push to the local remote whose pre-push hook runs `during_push`."""
        real = subprocess.run

        def run(argv, *args, **kwargs):
            if 'push' in argv and any('core.hooksPath' in str(part) for part in argv):
                script = self.work / '.git/john-hooks/pre-push'
                script.write_text('#!/bin/sh\n' + during_push() + '\n', newline='\n')
                script.chmod(0o755)
            return real(argv, *args, **kwargs)

        (self.work / '.git/john-hooks').mkdir(exist_ok=True)
        (self.work / '.git/john-hooks/pre-push').touch()
        self.enterContext(patch('john.workflow_verify.release_healthy', return_value=True))
        self.enterContext(patch.object(supervisor.os, 'access', return_value=True))
        self.enterContext(patch.object(supervisor.subprocess, 'run', side_effect=run))

    def candidate(self):
        workflow, ident, row = self.job()
        self.passing()
        self.settle(workflow, row)
        self.assertEqual(self.state(workflow, ident)[0], 'approved')
        supervisor.validate_candidate.side_effect = lambda home, work: [
            self.baseline(), self.git(self.work, 'rev-parse', 'HEAD')]
        real = supervisor.command
        self.enterContext(patch.object(supervisor, 'command', side_effect=lambda argv, **kwargs: (
            '' if 'install' in argv else real(argv, **kwargs))))
        return workflow, ident

    def evidence(self, workflow):
        return json.loads(workflow.db.execute('SELECT evidence FROM john_workflow').fetchone()[0])

    def test_owner_push_during_our_push_is_retested_then_released(self):
        workflow, ident = self.candidate()
        self.write(self.owner, 'docs/owner.md', 'owner\n')
        self.git(self.owner, 'add', '-A')
        self.git(self.owner, 'commit', '-qm', 'Owner')
        pushed = self.git(self.owner, 'rev-parse', 'HEAD')
        # The hook runs after Git read the old remote tip, like the real test gate.
        # Drop the inherited hooksPath, or the owner push would run this hook too.
        self.publishing(lambda: f'env -u GIT_DIR -u GIT_CONFIG_PARAMETERS -u GIT_CONFIG_COUNT git -C "{self.owner.as_posix()}" push -q origin main')
        supervisor.release_tick(workflow, self.root, self.task.parent)
        self.assertEqual(self.remote_main(), pushed)
        self.assertEqual(self.state(workflow, ident), ('blocked', 'retest_pending'))
        self.assertIs(self.evidence(workflow)['uncertain_effects'], False)
        supervisor.release_tick(workflow, self.root, self.task.parent)
        self.assertEqual(self.baseline(), pushed)
        self.assertEqual(self.state(workflow, ident)[0], 'deploying')
        self.assertEqual(self.notices(workflow), '')
        self.assertEqual(self.remote_main(), self.git(self.work, 'rev-parse', 'HEAD'))
        self.git(self.remote, 'merge-base', '--is-ancestor', pushed, 'refs/heads/main')

    def test_manual_approval_is_requested_again_for_the_retested_candidate(self):
        workflow, ident, row = self.job(autonomous=False)
        self.passing()
        self.settle(workflow, row)
        first = self.evidence(workflow)['local_sha'][:12]
        self.assertIn(first, self.notices(workflow))
        workflow.approve(self.caller, ident, first, 'message')
        self.owner_push('docs/owner.md')
        moved = supervisor.PrePushError('main_drifted', 'moved')
        with patch.object(supervisor, 'publish', side_effect=moved), \
                patch('john.workflow_verify.release_healthy', return_value=True):
            supervisor.release_tick(workflow, self.root, self.task.parent)
            self.assertEqual(self.notices(workflow), '')
            supervisor.release_tick(workflow, self.root, self.task.parent)
        self.assertEqual(self.state(workflow, ident)[0], 'awaiting_approval')
        second = self.evidence(workflow)['local_sha'][:12]
        self.assertNotEqual(first, second)
        self.assertIn(second, self.notices(workflow))

    def test_failure_after_a_recovered_drift_still_reaches_the_owner(self):
        workflow, ident = self.candidate()
        self.owner_push('docs/owner.md')
        errors = [supervisor.PrePushError('main_drifted', 'moved'), supervisor.PrePushError('release_unhealthy', 'no')]
        with patch.object(supervisor, 'publish', side_effect=errors), \
                patch('john.workflow_verify.release_healthy', return_value=True):
            sent = []
            for _ in range(3):
                supervisor.release_tick(workflow, self.root, self.task.parent)
                sent.append(bool(self.notices(workflow)))
        self.assertEqual(sent, [False, True, False])
        self.assertEqual(self.state(workflow, ident), ('blocked', 'publish_failed'))

    def test_unreadable_remote_after_failed_push_stays_uncertain(self):
        workflow, ident = self.candidate()
        self.publishing(lambda: f'mv "{self.remote.as_posix()}" "{self.remote.as_posix()}.gone"; exit 1')
        supervisor.release_tick(workflow, self.root, self.task.parent)
        self.assertEqual(self.state(workflow, ident), ('blocked', 'publish_failed'))
        self.assertIs(self.evidence(workflow)['uncertain_effects'], True)

    def test_owner_push_on_top_of_john_counts_as_deployed(self):
        self.write(self.work, 'docs/john.md', 'john\n')
        john = self.save(self.work, push=True)
        self.git(self.owner, 'pull', '-q', 'origin', 'main')
        self.write(self.owner, 'docs/owner.md', 'owner\n')
        later = self.save(self.owner, push=True)
        proof = {'local_sha': john, 'baseline_sha': self.base, 'verified_at': 0}
        for live, expected in ((later, True), (self.base, False)):
            (self.root / 'active-release.json').write_text(json.dumps({'sha': live}))
            with self.subTest(live=live), patch('john.workflow_verify.release_healthy',
                                                side_effect=lambda home, sha, since=0: sha == live):
                self.assertEqual(supervisor.deployed(self.root / 'home', self.task.parent,
                                                     {'task_id': 't_1'}, proof), expected)

    def test_pending_baseline_survives_remote_outage_then_resumes(self):
        workflow, ident = self.candidate()
        with patch('john.workflow_verify.release_healthy', side_effect=[False, True]), \
                patch('john.workflow_verify.git', side_effect=OSError), \
                patch.object(supervisor, 'publish', return_value={
                    'remote_main_sha': self.evidence(workflow)['local_sha']}) as push:
            supervisor.release_tick(workflow, self.root, self.task.parent)
            push.assert_not_called()
            self.assertEqual(self.state(workflow, ident)[0], 'approved')
            supervisor.release_tick(workflow, self.root, self.task.parent)
            push.assert_called_once()
            self.assertEqual(self.state(workflow, ident)[0], 'deploying')

    def test_network_retry_schedule_and_milestones(self):
        workflow, ident = self.candidate()
        self.assertIn('lolos audit', self.notices(workflow))
        self.assertEqual(self.notices(workflow), '')
        now = workflow.clock()
        workflow.clock = lambda: now
        error = supervisor.PrePushError('network_transient', 'secret=private')
        with patch.object(supervisor, 'publish', side_effect=error) as push, \
                patch('john.workflow_verify.release_healthy', return_value=True):
            for count, delay in enumerate((120, 600), 1):
                supervisor.release_tick(workflow, self.root, self.task.parent)
                self.assertEqual(self.state(workflow, ident), ('blocked', 'network_retry_pending'))
                proof = self.evidence(workflow)
                self.assertEqual(proof['network_retry_at'], now + delay)
                self.assertEqual(proof['network_retries'], count)
                self.assertNotIn('private', json.dumps(proof))
                notice = self.notices(workflow)
                self.assertEqual('2 menit' in notice, count == 1)
                self.assertNotIn('private', notice)
                now += delay - 1
                supervisor.release_tick(workflow, self.root, self.task.parent)
                self.assertEqual(push.call_count, count)
                now += 1
            supervisor.release_tick(workflow, self.root, self.task.parent)
            supervisor.release_tick(workflow, self.root, self.task.parent)
            self.assertEqual(push.call_count, 3)
        self.assertEqual(self.state(workflow, ident), ('blocked', 'publish_failed'))
        self.assertIn('2 kali', self.notices(workflow))
        self.assertEqual(self.notices(workflow), '')

    def test_remote_network_error_only_before_push(self):
        workflow, ident = self.candidate()
        self.publishing(lambda: 'exit 0')
        from john import workflow_verify as verifier
        dns = 'ssh: Could not resolve hostname github.com: Temporary failure in name resolution'
        for msg in ('Permission denied (publickey)', 'AssertionError: ' + dns, 'secret_guard failed'):
            self.assertFalse(verifier.transient_remote_error(msg))
        self.assertTrue(verifier.transient_remote_error(dns))
        with patch.object(verifier, 'git', side_effect=verifier.NetworkTransient):
            supervisor.release_tick(workflow, self.root, self.task.parent)
        self.assertEqual(self.state(workflow, ident)[1], 'network_retry_pending')
        now = workflow.clock() + 121
        workflow.clock = lambda: now
        supervisor.release_tick(workflow, self.root, self.task.parent)
        self.assertEqual(self.state(workflow, ident)[0], 'deploying')
        self.assertIn('deploy', self.notices(workflow))
        self.assertEqual(self.notices(workflow), '')

    def test_verification_dns_retry_survives_restart_and_shares_publish_budget(self):
        from john.workflow import Workflow
        from john import workflow_verify as verifier
        workflow, ident, row = self.job()
        checks = self.passing()
        with workflow.transaction():
            workflow.transition(row, 'running', 'independent_verification')
        self.assertIn('mulai periksa', self.notices(workflow))
        self.assertEqual(self.notices(workflow), '')
        with patch.object(verifier, 'git', side_effect=verifier.NetworkTransient):
            self.settle(workflow, workflow._head())
        checks.assert_not_called()
        due = self.evidence(workflow)['network_retry_at']
        reopened = Workflow(self.root / 'workflow.db', clock=lambda: due)
        self.addCleanup(reopened.close)
        with patch.object(verifier, 'release_healthy', return_value=True), \
                patch.object(supervisor, 'publish', side_effect=supervisor.PrePushError('network_transient', '')):
            supervisor.release_tick(reopened, self.root, self.task.parent)
        checks.assert_called_once()
        self.assertEqual(self.evidence(reopened)['network_retry_at'], due + 600)
        self.assertEqual(self.evidence(reopened)['network_retries'], 2)

    def test_network_failure_on_push_readback_never_replays(self):
        from john import workflow_verify as verifier
        workflow, ident = self.candidate()
        self.publishing(lambda: 'exit 0')
        with patch.object(verifier, 'git', side_effect=[self.base + ' refs/heads/main', verifier.NetworkTransient]):
            supervisor.release_tick(workflow, self.root, self.task.parent)
        self.assertEqual(self.remote_main(), self.evidence(workflow)['local_sha'])
        self.assertTrue(self.evidence(workflow)['uncertain_effects'])
        self.assertEqual(self.state(workflow, ident), ('blocked', 'publish_failed'))
        with patch.object(supervisor, 'publish') as push:
            supervisor.release_tick(workflow, self.root, self.task.parent)
            push.assert_not_called()

    def test_failed_assertion_is_not_retried_when_final_lookup_fails(self):
        from john import workflow_verify as verifier
        workflow, ident, row = self.job()
        self.enterContext(patch.object(supervisor, 'validate_candidate'))
        real = verifier.git
        def lookup(work, *args):
            if args[0] == 'ls-remote' and checks.called:
                raise verifier.NetworkTransient()
            return real(work, *args)
        with patch.object(verifier, 'git', side_effect=lookup), \
                patch.object(verifier, 'run_checks', return_value=[{'exit': 1}, {'exit': 0}]) as checks:
            self.settle(workflow, row)
        checks.assert_called_once()
        self.assertEqual(self.state(workflow, ident)[0], 'blocked')
        self.assertNotIn('network_retry_at', self.evidence(workflow))

    def test_auth_failure_does_not_schedule_retry(self):
        workflow, ident = self.candidate()
        self.publishing(lambda: 'exit 0')
        with patch('john.workflow_verify.git', side_effect=RuntimeError('Permission denied (publickey)')):
            supervisor.release_tick(workflow, self.root, self.task.parent)
        self.assertEqual(self.state(workflow, ident), ('blocked', 'publish_failed'))
        self.assertNotIn('network_retry_at', self.evidence(workflow))
        self.assertNotIn('publickey', self.notices(workflow))

    def test_hook_failure_keeps_only_safe_reason(self):
        workflow, ident = self.candidate()
        error = supervisor.PrePushError('pre_push_hook_failed', 'private hook output')
        with patch('john.workflow_verify.release_healthy', return_value=True), \
                patch.object(supervisor, 'publish', side_effect=error):
            supervisor.release_tick(workflow, self.root, self.task.parent)
        proof = self.evidence(workflow)
        self.assertNotIn('private hook output', json.dumps(proof))
        self.assertEqual(proof['publish_error_code'], 'pre_push_hook_failed')
        self.assertFalse(proof['uncertain_effects'])
        self.assertIn('pemeriksaan sebelum push gagal', self.notices(workflow))

    def test_waits_while_owner_release_is_deploying(self):
        workflow, ident, row = self.job()
        self.passing()
        self.settle(workflow, row)
        unhealthy = supervisor.PrePushError('release_unhealthy', 'not live')
        with patch('john.workflow_verify.release_healthy', return_value=False), \
                patch.object(supervisor, 'publish', side_effect=unhealthy) as push:
            supervisor.release_tick(workflow, self.root, self.task.parent)
            push.assert_not_called()
            self.assertEqual(self.state(workflow, ident)[0], 'approved')
            with workflow.transaction():
                workflow.db.execute('UPDATE john_workflow SET updated=updated-1900')
            supervisor.release_tick(workflow, self.root, self.task.parent)
            push.assert_called_once()
        self.assertEqual(self.state(workflow, ident), ('blocked', 'publish_failed'))

        self.assertEqual(self.evidence(workflow)['publish_error_code'], 'release_unhealthy')
        self.assertIn('rilis sebelumnya belum aktif atau sehat di VPS', self.notices(workflow))

    def test_drift_is_reported_before_release_health(self):
        sha, base = 'a' * 40, 'b' * 40
        proof = {'local_sha': sha, 'baseline_sha': base}
        row = {'task_id': 't_1', 'origin': 'owner', 'steering': '[]', 'token': 'fixture', 'evidence': json.dumps(proof)}
        proof['john_audit'] = {'approved': True, 'binding': supervisor.approval_binding(row, proof)}
        row['evidence'] = json.dumps(proof)
        with patch.object(supervisor, 'validate_candidate', return_value=[base, sha]), \
                patch.object(supervisor, 'command'), patch.object(supervisor.os, 'access', return_value=True), \
                patch('john.workflow_verify.git', return_value='c' * 40 + '\trefs/heads/main'), \
                patch('john.workflow_verify.release_healthy', return_value=False), \
                self.assertRaises(supervisor.PrePushError) as caught:
            supervisor.publish(self.root, self.root, row)
        self.assertEqual(caught.exception.code, 'main_drifted')

    def test_secret_in_candidate_blocks_the_gate(self):
        self.git(self.work, 'remote', 'set-url', 'origin', gate.REPOSITORY)
        self.write(self.work, 'docs/bad.md', 'ghp_' + 'Z' * 24 + '\n')
        self.save(self.work)
        with self.assertRaisesRegex(RuntimeError, 'Secret or risky file'):
            gate.validate(self.work)

    def rejected(self, message, limit=3):
        workflow, ident, row = self.job()
        (self.work / '.git/john-hooks').mkdir()
        (self.task / 'events-1.jsonl').write_text('{}')
        failure = subprocess.CalledProcessError(1, ['validate'], stderr=message)
        with patch.object(supervisor, 'validate_candidate', side_effect=failure), \
                patch('john.workflow_verify.run_checks') as checks:
            supervisor.automatic_settle(workflow, self.root, self.task.parent, row, {'max_attempts': limit})
            checks.assert_not_called()
        return self.state(workflow, ident)[0], self.evidence(workflow)

    def test_validation_retry_reports_only_location(self):
        finding = 'generic_secret:docs/john.md:17'
        state, proof = self.rejected('Traceback /private/path\nRuntimeError: Secret or risky file detected in self-update diff: ' + finding)
        self.assertEqual(state, 'queued')
        self.assertTrue(proof['safe_local_retry'])
        self.assertFalse(proof['uncertain_effects'])
        self.assertEqual(proof['validation_error'], finding)
        for name in ('revision.md', 'verify-failure.log'):
            log = (self.task / name).read_text()
            self.assertIn(finding, log)
            self.assertNotIn('/private', log)

    def test_frozen_rejection_cannot_retry(self):
        state, proof = self.rejected('Invalid or frozen repository entry: native/host/PERSONALITY.md')
        self.assertEqual(state, 'blocked')
        self.assertEqual(proof['blocker'], 'validation_forbidden')

    def test_validation_budget(self):
        state, proof = self.rejected('Add a new regression test for this code change.', 1)
        self.assertEqual(state, 'blocked')
        self.assertFalse(proof['safe_local_retry'])

    def test_transient_auditor_does_not_repeat_tests(self):
        workflow, ident, row = self.job()
        checks = self.passing()
        from john.workflow_audit import AuditTransient, audit
        supervisor.validate_candidate.side_effect = lambda home, work: [self.base, self.git(work, 'rev-parse', 'HEAD')]
        audit.side_effect = [AuditTransient(), {'approved': True, 'summary': 'ok', 'digest': 'abc'}]
        self.settle(workflow, row)
        self.assertEqual(self.state(workflow, ident), ('approved', 'john_audited'))
        self.settle(workflow, row)
        supervisor.retry_audits(workflow, self.root, self.task.parent, {})
        self.assertEqual(audit.call_count, 2)
        checks.assert_called_once()

    def test_repaired_head_does_not_publish_rejected_parent(self):
        workflow, ident, row = self.job()
        (self.work / '.git/john-hooks').mkdir()
        (self.task / 'events-1.jsonl').write_text('{}')
        self.write(self.work, 'docs/john.md', 'first\n' + 'ghp_' + 'J' * 24 + '\n')
        with patch.object(gate, 'REPOSITORY', str(self.remote)), patch.object(gate, 'check_host_policy'), \
                patch.object(supervisor, 'validate_candidate', side_effect=lambda home, work: gate.validate(work)):
            self.settle(workflow, row)
            self.assertEqual(self.evidence(workflow)['validation_error'], 'github_token:docs/john.md:2')
            rejected = self.git(self.work, 'rev-parse', 'HEAD')
            self.assertEqual(self.state(workflow, ident)[0], 'queued')
            row = workflow.claim()
            (self.task / f"worker-ok-{row['attempt']}").touch()
            self.write(self.work, 'docs/john.md', 'fixed\n')
            with patch('john.workflow_verify.run_checks', return_value=[{'exit': 0}, {'exit': 0}]), \
                    patch('john.workflow_audit.audit', return_value={'approved': True, 'digest': 'abc'}):
                self.settle(workflow, row)
            self.assertEqual(self.state(workflow, ident), ('approved', 'john_audited'))
            self.assertEqual(self.git(self.work, 'rev-parse', 'HEAD^'), self.base)
            self.assertEqual(self.git(self.work, 'rev-parse', 'refs/john-rejected/' + rejected), rejected)

    def test_deleted_credential_in_intermediate_commit_remains_blocked(self):
        self.git(self.work, 'remote', 'set-url', 'origin', gate.REPOSITORY)
        self.write(self.work, 'docs/bad.md', 'ghp_' + 'Z' * 24 + '\n')
        self.save(self.work)
        self.write(self.work, 'docs/bad.md', 'fixed\n')
        self.save(self.work)
        with self.assertRaisesRegex(RuntimeError, 'intermediate'):
            gate.validate(self.work)

    def test_transient_gate_uses_verification_budget(self):
        state, proof = self.rejected('Validation temporarily unavailable.')
        self.assertEqual(state, 'blocked')
        self.assertEqual(proof['audit_problem'], 'verifier')
        self.assertFalse(proof['safe_local_retry'])

    def test_sensitive_diff_defers_auditor_outage(self):
        workflow, ident, row = self.job()
        self.write(self.work, 'docs/auth.md', 'sensitive\n')
        self.passing()
        from john.workflow_audit import AuditTransient, audit
        supervisor.validate_candidate.side_effect = lambda home, work: [self.base, self.git(work, 'rev-parse', 'HEAD')]
        audit.side_effect = AuditTransient()
        self.settle(workflow, row)
        self.assertEqual(self.state(workflow, ident), ('blocked', 'audit_retry_pending'))
        audit.assert_called_once()

    def test_unknown_failure_does_not_echo_stderr_or_invent_effects(self):
        state, proof = self.rejected('Traceback /home/private/file\n' + 'ghp_' + 'A' * 24)
        self.assertEqual(state, 'blocked')
        self.assertFalse(proof['uncertain_effects'])
        self.assertFalse(proof['safe_local_retry'])
        self.assertEqual(proof['blocker'], 'validation_unknown')
        self.assertNotIn('ghp_', json.dumps(proof))
        self.assertNotIn('/home/', (self.task / 'verify-failure.log').read_text())
