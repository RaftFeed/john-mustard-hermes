"""Companion cron lifecycle uses only disposable profiles and fake native dispatch."""
from contextlib import closing
from pathlib import Path
import sys
import sqlite3
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john import heartbeat
from john.identity import Caller
from john.store import Store


class HeartbeatCronLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.database = self.home / 'business.db'
        with closing(sqlite3.connect(self.database)) as conn:
            conn.execute('CREATE TABLE bot_settings (key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER)')
            for table in ('todos', 'notes', 'reminders', 'logbook_books', 'logbook_entries'):
                conn.execute(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY)')
            conn.commit()
        self.caller = Caller('628111@s.whatsapp.net', ('628111@s.whatsapp.net', '628111'), True)
        self.config = {'JOHN_DB_PATH': str(self.database), 'JOHN_OWNER_IDS': '628111'}
        self.jobs = {}
        self.calls = []
        self.constants = types.SimpleNamespace(get_hermes_home=lambda: self.home)

    def dispatch(self, name, args):
        self.assertEqual(name, 'cronjob_manage')
        self.calls.append(dict(args))
        action = args['action']
        if action == 'list':
            return {'jobs': list(self.jobs.values())}
        if action == 'create':
            job_id = 'job-' + str(len(self.jobs))
            self.jobs[job_id] = {**args, 'id': job_id, 'enabled': True}
            return {'success': True, 'job_id': job_id}
        job_id = args['job_id']
        if action == 'remove':
            del self.jobs[job_id]
        elif action == 'update':
            self.jobs[job_id].update(args)
        elif action in {'pause', 'resume'}:
            self.jobs[job_id]['enabled'] = action == 'resume'
        return {'success': True}

    def execute(self, action, dispatch=None):
        with patch.dict(sys.modules, {'hermes_constants': self.constants}):
            return heartbeat.execute_heartbeat('john_heartbeat', {'action': action},
                caller=self.caller, read_config=self.config.get,
                dispatch_native=dispatch or self.dispatch)

    def test_configure_companion_is_no_agent_idempotent_and_pause_covers_both(self):
        result = self.execute('configure')
        self.assertTrue(result['active'])
        self.assertTrue(result['urgent_active'])
        urgent = next(j for j in self.jobs.values() if j['name'] == 'john.heartbeat.urgent')
        self.assertEqual(urgent['schedule'], '*/5 7-20 * * *')
        self.assertTrue(urgent['no_agent'])
        self.assertEqual(urgent['deliver'], 'local')
        script = self.home / 'scripts' / urgent['script']
        code = script.read_text(encoding='utf-8')
        self.assertIn('urgent_only=True', code)
        self.assertIn(repr(str(self.database)), code)
        self.assertIn(repr(self.caller.chat_id), code)
        compile(code, str(script), 'exec')

        self.execute('configure')
        self.assertEqual(len(self.jobs), 2)
        status = self.execute('status')
        self.assertTrue(status['urgent_job_enabled'])
        paused = self.execute('pause')
        self.assertTrue(paused['cron_paused'])
        self.assertTrue(paused['urgent_cron_paused'])
        self.assertTrue(all(not j['enabled'] for j in self.jobs.values()))
        self.execute('configure')
        self.assertTrue(all(j['enabled'] for j in self.jobs.values()))

    def test_companion_failure_is_reported_as_partial_configuration(self):
        def dispatch(name, args):
            if args['action'] == 'create' and args.get('name') == 'john.heartbeat.urgent':
                return {'success': False}
            return self.dispatch(name, args)
        result = self.execute('configure', dispatch)
        self.assertTrue(result['active'])
        self.assertFalse(result['urgent_active'])
        self.assertEqual(result['urgent_error'], 'CRON_CALL_FAILED')

    def test_existing_authorized_tick_installs_once_and_preserves_disabled_job(self):
        store = Store(self.database)
        try:
            store.set_setting('john_heartbeat_chat', self.caller.chat_id)
        finally:
            store.close()
        with patch.dict(sys.modules, {'hermes_constants': self.constants}), \
             patch.object(heartbeat, '_resolve_secret', side_effect=lambda key, default='', **kw: self.config.get(key, default)):
            heartbeat._ensure_urgent_job(self.database, self.caller.aliases, dispatch_native=self.dispatch)
            job = next(iter(self.jobs.values()))
            job['enabled'] = False
            self.calls.clear()
            heartbeat._ensure_urgent_job(self.database, self.caller.aliases, dispatch_native=self.dispatch)
        self.assertEqual(len(self.jobs), 1)
        self.assertFalse(job['enabled'])
        self.assertFalse(any(c['action'] in {'update', 'resume', 'create'} for c in self.calls))

    def test_companion_install_rejects_paused_or_changed_owner_scope(self):
        store = Store(self.database)
        try:
            store.set_setting('john_heartbeat_chat', self.caller.chat_id)
            store.set_setting('john_heartbeat_paused', '1')
        finally:
            store.close()
        with patch.dict(sys.modules, {'hermes_constants': self.constants}), \
             patch.object(heartbeat, '_resolve_secret', return_value='999111'):
            heartbeat._ensure_urgent_job(self.database, self.caller.aliases, dispatch_native=self.dispatch)
        self.assertEqual(self.jobs, {})
        store = Store(self.database)
        try:
            store.set_setting('john_heartbeat_paused', '0')
        finally:
            store.close()
        with patch.dict(sys.modules, {'hermes_constants': self.constants}), \
             patch.object(heartbeat, '_resolve_secret', return_value='999111'):
            heartbeat._ensure_urgent_job(self.database, self.caller.aliases, dispatch_native=self.dispatch)
        self.assertEqual(self.jobs, {})

    def test_entrypoint_forwards_urgent_flag_and_never_installs_recursively(self):
        with patch.object(heartbeat, '_ensure_urgent_job', create=True) as ensure, \
             patch.object(heartbeat, 'run_heartbeat', return_value={'status': 'quiet'}) as run, \
             patch('john.shared_delivery.install'):
            heartbeat._heartbeat_main(self.database, self.caller.aliases, urgent_only=True)
            self.assertTrue(run.call_args.kwargs['urgent_only'])
            ensure.assert_not_called()
            heartbeat._heartbeat_main(self.database, self.caller.aliases)
            ensure.assert_called_once()

    def test_urgent_cron_is_managed_for_bounded_failure_notices(self):
        from john.cron_notices import _is_john_managed_cron
        self.assertTrue(_is_john_managed_cron('john.heartbeat.urgent'))

    def test_generic_triage_failure_does_not_prevent_companion_upgrade(self):
        with patch.object(heartbeat, '_ensure_urgent_job') as ensure, \
             patch.object(heartbeat, 'run_heartbeat', return_value={'status': 'failed', 'error': 'TRIAGE_FAILED'}), \
             patch('john.shared_delivery.install'):
            with self.assertRaisesRegex(RuntimeError, 'TRIAGE_FAILED'):
                heartbeat._heartbeat_main(self.database, self.caller.aliases)
            ensure.assert_called_once()

    def test_lazy_upgrade_error_is_visible_in_status(self):
        with patch.object(heartbeat, '_ensure_urgent_job', side_effect=RuntimeError('private details')), \
             patch.object(heartbeat, 'run_heartbeat', return_value={'status': 'quiet'}), \
             patch('john.shared_delivery.install'):
            result = heartbeat._heartbeat_main(self.database, self.caller.aliases)
        self.assertEqual(result['urgent_error'], 'CRON_CALL_FAILED')
        status = self.execute('status')
        self.assertEqual(status['last_run']['urgent_error'], 'CRON_CALL_FAILED')
        self.assertNotIn('private details', str(status))


if __name__ == '__main__':
    unittest.main()
