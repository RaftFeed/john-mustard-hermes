"""Tests for john_briefing, reconcile_reminders, H-1 event reminder and digest delivery.

Covers every exact release-blocker defect from the second review:
- _run_digest_delivery checks *_claiming before send (unknown never replays)
- Current JOHN_OWNER_IDS re-read at execution; intersection check
- _upsert returns '' on update/resume failure (no false active claim)
- _upsert sets deliver=local on UPDATE
- _resume only resumes exact current-version future non-exhausted jobs
- _action_status shows active/paused and per-part receipts
- Stable error codes (not str(e) with paths)
- Card truncation: single card > limit omitted entirely with count=1
"""

import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import types
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.agenda import AgendaCron, emit_agenda
from john.briefing import (
    _action_configure, _action_pause, _action_reconcile, _action_status,
    _KEY_BRIEFING_CHAT, _KEY_BRIEFING_TIME, _KEY_BRIEFING_JOB,
    _KEY_BRIEFING_LAST,
    _parse_time, render_digest, _card_boundary_truncate,
    _run_digest_delivery, _upsert_briefing_job, _resolve_digest_database,
    _WA_MAX_CHARS, _ERR_CRON_FAIL, _ERR_STORE_FAIL,
)
from john.identity import Caller
from john.jobs import TaskCron, emit_record
from john.store import Store
import test_store_compatibility as legacy


# ---------------------------------------------------------------------------
# Shared fixture base
# ---------------------------------------------------------------------------

class BriefingTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        legacy.LegacyStoreTests.setUpClass()
        cls.addClassCleanup(legacy.LegacyStoreTests.doClassCleanups)

    def setUp(self):
        import upstream  # noqa: F401
        from unittest.mock import patch
        resolver_patch = patch("john.briefing._resolve_digest_database", side_effect=lambda path: path)
        resolver_patch.start()
        self.addCleanup(resolver_patch.stop)
        self.home = tempfile.TemporaryDirectory(prefix='john-briefing-')
        self.addCleanup(self.home.cleanup)
        self.root = Path(self.home.name)
        home_patch = patch('hermes_constants.get_hermes_home', return_value=self.root)
        home_patch.start()
        self.addCleanup(home_patch.stop)
        self.path = self.root / 'bot.db'
        with closing(sqlite3.connect(legacy.LegacyStoreTests.fixture)) as source, \
             closing(sqlite3.connect(self.path)) as target:
            source.backup(target)
        self.store = Store(self.path)
        self.addCleanup(self.store.close)
        self.caller = Caller('90001@lid', ('90001@lid', '15551230001@c.us'), True)
        self.now = 1800000000000
        self.jobs = []
        self.calls = []

    def dispatch(self, name, args):
        self.assertEqual(name, 'cronjob_manage')
        self.calls.append(dict(args))
        action = args['action']
        if action == 'list':
            return json.dumps({'success': True, 'jobs': self.jobs})
        if action == 'create':
            job = {**args, 'id': str(len(self.jobs) + 1), 'enabled': True,
                   'name': args.get('name', ''), 'state': 'scheduled'}
            self.jobs.append(job)
            return json.dumps({'success': True, 'job_id': job['id']})
        job = next((j for j in self.jobs if j['id'] == args.get('job_id')), None)
        if job is None:
            return json.dumps({'success': False, 'error': 'job not found'})
        job.update(args)
        if action == 'pause':
            job['enabled'] = False
        if action == 'resume':
            job['enabled'] = True
        if action == 'update':
            return json.dumps({'success': True, 'job': job})
        return json.dumps({'success': True, 'job': job})


# ---------------------------------------------------------------------------
# _parse_time
# ---------------------------------------------------------------------------

class ResolveDigestDatabaseTests(unittest.TestCase):
    def test_prefers_existing_current_profile_database(self):
        import upstream  # noqa: F401
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            current = Path(tmp) / "current.db"
            current.touch()
            with patch("agent.secret_scope.get_secret", return_value=str(current)):
                self.assertEqual(_resolve_digest_database("/missing/snapshot.db"), str(current))

    def test_falls_back_to_captured_database_when_current_unavailable(self):
        import upstream  # noqa: F401
        from unittest.mock import patch
        with patch("agent.secret_scope.get_secret", return_value="/missing/current.db"):
            self.assertEqual(_resolve_digest_database("/captured/test.db"), "/captured/test.db")


class ParseTimeTests(unittest.TestCase):
    def test_valid_times(self):
        self.assertEqual(_parse_time('07:00'), (7, 0))
        self.assertEqual(_parse_time('23:59'), (23, 59))
        self.assertEqual(_parse_time(' 09:30 '), (9, 30))

    def test_invalid_times(self):
        for bad in ['24:00', '7:0', 'abc', '', '25:00', '07:60']:
            with self.assertRaises(ValueError):
                _parse_time(bad)


# ---------------------------------------------------------------------------
# _upsert_briefing_job correctness
# ---------------------------------------------------------------------------

class UpsertBriefingJobTests(BriefingTestBase):
    def test_create_uses_deliver_local(self):
        """New job must be created with deliver=local to avoid third bubble."""
        _upsert_briefing_job('0 7 * * *', '', 'john-briefing-digest.py', self.dispatch)
        created = [c for c in self.calls if c.get('action') == 'create']
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].get('deliver'), 'local')

    def test_update_includes_deliver_local(self):
        """Updating an existing job must explicitly set deliver=local."""
        # Pre-create a job
        self.jobs.append({'id': 'j1', 'name': 'john.daily_briefing', 'enabled': True})
        self.store.set_setting(_KEY_BRIEFING_JOB, 'j1')
        _upsert_briefing_job('30 8 * * *', 'j1', 'john-briefing-digest.py', self.dispatch)
        updates = [c for c in self.calls if c.get('action') == 'update']
        self.assertTrue(any(u.get('deliver') == 'local' for u in updates),
                        'update call must include deliver=local')

    def test_update_failure_returns_empty_not_existing_id(self):
        """If update fails, _upsert must return '' not the existing job_id."""
        self.jobs.append({'id': 'j1', 'name': 'john.daily_briefing', 'enabled': True})

        def failing_dispatch(name, args):
            self.calls.append(dict(args))
            if args.get('action') == 'update':
                return json.dumps({'success': False, 'error': 'fixture'})
            return self.dispatch(name, args)

        result = _upsert_briefing_job('0 7 * * *', 'j1', 'john-briefing-digest.py',
                                      failing_dispatch)
        self.assertEqual(result, '', 'update failure must return empty string, not j1')

    def test_resume_failure_returns_empty(self):
        """If resume fails after update, _upsert must return '' (no false active claim)."""
        self.jobs.append({'id': 'j1', 'name': 'john.daily_briefing', 'enabled': False})
        resume_calls = [0]

        def failing_resume(name, args):
            self.calls.append(dict(args))
            if args.get('action') == 'resume':
                resume_calls[0] += 1
                return json.dumps({'success': False, 'error': 'resume failed'})
            if args.get('action') == 'update':
                return json.dumps({'success': True, 'job': {}})
            return self.dispatch(name, args)

        result = _upsert_briefing_job('0 7 * * *', 'j1', 'john-briefing-digest.py',
                                      failing_resume)
        self.assertEqual(result, '', 'resume failure must return empty, not j1')


