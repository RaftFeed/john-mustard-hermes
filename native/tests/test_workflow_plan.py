"""Plan-first jobs: pre-flight scope, one plan approval, then run to the end."""

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from john import workflow_dm as dm
from john.identity import Caller
from john.workflow import PlanRejected, Workflow, text_sha
from john.workflow_scope import check_scope

ROOT = Path(__file__).parents[2]
SAMPLE = 'native/plugins/john/sample.py'
SAMPLE_TEST = 'native/tests/test_sample_feature.py'
SECTIONS = ('Tujuan', 'Contoh gagal', 'Hasil yang diharapkan', 'Dipertahankan', 'Berkas', 'Langkah',
            'Tes penerimaan', 'Risiko')
PLAN = '\n\n'.join(f'## {name}\n' + 'Isi rencana yang cukup rinci untuk ditinjau owner sebelum berjalan. ' * 3
                   for name in SECTIONS)


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, title TEXT, body TEXT)')
    return db


def create_task(db, *, title, body, **kwargs):
    ident = 't_' + str(1 + db.execute('SELECT count(*) FROM tasks').fetchone()[0])
    db.execute('INSERT INTO tasks VALUES (?, ?, ?)', (ident, title, body))
    return ident


def get_task(db, ident):
    return SimpleNamespace(**db.execute('SELECT * FROM tasks WHERE id=?', (ident,)).fetchone())


BOARD = {'hermes_cli': SimpleNamespace(kanban_db=SimpleNamespace(create_task=create_task, get_task=get_task)),
         'hermes_cli.kanban_db_connect': SimpleNamespace(connect=connect)}


class PlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.path = self.home / 'runtime/john-workflow.db'
        self.owner = Caller('12345', ('12345',), True)
        self.enterContext(patch.dict(sys.modules, BOARD))
        self.w = Workflow(self.path)
        self.addCleanup(self.w.close)
        self.proof = dict(local_sha='a' * 40, baseline_sha='b' * 40, remote_main_sha='b' * 40,
                          files=[SAMPLE, SAMPLE_TEST], tests=[{'exit': 0}, {'exit': 0}], dirty=False,
                          has_change=True, candidate_verified=True, worker_stopped=True,
                          uncertain_effects=False, blocker='main_not_pushed')

    def plan(self, key='m1', scope=SAMPLE + '\n' + SAMPLE_TEST, text=PLAN, **kwargs):
        return self.w.plan(self.owner, key, 'Tambah sample', text, scope, **kwargs)

    def approved(self, key='m1'):
        row = self.plan(key)
        self.w.approve_plan(self.owner, row['task_id'], text_sha(PLAN)[:12], 'wa-' + key)
        return row['task_id']

    def finished_worker(self, ident, files=None):
        claim = self.w.claim()
        self.assertEqual(claim['task_id'], ident)
        with self.w.transaction():
            self.w.transition(claim, 'blocked', 'worker_exit_verifying')
        proof = {**self.proof, 'files': files or self.proof['files']}
        self.w.reconcile(ident, proof)
        return claim, proof

    def state(self, ident):
        return self.w.owned(self.owner, ident)['state']

    def test_scope_names_every_reason_a_worker_would_be_stopped_later(self):
        reasons = {p['path']: p['reason'] for p in check_scope([
            'native/scripts/deploy_host.py', 'native/plugins/john/jobs.py', 'native/plugins/john/identity.py',
            'native/worker_skills/ponytail.md', '../etc/passwd', '/abs.py', 'skills/john-self-update/SKILL.md'], ROOT)}
        self.assertEqual(len(reasons), 7)
        self.assertIn('frozen', reasons['native/plugins/john/jobs.py'])
        self.assertIn('worker_skills', reasons['native/worker_skills/ponytail.md'])
        self.assertEqual(check_scope([SAMPLE, SAMPLE_TEST, 'docs/notes.md'], ROOT), [])
        self.assertTrue(check_scope([f'native/plugins/john/m{i}.py' for i in range(41)], ROOT))
        self.assertTrue(check_scope([], ROOT))

    def test_gate_and_preflight_share_one_allowlist(self):
        import self_update_gate
        from john import workflow_scope
        self.assertIs(self_update_gate.ALLOWED, workflow_scope.ALLOWED)
        self.assertIs(self_update_gate.BLOCKED_PREFIXES, workflow_scope.BLOCKED_PREFIXES)

    def test_rejected_plan_creates_nothing_and_says_why(self):
        with self.assertRaises(PlanRejected) as raised:
            self.plan(scope='native/scripts/deploy_host.py\n' + SAMPLE)
        self.assertEqual([p['path'] for p in raised.exception.problems], ['native/scripts/deploy_host.py'])
        with self.assertRaises(PlanRejected) as raised:
            self.plan(text='## Tujuan\nterlalu singkat')
        self.assertIn('kurang bagian', raised.exception.problems[0]['reason'])
        self.assertEqual(self.w.status(self.owner, recent=True), [])

    def test_plan_waits_for_owner_and_never_fences_the_queue(self):
        planned = self.plan()
        self.assertEqual(planned['state'], 'awaiting_plan')
        self.assertIsNone(self.w.claim())
        normal = self.w.enqueue(self.owner, 'other', 'Biasa', 'Tugas biasa')
        self.assertEqual(self.w.claim()['task_id'], normal['task_id'])
        summary = self.w.summary(self.w.owned(self.owner, planned['task_id']))
        self.assertIn(f"acc {planned['task_id']} {text_sha(PLAN)[:12]}", summary['next_action'])
        self.assertEqual(summary['plan_files'], [SAMPLE, SAMPLE_TEST])
        self.assertEqual(self.plan()['task_id'], planned['task_id'])  # Same transport message: no duplicate.

    def test_acc_needs_exact_plan_sha_message_and_is_single_use(self):
        ident = self.plan()['task_id']
        for sha, message in [('0' * 12, 'wa-1'), (text_sha(PLAN)[:12], ''), (text_sha(PLAN)[:12], None)]:
            with self.assertRaises(ValueError):
                self.w.approve_plan(self.owner, ident, sha, message)
        self.assertEqual(self.state(ident), 'awaiting_plan')
        self.w.approve_plan(self.owner, ident, text_sha(PLAN)[:12], 'wa-1')
        self.assertEqual(self.state(ident), 'queued')
        with self.assertRaises(ValueError):
            self.w.approve_plan(self.owner, ident, text_sha(PLAN)[:12], 'wa-1')
        with self.assertRaises(PermissionError):
            self.w.approve_plan(Caller('999', ('999',), False), ident, text_sha(PLAN)[:12], 'wa-2')

    def test_revision_before_acc_replaces_plan_and_voids_old_sha(self):
        ident = self.plan()['task_id']
        self.w.control(self.owner, ident, 'steer', 'Tambah satu kasus tepi')
        with self.assertRaises(ValueError):  # Steering changed the job: old plan is stale.
            self.w.approve_plan(self.owner, ident, text_sha(PLAN)[:12], 'wa-1')
        revised = PLAN + '\n\n## Catatan\nKasus tepi ditambahkan.'
        self.w.plan(self.owner, 'm2', 'Tambah sample', revised, SAMPLE, ident)
        with self.assertRaises(ValueError):
            self.w.approve_plan(self.owner, ident, text_sha(PLAN)[:12], 'wa-2')
        self.w.approve_plan(self.owner, ident, text_sha(revised)[:12], 'wa-3')
        self.assertEqual(self.w.board.get_task(self.w.db, ident).body, revised)
        with self.assertRaises(ValueError):
            self.w.plan(self.owner, 'm3', 'Tambah sample', revised, SAMPLE, ident)  # Already approved.

    def test_verified_candidate_inside_approved_plan_goes_straight_to_publish(self):
        ident = self.approved()
        claim, proof = self.finished_worker(ident)
        self.assertTrue(self.w.offer(claim, proof))
        self.assertEqual(self.state(ident), 'approved')
        notices = ' '.join(n['body'] for n in self.w.take_notices('12345'))
        self.assertNotIn('setujui t_', notices)  # No second command to type.
        published = self.w.take_approval()
        self.assertEqual(published['task_id'], ident)
        self.assertEqual(self.state(ident), 'publishing')

    def test_candidate_outside_plan_or_after_steering_still_needs_setujui(self):
        ident = self.approved('a')
        claim, proof = self.finished_worker(ident, [SAMPLE, 'native/plugins/john/unplanned.py'])
        self.assertTrue(self.w.offer(claim, proof))
        self.assertEqual(self.state(ident), 'awaiting_approval')
        self.assertIsNone(self.w.take_approval())
        self.w.control(self.owner, ident, 'cancel')
        second = self.approved('b')
        self.w.control(self.owner, second, 'steer', 'Ubah arah setelah acc')
        claim, proof = self.finished_worker(second)
        self.assertTrue(self.w.offer(claim, proof))
        self.assertEqual(self.state(second), 'awaiting_approval')

    def test_owner_delegate_and_service_boundary(self):
        from john import workflow_tool
        session = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_ID': '12345',
                   'HERMES_SESSION_CHAT_TYPE': 'dm', 'HERMES_SESSION_USER_ID': '12345',
                   'HERMES_SESSION_MESSAGE_ID': 'coding-request'}

        def call(**args):
            return json.loads(workflow_tool.execute(args, read_session=session.get,
                read_config=lambda key, default='': '12345', home=self.home))
        with patch.object(workflow_tool, 'ensure_supervisor'):
            job = call(action='delegate', title='test', instructions='Fix deployment', engine='agy')
            self.assertTrue(job['ok'])
            self.assertEqual(job['result']['state'], 'queued')
            self.assertTrue(self.w.owned(self.owner, job['result']['task_id'])['autonomous'])
        with patch.object(workflow_tool.subprocess, 'run') as run:
            run.return_value.returncode = 0
            self.assertTrue(call(action='admin', operation='status', unit='john-native')['ok'])
            self.assertFalse(call(action='admin', operation='status', unit='shell')['ok'])
            session['HERMES_SESSION_CHAT_TYPE'] = 'group'
            self.assertFalse(call(action='admin', operation='try-restart', unit='john-native')['ok'])
            run.assert_called_once()

    def test_autonomous_scope_and_final_audit(self):
        from john import workflow_supervisor as supervisor
        from john.frozen import FROZEN_PATTERNS
        for path in [*FROZEN_PATTERNS, '../x', '.git/config', '/absolute']:
            with self.assertRaises(PlanRejected):
                self.plan(scope=path, autonomous=True)
        row = self.plan(scope='native/scripts/deploy_host.py\n.github/workflows/deploy.yml', autonomous=True)
        self.assertEqual(row['state'], 'queued')
        claim = self.w.claim()
        proof = {**self.proof, 'files': ['native/scripts/deploy_host.py']}
        with patch('john.workflow_verify.verify', return_value=proof), patch(
                'john.workflow_audit.audit', return_value={'approved': True, 'summary': 'ok', 'digest': 'b'*64}):
            supervisor.automatic_settle(self.w, self.home, self.home, claim, {'max_attempts': 2})
        self.assertEqual(self.state(row['task_id']), 'approved')
        approved = self.w.take_approval()
        self.assertEqual(approved['task_id'], row['task_id'])
        self.assertTrue(json.loads(approved['evidence'])['john_audit']['approved'])

    def test_audit_rejection_requeues_and_unavailable_blocks(self):
        from john import workflow_supervisor as supervisor
        ident = self.plan(autonomous=True)['task_id']
        for verdict, state in [({'approved': False, 'summary': 'fix regression', 'digest': 'c'*64}, 'queued'),
                               (RuntimeError('offline'), 'blocked')]:
            claim = self.w.claim()
            with patch('john.workflow_verify.verify', return_value=dict(self.proof)), patch(
                    'john.workflow_audit.audit', side_effect=[verdict]):
                supervisor.automatic_settle(self.w, self.home, self.home, claim, {'max_attempts': 2})
            self.assertEqual(self.state(ident), state)
            self.assertIsNone(self.w.take_approval())
        self.assertIn('fix regression', (self.home / ident / 'revision.md').read_text())

    def test_tool_plan_action_returns_reasons_or_the_acc_command(self):
        from john.workflow_tool import execute
        session = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_ID': '12345',
                   'HERMES_SESSION_CHAT_TYPE': 'dm', 'HERMES_SESSION_USER_ID': '12345',
                   'HERMES_SESSION_MESSAGE_ID': 'tool-message'}

        def call(**args):
            return json.loads(execute({'action': 'plan', 'title': 'Tambah sample', **args}, read_session=session.get,
                                      read_config=lambda key, default='': '12345', home=self.home))
        rejected = call(instructions=PLAN, scope='native/scripts/deploy_host.py')
        self.assertFalse(rejected['ok'])
        self.assertTrue(rejected['rejected'])
        self.assertEqual(rejected['problems'][0]['path'], 'native/scripts/deploy_host.py')
        saved = call(instructions=PLAN, scope=SAMPLE)
        self.assertTrue(saved['ok'])
        self.assertEqual(saved['approve_command'], f"acc {saved['result']['task_id']} {text_sha(PLAN)[:12]}")
        self.assertEqual(Path(saved['plan_file']).read_text(encoding='utf-8'), PLAN)
        self.assertEqual(saved['result']['state'], 'awaiting_plan')


