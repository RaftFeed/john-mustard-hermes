from copy import deepcopy
import test_jobs
from john.agenda import AgendaCron
from john.calendar_sync import CalendarSync
from john.identity import Caller


class FakeCalendar:
    calendar = 'test'
    dedicated = True

    def __init__(self):
        self.events = {}
        self.writes = 0
        self.timeout = False

    def changes(self, token):
        self.token = token
        return deepcopy(self.events), 'next'

    def get(self, key):
        return deepcopy(self.events[key])

    def write(self, key, body, etag):
        old = self.events.get(key, {})
        assert old.get('etag') == etag
        self.writes += 1
        self.events[key] = {**old, **(body or {'status': 'cancelled'}), 'id': key, 'etag': str(self.writes)}
        if self.timeout:
            self.timeout = False
            raise TimeoutError()
        return self.get(key)


class CalendarTests(test_jobs.unittest.TestCase):
    setUpClass = classmethod(test_jobs.JobsTests.setUpClass.__func__)
    dispatch = test_jobs.JobsTests.dispatch

    def setUp(self):
        test_jobs.JobsTests.setUp(self)
        self.caller = Caller("98765@s.whatsapp.net", ("98765@s.whatsapp.net", "98765@c.us"), True)
        self.api = FakeCalendar()
        agenda = AgendaCron(self.store, self.root, self.dispatch, clock=lambda: self.now)
        self.sync = CalendarSync(self.store, self.caller, self.api, self.scheduler, agenda)

    def test_export_retry_done_delete_restore_and_scope(self):
        s, c = self.store, self.caller
        s.add_task(c, 'undated')
        for chat in ('123@lid', '123@g.us'):
            s.add_task(Caller(chat, (chat,)), 'private', deadline=self.now)
        s.add_reminder(c, 'excluded', self.now, task_type='scheduled_action')
        s.add_reminder(c, 'optional', self.now)
        task = s.add_task(c, 'One', deadline=self.now + 7200000)
        self.api.timeout = True
        self.sync.run()
        self.sync.run()
        self.assertEqual(self.api.token, 'next')
        self.assertEqual(self.api.writes, 1)
        self.assertEqual(len(s.tasks(c)), 2)
        key, = self.api.events
        s.update_task(c, task['id'], {'done': True, 'task': 'Two'})
        self.sync.run()
        self.assertEqual(self.api.events[key]['summary'], '[DONE] [TODO] Two')
        s.update_task(c, task['id'], {'deleted_at': self.now})
        self.sync.run()
        self.assertEqual(self.api.events[key]['status'], 'cancelled')
        s.restore_task(c, task['id'])
        self.sync.run()
        self.assertEqual(len(self.api.events), 2)

    def test_import_merge_conflict_and_native_jobs(self):
        event = self.api.events['a'] = dict(id='a', etag='a', summary='Talk',
            start={'dateTime': '2030-05-01T10:00:00+07:00'}, end={'dateTime': '2030-05-01T12:00:00+07:00'})
        self.sync.run()
        s, c = self.store, self.caller
        row, = s.reminders(c)
        self.assertEqual(row['event_at'] - row['remind_at'], 3600000)
        self.assertEqual(len(self.jobs), 2)
        s.update_reminder(c, row['id'], {'message': 'Local', 'remind_at': row['event_at']-7200000})
        event.update(etag='b', description='https://example.org')
        self.sync.run()
        self.assertEqual(self.api.events['a']['summary'], 'Local')
        self.assertEqual(s.reminders(c)[0]['message'], 'Local\nhttps://example.org')
        self.sync.run()
        self.assertEqual(self.api.writes, 1)
        s.update_reminder(c, row['id'], {'message': 'Mine'})
        self.api.events['a'].update(etag='c', summary='Other')
        self.sync.run()
        self.assertEqual(len(self.sync.conflicts()), 1)
        self.sync.resolve('a', 'google')
        self.sync.run()
        self.assertTrue(s.reminders(c)[0]['message'].startswith('Other'))
        self.api.events['a'].update(etag='d', status='cancelled')
        self.sync.run()
        self.assertFalse(s.reminders(c))
        self.assertFalse(any(j['enabled'] for j in self.jobs))

    def test_all_day(self):
        e = self.api.events['b'] = dict(id='b', etag='a', summary='Book',
            start={'date': '2030-04-30'}, end={'date': '2030-05-02'})
        self.sync.run()
        e.update(etag='b', summary='[DONE] Book')
        self.sync.run()
        row, = self.store.tasks(self.caller)
        self.assertTrue(row['done'])
        e.update(etag='c', summary='Book')
        self.sync.run()
        self.assertFalse(self.store.tasks(self.caller)[0]['done'])
        self.store.update_task(self.caller, row['id'], {'description': 'new'})
        self.sync.run()
        self.assertEqual(self.api.events['b']['end'], e['end'])

    def test_agenda_roundtrip_offset_recurrence_done_and_restore(self):
        s, c = self.store, self.caller
        at = self.now + 86400000
        row = s.add_reminder(c, 'Talk\nlink', at-7200000, task_type='acara', event_at=at, recurrence='weekly')
        self.sync.run()
        key, = self.api.events
        event = self.api.events[key]
        self.assertEqual(event['recurrence'], ['RRULE:FREQ=WEEKLY'])
        event.update(etag='next', summary='[DONE] Changed', start={'dateTime': '2030-01-01T09:00:00Z'},
                     end={'dateTime': '2030-01-01T11:00:00Z'})
        self.sync.run()
        current, = s.reminders(c)
        self.assertEqual(current['status'], 'completed')
        self.assertEqual(current['event_at']-current['remind_at'], 7200000)
        s.update_reminder(c, row['id'], {'status': 'pending'})
        self.sync.run()
        self.assertEqual(self.api.events[key]['summary'], 'Changed')
        self.assertTrue(self.api.events[key]['end']['dateTime'].startswith('2030-01-01T18:00'))
        s.update_reminder(c, row['id'], {'deleted_at': self.now})
        self.sync.run()
        self.assertEqual(self.api.events[key]['status'], 'cancelled')
        s.update_reminder(c, row['id'], {'deleted_at': None})
        self.sync.run()
        self.assertEqual(len(self.api.events), 2)

    def test_no_owner_history_or_spoofed_marker(self):
        self.api.dedicated = False
        self.api.events['old'] = dict(id='old', created='2001-01-01T00:00:00Z')
        self.api.events['fake'] = dict(id='fake', extendedProperties={'private': {'john_id': '1'}})
        self.sync.run()
        self.assertEqual(self.store.tasks(self.caller), [])
        self.assertEqual(len(self.sync.conflicts()), 1)

    def test_cursor_reset_and_reminder_retry(self):
        from john.calendar_api import CalendarError
        from unittest.mock import patch
        self.api.events['b'] = dict(id='b', etag='a', summary='Book',
            start={'date': '2030-04-30'}, end={'date': '2030-05-02'})
        with patch.object(self.scheduler, 'sync_task', return_value={'ok': False}):
            self.sync.run()
        self.assertTrue(self.sync.links()[0]['reminder_pending'])
        with patch.object(self.api, 'changes', side_effect=[CalendarError(410), ({}, 'renewed')]) as fetch:
            self.sync.run()
            self.assertEqual(fetch.call_args.args, (None,))
        self.assertFalse(self.sync.links()[0]['reminder_pending'])
        self.assertEqual(len(self.jobs), 2)
        self.api.events['b'].update(etag='c', status='cancelled')
        self.sync.run()
        self.assertFalse(self.store.tasks(self.caller))
        self.assertFalse(any(job['enabled'] for job in self.jobs))
        self.api.events['b'].update(etag='d', status='confirmed')
        self.sync.run()
        self.assertEqual(len(self.store.tasks(self.caller)), 1)

    def test_inflight_edit_and_delete_conflict(self):
        from unittest.mock import patch
        s, c = self.store, self.caller
        row = s.add_task(c, 'Start', deadline=self.now+86400000)
        write = self.api.write
        def interleave(*args):
            self.assertFalse(s.db.in_transaction)
            s.update_task(c, row['id'], {'task': 'Later'})
            return write(*args)
        with patch.object(self.api, 'write', side_effect=interleave):
            self.sync.run()
        self.assertTrue(self.sync.links()[0]['dirty'])
        self.sync.run()
        key, = self.api.events
        self.assertEqual(self.api.events[key]['summary'], '[TODO] Later')
        self.api.events[key].update(etag='z', status='cancelled')
        s.update_task(c, row['id'], {'task': 'Save me'})
        self.sync.run()
        self.assertEqual(self.sync.conflicts()[0]['reason'], 'overlap')
        self.assertEqual(s.tasks(c)[0]['task'], 'Save me')
        self.sync.resolve(key, 'john')
        self.sync.run()
        self.assertEqual(len(self.api.events), 2)

    def test_add_complete_before_poll_and_rollback(self):
        self.sync.run()
        s, c = self.store, self.caller
        row = s.add_task(c, 'Fast', deadline=self.now)
        s.update_task(c, row['id'], {'done': True})
        self.sync.run()
        self.assertEqual(self.api.writes, 1)
        with self.assertRaises(RuntimeError), s.db:
            s.db.execute('BEGIN IMMEDIATE')
            s.update_task(c, row['id'], {'task': 'rollback'})
            raise RuntimeError()
        self.assertFalse(self.sync.links()[0]['dirty'])
        self.assertEqual(s.tasks(c)[0]['task'], 'Fast')

    def test_optional_reminder_and_unsupported_series(self):
        self.api.events['r'] = dict(id='r', etag='x', summary='[REMINDER] Tea',
            start={'dateTime': '2030-05-01T10:00:00+07:00'}, end={'dateTime': '2030-05-01T11:00:00+07:00'})
        self.api.events['s'] = dict(self.api.events['r'], id='s', summary='Complex',
                                    recurrence=['RRULE:FREQ=WEEKLY;INTERVAL=2'])
        self.sync.run()
        self.assertFalse(self.store.reminders(self.caller))
        self.assertEqual(self.sync.conflicts()[0]['reason'], 'unsupported')
        self.sync.reminders = True
        self.sync.run()
        row, = self.store.reminders(self.caller)
        self.assertEqual(row['task_type'], 'reminder')
        self.assertEqual(row['message'], 'Tea')
        self.assertIsNone(row['event_at'])
        self.assertEqual(len(self.jobs), 1)

    def test_precondition_and_failed_page(self):
        from john.calendar_api import CalendarError
        from unittest.mock import patch
        row = self.store.add_task(self.caller, 'Start', deadline=self.now)
        self.sync.run()
        key, = self.api.events
        self.store.update_task(self.caller, row['id'], {'task': 'John'})
        def race(*args):
            self.api.events[key].update(etag='changed', summary='[TODO] Google')
            raise CalendarError(412)
        with patch.object(self.api, 'write', side_effect=race):
            self.sync.run()
        self.assertEqual(self.sync.conflicts()[0]['reason'], 'overlap')
        with patch.object(self.api, 'changes', side_effect=CalendarError(500)):
            with self.assertRaises(CalendarError):
                self.sync.run()
        self.assertEqual(self.sync.sql('SELECT token FROM john_calendar_state').fetchone()[0], 'next')
        self.assertEqual(self.api.writes, 1)

    def test_block_copied_marker_and_handle_missing_marker(self):
        row = self.store.add_task(self.caller, 'Start', deadline=self.now)
        self.sync.run()
        key, = self.api.events
        event = self.api.events[key]
        self.api.events['copy'] = dict(event, id='copy', summary='Spoof')
        event.pop('extendedProperties')
        event.update(etag='changed', summary='Changed')
        self.sync.run()
        task, = self.store.tasks(self.caller)
        self.assertEqual(task['id'], row['id'])
        self.assertEqual(task['task'], 'Changed')
        self.assertEqual(self.sync.conflicts()[0]['eid'], 'copy')