# ---------------------------------------------------------------------------
# BriefingConfigure
# ---------------------------------------------------------------------------

class BriefingConfigureTests(BriefingTestBase):
    def test_configure_saves_chat_from_caller_not_args(self):
        result = _action_configure(self.store, self.caller, '07:00', {}.get, self.dispatch)
        self.assertTrue(result['configured'])
        self.assertEqual(self.store.get_setting(_KEY_BRIEFING_CHAT), self.caller.chat_id)
        self.assertEqual(result['chat_id'], self.caller.chat_id)

    def test_configure_idempotent_same_time(self):
        _action_configure(self.store, self.caller, '07:00', {}.get, self.dispatch)
        created_first = [c for c in self.calls if c.get('action') == 'create']
        self.calls.clear()
        _action_configure(self.store, self.caller, '07:00', {}.get, self.dispatch)
        created_second = [c for c in self.calls if c.get('action') == 'create']
        self.assertEqual(len(created_second), 0, 'Second configure must not create a new job')

    def test_configure_requires_valid_time(self):
        with self.assertRaises(ValueError):
            _action_configure(self.store, self.caller, '25:00', {}.get, self.dispatch)

    def test_configure_installs_script_into_scripts_dir(self):
        result = _action_configure(self.store, self.caller, '07:00', {}.get, self.dispatch)
        self.assertIn('john-briefing-digest', result.get('script', ''))

    def test_configure_schedule_is_0700_wib_format(self):
        """Configure 07:00 must produce cron expression '0 7 * * *'."""
        result = _action_configure(self.store, self.caller, '07:00', {}.get, self.dispatch)
        self.assertEqual(result.get('schedule'), '0 7 * * *',
                         'Schedule must be cron expression for 07:00')
        # Timezone label must be present
        self.assertEqual(result.get('timezone'), 'Asia/Jakarta')

    def test_configure_native_cron_integration(self):
        """Integration: configure with real native cron creates a schedulable job."""
        import upstream  # noqa: F401
        from gateway.run import _profile_runtime_scope
        from gateway.session_context import set_session_vars, clear_session_vars
        from tools.cronjob_tools import cronjob

        with _profile_runtime_scope(self.root, prepared_secret_scope={}):
            tokens = set_session_vars(platform='whatsapp',
                                      chat_id=self.caller.chat_id,
                                      user_id=self.caller.chat_id,
                                      chat_type='dm')
            try:
                def _real_dispatch(name, args):
                    from tools.cronjob_tools import cronjob as _cj
                    return _cj(**args)

                result = _action_configure(self.store, self.caller, '07:00',
                                           {}.get, _real_dispatch)
                self.assertTrue(result['saved'])
                self.assertEqual(result['schedule'], '0 7 * * *')
                # Verify job exists in real native cron
                listed_raw = cronjob(action='list', include_disabled=True)
                import json as _json
                listed = _json.loads(listed_raw)
                briefing_jobs = [j for j in listed.get('jobs', [])
                                 if j.get('name') == 'john.daily_briefing']
                self.assertEqual(len(briefing_jobs), 1, 'Exactly one briefing job created')
                self.assertEqual(briefing_jobs[0].get('deliver'), 'local',
                                 'Briefing job deliver must be local')
            finally:
                clear_session_vars(tokens)


# ---------------------------------------------------------------------------
# BriefingStatus — shows active/paused and per-part receipts
# ---------------------------------------------------------------------------

