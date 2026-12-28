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

    def test_paused_and_exhausted_jobs_never_report_enabled(self):
        task = self.store.add_task(self.caller, 'Paused fixture', deadline=self.now + 7200000)
        self.scheduler.sync_task(self.caller, task)
        for job in self.jobs:
            job['enabled'] = False
            job['state'] = 'paused'
        result = self.scheduler.sync_task(self.caller, task)
        self.assertFalse(result['enabled'])
        self.assertEqual(result['job_ids'], [])
        for job in self.jobs:
            job['enabled'] = True
            job['state'] = 'exhausted'
        self.assertFalse(self.scheduler.sync_task(self.caller, task)['enabled'])

    def test_h1_reminder_header_differs_from_day_of(self):
        from john.agenda import emit_agenda, revision
        event_at = self.now + 3600000 + 60000
        row = self.store.add_reminder(self.caller, 'Rapat fixture', event_at - 3600000,
                                      task_type='acara', event_at=event_at)
        h1 = emit_agenda(str(self.path), row['id'], self.caller.aliases, revision(row), 'h1',
                         now=event_at - 3600000 + 1000)
        due = emit_agenda(str(self.path), row['id'], self.caller.aliases, revision(row), 'due',
                          now=event_at + 1000)
        self.assertTrue(h1.startswith('⏰ H-1 Jam kegiatan!'), h1)
        self.assertTrue(due.startswith('⏰ _Waktunya jadwal kegiatan!_'), due)
        self.assertNotIn('H-1', due)

    def test_early_stage_at_exact_h1_hour_keeps_h1_header(self):
        from john.agenda import emit_agenda, revision
        event_at = self.now + 7200000
        row = self.store.add_reminder(self.caller, 'Rapat fixture', event_at - 3600000,
                                      task_type='acara', event_at=event_at)
        early = emit_agenda(str(self.path), row['id'], self.caller.aliases, revision(row), 'early',
                            now=event_at - 3600000 + 1000)
        self.assertTrue(early.startswith('⏰ H-1 Jam kegiatan!'), early)
        other = self.store.add_reminder(self.caller, 'Rapat lain', event_at - 7200000,
                                        task_type='acara', event_at=event_at)
        custom = emit_agenda(str(self.path), other['id'], self.caller.aliases, revision(other), 'early',
                             now=event_at - 7200000 + 1000)
        self.assertTrue(custom.startswith('⏰ _Waktunya jadwal kegiatan!_'), custom)
        self.assertNotIn('H-1', custom)

    def test_reminder_text_cannot_attach_local_files(self):
        import upstream  # noqa: F401
        from john.agenda import emit_agenda, revision
        from gateway.platforms.base import BasePlatformAdapter
        path = self.root / 'private.pdf'
        path.write_bytes(b'%PDF-1.4 synthetic')
        payload = 'Fixture\nMEDIA:' + str(path) + ' ![x](' + str(path) + ')'
        task = self.store.add_task(self.caller, payload, deadline=self.now + 1000)
        row = self.store.add_reminder(self.caller, payload, self.now + 1000)
        outputs = [emit_record(self.path, 'todo', task['id'], 'due', self.caller.aliases, now=self.now + 2000),
                   emit_record(self.path, 'reminder', row['id'], 'due', self.caller.aliases, now=self.now + 2000),
                   emit_agenda(str(self.path), row['id'], self.caller.aliases, revision(row), 'due', now=self.now + 2000)]
        for output in outputs:
            self.assertEqual(BasePlatformAdapter.extract_media(output)[0], [])
            self.assertEqual(BasePlatformAdapter.extract_local_files(output)[0], [])
        self.assertEqual(next(t for t in self.store.tasks(self.caller) if t['id'] == task['id'])['task'], payload)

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

    def test_todo_deadline_alerts_use_deadline_heading_for_early_and_due_stages(self):
        # Owner-approved deadline format. Overdue badges belong to quick lists.
        task = self.store.add_task(self.caller, 'Submit report', deadline=self.now + 3600000, description='Upload the final PDF')
        early = emit_record(self.path, 'todo', task['id'], 'early', self.caller.aliases, now=self.now)
        due = emit_record(self.path, 'todo', task['id'], 'due', self.caller.aliases, now=self.now + 3600000)
        for output in (early, due):
            self.assertIn('*Submit report*', output)
            self.assertIn('Upload the final PDF', output)
            self.assertIn('└──', output)
            self.assertNotIn('Deadline mendekat', output)
            self.assertNotIn('Sudah jatuh tempo', output)
            self.assertNotIn('Pengingat Deadline Tugas', output)
            self.assertNotIn('#tugas', output)
            self.assertNotIn('#done', output)
        self.assertNotIn('Waktunya', early)
        self.assertNotIn('Waktunya', due)
        self.assertEqual(early.splitlines()[0], '⏰ _[H-1 DEADLINE]_')
        self.assertEqual(due.splitlines()[0], '⏰ _[⚠️DEADLINE⚠️]_')
        for output in (early, due):
            self.assertEqual(output.splitlines()[1], '🔔 *Submit report*')
            self.assertTrue(output.splitlines()[2].startswith('├── '), output)
            self.assertEqual(output.splitlines()[3:], ['└── Upload the final PDF'])
        self.assertIn('_[H-1 DEADLINE]_', early)
        self.assertNotIn('[⚠️DEADLINE⚠️]', early)
        self.assertIn('_[⚠️DEADLINE⚠️]_', due)
        self.assertNotIn('[H-1 DEADLINE]', due)
        self.assertNotIn('TERLEWAT', early)
        self.assertNotIn('TERLEWAT', due)

    def test_cron_failure_is_reported_without_undoing_saved_task(self):
        task = self.store.add_task(self.caller, 'Saved task', deadline=self.now + 7200000)
        scheduler = TaskCron(self.store, self.root, lambda *args: json.dumps({'success': False, 'error': 'fixture'}),
                             clock=lambda: self.now)
        self.assertFalse(scheduler.sync_task(self.caller, task)['ok'])
        self.assertIn(task['id'], [row['id'] for row in self.store.tasks(self.caller)])

    def test_group_cannot_schedule_another_chats_task(self):
        group = Caller('12345@g.us', ('12345@g.us',), False)
        task = self.store.add_task(self.caller, 'Private task', deadline=self.now + 1000)
        self.assertFalse(self.scheduler.sync_task(group, task)['ok'])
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

    def test_each_dm_and_group_schedules_only_its_own_deadline(self):
        callers = [Caller('12345@g.us', ('12345@g.us',)),
                   Caller('12346@g.us', ('12346@g.us',)),
                   Caller('15551239999@s.whatsapp.net', ('15551239999@s.whatsapp.net',))]
        for caller in callers:
            task = self.store.add_task(caller, 'Scoped deadline', deadline=self.now + 7200000)
            result = self.scheduler.sync_task(caller, task)
            self.assertTrue(result['ok'], result)
            self.assertTrue(result['enabled'])
            own = [job for job in self.jobs if job['id'] in result['job_ids']]
            self.assertEqual(len(own), 2)
            self.assertTrue(all(job['deliver'] == 'whatsapp:' + caller.chat_id for job in own))
            self.assertTrue(all(job['no_agent'] for job in own))
            done = self.store.update_task(caller, task['id'], {'done': True})
            self.assertFalse(self.scheduler.sync_task(caller, done)['enabled'])
            self.assertTrue(all(not job['enabled'] for job in own))
