from datetime import datetime
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from migrate_schedule import reminder_plan


class ScheduleMigrationTests(unittest.TestCase):
    def setUp(self):
        self.now = int(datetime.fromisoformat('2026-11-04T10:00:00+07:00').timestamp() * 1000)
        self.row = {'id': 1, 'status': 'pending', 'deleted_at': None, 'recurrence': None,
                    'task_type': 'reminder', 'event_at': None, 'remind_at': self.now + 7200000}

    def test_sent_and_deleted_rows_never_replay(self):
        for patch in [{'status': 'sent'}, {'deleted_at': self.now}]:
            self.assertEqual(reminder_plan({**self.row, **patch}, self.now), [])

    def test_one_shot_uses_explicit_timezone_and_repeat_one(self):
        result = reminder_plan(self.row, self.now)[0]
        self.assertEqual(result['schedule'], '2026-11-04T12:00:00+07:00')
        self.assertEqual(result['repeat'], 1)

    def test_event_preserves_two_distinct_stages(self):
        row = {**self.row, 'task_type': 'event', 'event_at': self.now + 10800000}
        result = reminder_plan(row, self.now)
        self.assertEqual([part['stage'] for part in result], ['early', 'due'])
        self.assertEqual([part['schedule'][11:16] for part in result], ['12:00', '13:00'])

    def test_daily_uses_local_wall_clock_and_does_not_exhaust_after_one_run(self):
        result = reminder_plan({**self.row, 'recurrence': 'daily'}, self.now)[0]
        self.assertEqual(result['schedule'], '0 12 * * *')
        self.assertIsNone(result['repeat'])

    def test_custom_early_time_is_preserved_and_sent_early_is_not_recreated(self):
        event = self.now + 7200000
        row = {**self.row, 'task_type': 'event', 'event_at': event, 'remind_at': event - 1800000}
        self.assertEqual(reminder_plan(row, self.now)[0]['schedule'][11:16], '11:30')
        row['remind_at'] = event
        self.assertEqual([part['stage'] for part in reminder_plan(row, self.now)], ['due'])

    def test_overdue_one_shot_is_retained_for_review_without_auto_send(self):
        self.assertEqual(reminder_plan({**self.row, 'remind_at': self.now - 1}, self.now), [])

    def test_unknown_recurrence_stops_instead_of_dropping_obligation(self):
        with self.assertRaises(ValueError):
            reminder_plan({**self.row, 'recurrence': 'unsupported'}, self.now)