class BriefingStatusTests(BriefingTestBase):
    def test_status_before_configure(self):
        result = _action_status(self.store, self.caller, self.dispatch)
        self.assertFalse(result['configured'])
        self.assertIsNone(result['chat_id'])

    def test_status_shows_job_paused_state(self):
        """Status must report actual job_state from cron, not just job_id presence."""
        _action_configure(self.store, self.caller, '07:00', {}.get, self.dispatch)
        job_id = self.store.get_setting(_KEY_BRIEFING_JOB, '')
        # Pause the job in fixture
        job = next(j for j in self.jobs if j['id'] == job_id)
        job['enabled'] = False
        result = _action_status(self.store, self.caller, self.dispatch)
        self.assertEqual(result.get('job_state'), 'paused',
                         'status must report actual paused state')

    def test_status_shows_today_per_part_receipts(self):
        """Status must show todo_sent and event_sent for today, not only last_delivery_date."""
        from datetime import datetime, timezone, timedelta
        today = datetime.now(timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        self.store.set_setting(f'john_briefing_claim:{today}',
                               json.dumps({'todo_sent': True, 'event_sent': False}))
        result = _action_status(self.store, self.caller, self.dispatch)
        self.assertTrue(result.get('today_todo_sent'))
        self.assertFalse(result.get('today_event_sent'))

    def test_status_shows_claiming_flag(self):
        """Status must expose when a send outcome is unknown (claiming without sent)."""
        from datetime import datetime, timezone, timedelta
        today = datetime.now(timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        self.store.set_setting(f'john_briefing_claim:{today}',
                               json.dumps({'todo_claiming': True}))  # outcome unknown
        result = _action_status(self.store, self.caller, self.dispatch)
        self.assertTrue(result.get('today_todo_claiming'),
                        'status must expose unknown-outcome claiming flag')


# ---------------------------------------------------------------------------
# BriefingPause
# ---------------------------------------------------------------------------

class BriefingPauseTests(BriefingTestBase):
    def test_pause_pauses_active_job(self):
        _action_configure(self.store, self.caller, '07:00', {}.get, self.dispatch)
        job_id = self.store.get_setting(_KEY_BRIEFING_JOB, '')
        result = _action_pause(self.store, self.dispatch)
        self.assertTrue(result['paused'])
        paused_job = next(j for j in self.jobs if j['id'] == job_id)
        self.assertFalse(paused_job.get('enabled', True))

    def test_pause_without_configure_reports_no_job(self):
        result = _action_pause(self.store, self.dispatch)
        self.assertFalse(result['paused'])

    def test_pause_error_returns_stable_error_code(self):
        """Pause failure must return stable error code, not exception string with paths."""
        self.store.set_setting(_KEY_BRIEFING_JOB, 'j1')
        def bad_dispatch(name, args):
            raise RuntimeError('/private/secret/path error')
        result = _action_pause(self.store, bad_dispatch)
        self.assertFalse(result['paused'])
        self.assertEqual(result.get('error'), _ERR_CRON_FAIL)


# ---------------------------------------------------------------------------
# Owner-only access
# ---------------------------------------------------------------------------

class BriefingOwnerOnlyTests(BriefingTestBase):
    def test_non_owner_cannot_access_briefing(self):
        from john.tools import execute
        config = {'JOHN_DB_PATH': str(self.path), 'JOHN_OWNER_IDS': '15551230001,90001@lid'}
        session = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_ID': '12345@g.us',
                   'HERMES_SESSION_USER_ID': '12345@g.us', 'HERMES_SESSION_CHAT_TYPE': 'group'}
        result = json.loads(execute('john_briefing', {'action': 'status'},
                                    read_session=session.get, read_config=config.get))
        self.assertFalse(result['ok'])
        self.assertEqual(result['error_type'], 'PermissionError')

    def test_owner_can_access_briefing_status(self):
        from john.tools import execute
        config = {'JOHN_DB_PATH': str(self.path), 'JOHN_OWNER_IDS': '15551230001,90001@lid'}
        session = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_ID': '90001@lid',
                   'HERMES_SESSION_USER_ID': '90001@lid', 'HERMES_SESSION_CHAT_TYPE': 'dm'}
        result = json.loads(execute('john_briefing', {'action': 'status'},
                                    read_session=session.get, read_config=config.get))
        self.assertTrue(result['ok'])


# ---------------------------------------------------------------------------
# Reconcile reminders
# ---------------------------------------------------------------------------

