"""Approval lifecycle with real SQLite transactions and no live Hermes profile."""

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.identity import Caller
from john.workflow import Workflow


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, title TEXT, body TEXT)')
    return db


def create_task(db, *, title, body, **kwargs):
    ident = 't_' + str(1 + db.execute('SELECT count(*) FROM tasks').fetchone()[0])
    db.execute('INSERT INTO tasks VALUES (?, ?, ?)', (ident, title, body))
    return ident


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'workflow.db'
        self.now = 1000
        self.owner = Caller('12345', ('12345',), True)
        self.w = self.open()
        self.proof = dict(local_sha='a' * 40, baseline_sha='b' * 40, remote_main_sha='b' * 40,
                          files=['native/plugins/john/sample.py'], tests=[{'exit': 0}, {'exit': 0}],
                          dirty=False, has_change=True, candidate_verified=True, worker_stopped=True,
                          uncertain_effects=False, blocker='main_not_pushed')
        self.row = self.prepare('one')
        self.ident = self.row['task_id']

    def open(self):
        def get_task(db, ident):
            return SimpleNamespace(**db.execute('SELECT * FROM tasks WHERE id=?', (ident,)).fetchone())
        board = SimpleNamespace(create_task=create_task, get_task=get_task)
        with patch.dict(sys.modules, {'hermes_cli': SimpleNamespace(kanban_db=board),
                                     'hermes_cli.kanban_db_connect': SimpleNamespace(connect=connect)}):
            workflow = Workflow(self.path, clock=lambda: self.now)
        self.addCleanup(workflow.close)
        return workflow

    def prepare(self, key):
        self.w.enqueue(self.owner, key, 'Contoh', 'Jaga pengingat token=private-value')
        row = self.w.claim()
        with self.w.transaction():
            self.w.transition(row, 'blocked', 'worker_exit_verifying')
        self.w.reconcile(row['task_id'], self.proof)
        return row

    def state(self):
        return self.w.owned(self.owner, self.ident)['state']

    def approve(self):
        self.assertTrue(self.w.offer(self.row, self.proof))
        self.w.approve(self.owner, self.ident, 'a' * 12, 'message')
        self.assertEqual(self.state(), 'approved')

    def test_review_requires_owner_exact_sha_and_transport_id(self):
        self.assertTrue(self.w.offer(self.row, self.proof))
        status = self.w.status(self.owner)[0]
        notice = self.w.take_notices(self.owner.chat_id)[-1]['body']
        self.assertTrue(status['evidence']['tests'])
        for text in (notice, json.dumps(status)):
            for item in ('setujui t_1 aaaaaaaaaaaa', 'batal t_1', 'revisi t_1', 'sample.py', 'Jaga pengingat'):
                self.assertIn(item, text)
            self.assertNotIn('private-value', text)
            self.assertNotIn(self.row['token'], text)
        for sha, mid in [('a' * 11, 'ok'), ('d' * 12, 'ok'), ('a' * 12, ' ')]:
            with self.assertRaises(ValueError):
                self.w.approve(self.owner, self.ident, sha, mid)
        with self.assertRaises(PermissionError):
            self.w.approve(Caller('12345', ('12345',)), self.ident, 'a' * 12, 'message')
        with self.assertRaises(LookupError):
            self.w.approve(Caller('678', ('678',), True), self.ident, 'a' * 12, 'message')
        self.assertEqual(self.state(), 'awaiting_approval')
        self.assertIsNone(self.w.take_approval())

    def test_offer_rejects_stale_or_unverified_snapshot(self):
        for bad in [dict(candidate_verified=False), dict(dirty=True), dict(worker_stopped=False),
                    dict(uncertain_effects=True), dict(tests=[]), dict(tests=[{'exit': 1}]),
                    dict(tests=[{'exit': False}]), dict(files=['']),
                    dict(remote_main_sha='d' * 40), dict(local_sha='b' * 40)]:
            evidence = {**self.proof, **bad}
            self.w.reconcile(self.ident, evidence)
            self.assertFalse(self.w.offer(self.row, evidence))
        self.w.reconcile(self.ident, self.proof)
        self.assertFalse(self.w.offer(dict(self.row, token='other'), self.proof))
        self.w.control(self.owner, self.ident, 'steer', 'Pertahankan format')
        self.assertFalse(self.w.offer(self.row, self.proof))
        self.assertEqual(self.state(), 'blocked')

    def test_replay_rejected_across_cancel_and_reopen(self):
        self.approve()
        with self.assertRaises(ValueError):
            self.w.approve(self.owner, self.ident, 'a' * 12, 'other')
        self.w.control(self.owner, self.ident, 'cancel')
        self.assertIsNone(self.w.take_approval())
        row = self.prepare('two')
        self.w.offer(row, self.proof)
        with self.assertRaises(ValueError):
            self.open().approve(self.owner, row['task_id'], 'a' * 12, 'message')

    def test_revision_invalidates_approval(self):
        self.approve()
        self.w.control(self.owner, self.ident, 'steer', 'Pertahankan format')
        self.assertIsNone(self.w.take_approval())
        self.assertEqual(self.state(), 'queued')
        self.assertNotEqual(self.w.claim()['token'], self.row['token'])

    def test_revision_before_approval_closes_offer(self):
        self.assertTrue(self.w.offer(self.row, self.proof))
        self.w.control(self.owner, self.ident, 'steer', 'Pertahankan format')
        with self.assertRaises(ValueError):
            self.w.approve(self.owner, self.ident, 'a' * 12, 'late')
        self.assertIsNone(self.w.take_approval())

    def test_expired_offer(self):
        self.w.offer(self.row, self.proof)
        self.now += 86400
        with self.assertRaises(ValueError):
            self.w.approve(self.owner, self.ident, 'a' * 12, 'message')
        self.assertIsNone(self.w.take_approval())

    def test_approved_job_also_expires(self):
        self.approve()
        self.now += 86400
        self.assertIsNone(self.w.take_approval())
        self.assertEqual(self.state(), 'blocked')

    def test_full_commit_bound_even_when_prefix_matches(self):
        self.approve()
        tampered = dict(self.proof, local_sha='a' * 12 + 'd' * 28)
        with self.w.transaction():
            self.w.db.execute('UPDATE john_workflow SET evidence=?', (json.dumps(tampered),))
        self.assertIsNone(self.w.take_approval())

    def test_publication_claim_survives_restart_and_serializes_queue(self):
        self.approve()
        self.w.enqueue(self.owner, 'two', 'Second', 'Unrelated task')
        claimed = self.w.take_approval()
        self.assertEqual(json.loads(claimed['evidence'])['local_sha'], self.proof['local_sha'])
        other = self.open()
        pushed = dict(self.proof, remote_main_sha='a' * 40)
        for state in ('publishing', 'deploying'):
            self.assertEqual(self.state(), state)
            self.assertIsNone(other.take_approval())
            self.assertIsNone(other.claim())
            for action in ('cancel', 'steer', 'resume'):
                with self.assertRaises(ValueError):
                    other.control(self.owner, self.ident, action, 'Change')
            if state == 'publishing':
                self.w.publish_result(claimed, pushed, pushed=True)
        self.w.deploy_result(claimed, dict(pushed, deploy_verified=True), success=True)
        self.assertEqual(self.state(), 'completed')
        self.assertNotEqual(other.claim()['task_id'], self.ident)

    def test_uncertain_push_never_retries(self):
        self.approve()
        claimed = self.w.take_approval()
        self.w.publish_result(claimed, {}, pushed=False)
        self.assertEqual(self.state(), 'blocked')
        self.assertIsNone(self.w.take_approval())
        with self.assertRaises(ValueError):
            self.w.control(self.owner, self.ident, 'resume')

    def test_wrong_publisher_token_or_remote_cannot_advance(self):
        self.approve()
        claimed = self.w.take_approval()
        with self.assertRaises(ValueError):
            self.w.publish_result(dict(claimed, token='other'), dict(self.proof, remote_main_sha='a' * 40), pushed=True)
        self.assertEqual(self.state(), 'publishing')
        self.w.publish_result(claimed, dict(self.proof, remote_main_sha='d' * 40), pushed=True)
        self.assertEqual(self.state(), 'blocked')
        self.assertFalse(self.w.status(self.owner)[0]['evidence']['push'])

    def test_deploy_requires_matching_proof(self):
        self.approve()
        claimed = self.w.take_approval()
        pushed = dict(self.proof, remote_main_sha='a' * 40)
        self.w.publish_result(claimed, pushed, pushed=True)
        self.w.deploy_result(claimed, dict(pushed, deploy_verified=False), success=True)
        self.assertEqual(self.state(), 'blocked')

    def test_invalid_audit_cannot_reserve_or_replay_binding(self):
        from john.workflow import approval_binding
        with self.w.transaction():
            self.w.db.execute('UPDATE john_workflow SET autonomous=1 WHERE task_id=?', (self.ident,))
        binding = approval_binding(self.row, self.proof)
        for value in ('invalid', binding):
            proof = dict(self.proof, john_audit={'approved': True, 'binding': value, 'digest': 'abc'})
            self.w.reconcile(self.ident, proof)
            self.assertEqual(self.w.offer(self.row, proof), value == binding)
        self.assertFalse(self.w.offer(self.row, proof))
        self.assertTrue(self.w.take_approval())
        self.assertIsNone(self.w.take_approval())
