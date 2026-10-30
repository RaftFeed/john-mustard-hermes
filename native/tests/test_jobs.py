from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.jobs import TaskCron, emit_record
from john.identity import Caller
from john.store import Store
import test_store_compatibility as legacy


class JobsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        legacy.LegacyStoreTests.setUpClass()
        cls.addClassCleanup(legacy.LegacyStoreTests.doClassCleanups)

    def setUp(self):
        self.home = tempfile.TemporaryDirectory(prefix='john-jobs-')
        self.addCleanup(self.home.cleanup)
        self.root = Path(self.home.name)
        self.path = self.root / 'bot.db'
        with closing(sqlite3.connect(legacy.LegacyStoreTests.fixture)) as source, closing(sqlite3.connect(self.path)) as target:
            source.backup(target)
        self.store = Store(self.path)
        self.addCleanup(self.store.close)
        self.caller = Caller('90001@lid', ('90001@lid', '15551230001@c.us'), True)
        self.now = 1800000000000
        self.jobs = []
        self.calls = []
        self.scheduler = TaskCron(self.store, self.root, self.dispatch, clock=lambda: self.now)

    def dispatch(self, name, args):
        self.assertEqual(name, 'cronjob_manage')
        self.calls.append(args)
        action = args['action']
        if action == 'list':
            return json.dumps({'success': True, 'jobs': self.jobs})
        if action == 'create':
            job = {**args, 'id': str(len(self.jobs) + 1), 'enabled': True}
            self.jobs.append(job)
            return json.dumps({'success': True, 'job_id': job['id']})
        job = next(row for row in self.jobs if row['id'] == args['job_id'])
        job.update(args)
        if action == 'pause':
            job['enabled'] = False
        if action == 'resume':
            job['enabled'] = True
        return json.dumps({'success': True, 'job': job})

    def test_task_reconciliation_is_idempotent_and_native_script_only(self):
        task = self.store.add_task(self.caller, 'Deadline fixture', deadline=self.now + 7200000)
        self.assertTrue(self.scheduler.sync_task(self.caller, task)['ok'])
        self.assertTrue(self.scheduler.sync_task(self.caller, task)['ok'])
        self.assertEqual(len(self.jobs), 2)
        for job in self.jobs:
            self.assertTrue(job['no_agent'])
            self.assertEqual(job['deliver'], 'whatsapp:90001@lid')
            self.assertTrue((self.root / 'scripts' / job['script']).is_file())

    def test_completed_task_pauses_jobs_and_emits_nothing(self):
        task = self.store.add_task(self.caller, 'Deadline fixture', deadline=self.now + 7200000)
        self.scheduler.sync_task(self.caller, task)
        done = self.store.update_task(self.caller, task['id'], {'done': True})
        self.scheduler.sync_task(self.caller, done)
        self.assertTrue(all(not job['enabled'] for job in self.jobs))
        self.assertEqual(emit_record(self.path, 'todo', task['id'], 'due', self.caller.aliases, now=self.now + 9000000), '')

    def test_emit_uses_current_row_and_never_sends_itself(self):
        task = self.store.add_task(self.caller, 'Current task', deadline=self.now + 1000)
        self.assertEqual(emit_record(self.path, 'todo', task['id'], 'due', self.caller.aliases, now=self.now), '')
        result = emit_record(self.path, 'todo', task['id'], 'due', self.caller.aliases, now=self.now + 2000)
        self.assertIn('Current task', result)
        self.assertEqual(emit_record(self.path, 'todo', task['id'], 'due', ('12345@g.us',), now=self.now + 2000), '')

    def test_cron_failure_is_reported_without_undoing_saved_task(self):
        task = self.store.add_task(self.caller, 'Saved task', deadline=self.now + 7200000)
        scheduler = TaskCron(self.store, self.root, lambda *args: json.dumps({'success': False, 'error': 'fixture'}),
                             clock=lambda: self.now)
        self.assertFalse(scheduler.sync_task(self.caller, task)['ok'])
        self.assertIn(task['id'], [row['id'] for row in self.store.tasks(self.caller)])

    def test_group_task_cannot_create_outbound_jobs(self):
        group = Caller('12345@g.us', ('12345@g.us',), False)
        task = self.store.add_task(group, 'Group task', deadline=self.now + 1000)
        self.assertFalse(self.scheduler.sync_task(group, task)['enabled'])
        self.assertEqual(self.calls, [])

    def test_newer_database_deadline_wins_over_stale_tool_result(self):
        task = self.store.add_task(self.caller, 'Deadline fixture', deadline=self.now + 7200000)
        self.store.update_task(self.caller, task['id'], {'deadline': self.now + 14400000})
        self.scheduler.sync_task(self.caller, task)
        from datetime import datetime
        due = next(job for job in self.jobs if job['name'].endswith('.due'))
        self.assertEqual(int(datetime.fromisoformat(due['schedule']).timestamp() * 1000), self.now + 14400000)

    def test_changed_deadline_creates_fresh_jobs_and_pauses_old_generation(self):
        task = self.store.add_task(self.caller, 'Deadline fixture', deadline=self.now + 7200000)
        self.scheduler.sync_task(self.caller, task)
        old_ids = {job['id'] for job in self.jobs}
        changed = self.store.update_task(self.caller, task['id'], {'deadline': self.now + 14400000})
        self.scheduler.sync_task(self.caller, changed)
        self.assertEqual(len(self.jobs), 4)
        self.assertTrue(all(not job['enabled'] for job in self.jobs if job['id'] in old_ids))
        self.assertTrue(all(job['enabled'] for job in self.jobs if job['id'] not in old_ids))

    def test_native_cron_registration_without_a_parallel_scheduler(self):
        import upstream  # noqa: F401
        from gateway.run import _profile_runtime_scope
        from gateway.session_context import set_session_vars, clear_session_vars
        from tools.cronjob_tools import cronjob

        task = self.store.add_task(self.caller, 'Native cron fixture', deadline=1900000000000)
        with _profile_runtime_scope(self.root, prepared_secret_scope={}):
            tokens = set_session_vars(platform='whatsapp', chat_id=self.caller.chat_id,
                                      user_id=self.caller.chat_id, chat_type='dm')
            try:
                scheduler = TaskCron(self.store, self.root, lambda name, args: cronjob(**args))
                result = scheduler.sync_task(self.caller, task)
                self.assertTrue(result['ok'], result)
                self.assertEqual(len(result['job_ids']), 2)
                listed = json.loads(cronjob(action='list', include_disabled=True))
                self.assertEqual(len(listed['jobs']), 2)
            finally:
                clear_session_vars(tokens)