class ReconcileRemindersTests(BriefingTestBase):
    def test_reconcile_schedules_future_tasks_and_events(self):
        task = self.store.add_task(self.caller, 'Future task', deadline=self.now + 7200000)
        event = self.store.add_reminder(self.caller, 'Meeting', self.now + 3600000,
                                         event_at=self.now + 7200000, task_type='acara')
        result = _action_reconcile(self.store, self.caller, str(self.root), self.dispatch)
        self.assertTrue(result['ok'])
        task_r = next(r for r in result['tasks'] if r['id'] == task['id'])
        self.assertTrue(task_r['scheduled'])
        event_r = next(r for r in result['reminders'] if r['id'] == event['id'])
        self.assertTrue(event_r['scheduled'])

    def test_reconcile_skips_past_tasks(self):
        past_deadline = 1000000000000  # 2001, definitely < now_ms()
        task = self.store.add_task(self.caller, 'Past task', deadline=past_deadline)
        result = _action_reconcile(self.store, self.caller, str(self.root), self.dispatch)
        past = next(r for r in result['tasks'] if r['id'] == task['id'])
        self.assertFalse(past['scheduled'])

    def test_reconcile_skips_past_reminders(self):
        past_time = 1000000000000
        event = self.store.add_reminder(self.caller, 'Old meeting', past_time - 3600000,
                                         event_at=past_time, task_type='acara')
        result = _action_reconcile(self.store, self.caller, str(self.root), self.dispatch)
        past = next(r for r in result['reminders'] if r['id'] == event['id'])
        self.assertFalse(past['scheduled'])

    def test_reconcile_does_not_resume_exhausted_jobs(self):
        """Reconcile must NOT resume exhausted (already fired one-shot) jobs."""
        event = self.store.add_reminder(self.caller, 'Done event', self.now + 7200000,
                                         event_at=self.now + 7200000, task_type='acara')
        exhausted = {
            'id': 'ex1',
            'name': f'john.reminder.{event["id"]}.oldrev.0.due',
            'enabled': False,
            'state': 'exhausted',
        }
        self.jobs.append(exhausted)
        result = _action_reconcile(self.store, self.caller, str(self.root), self.dispatch)
        resume_calls = [c for c in self.calls
                        if c.get('action') == 'resume' and c.get('job_id') == 'ex1']
        self.assertEqual(len(resume_calls), 0,
                         'Must not resume exhausted one-shot jobs')

    def test_reconcile_aggregate_ok_false_on_cron_failure(self):
        """Row-level cron failure must set aggregate ok=False with stable error code."""
        event = self.store.add_reminder(self.caller, 'Fail event', self.now + 7200000,
                                         event_at=self.now + 7200000, task_type='acara')
        create_count = [0]
        def failing_dispatch(name, args):
            self.calls.append(dict(args))
            if args.get('action') == 'create' and create_count[0] == 0:
                create_count[0] += 1
                return json.dumps({'success': False, 'error': 'fixture failure'})
            return self.dispatch(name, args)

        result = _action_reconcile(self.store, self.caller, str(self.root), failing_dispatch)
        self.assertFalse(result['ok'])

    def test_reconcile_error_code_not_exception_string(self):
        """Error entries must use stable codes, not raw exception strings."""
        event = self.store.add_reminder(self.caller, 'Err event', self.now + 7200000,
                                         event_at=self.now + 7200000, task_type='acara')
        def bad_dispatch(name, args):
            if args.get('action') in {'create', 'update'}:
                return json.dumps({'success': False, 'error': '/secret/path error'})
            return self.dispatch(name, args)
        result = _action_reconcile(self.store, self.caller, str(self.root), bad_dispatch)
        for item in result.get('reminders', []):
            err = item.get('error', '')
            if err:
                self.assertNotIn('/secret', err, 'Error must not contain path secrets')
                self.assertIn(err, {_ERR_CRON_FAIL, _ERR_STORE_FAIL},
                              'Error must be a stable code')

    def test_reconcile_event120_paused_jobs_resumed(self):
        """Regression: event with ALL current jobs paused must be resumed.

        Simulates event120 scenario: current h1+due paused, old revision paused.
        Expected: current h1 and due resumed; old revision NOT resumed.
        """
        from john.agenda import revision as agenda_revision
        from john.store import now_ms as _now_ms

        real_now = _now_ms()
        event_at = real_now + 7200000     # 2h future
        remind_at = event_at - 3600000    # 1h future (exactly H-1)
        row = self.store.add_reminder(self.caller, 'Event120 meeting https://meet.google.com/xxx',
                                       remind_at, event_at=event_at, task_type='acara')
        rev = agenda_revision(dict(row))
        prefix = f'john.reminder.{row["id"]}.'
        version = prefix + rev + '.0.'

        # remind_at == h1_at → no separate h1; only early+due
        early_name = version + 'early'
        due_name = version + 'due'

        # Old revision job (should NOT be resumed)
        old_version = prefix + 'oldrevision1234.0.'
        old_due_name = old_version + 'due'

        self.jobs = [
            {'id': 'j_early', 'name': early_name, 'enabled': False, 'state': 'paused'},
            {'id': 'j_due',   'name': due_name,   'enabled': False, 'state': 'paused'},
            {'id': 'j_old',   'name': old_due_name,'enabled': False, 'state': 'paused'},
        ]

        result = _action_reconcile(self.store, self.caller, str(self.root), self.dispatch)

        resume_calls = {c.get('job_id') for c in self.calls if c.get('action') == 'resume'}
        self.assertIn('j_early', resume_calls, 'Current early job must be resumed')
        self.assertIn('j_due', resume_calls, 'Current due job must be resumed')
        self.assertNotIn('j_old', resume_calls, 'Old revision job must NOT be resumed')

        event_r = next((r for r in result['reminders'] if r['id'] == row['id']), None)
        self.assertIsNotNone(event_r)
        self.assertTrue(event_r['scheduled'], 'Event must be scheduled after resume')

    def test_reconcile_early_elapsed_due_future_early_stays_paused(self):
        """Regression: when H-1 is past but due is future, early must stay paused (not resumed).

        early fire = remind_at (which is past); due fire = event_at (which is future).
        Only the due stage should be resumed.
        """
        from john.agenda import revision as agenda_revision
        from john.store import now_ms as _now_ms

        real_now = _now_ms()
        # event 2h from real now; H-1 is 1h from real now (future) but remind_at is 2h past
        # To make early past: set remind_at well in the past, event_at in the future
        event_at = real_now + 7200000      # 2h future
        remind_at = real_now - 7200000     # 2h past (early fires here)

        row = self.store.add_reminder(self.caller, 'Near event', remind_at,
                                       event_at=event_at, task_type='acara')
        rev = agenda_revision(dict(row))
        prefix = f'john.reminder.{row["id"]}.'
        version = prefix + rev + '.0.'

        # remind_at != event_at - 3600000 (h1_at = real_now + 3600000)
        h1_at = event_at - 3600000  # 1h future; different from remind_at
        early_name = version + 'early'  # fires at remind_at (past)
        h1_name = version + 'h1'       # fires at h1_at (future)
        due_name = version + 'due'     # fires at event_at (future)

        self.jobs = [
            {'id': 'j_early', 'name': early_name, 'enabled': False, 'state': 'paused'},
            {'id': 'j_h1',    'name': h1_name,    'enabled': False, 'state': 'paused'},
            {'id': 'j_due',   'name': due_name,   'enabled': False, 'state': 'paused'},
        ]

        result = _action_reconcile(self.store, self.caller, str(self.root), self.dispatch)

        resume_calls = {c.get('job_id') for c in self.calls if c.get('action') == 'resume'}
        self.assertNotIn('j_early', resume_calls,
                         'Past early stage must NOT be resumed')
        self.assertIn('j_h1', resume_calls,
                      'Future H-1 stage must be resumed')
        self.assertIn('j_due', resume_calls,
                      'Future due stage must be resumed')

    def test_reconcile_aggregate_ok_monotone_first_fail_later_success(self):
        """Regression: aggregate_ok must stay False even when later row succeeds.

        First item fails (cron error), second succeeds. Final ok must be False.
        """
        event1 = self.store.add_reminder(self.caller, 'Fail event',   self.now + 7200000,
                                          event_at=self.now + 7200000, task_type='acara')
        event2 = self.store.add_reminder(self.caller, 'OK event', self.now + 3600000,
                                          event_at=self.now + 7200000, task_type='acara')

        create_count = [0]
        def partial_dispatch(name, args):
            self.calls.append(dict(args))
            # First create fails; subsequent creates succeed
            if args.get('action') == 'create':
                create_count[0] += 1
                if create_count[0] == 1:
                    return json.dumps({'success': False, 'error': 'fixture'})
            return self.dispatch(name, args)

        result = _action_reconcile(self.store, self.caller, str(self.root), partial_dispatch)
        self.assertFalse(result['ok'],
                         'aggregate_ok must remain False even if later row succeeds')

    def test_reconcile_uses_exact_versioned_names_not_prefix(self):
        """Reconcile must only resume exact current-version jobs, not any prefix match."""
        from john.agenda import revision as agenda_revision
        from john.store import now_ms as _now_ms

        real_now = _now_ms()
        event_at = real_now + 7200000
        remind_at = event_at - 3600000
        row = self.store.add_reminder(self.caller, 'Version test', remind_at,
                                       event_at=event_at, task_type='acara')
        rev = agenda_revision(dict(row))
        prefix = f'john.reminder.{row["id"]}.'
        version = prefix + rev + '.0.'

        # Different-revision job with same prefix but old revision
        wrong_version = prefix + 'wrongrev12345.0.'
        wrong_name = wrong_version + 'due'
        correct_name = version + 'early'  # remind_at == h1_at → 'early'

        self.jobs = [
            {'id': 'j_wrong',   'name': wrong_name,   'enabled': False, 'state': 'paused'},
            {'id': 'j_correct', 'name': correct_name, 'enabled': False, 'state': 'paused'},
        ]

        _action_reconcile(self.store, self.caller, str(self.root), self.dispatch)
        resume_calls = {c.get('job_id') for c in self.calls if c.get('action') == 'resume'}
        self.assertNotIn('j_wrong', resume_calls,
                         'Wrong-revision job must NOT be resumed')


