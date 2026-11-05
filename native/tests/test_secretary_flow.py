"""Secretary scenarios using real legacy SQLite and native-cron protocol."""

from datetime import datetime
import json
from pathlib import Path
import unittest

import test_plugin_tools as helpers
from john.agenda import AgendaCron, emit_agenda, revision
from john.identity import Caller
from john.store import Store
from john.tools import execute


class SecretaryFlowTests(unittest.TestCase):
    setUpClass = classmethod(helpers.PluginToolTests.setUpClass.__func__)
    setUp = helpers.PluginToolTests.setUp
    run_tool = helpers.PluginToolTests.run_tool
    def test_shared_agenda_and_tasks_between_owner_and_karimah(self):
        karimah_session = {'HERMES_SESSION_PLATFORM': 'whatsapp',
                           'HERMES_SESSION_CHAT_ID': '6289514718700@s.whatsapp.net',
                           'HERMES_SESSION_CHAT_TYPE': 'dm',
                           'HERMES_SESSION_USER_ID': '6289514718700@s.whatsapp.net'}
        other_session = {'HERMES_SESSION_PLATFORM': 'whatsapp',
                         'HERMES_SESSION_CHAT_ID': '6282297432850@s.whatsapp.net',
                         'HERMES_SESSION_CHAT_TYPE': 'dm',
                         'HERMES_SESSION_USER_ID': '6282297432850@s.whatsapp.net'}

        # Owner adds a task and agenda
        t_owner = self.run_tool('john_tasks', {'action': 'add', 'task': 'Beli kado ultah', 'deadline': 1800000000000})['result']
        a_owner = self.run_tool('john_agenda', {'action': 'add', 'message': 'Dinner bareng', 'event_at': 1800000000000, 'remind_at': 1800000000000})['result']

        # Karimah adds a task and agenda
        t_karimah = json.loads(execute('john_tasks', {'action': 'add', 'task': 'Booking tiket nonton', 'deadline': 1800000000000},
                                       read_session=karimah_session.get, read_config=self.config.get))
        self.assertTrue(t_karimah['ok'])
        t_karimah = t_karimah['result']
        a_karimah = json.loads(execute('john_agenda', {'action': 'add', 'message': 'Nonton bioskop', 'event_at': 1800000000000, 'remind_at': 1800000000000},
                                       read_session=karimah_session.get, read_config=self.config.get))
        self.assertTrue(a_karimah['ok'], a_karimah.get('error'))
        a_karimah = a_karimah['result']

        # Owner should see both tasks and agendas
        owner_tasks = [t['id'] for t in self.run_tool('john_tasks', {'action': 'list'})['result']]
        self.assertIn(t_owner['id'], owner_tasks)
        self.assertIn(t_karimah['id'], owner_tasks)

        owner_agenda = [a['id'] for a in self.run_tool('john_agenda', {'action': 'list'})['result']]
        self.assertIn(a_owner['id'], owner_agenda)
        self.assertIn(a_karimah['id'], owner_agenda)

        # Karimah should also see both tasks and agendas
        karimah_tasks = [t['id'] for t in json.loads(execute('john_tasks', {'action': 'list'},
                                                              read_session=karimah_session.get, read_config=self.config.get))['result']]
        self.assertIn(t_owner['id'], karimah_tasks)
        self.assertIn(t_karimah['id'], karimah_tasks)

        karimah_agenda = [a['id'] for a in json.loads(execute('john_agenda', {'action': 'list'},
                                                              read_session=karimah_session.get, read_config=self.config.get))['result']]
        self.assertIn(a_owner['id'], karimah_agenda)
        self.assertIn(a_karimah['id'], karimah_agenda)

        # Other users (e.g. stranger/other contact) should NOT see them
        other_tasks = [t['id'] for t in json.loads(execute('john_tasks', {'action': 'list'},
                                                            read_session=other_session.get, read_config=self.config.get))['result']]
        self.assertNotIn(t_owner['id'], other_tasks)
        self.assertNotIn(t_karimah['id'], other_tasks)

    def test_wib_date_filter_and_restore_do_not_cross_scope(self):
        midnight = int(datetime.fromisoformat('2026-11-06T00:00:00+07:00').timestamp() * 1000)
        before = self.run_tool('john_tasks', {'action': 'add', 'task': 'Thursday', 'deadline': midnight - 1})['result']
        target = self.run_tool('john_tasks', {'action': 'add', 'task': 'Friday', 'deadline': midnight})['result']
        rows = self.run_tool('john_tasks', {'action': 'list', 'target_date': '2026-11-06'})['result']
        self.assertEqual([row['id'] for row in rows], [target['id']])
        self.run_tool('john_tasks', {'action': 'delete', 'id': target['id']})
        self.assertNotIn(target['id'], [row['id'] for row in self.run_tool('john_tasks', {'action': 'list'})['result']])
        self.assertTrue(self.run_tool('john_tasks', {'action': 'restore', 'id': target['id']})['ok'])
        self.session.update(HERMES_SESSION_CHAT_TYPE='group', HERMES_SESSION_CHAT_ID='12345@g.us')
        self.assertFalse(self.run_tool('john_tasks', {'action': 'restore', 'id': before['id']})['ok'])

    def test_add_event_remind_again_and_move_are_distinct(self):
        event = 1900000000000
        result = self.run_tool('john_agenda', {'action': 'add', 'message': 'Rapat', 'event_at': event})
        self.assertTrue(result['ok'])
        row = result['result']
        self.assertEqual(row['remind_at'], event - 3600000)
        self.assertFalse(row['native_reminders']['ok'])  # no false scheduling claim without cron
        reminder = self.run_tool('john_agenda', {'action': 'add', 'message': 'Ingat rapat lagi', 'remind_at': event + 600000})
        self.assertIsNone(reminder['result']['event_at'])
        rows = self.run_tool('john_agenda', {'action': 'list', 'category': 'event'})['result']
        self.assertEqual(rows[0]['event_at'], event)
        moved = self.run_tool('john_agenda', {'action': 'update', 'id': row['id'],
                              'changes': {'event_at': event + 7200000}})['result']
        self.assertEqual(moved['remind_at'], event + 3600000)
        self.assertFalse(self.run_tool('john_agenda', {'action': 'update', 'id': row['id'],
                         'changes': {'remind_at': event + 9000000}})['ok'])

    def test_group_cannot_create_or_cancel_owner_agenda(self):
        row = self.run_tool('john_agenda', {'action': 'add', 'message': 'Private', 'remind_at': 1900000000000})['result']
        self.session.update(HERMES_SESSION_CHAT_TYPE='group', HERMES_SESSION_CHAT_ID='12345@g.us')
        self.assertFalse(self.run_tool('john_agenda', {'action': 'add', 'message': 'No', 'remind_at': 1900000000000})['ok'])
        self.assertFalse(self.run_tool('john_agenda', {'action': 'delete', 'id': row['id']})['ok'])

    def test_native_agenda_jobs_replace_migrated_jobs_and_suppress_stale_script(self):
        now = 1800000000000
        caller = Caller('90001@lid', ('90001@lid', '15551230001@c.us'), True)
        store = Store(self.path)
        self.addCleanup(store.close)
        row = store.add_reminder(caller, 'Rapat', now + 3600000, event_at=now + 7200000, task_type='acara')
        jobs = [{'id': 'legacy', 'name': f'john.reminder.{row["id"]}.early', 'enabled': True}]

        def dispatch(name, args):
            if args['action'] == 'list':
                return {'success': True, 'jobs': jobs}
            if args['action'] == 'create':
                ident = str(len(jobs))
                jobs.append({**args, 'id': ident, 'enabled': True})
                return {'success': True, 'job_id': ident}
            next(job for job in jobs if job['id'] == args['job_id'])['enabled'] = False
            return {'success': True}

        cron = AgendaCron(store, Path(self.home.name), dispatch, clock=lambda: now)
        self.assertTrue(cron.sync(caller, row)['ok'])
        self.assertFalse(jobs[0]['enabled'])
        self.assertEqual(len(jobs), 3)
        self.assertTrue(cron.sync(caller, row)['ok'])
        self.assertEqual(len(jobs), 3)
        self.assertEqual(emit_agenda(self.path, row['id'], caller.aliases, revision(row), 'early', now=now), '')
        self.assertIn('Rapat', emit_agenda(self.path, row['id'], caller.aliases, revision(row), 'early', now=now + 3600000))
        changed = store.update_reminder(caller, row['id'], {'event_at': now + 14400000, 'remind_at': now + 10800000})
        self.assertEqual(emit_agenda(self.path, row['id'], caller.aliases, revision(row), 'due', now=now + 8000000), '')
        self.assertTrue(cron.sync(caller, changed)['ok'])
        self.assertTrue(all(not job['enabled'] for job in jobs[:3]))
        store.update_reminder(caller, row['id'], {'deleted_at': now})
        self.assertTrue(cron.sync(caller, changed)['ok'])
        self.assertTrue(all(not job['enabled'] for job in jobs))

    def test_agenda_cron_failure_keeps_data_and_reports_partial_success(self):
        caller = Caller('90001@lid', ('90001@lid',), True)
        store = Store(self.path)
        self.addCleanup(store.close)
        row = store.add_reminder(caller, 'Saved', 1900000000000)
        cron = AgendaCron(store, self.home.name, lambda *args: {'success': False})
        self.assertFalse(cron.sync(caller, row)['ok'])
        self.assertEqual(store.reminders(caller)[0]['message'], 'Saved')

    def test_done_filter_and_clearing_deadline(self):
        row = self.run_tool('john_tasks', {'action': 'add', 'task': 'Finish', 'deadline': 1900000000000})['result']
        self.run_tool('john_tasks', {'action': 'update', 'id': row['id'], 'changes': {'done': True, 'deadline': None}})
        rows = self.run_tool('john_tasks', {'action': 'list', 'include_done': False})['result']
        self.assertNotIn(row['id'], [item['id'] for item in rows])
        rows = self.run_tool('john_tasks', {'action': 'list', 'include_done': True})['result']
        self.assertIsNone(next(item for item in rows if item['id'] == row['id'])['deadline'])

    def test_recurring_agenda_uses_requested_wib_day(self):
        when = int(datetime.fromisoformat('2026-11-06T09:00:00+07:00').timestamp() * 1000)
        row = self.run_tool('john_agenda', {'action': 'add', 'message': 'Weekly', 'event_at': when,
                                           'recurrence': 'weekly'})['result']
        rows = self.run_tool('john_agenda', {'action': 'list', 'target_date': '2026-11-13'})['result']
        item = next(item for item in rows if item['id'] == row['id'])
        self.assertEqual(item['occurrence_at'], when + 7 * 86400000)
        rows = self.run_tool('john_agenda', {'action': 'list', 'target_date': '2026-11-12'})['result']
        self.assertNotIn(row['id'], [item['id'] for item in rows])

    def test_vault_save_search_and_path_containment(self):
        cache = Path(self.home.name) / 'cache'
        cache.mkdir()
        source = cache / 'proposal.pdf'
        source.write_bytes(b'%PDF-1.4\nfixture')
        self.config.update(JOHN_VAULT_ROOT=str(Path(self.home.name) / 'vault'), JOHN_MEDIA_CACHE_ROOTS=str(cache))
        saved = self.run_tool('john_vault', {'action': 'save', 'path': str(source)})
        self.assertTrue(saved['ok'])
        rows = self.run_tool('john_vault', {'action': 'search', 'query': 'PROPOSAL'})['result']
        self.assertEqual(rows[0]['id'], saved['result']['id'])
        self.assertFalse(self.run_tool('john_vault', {'action': 'save', 'path': str(self.path)})['ok'])
        self.session.update(HERMES_SESSION_CHAT_TYPE='group', HERMES_SESSION_CHAT_ID='12345@g.us')
        self.assertFalse(self.run_tool('john_vault', {'action': 'search', 'query': 'proposal'})['ok'])

    def test_agenda_roundtrip_through_real_native_cron_in_isolated_profile(self):
        from gateway.run import _profile_runtime_scope
        from gateway.session_context import set_session_vars, clear_session_vars
        from tools.cronjob_tools import cronjob
        from john.tools import execute
        profile = Path(self.home.name) / 'profile'
        profile.mkdir()
        with _profile_runtime_scope(profile, prepared_secret_scope=self.config):
            tokens = set_session_vars(platform='whatsapp', chat_id='90001@lid', user_id='90001@lid', chat_type='dm')
            try:
                def run(args):
                    return json.loads(execute('john_agenda', args, read_config=self.config.get,
                                              dispatch_native=lambda name, fields: cronjob(**fields)))
                event = int(datetime.now().timestamp() * 1000) + 7200000
                created = run({'action': 'add', 'message': 'Fixture only', 'event_at': event})
                self.assertTrue(created['ok'], created)
                native = created['result']['native_reminders']
                self.assertTrue(native['ok'], native)
                self.assertEqual(len(native['job_ids']), 2)
                listing = json.loads(cronjob(action='list', include_disabled=True))
                self.assertEqual(len(listing['jobs']), 2)
                self.assertTrue(all(job['no_agent'] for job in listing['jobs']))
                ident = created['result']['id']
                run({'action': 'delete', 'id': ident})
                self.assertTrue(all(not job['enabled'] for job in json.loads(cronjob(action='list', include_disabled=True))['jobs']))
                restored = run({'action': 'restore', 'id': ident})
                self.assertTrue(restored['result']['native_reminders']['enabled'])
                self.assertTrue(set(native['job_ids']).isdisjoint(restored['result']['native_reminders']['job_ids']))
            finally:
                clear_session_vars(tokens)

    def test_monthly_early_alert_across_month_boundary(self):
        def ms(value):
            return int(datetime.fromisoformat(value).timestamp() * 1000)
        caller = Caller('90001@lid', ('90001@lid',), True)
        store = Store(self.path)
        self.addCleanup(store.close)
        start = ms('2027-02-01T00:30:00+07:00')
        row = store.add_reminder(caller, 'Monthly', start - 3600000, event_at=start,
                                 task_type='acara', recurrence='monthly')
        self.assertEqual(emit_agenda(self.path, row['id'], caller.aliases, revision(row), 'early',
                                    now=ms('2027-01-30T23:30:00+07:00')), '')
        self.assertIn('Monthly', emit_agenda(self.path, row['id'], caller.aliases, revision(row), 'early',
                                            now=ms('2027-01-31T23:30:00+07:00')))

    def test_iso_times_preserve_year_offset_and_reject_naive_input(self):
        iso = '2026-11-05T09:00:00+07:00'
        expected = int(datetime.fromisoformat(iso).timestamp() * 1000)
        event = self.run_tool('john_agenda', {'action': 'add', 'message': 'ISO', 'event_at': iso})['result']
        self.assertEqual(event['event_at'], expected)
        task = self.run_tool('john_tasks', {'action': 'add', 'task': 'ISO', 'deadline': iso})['result']
        self.assertEqual(task['deadline'], expected)
        moved = self.run_tool('john_agenda', {'action': 'update', 'id': event['id'],
                              'changes': {'event_at': '2026-11-05T11:00:00+07:00'}})['result']
        self.assertEqual(moved['remind_at'], expected + 3600000)
        self.assertFalse(self.run_tool('john_agenda', {'action': 'add', 'message': 'Naive',
                                                      'remind_at': '2026-11-05T11:00:00'})['ok'])

    def test_weekly_schedule_reads_only_requested_note(self):
        self.run_tool('john_notes', {'action': 'save', 'key': 'jadwal_kuliah', 'content': 'Senin algoritme'})
        rows = self.run_tool('john_notes', {'action': 'list', 'key': 'jadwal_kuliah'})['result']
        self.assertEqual([row['content'] for row in rows], ['Senin algoritme'])
        self.assertEqual(self.run_tool('john_notes', {'action': 'list', 'key': 'jadwal_pelajaran'})['result'], [])