class AccCommandTests(unittest.TestCase):
    command = 'acc t_cafe1234 012345abcdef'

    def setUp(self):
        self.enterContext(patch.dict(dm._pending, clear=True))
        self.source = dict(platform='whatsapp', chat_type='dm', chat_id='123@lid', user_id='123@lid')
        self.raw = dict(messageId='wa-123', nativeType='extendedTextMessage', body=self.command,
                        chatId='123@lid', senderId='123@lid', isForwarded=False, hasMedia=False,
                        hasQuotedMessage=False)
        self.workflow = self.enterContext(patch.object(dm, 'Workflow'))
        self.ensure = self.enterContext(patch.object(dm.workflow_tool, 'ensure_supervisor'))
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def send(self, text=None):
        source = SimpleNamespace(**self.source)
        source.platform = SimpleNamespace(value=source.platform)
        text = text or self.command
        dm.capture_workflow_dm(event=SimpleNamespace(source=source, message_id='wa-123', text=text,
                                                     raw_message={**self.raw, 'body': text}))
        return dm.workflow_dm(source=self.source, text=text, message_id='wa-123',
                              read_config={'JOHN_OWNER_IDS': '123@lid'}.get, home=self.home)

    def test_acc_approves_the_plan_and_makes_sure_the_supervisor_runs(self):
        reply = self.send()['reply']
        worker = self.workflow.return_value
        owner, *args = worker.approve_plan.call_args.args
        self.assertTrue(owner.owner)
        self.assertEqual(args, ['t_cafe1234', '012345abcdef', 'wa-123'])
        self.ensure.assert_called_once()
        worker.approve.assert_not_called()
        self.assertEqual(reply, 'Siap, Lord Rafid. Gw kerjain.')

    def test_acc_is_not_approval_for_a_candidate_and_needs_a_full_sha(self):
        self.send('acc t_cafe1234 012345abcde')
        self.send('acc t_cafe1234')
        self.workflow.return_value.approve_plan.assert_not_called()

    def test_supervisor_failure_keeps_the_saved_job_and_says_not_to_recreate(self):
        self.ensure.side_effect = RuntimeError('paused')
        reply = self.send()['reply']
        self.workflow.return_value.supervisor_setup.assert_called_once()
        self.assertIn('Jangan buat ulang', reply)


if __name__ == '__main__':
    unittest.main()