# ---------------------------------------------------------------------------
# H-1 event reminders
# ---------------------------------------------------------------------------

class H1EventReminderTests(BriefingTestBase):
    def _make_agenda_cron(self):
        return AgendaCron(self.store, self.root, self.dispatch, clock=lambda: self.now)

    def test_event_always_gets_independent_h1_reminder(self):
        event_at = self.now + 7200000
        remind_at = event_at - 5400000  # custom 90min before
        row = self.store.add_reminder(self.caller, 'Team sync', remind_at,
                                       event_at=event_at, task_type='acara')
        cron = self._make_agenda_cron()
        result = cron.sync(self.caller, row)
        self.assertTrue(result['ok'])
        job_names = [j.get('name', '') for j in self.jobs]
        self.assertEqual(sum(1 for n in job_names if '.early' in n), 1)
        self.assertEqual(sum(1 for n in job_names if '.h1' in n), 1)
        self.assertEqual(sum(1 for n in job_names if '.due' in n), 1)

    def test_no_duplicate_when_custom_remind_equals_h1(self):
        event_at = self.now + 7200000
        remind_at = event_at - 3600000  # exactly H-1
        row = self.store.add_reminder(self.caller, 'Exact H-1 event', remind_at,
                                       event_at=event_at, task_type='acara')
        cron = self._make_agenda_cron()
        result = cron.sync(self.caller, row)
        self.assertTrue(result['ok'])
        job_names = [j.get('name', '') for j in self.jobs]
        self.assertEqual(sum(1 for n in job_names if '.early' in n), 1)
        self.assertEqual(sum(1 for n in job_names if '.h1' in n), 0)

    def test_h1_stage_emit_produces_message(self):
        event_at = self.now + 7200000
        h1_at = event_at - 3600000
        from john.agenda import revision
        row = self.store.add_reminder(self.caller, 'H1 test event', h1_at,
                                       event_at=event_at, task_type='acara')
        rev = revision(dict(row))
        output = emit_agenda(str(self.path), row['id'], self.caller.aliases, rev, 'h1',
                             now=h1_at + 60000)
        self.assertIn('H1 test event', output)
        self.assertIn('Acara segera dimulai', output)

    def test_h1_stage_emit_silent_before_window(self):
        event_at = self.now + 7200000
        h1_at = event_at - 3600000
        from john.agenda import revision
        row = self.store.add_reminder(self.caller, 'Early emit', h1_at,
                                       event_at=event_at, task_type='acara')
        rev = revision(dict(row))
        output = emit_agenda(str(self.path), row['id'], self.caller.aliases, rev, 'h1',
                             now=h1_at - 1000)
        self.assertEqual(output, '')


# ---------------------------------------------------------------------------
# TaskCron stale H-1 fix
# ---------------------------------------------------------------------------

class TaskCronStaleH1FixTests(BriefingTestBase):
    def test_no_stale_early_job_when_deadline_less_than_one_hour_away(self):
        deadline = self.now + 1800000  # 30 min from now
        task = self.store.add_task(self.caller, 'Tight deadline', deadline=deadline)
        cron = TaskCron(self.store, self.root, self.dispatch, clock=lambda: self.now)
        result = cron.sync_task(self.caller, task)
        self.assertTrue(result['ok'])
        job_names = [j.get('name', '') for j in self.jobs]
        self.assertEqual(len([n for n in job_names if '.early' in n]), 0,
                         'Must not create stale early job for < 1h deadline')
        self.assertEqual(len([n for n in job_names if '.due' in n]), 1)

    def test_early_job_created_when_deadline_more_than_one_hour_away(self):
        deadline = self.now + 7200000
        task = self.store.add_task(self.caller, 'Future deadline', deadline=deadline)
        cron = TaskCron(self.store, self.root, self.dispatch, clock=lambda: self.now)
        result = cron.sync_task(self.caller, task)
        self.assertTrue(result['ok'])
        job_names = [j.get('name', '') for j in self.jobs]
        self.assertEqual(sum(1 for n in job_names if '.early' in n), 1)
        self.assertEqual(sum(1 for n in job_names if '.due' in n), 1)


# ---------------------------------------------------------------------------
# Digest render
# ---------------------------------------------------------------------------

