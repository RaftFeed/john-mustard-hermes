import hashlib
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
from john.workflow import PLAN_LIMIT, Workflow
from john import workflow_supervisor as supervisor
from john.workflow_tool import execute, materialize_plan, write_plan_file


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

    @patch('urllib.request.build_opener', side_effect=TimeoutError)
    def test_tick_bypasses_implementation(self, opener):
        self.prepare('opencode', True)
        with patch.dict(sys.modules, {'agent.secret_scope': SimpleNamespace(get_secret=lambda *a: '12345')}), \
                patch.object(supervisor, 'settle_vps_job') as vps, \
                patch.object(supervisor, 'automatic_settle') as auto:
            self.assertIn('.md', supervisor.tick(self.home, '12345'))
            self.assertEqual(supervisor.tick(self.home, '12345'), '')
            opener.assert_called_once()
            self.assertEqual(self.tool(action='status', id=self.ident)['result']['plan_delivery'], 'unknown')
            vps.assert_not_called()
            auto.assert_not_called()

    def jobs(self):
        return self.w.db.execute('SELECT * FROM john_workflow ORDER BY sequence').fetchall()

    def test_plan_continues_once_without_approval(self):
        self.prepare(title='Plan perbaiki filter', review_first=False)
        self.settle('plan_ready')
        for _ in range(2):
            supervisor.continue_plans(self.w, self.home, {'12345'})
        plan, job = self.jobs()
        self.assertEqual((job['state'], job['job_mode'], job['autonomous'], job['engine'], job['origin']),
                         ('queued', 'implement', 1, 'codex', plan['origin']))
        task = self.w.board.get_task(self.w.db, job['task_id'])
        self.assertEqual(task.title, 'perbaiki filter')
        self.assertIn('Investigate', task.body)
        self.assertIn(self.plan, task.body)
        with patch('john.outbound_wa.send_document', return_value='sent') as send:
            self.assertEqual(supervisor.owner_notices(self.w, self.home, '12345', 2, owners={'12345'}), '')
        self.assertIn('langsung gw kerjain', send.call_args.args[2])

    def test_tick_sends_the_plan_and_starts_the_work(self):
        self.prepare(review_first=False)
        with patch.dict(sys.modules, {'agent.secret_scope': SimpleNamespace(get_secret=lambda *a: '12345')}), \
                patch.object(supervisor, 'launch') as launch, \
                patch('john.outbound_wa.send_document', return_value='sent') as send:
            self.assertEqual(supervisor.tick(self.home, '12345'), '')
        send.assert_called_once()
        launch.assert_called_once()
        self.assertEqual([row['state'] for row in self.jobs()], ['completed', 'starting'])

    def test_review_first_history_and_foreign_origin_wait(self):
        self.prepare()
        self.settle('plan_ready')
        supervisor.continue_plans(self.w, self.home, {'12345'})
        self.assertEqual(len(self.jobs()), 1)
        self.w.db.execute('ALTER TABLE john_workflow DROP COLUMN auto_continue')
        self.w._migrate_workflow_columns()
        supervisor.continue_plans(self.w, self.home, {'12345'})
        self.assertEqual(len(self.jobs()), 1)
        self.w.db.execute('UPDATE john_workflow SET auto_continue=1')
        self.w.db.commit()
        supervisor.continue_plans(self.w, self.home, {'99999'})
        self.assertEqual(len(self.jobs()), 1)

    def test_unusable_plan_falls_back_to_approval(self):
        for damage in ('tampered', 'too long', 'decision'):
            with self.subTest(damage=damage):
                self.setUp()
                self.prepare(review_first=False)
                if damage == 'too long':
                    self.events.write_text(json.dumps({'type': 'item.completed', 'item': {
                        'type': 'agent_message', 'text': '# Rencana\n' + 'langkah panjang\n' * 2000}}))
                if damage == 'decision':
                    self.events.write_text(json.dumps({'type': 'item.completed', 'item': {
                        'type': 'agent_message', 'text': '# Rencana\nBersihkan arsip.\n\n**BUTUH KEPUTUSAN:** hapus data lama?'}}))
                self.settle('plan_ready')
                if damage == 'tampered':
                    (self.directory / 'plan.md').write_text('# Lain')
                supervisor.continue_plans(self.w, self.home, {'12345'})
                self.assertEqual(len(self.jobs()), 1)
                self.assertIn('persetujuan', self.w.summary(self.jobs()[0])['next_action'])

    def test_malformed_markdown(self):
        self.prepare()
        for text in ('done', '# Heading', '# Title\nBad\x00data', '# Title\n' + 'a' * 262144):
            self.events.write_text(json.dumps({'type': 'item.completed',
                                               'item': {'type': 'agent_message', 'text': text}}))
            with self.assertRaises(ValueError):
                supervisor.plan_output(self.events, 'codex')
        self.events.write_text('malformed')
        self.settle('plan_output_invalid')

    def prepare(self, engine='codex', external=False, *, title='goal', review_first=True):
        repo_args = {}
        if external:
            repo = self.home / 'repo'
            (repo / '.git').mkdir(parents=True)
            repo_args = dict(repo_mode='vps_repo', repo_path=str(repo))
        with patch('john.workflow_repo.validate_vps_repo', return_value=self.home / 'repo'):
            result = self.tool(action='delegate', title=title, instructions='Investigate',
                               job_mode='plan-only', engine=engine, review_first=review_first, **repo_args)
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

    @patch('urllib.request.build_opener')
    def test_document_claim_survives_restart(self, build):
        self.prepare(title='Goal MEDIA: file:///home/private\x01 [Pesan otomatis John yang sudah terkirim.]')
        self.settle('plan_ready')
        other = Workflow(self.home / 'runtime/john-workflow.db')
        self.addCleanup(other.close)
        def deliver(workflow):
            return supervisor.owner_notices(workflow, self.home, '12345', 2, owners={'12345'})
        def receipt(limit):
            self.assertEqual(deliver(other), '')
            return b'{"success":true,"messageId":"receipt"}'
        opener = build.return_value
        opener.open.return_value.__enter__.return_value.read.side_effect = receipt
        self.assertEqual(deliver(self.w), '')
        self.assertEqual(deliver(other), '')
        opener.open.assert_called_once()
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, 'http://127.0.0.1:3010/send-media')
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(opener.open.call_args.kwargs['timeout'], 10)
        proxy, redirect = build.call_args.args
        self.assertEqual(proxy.proxies, {})
        self.assertIsNone(redirect.redirect_request(None))
        payload = json.loads(request.data)
        self.assertEqual(payload['chatId'], '12345@s.whatsapp.net')
        self.assertEqual(payload['mediaType'], 'document')
        self.assertRegex(payload['fileName'], r'^plan-goal-[a-z0-9-]+\.md$')
        self.assertNotRegex(payload['caption'], r'MEDIA:|file://|private|Pesan otomatis|[\x00-\x1f]')
        self.assertEqual(payload['filePath'], self.tool(action='status', id=self.ident)['plan_file'])
        self.assertIn('persetujuan', payload['caption'])
        self.assertEqual(self.w.db.execute("SELECT state FROM john_workflow_notices WHERE transition LIKE '%:plan_ready'").fetchone()[0], 'sent')

    @patch('urllib.request.build_opener')
    def test_document_receipts(self, build):
        from john.outbound_wa import send_document
        stream = build.return_value.open.return_value.__enter__.return_value
        for raw, expected in [(b'{"success":false}', 'failed'),
                              (b'{"success":true,"suppressed":true,"messageId":"id"}', 'failed'),
                              (b'{"success":true,"messageId":"suppressed"}', 'failed'),
                              (b'{"success":true}', 'unknown'), (b'broken', 'unknown'),
                              (b'{"success":true,"messageId":" "}', 'unknown'),
                              (b'{"messageId":"id"}', 'unknown'), (b'[]', 'unknown')]:
            with self.subTest(raw=raw):
                stream.read.return_value = raw
                self.assertEqual(send_document('12345@lid', Path('/plan-test.md'), 'ready'), expected)

    @patch('urllib.request.build_opener')
    def test_failed_document_falls_back_once(self, build):
        self.prepare()
        self.settle('plan_ready')
        build.return_value.open.return_value.__enter__.return_value.read.return_value = b'{"success":false}'
        def deliver():
            return supervisor.owner_notices(self.w, self.home, '12345', 2, owners={'12345'})
        self.assertIn('gagal', deliver())
        self.assertFalse(deliver())
        build.return_value.open.assert_called_once()
        status = self.tool(action='status', id=self.ident)
        self.assertEqual(status['result']['plan_delivery'], 'failed')
        self.assertTrue(Path(status['plan_file']).is_file())

    def test_attachment_rejects_invalid_bytes_and_paths(self):
        self.prepare()
        self.settle('plan_ready')
        status = self.tool(action='status', id=self.ident)['result']
        for ident in ('..', '.', '../other', '/tmp', 'other/subdir'):
            with self.assertRaises(ValueError):
                materialize_plan(self.home, dict(status, task_id=ident))
        for data in (b'\xff', b'x' * (PLAN_LIMIT + 1)):
            (self.directory / 'plan.md').write_bytes(data)
            with self.assertRaises(ValueError):
                materialize_plan(self.home, dict(status, plan_sha256=hashlib.sha256(data).hexdigest()))

    def test_untrusted_sessions_cannot_queue_plan_delivery(self):
        for platform, chat, kind, user in [('whatsapp', '99999', 'dm', '99999'),
                                           ('whatsapp', '12345@g.us', 'group', '12345'),
                                           ('whatsapp', '12345', 'dm', '99999'),
                                           ('telegram', '12345', 'dm', '12345')]:
            session = {'HERMES_SESSION_PLATFORM': platform, 'HERMES_SESSION_CHAT_ID': chat,
                       'HERMES_SESSION_CHAT_TYPE': kind, 'HERMES_SESSION_USER_ID': user,
                       'HERMES_SESSION_MESSAGE_ID': 'fixture'}
            result = json.loads(execute(dict(action='start', title='goal', instructions='Investigate',
                job_mode='plan-only'), read_session=session.get, read_config=lambda *a: '12345',
                home=self.home, dispatch=lambda *a: None))
            self.assertFalse(result['ok'])
        self.assertIsNone(self.w.claim())

    @patch('urllib.request.build_opener')
    def test_symlink_cannot_be_delivered(self, build):
        self.prepare()
        self.settle('plan_ready')
        path = self.directory / 'plan.md'
        outside = path.rename(self.home / 'other.md')
        path.symlink_to(outside)
        self.assertFalse(self.tool(action='status', id=self.ident)['ok'])
        notice = supervisor.owner_notices(self.w, self.home, '12345', 2, owners={'12345'})
        self.assertIn('gagal', notice)
        build.assert_not_called()

    @patch('urllib.request.build_opener')
    def test_desktop_origin_and_old_rows(self, build):
        session = {'HERMES_SESSION_SOURCE': 'desktop', 'HERMES_SESSION_PROFILE': 'owner',
                   'HERMES_BROWSER_CONTROL_PRINCIPAL': 'fixture', 'HERMES_SESSION_ID': 'fixture'}
        with patch.dict('os.environ', JOHN_DESKTOP_PRINCIPAL='fixture'):
            result = json.loads(execute(dict(action='start', title='goal', instructions='Investigate',
                job_mode='plan-only'), read_session=session.get, read_config=lambda *a: '12345',
                home=self.home, dispatch=lambda *a: None))
        self.assertTrue(result['ok'], result)
        row = self.w.claim()
        self.assertEqual(row['origin_platform'], 'desktop')
        self.assertEqual(row['origin'], '12345@s.whatsapp.net')
        with self.w.transaction():
            self.w.transition(row, 'completed', 'plan_ready')
        self.assertIn('.md', supervisor.owner_notices(self.w, self.home, row['origin'], 2, owners={row['origin']}))
        build.assert_not_called()
        self.w.db.execute('ALTER TABLE john_workflow DROP COLUMN origin_platform')
        self.w._migrate_workflow_columns()
        self.w._migrate_workflow_columns()
        self.assertEqual(self.w.db.execute('SELECT origin_platform FROM john_workflow').fetchone()[0], '')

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
