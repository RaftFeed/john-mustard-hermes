import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import upstream
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.identity import Caller
from john.workflow import Workflow
from john import workflow_supervisor as supervisor
from john.workflow_tool import execute, write_plan_file


class PlanOnlyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / 'runtime/engineering'
        self.w = Workflow(self.home / 'runtime/john-workflow.db')
        self.addCleanup(self.w.close)
        self.owner = Caller('12345', ('12345',), True)

    def tool(self, user='12345', **args):
        session = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_ID': user,
                   'HERMES_SESSION_CHAT_TYPE': 'dm', 'HERMES_SESSION_USER_ID': user,
                   'HERMES_SESSION_MESSAGE_ID': 'fixture-message'}
        return json.loads(execute(args, read_session=session.get,
            read_config=lambda key, default='': '12345', home=self.home, dispatch=lambda *a: None))

    def test_explicit_only(self):
        for extra in ({'job_mode': 'other'}, {'job_mode': 'plan-only', 'judge': True},
                      {'job_mode': 'plan-only', 'test_cmd': 'pytest'}):
            self.assertFalse(self.tool(action='delegate', title='goal', instructions='plan-only', **extra)['ok'])
        result = self.tool(action='start', title='goal', instructions='plan-only')
        self.assertEqual(result['result']['job_mode'], 'implement')

    def test_implement_without_changes_is_not_a_plan(self):
        self.w.enqueue(self.owner, 'normal', 'plan-only', 'plan-only', autonomous=True)
        row = self.w.claim()
        proof = {'blocker': 'no_verified_change', 'uncertain_effects': False, 'worker_stopped': True}
        with patch('john.workflow_verify.verify', return_value=proof):
            supervisor.automatic_settle(self.w, self.home, self.root, row, {'max_attempts': 1})
        current = self.w.owned(self.owner, row['task_id'])
        self.assertEqual(current['state'], 'blocked')
        self.assertEqual(json.loads(current['evidence'])['blocker'], 'no_verified_change')

    def test_migration_preserves_history(self):
        row = self.w.enqueue(self.owner, 'old', 'plan-only', 'plan-only')
        self.w.db.execute('ALTER TABLE john_workflow DROP COLUMN job_mode')
        self.w.db.commit()
        self.assertEqual(self.tool(action='status', id=row['task_id'])['result']['job_mode'], 'implement')
        self.w._migrate_workflow_columns()
        self.w._migrate_workflow_columns()
        self.assertEqual(self.w.claim()['job_mode'], 'implement')

    def test_tick_bypasses_implementation(self):
        self.prepare('opencode', True)
        with patch.dict(sys.modules, {'agent.secret_scope': SimpleNamespace(get_secret=lambda *a: '12345')}), \
                patch.object(supervisor, 'settle_vps_job') as vps, \
                patch.object(supervisor, 'automatic_settle') as auto:
            self.assertIn('.md', supervisor.tick(self.home, '12345'))
            self.assertEqual(supervisor.tick(self.home, '12345'), '')
            vps.assert_not_called()
            auto.assert_not_called()

    def test_malformed_markdown(self):
        self.prepare()
        for text in ('done', '# Heading', '# Title\nBad\x00data', '# Title\n' + 'a' * 262144):
            self.events.write_text(json.dumps({'type': 'item.completed',
                                               'item': {'type': 'agent_message', 'text': text}}))
            with self.assertRaises(ValueError):
                supervisor.plan_output(self.events, 'codex')
        self.events.write_text('malformed')
        self.settle('plan_output_invalid')

    def prepare(self, engine='codex', external=False):
        repo_args = {}
        if external:
            repo = self.home / 'repo'
            (repo / '.git').mkdir(parents=True)
            repo_args = dict(repo_mode='vps_repo', repo_path=str(repo))
        with patch('john.workflow_repo.validate_vps_repo', return_value=self.home / 'repo'):
            result = self.tool(action='delegate', title='goal', instructions='Investigate',
                               job_mode='plan-only', engine=engine, **repo_args)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['result']['test_cmd'], '')
        row = self.w.claim()
        row['body'] = 'Investigate'
        self.ident = row['task_id']
        self.directory = self.root / self.ident
        if not external:
            repo = self.directory / 'worktree'
            repo.mkdir(parents=True)
        self.repo = repo
        self.row = row
        self.events = self.directory / 'events-1.jsonl'
        (self.home / '.local/bin').mkdir(parents=True)
        (self.home / '.local/bin' / engine).touch()
        (self.home / '.codex').mkdir()
        (self.home / '.codex/auth.json').write_text('{}')
        settings = supervisor.policy(self.home)
        def git(path, *args):
            if '--show-toplevel' in args:
                return str(repo)
            if 'HEAD' in args:
                return 'a' * 40
            return 'changed' if (repo / 'changed').exists() else ''
        mock = patch('john.workflow_audit._git', side_effect=git)
        mock.start()
        self.addCleanup(mock.stop)
        def command(argv, **kwargs):
            if 'get-url' in argv:
                return 'git@github.com:RaftFeed/john-mustard-hermes.git'
            if 'models' in argv:
                return settings['worker_agy_model'] if engine == 'agy' else settings['worker_models'][0]
            return ''
        with patch.object(Path, 'home', return_value=self.home), patch(
                'john.workflow_verify.git_environment', return_value={}), patch.object(
                supervisor, 'command', side_effect=command) as calls:
            supervisor.launch(self.home, self.root, row, settings)
        self.assertIn('--plan-only', calls.call_args.args[0])
        self.assertNotIn('Implement attached', ' '.join(calls.call_args.args[0]))
        prompt = (self.directory / 'task.md').read_text()
        self.assertIn('plan-only', prompt)
        self.assertNotIn('npm test', prompt)
        self.assertNotIn('Prepare a patch', prompt)
        self.marker = self.directory / 'worker-ok-1'
        self.marker.touch()
        self.plan = '# Rencana\n- Periksa kontrak dan tambahkan tes.'
        event = {'codex': {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': self.plan}},
                 'agy': {'event': 'result', 'result': {'status': 'SUCCESS', 'response': self.plan}},
                 'opencode': {'type': 'text', 'part': {'text': self.plan}}}[engine]
        self.events.write_text(json.dumps(event))

    def settle(self, stage):
        supervisor.settle_plan_job(self.w, self.home, self.root, self.row, {})
        status = self.w.summary(self.w.owned(self.owner, self.ident))
        self.assertEqual(status['stage'], stage)
        self.assertEqual(status['state'], 'completed' if stage == 'plan_ready' else 'blocked')
        self.assertFalse(any(status['evidence'][key] for key in ('tests', 'commit', 'push', 'deploy')))

    def test_status_attachment_name(self):
        self.prepare()
        self.settle('plan_ready')
        fallback = self.ident.replace('_', '-')
        for title, slug in [('Outbound WhatsApp Messaging Tool', 'outbound-whatsapp-messaging-tool'),
                            ('[plan-only] Plan Plan-only: Toggle', 'toggle'),
                            ('Plan QA', 'qa'), ('', fallback), ('!!!', fallback),
                            (r'../../Folder\..\Test', 'folder-test'), ('X' * 90, 'x' * 56)]:
            with self.subTest(title=title):
                self.w.db.execute('UPDATE tasks SET title=? WHERE id=?', (title, self.ident))
                self.w.db.commit()
                result = self.tool(action='status', id=self.ident)
                self.assertEqual(Path(result['plan_file']), self.home / 'cache/scratch' / f'plan-{slug}.md')

    def test_attachment_skips_existing_symlink(self):
        scratch = self.home / 'cache/scratch'
        scratch.mkdir(parents=True)
        outside = self.home / 'outside.md'
        outside.write_text('# Original')
        (scratch / 'plan-shared.md').symlink_to(outside)
        path = Path(write_plan_file(self.home, 't_first', '# Original', title='Shared'))
        self.assertEqual(path, scratch / 'plan-shared-2.md')
        self.assertTrue((scratch / 'plan-shared.md').is_symlink())

    def test_same_title_preserves_both_plans(self):
        def attachment(ident, text):
            return Path(write_plan_file(self.home, ident, text, title='Shared'))

        first = attachment('t_first', '# First')
        second = attachment('t_second', '# Second')
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_text(), '# First')
        self.assertEqual(second.read_text(), '# Second')
        self.assertEqual(attachment('t_second', '# Second'), second)

    def test_ready_attachment_and_replay(self):
        self.prepare()
        self.settle('plan_ready')
        self.events.write_text('invalid')
        self.settle('plan_ready')
        args = dict(action='status', id=self.ident)
        self.assertFalse(self.tool(user='99999', **args)['ok'])
        result = self.tool(**args)
        path = Path(result['plan_file'])
        self.assertEqual(path.parent, self.home / 'cache/scratch')
        self.assertEqual(path.read_text().strip(), self.plan)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('plan_file', self.tool(action='status', recent=True))
        (self.directory / 'plan.md').write_text('tampered')
        self.assertFalse(self.tool(**args)['ok'])
        notice = supervisor.owner_notices(self.w, self.home, self.owner.chat_id, 2)
        self.assertIn('.md', notice)
        self.assertIn('persetujuan', notice)
        self.assertFalse(supervisor.owner_notices(self.w, self.home, self.owner.chat_id, 2))

    def test_vps_agy_recovery(self):
        self.prepare('agy', True)
        supervisor.recover(self.home)
        self.assertEqual(self.tool(action='status', id=self.ident)['result']['stage'], 'plan_ready')

    def test_opencode(self):
        self.prepare('opencode')
        self.settle('plan_ready')

    def test_missing(self):
        self.prepare()
        self.events.write_text('{"type":"turn.completed"}')
        self.settle('plan_output_missing')

    def test_failed(self):
        self.prepare()
        self.marker.unlink()
        self.settle('plan_worker_failed')

    def test_invalid(self):
        self.prepare('agy')
        with self.events.open('a') as stream:
            stream.write('\n{"event":"result","result":{"status":"ERROR"}}')
        self.settle('plan_output_invalid')

    def test_changed(self):
        self.prepare()
        (self.repo / 'changed').touch()
        self.settle('plan_workspace_changed')

    def test_steering_race(self):
        self.prepare()
        self.w.control(self.owner, self.ident, 'steer', 'new instructions')
        self.settle('plan_stale')
        self.assertFalse((self.directory / 'plan.md').exists())

    def test_write_failure(self):
        self.prepare()
        with patch('john.workflow.save_markdown', side_effect=OSError):
            self.settle('plan_artifact_failed')

    def test_read_only_mounts(self):
        sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
        import workflow_sandbox as sandbox
        task = self.home / 'task'
        work = task / 'repo'
        (work / '.git').mkdir(parents=True)
        (self.home / '.codex').mkdir()
        (self.home / '.codex/auth.json').write_text('{}')
        (self.home / '.gemini').mkdir()
        config = self.home / '.config/opencode/opencode.jsonc'
        config.parent.mkdir(parents=True)
        config.write_text('{"provider":{"9router":{}}}')
        for external in (True, False):
            for engine in ('codex', 'agy', 'opencode'):
                with self.subTest(engine=engine, external=external), patch.object(
                        Path, 'home', return_value=self.home), patch.object(subprocess, 'run') as run:
                    (task / 'task.md').touch()
                    if external:
                        sandbox.vps_worker(work, task, [engine], job_mode='plan-only')
                    else:
                        sandbox.worker(work, [engine], job_mode='plan-only')
                    argv = run.call_args.args[0]
                    mounts = [argv[i-1] for i, path in enumerate(argv) if path == str(work)
                              and argv[i-1] in ('--bind', '--ro-bind')]
                    self.assertEqual(mounts, ['--ro-bind'])