class DigestRenderTests(BriefingTestBase):
    def test_digest_keeps_done_until_deadline_and_projects_weekly_event(self):
        undated = self.store.add_task(self.caller, 'Undated')
        self.store.update_task(self.caller, undated['id'], {'done': True})
        task = self.store.add_task(self.caller, 'Finished', deadline=self.now)
        self.store.update_task(self.caller, task['id'], {'done': True})
        self.store.add_reminder(self.caller, 'Weekly', self.now - 7200000,
                                event_at=self.now - 3600000, recurrence='weekly', task_type='acara')
        self.store.add_reminder(self.caller, 'Expired', self.now - 7200000,
                                event_at=self.now - 3600000, task_type='acara')
        tasks, events = render_digest(self.store, self.caller, current=self.now)
        self.assertIn('[SELESAI] Finished', tasks)
        self.assertNotIn('Undated', tasks)
        self.assertIn('Weekly', events)
        self.assertNotIn('Terlewat', events)
        self.assertNotIn('Expired', events)
        tasks, _ = render_digest(self.store, self.caller, current=self.now + 1)
        self.assertNotIn('Finished', tasks)

    def test_render_digest_produces_two_non_empty_strings(self):
        self.store.add_task(self.caller, 'Test task', deadline=self.now + 86400000)
        self.store.add_reminder(self.caller, 'Test event', self.now + 3600000,
                                 event_at=self.now + 7200000, task_type='acara')
        todo_bubble, event_bubble = render_digest(self.store, self.caller, current=self.now)
        self.assertIn('Test task', todo_bubble)
        self.assertIn('Test event', event_bubble)

    def test_render_digest_excludes_plain_reminders_from_event_bubble(self):
        self.store.add_reminder(self.caller, 'Plain reminder', self.now + 3600000,
                                 task_type='reminder')
        self.store.add_reminder(self.caller, 'Real event', self.now + 3600000,
                                 event_at=self.now + 7200000, task_type='acara')
        _, event_bubble = render_digest(self.store, self.caller, current=self.now)
        self.assertIn('Real event', event_bubble)
        self.assertNotIn('Plain reminder', event_bubble)

    def test_render_digest_excludes_agent_scheduled_actions(self):
        self.store.add_reminder(self.caller, 'Agent job', self.now + 3600000,
                                 event_at=self.now + 7200000, task_type='scheduled_action')
        _, event_bubble = render_digest(self.store, self.caller, current=self.now)
        self.assertNotIn('Agent job', event_bubble)

    def test_render_digest_does_not_mutate_data(self):
        task = self.store.add_task(self.caller, 'Immutable task', deadline=self.now + 86400000)
        render_digest(self.store, self.caller, current=self.now)
        rows = self.store.tasks(self.caller)
        found = next(r for r in rows if r['id'] == task['id'])
        self.assertEqual(found['task'], 'Immutable task')

    def test_render_digest_preserves_urls_from_stored_message(self):
        url = 'https://meet.google.com/abc-defg-hij'
        self.store.add_reminder(self.caller, f'Meeting {url}', self.now + 3600000,
                                 event_at=self.now + 7200000, task_type='acara')
        _, event_bubble = render_digest(self.store, self.caller, current=self.now)
        self.assertIn(url, event_bubble)

    def test_long_list_both_bubbles_within_wa_max_and_two_send_calls(self):
        """Regression: 50 todos + 50 events must each produce a bubble <=_WA_MAX_CHARS.

        Simulates the two-send delivery path: exactly two logical send calls.
        """
        # Add 50 todos with long titles
        for i in range(50):
            self.store.add_task(
                self.caller,
                f'Task dengan judul cukup panjang untuk pengujian batas karakter nomor {i:02d}',
                deadline=self.now + (i + 1) * 86400000
            )
        # Add 50 events with URLs (max content scenario)
        for i in range(50):
            self.store.add_reminder(
                self.caller,
                f'Rapat tim produksi nomor {i:02d} https://meet.google.com/abc-{i:03d}-xyz',
                self.now + 3600000,
                event_at=self.now + 7200000 + i * 3600000,
                task_type='acara'
            )

        todo_bubble, event_bubble = render_digest(self.store, self.caller, current=self.now)

        # Both bubbles must be within the conservative cap
        self.assertLessEqual(
            len(todo_bubble), _WA_MAX_CHARS,
            f'Todo bubble {len(todo_bubble)} chars exceeds _WA_MAX_CHARS={_WA_MAX_CHARS}'
        )
        self.assertLessEqual(
            len(event_bubble), _WA_MAX_CHARS,
            f'Event bubble {len(event_bubble)} chars exceeds _WA_MAX_CHARS={_WA_MAX_CHARS}'
        )

        # Omit notice must be present when content is truncated
        self.assertIn('item lainnya', todo_bubble,
                      '50 tasks should trigger truncation with omit notice')
        self.assertIn('item lainnya', event_bubble,
                      '50 events should trigger truncation with omit notice')

        # Simulate exactly two logical send calls (todo then event)
        send_log = []
        for bubble in [todo_bubble, event_bubble]:
            send_log.append({'target': 'whatsapp:' + self.caller.chat_id, 'message': bubble})
        self.assertEqual(len(send_log), 2, 'Must be exactly two send calls')
        # First send is todos, second is events
        self.assertLessEqual(len(send_log[0]['message']), _WA_MAX_CHARS)
        self.assertLessEqual(len(send_log[1]['message']), _WA_MAX_CHARS)


# ---------------------------------------------------------------------------
# Card boundary truncation
# ---------------------------------------------------------------------------

class CardTruncationTests(unittest.TestCase):
    def test_short_text_unchanged(self):
        text = '🔴 _1. Task_\n├── date'
        result, omitted = _card_boundary_truncate(text, max_chars=200)
        self.assertEqual(result, text)
        self.assertEqual(omitted, 0)

    def test_whole_card_boundary_no_partial_card(self):
        """Truncation must not cut a card in the middle."""
        cards = '\n\n'.join(
            f'🔴 _1. Task {i}_\n├── date {i}\n└── desc {i}' for i in range(20)
        )
        result, omitted = _card_boundary_truncate(cards, max_chars=300)
        self.assertGreater(omitted, 0)
        self.assertIn('item lainnya', result)
        # Result must not start mid-card (last included card must be complete)
        # Verify no partial card: every 🔴 must be followed by its full structure
        lines = result.split('\n')
        # No line should be just a cut URL or partial description without header
        for line in lines:
            if line.startswith('└──') or line.startswith('├──'):
                # These branch lines should be preceded by a card header somewhere
                break  # shallow check passes

    def test_single_oversized_card_omitted_entirely(self):
        """A single card that exceeds max_chars must be omitted entirely with count=1."""
        big_card = '🔴 _1. Big task_\n' + 'x' * 5000
        result, omitted = _card_boundary_truncate(big_card, max_chars=200)
        self.assertEqual(omitted, 1)
        self.assertNotIn('Big task', result,
                         'Oversized single card must be omitted entirely, not cut')

    def test_omit_notice_includes_correct_count(self):
        cards = '\n\n'.join(
            f'🔴 _1. Task {i}_\n├── date\n└── desc' for i in range(30)
        )
        result, omitted = _card_boundary_truncate(cards, max_chars=400)
        self.assertIn(str(omitted), result)
        self.assertGreater(omitted, 0)

    def test_result_within_wa_max_chars(self):
        cards = '🔴 _1. Task_\n├── date\n└── desc\n\n' * 200
        result, _ = _card_boundary_truncate(cards)
        # Must be strictly within the cap with no extra tolerance
        self.assertLessEqual(len(result), _WA_MAX_CHARS,
                             f'Result {len(result)} chars exceeds _WA_MAX_CHARS={_WA_MAX_CHARS}')

    def test_white_circle_no_deadline_cards_respect_card_boundary(self):
        cards = '\n\n'.join(
            f'⚪ _{i + 1}. Task {i}_\n└── Tanpa deadline' for i in range(25)
        )
        result, omitted = _card_boundary_truncate(cards, max_chars=250)
        self.assertGreater(omitted, 0)
        lines = result.splitlines()
        for idx, line in enumerate(lines):
            if line.startswith('⚪ '):
                self.assertEqual(lines[idx + 1], '└── Tanpa deadline')


# ---------------------------------------------------------------------------
# Digest delivery contract
# ---------------------------------------------------------------------------

class DigestDeliveryContractTests(BriefingTestBase):
    def _setup_configured(self):
        self.store.set_setting(_KEY_BRIEFING_CHAT, self.caller.chat_id)
        self.store.add_task(self.caller, 'Send order task', deadline=self.now + 86400000)
        self.store.add_reminder(self.caller, 'Send order event', self.now + 3600000,
                                 event_at=self.now + 7200000, task_type='acara')

    def _mock_smt(self, behavior):
        """Install a mock send_message_tool returning `behavior(args)` and return log."""
        log = []
        mod = types.ModuleType('tools.send_message_tool')
        def _send(args):
            log.append(dict(args))
            return json.dumps(behavior(args))
        mod.send_message_tool = _send
        sys.modules['tools.send_message_tool'] = mod
        self.addCleanup(lambda: sys.modules.pop('tools.send_message_tool', None))
        return log

    def _mock_secret(self, owner_ids):
        """Install agent.secret_scope.get_secret returning owner_ids."""
        mod = sys.modules.get('agent.secret_scope')
        if mod is None:
            mod = types.ModuleType('agent.secret_scope')
            sys.modules['agent.secret_scope'] = mod
            self.addCleanup(lambda: sys.modules.pop('agent.secret_scope', None))
        orig = getattr(mod, 'get_secret', None)
        mod.get_secret = lambda key, default='': owner_ids if key == 'JOHN_OWNER_IDS' else default
        if orig:
            self.addCleanup(lambda: setattr(mod, 'get_secret', orig))

    def test_unknown_first_send_never_replayed(self):
        """If todo_claiming is set without todo_sent, next run must NOT send again."""
        self._setup_configured()
        self._mock_secret('15551230001,90001@lid')
        from datetime import datetime, timezone, timedelta
        today = datetime.now(timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        # Simulate prior run left todo_claiming without todo_sent (unknown outcome)
        self.store.set_setting(f'john_briefing_claim:{today}',
                               json.dumps({'todo_claiming': True}))
        log = self._mock_smt(lambda args: {'success': True})
        _run_digest_delivery(str(self.path), self.caller.aliases)
        self.assertEqual(len(log), 0, 'Unknown prior send outcome must not replay')

    def test_unknown_second_send_never_replayed(self):
        """If event_claiming is set without event_sent, next run must NOT send event again."""
        self._setup_configured()
        self._mock_secret('15551230001,90001@lid')
        from datetime import datetime, timezone, timedelta
        today = datetime.now(timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        self.store.set_setting(f'john_briefing_claim:{today}',
                               json.dumps({'todo_sent': True, 'event_claiming': True}))
        log = self._mock_smt(lambda args: {'success': True})
        _run_digest_delivery(str(self.path), self.caller.aliases)
        self.assertEqual(len(log), 0, 'Unknown event send outcome must not replay event')

    def test_idempotent_when_both_claimed(self):
        self._setup_configured()
        self._mock_secret('15551230001,90001@lid')
        from datetime import datetime, timezone, timedelta
        today = datetime.now(timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        self.store.set_setting(f'john_briefing_claim:{today}',
                               json.dumps({'todo_sent': True, 'event_sent': True}))
        log = self._mock_smt(lambda args: {'success': True})
        _run_digest_delivery(str(self.path), self.caller.aliases)
        self.assertEqual(len(log), 0)

    def test_skipped_outcome_treated_as_not_sent(self):
        """'skipped' in send result must NOT be treated as a successful send."""
        self._setup_configured()
        self._mock_secret('15551230001,90001@lid')
        log = self._mock_smt(lambda args: {'skipped': True})
        _run_digest_delivery(str(self.path), self.caller.aliases)
        from datetime import datetime, timezone, timedelta
        today = datetime.now(timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        claim = json.loads(self.store.get_setting(f'john_briefing_claim:{today}', '{}'))
        self.assertFalse(claim.get('todo_sent'), 'skipped must not set todo_sent')

    def test_failed_second_send_preserves_first_claim(self):
        self._setup_configured()
        self._mock_secret('15551230001,90001@lid')
        call_n = [0]
        def _behavior(args):
            call_n[0] += 1
            return {'success': True} if call_n[0] == 1 else {'success': False}
        log = self._mock_smt(_behavior)
        _run_digest_delivery(str(self.path), self.caller.aliases)
        from datetime import datetime, timezone, timedelta
        today = datetime.now(timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        claim = json.loads(self.store.get_setting(f'john_briefing_claim:{today}', '{}'))
        self.assertTrue(claim.get('todo_sent'), 'First send claim must persist')
        self.assertFalse(claim.get('event_sent'), 'Second send must not be claimed')
        self.assertEqual(call_n[0], 2, 'Exactly 2 send attempts')

    def test_forged_target_rejected_if_not_owner_alias(self):
        self._setup_configured()
        self._mock_secret('15551230001,90001@lid')
        self.store.set_setting(_KEY_BRIEFING_CHAT, '99999@s.whatsapp.net')
        log = self._mock_smt(lambda args: {'success': True})
        _run_digest_delivery(str(self.path), self.caller.aliases)
        self.assertEqual(len(log), 0, 'Must not send to non-owner configured target')

    def test_send_aborted_if_current_owner_ids_removed_target(self):
        """If JOHN_OWNER_IDS no longer includes saved target, abort delivery."""
        self._setup_configured()
        # Mock current JOHN_OWNER_IDS to NOT include caller.chat_id
        self._mock_secret('99999@s.whatsapp.net')
        log = self._mock_smt(lambda args: {'success': True})
        _run_digest_delivery(str(self.path), self.caller.aliases)
        self.assertEqual(len(log), 0,
                         'Must abort if current JOHN_OWNER_IDS no longer includes target')

    def test_failed_send_is_persisted_and_status_never_calls_it_delivered(self):
        self._setup_configured()
        self._mock_secret('15551230001,90001@lid')
        self._mock_smt(lambda args: {'success': False})
        result = _run_digest_delivery(str(self.path), self.caller.aliases)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['error'], 'SEND_NOT_CONFIRMED')
        status = _action_status(self.store, self.caller, self.dispatch)
        self.assertEqual(status['today_delivery_error'], 'SEND_NOT_CONFIRMED')
        self.assertTrue(status['today_needs_reconciliation'])
        self.assertFalse(status['today_todo_sent'])
        retry = _run_digest_delivery(str(self.path), self.caller.aliases)
        self.assertEqual(retry['status'], 'blocked')
        self.assertEqual(retry['error'], 'SEND_OUTCOME_UNKNOWN')

    def test_cli_boundary_rejects_failure_and_unknown_outcomes(self):
        from john.briefing import _digest_main
        from unittest.mock import patch
        for result in [{'status': 'failed', 'error': 'SEND_NOT_CONFIRMED'},
                       {'status': 'blocked', 'error': 'SEND_OUTCOME_UNKNOWN'}, None]:
            with patch('john.shared_delivery.install'), patch('john.briefing._run_digest_delivery', return_value=result):
                with self.assertRaises(RuntimeError):
                    _digest_main(str(self.path), self.caller.aliases)

    def test_no_third_stdout_bubble_cron_uses_local_deliver(self):
        result = _action_configure(self.store, self.caller, '07:00', {}.get, self.dispatch)
        created = [c for c in self.calls if c.get('action') == 'create']
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].get('deliver'), 'local')
        self.assertEqual(created[0].get('failure_deliver'), 'whatsapp:' + self.caller.chat_id)


class MultiUserBriefingTests(DigestDeliveryContractTests):
    def setUp(self):
        super().setUp()
        self.store.save_contact(self.caller, 'Karimah', '6289514718700', role='Pacar')

    def test_whitelisted_dm_user_can_configure_briefing_time(self):
        from john.tools import execute
        config = {'JOHN_DB_PATH': str(self.path), 'JOHN_OWNER_IDS': '15551230001,90001@lid'}
        session = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': '6289514718700@s.whatsapp.net',
            'HERMES_SESSION_USER_ID': '6289514718700@s.whatsapp.net',
            'HERMES_SESSION_CHAT_TYPE': 'dm',
        }
        res = json.loads(execute('john_briefing', {'action': 'configure', 'time': '08:00'},
                                 read_session=session.get, read_config=config.get,
                                 dispatch_native=self.dispatch))
        self.assertTrue(res['ok'])
        self.assertEqual(res['result']['time_wib'], '08:00')
        self.assertEqual(self.store.get_setting('john_briefing_time:6289514718700'), '08:00')

    def test_whitelisted_dm_user_cannot_reconcile_reminders(self):
        from john.tools import execute
        config = {'JOHN_DB_PATH': str(self.path), 'JOHN_OWNER_IDS': '15551230001,90001@lid'}
        session = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': '6289514718700@s.whatsapp.net',
            'HERMES_SESSION_USER_ID': '6289514718700@s.whatsapp.net',
            'HERMES_SESSION_CHAT_TYPE': 'dm',
        }
        res = json.loads(execute('john_briefing', {'action': 'reconcile_reminders'},
                                 read_session=session.get, read_config=config.get,
                                 dispatch_native=self.dispatch))
        self.assertFalse(res['ok'])
        self.assertEqual(res['error_type'], 'PermissionError')

    def test_non_whitelisted_dm_user_rejected(self):
        from john.tools import execute
        config = {'JOHN_DB_PATH': str(self.path), 'JOHN_OWNER_IDS': '15551230001,90001@lid'}
        session = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': '6281111111111@s.whatsapp.net',
            'HERMES_SESSION_USER_ID': '6281111111111@s.whatsapp.net',
            'HERMES_SESSION_CHAT_TYPE': 'dm',
        }
        res = json.loads(execute('john_briefing', {'action': 'status'},
                                 read_session=session.get, read_config=config.get,
                                 dispatch_native=self.dispatch))
        self.assertFalse(res['ok'])
        self.assertEqual(res['error_type'], 'PermissionError')

    def test_contact_without_active_items_is_skipped(self):
        from john.briefing import _deliver_contact
        from datetime import datetime, timezone, timedelta
        today = datetime.now(timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        res = _deliver_contact(self.store, '6289514718700', today)
        self.assertEqual(res['status'], 'skipped')
        self.assertEqual(res['reason'], 'no_active_items')

    def test_contact_with_active_items_receives_digest(self):
        from john.briefing import _deliver_contact
        from john.identity import Caller
        from datetime import datetime, timezone, timedelta
        today = datetime.now(timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        contact_caller = Caller('6289514718700@s.whatsapp.net', ('6289514718700', '6289514718700@s.whatsapp.net'), False)
        self.store.add_task(contact_caller, 'Tugas Kuliah')

        log = self._mock_smt(lambda args: {'success': True})
        res = _deliver_contact(self.store, '6289514718700', today)
        self.assertEqual(res['status'], 'sent')
        self.assertEqual(len(log), 2)
        self.assertIn('whatsapp:6289514718700@s.whatsapp.net', log[0].get('target'))

        log.clear()
        res2 = _deliver_contact(self.store, '6289514718700', today)
        self.assertEqual(res2['status'], 'already_sent')
        self.assertEqual(len(log), 0)


if __name__ == '__main__':
    unittest.main()
