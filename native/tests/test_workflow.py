import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import upstream
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.identity import Caller
from john.workflow import Workflow


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'workflow.db'
        self.w = Workflow(self.path)
        self.owner = Caller('12345', ('12345',), True)

    def tearDown(self):
        self.w.close()
        self.tmp.cleanup()

    def add(self, key='one'):
        return self.w.enqueue(self.owner, key, 'Implement scoped task', 'No business mutations')

    def test_serial_restart_barrier_and_explicit_resume_no_replay(self):
        first, second = self.add(), self.add('two')
        claim = self.w.claim()
        self.assertEqual(claim['task_id'], first['task_id'])
        self.assertIsNone(self.w.claim())
        proof = {'stage': 'committed', 'local_sha': 'a' * 40, 'uncertain_effects': True}
        self.w.observe(claim['task_id'], claim['token'], proof, alive=False,
                       max_attempts=2, stagnant_limit=3)
        self.w.close()
        self.w = Workflow(self.path)
        self.assertIsNone(self.w.claim())
        with self.assertRaises(ValueError):
            self.w.control(self.owner, first['task_id'], 'resume')
        proof['uncertain_effects'] = False
        self.w.reconcile(first['task_id'], proof)
        self.assertIsNone(self.w.claim())
        self.w.control(self.owner, first['task_id'], 'resume')
        resumed = self.w.claim()
        self.assertEqual(resumed['task_id'], first['task_id'])
        self.assertEqual(json.loads(resumed['evidence'])['local_sha'], 'a' * 40)
        self.assertNotEqual(resumed['token'], claim['token'])
        self.assertEqual(self.w.list(self.owner)[1]['task_id'], second['task_id'])

    def test_request_dedup_steering_and_capability_scope(self):
        first = self.add()
        self.assertEqual(self.add()['task_id'], first['task_id'])
        self.w.claim()
        self.w.control(self.owner, first['task_id'], 'steer', 'Preserve existing transport')
        self.w.control(self.owner, first['task_id'], 'steer', 'Preserve existing transport')
        self.assertEqual(self.w.list(self.owner)[0]['steering'], ['Preserve existing transport'])
        self.assertIsNone(self.w.claim())
        for caller in [Caller('123@g.us', ('123@g.us',)), Caller('99999', ('99999',))]:
            with self.assertRaises(PermissionError):
                self.w.enqueue(caller, 'bad', 'bad', '')
            with self.assertRaises(PermissionError):
                self.w.list(caller)

    def test_stagnation_is_bounded_and_notices_do_not_replay(self):
        self.add()
        claim = self.w.claim()
        for _ in range(4):
            stop = self.w.observe(claim['task_id'], claim['token'], {'stage': 'search'},
                                  alive=True, max_attempts=2, stagnant_limit=3)
        self.assertTrue(stop)
        self.assertEqual(self.w.list(self.owner)[0]['state'], 'blocked')
        self.assertIsNone(self.w.claim())
        notices = self.w.take_notices(self.owner.chat_id)
        self.assertEqual(len({r['transition'] for r in notices}), len(notices))
        self.assertEqual(len(notices), 3)
        self.w.close()
        self.w = Workflow(self.path)
        self.assertEqual(self.w.take_notices(self.owner.chat_id), [])

    def test_native_dispatcher_cannot_pick_workflow_tasks(self):
        row = self.add()
        task = self.w.board.get_task(self.w.db, row['task_id'])
        self.assertEqual(task.status, 'blocked')

    def test_completion_opens_next_job_only_with_verified_acceptance(self):
        first = self.add()
        self.add('second')
        claim = self.w.claim()
        self.w.observe(claim['task_id'], claim['token'], {}, alive=False, max_attempts=2, stagnant_limit=3)
        with self.assertRaises(ValueError):
            self.w.finish(first['task_id'], {'uncertain_effects': False})
        self.w.finish(first['task_id'], {'uncertain_effects': False, 'acceptance_verified': True})
        self.assertNotEqual(self.w.claim()['task_id'], first['task_id'])

    def test_restart_stops_external_worker_and_preserves_queue(self):
        from john.workflow_supervisor import recover
        home = Path(self.tmp.name) / 'profile'
        self.w.close()
        self.path = home / 'runtime/john-workflow.db'
        self.w = Workflow(self.path)
        first = self.add()
        self.add('second')
        self.w.claim()
        self.w.db.execute('UPDATE john_workflow SET unit=? WHERE task_id=?', ('john-opencode-fixture', first['task_id']))
        self.w.db.commit()
        with patch('john.workflow_supervisor.unit_alive', side_effect=[True, False]), \
                patch('john.workflow_supervisor.command') as stop:
            recover(home)
        stop.assert_called_once_with(['systemctl', '--user', 'stop', 'john-opencode-fixture'])
        self.assertEqual(self.w.list(self.owner)[0]['state'], 'interrupted')
        self.assertIsNone(self.w.claim())

    def test_worker_model_is_catalog_validated_and_attempt_bounded(self):
        from john.workflow_supervisor import launch, policy
        settings = policy(Path(self.tmp.name))
        self.add()
        row = self.w.claim()
        row['body'] = 'Implement fixture only'
        with patch('john.workflow_supervisor.command', return_value='missing-model'):
            with self.assertRaises(RuntimeError):
                launch(Path(self.tmp.name), Path(self.tmp.name), row, settings)
        row['attempt'] = settings['max_attempts'] + 1
        with patch('john.workflow_supervisor.command', return_value='\n'.join(settings['worker_models'])):
            with self.assertRaises(RuntimeError):
                launch(Path(self.tmp.name), Path(self.tmp.name), row, settings)

    def test_native_cron_supervisor_registration_is_deduplicated(self):
        from john.workflow_tool import ensure_supervisor
        jobs = []
        def dispatch(name, args):
            if args['action'] == 'list':
                return {'success': True, 'jobs': jobs}
            jobs.append({**args, 'id': 'fixture-supervisor'})
            return {'success': True, 'job_id': 'fixture-supervisor'}
        home = Path(self.tmp.name) / 'home'
        (home / 'runtime').mkdir(parents=True)
        ensure_supervisor(home, self.owner, dispatch)
        ensure_supervisor(home, self.owner, dispatch)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]['deliver'], 'whatsapp:12345')
        self.assertTrue(jobs[0]['no_agent'])
        self.assertTrue((home / 'scripts' / jobs[0]['script']).is_file())

    def test_workflow_tool_denies_group_even_when_schema_visible(self):
        from john.workflow_tool import execute
        session = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_ID': '12345@g.us',
                   'HERMES_SESSION_CHAT_TYPE': 'group', 'HERMES_SESSION_USER_ID': '12345'}
        result = json.loads(execute({'action': 'start', 'title': 'bad', 'instructions': 'bad'},
                            read_session=session.get, read_config=lambda key, default='': '12345',
                            home=Path(self.tmp.name) / 'must-not-create'))
        self.assertFalse(result['ok'])
        self.assertFalse((Path(self.tmp.name) / 'must-not-create').exists())

    def test_verified_owner_alias_preserves_each_jobs_notification_origin(self):
        owner = Caller('12345', ('12345', '90001@lid'), True)
        first = self.w.enqueue(owner, 'first-origin', 'First', 'Scoped task')
        second = self.w.enqueue(Caller('90001@lid', owner.aliases, True),
                                'second-origin', 'Second', 'Scoped task')
        self.assertEqual(first['origin'], '12345')
        self.assertEqual(second['origin'], '90001@lid')

    def test_supervisor_schedule_uses_real_native_cron_in_isolated_profile(self):
        from john.workflow_tool import ensure_supervisor
        from gateway.run import _profile_runtime_scope
        from tools.cronjob_tools import cronjob
        from cron.jobs import use_cron_store
        home = Path(self.tmp.name) / 'isolated-profile'
        home.mkdir()
        (home / 'config.yaml').write_text('{}')
        (home / 'runtime').mkdir()
        with _profile_runtime_scope(home), use_cron_store(home):
            ensure_supervisor(home, self.owner, lambda name, args: cronjob(**args))
            result = json.loads(cronjob(action='list', include_disabled=True))
        self.assertTrue(result['success'])
        self.assertEqual(len(result['jobs']), 1)


class OperationalConfigTests(unittest.TestCase):
    def test_managed_defaults_and_transport_drift_preserve_aliases(self):
        sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
        from operational_config import profile_settings, drift
        config = {'model_aliases': {'existing': 'catalog-id'}}
        for key, value in profile_settings('owner').items():
            node = config
            parts = key.split('.')
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = value
        self.assertEqual(drift(config, 'owner'), [])
        self.assertEqual(config['model']['default'], 'ag/gemini-3.8-flash-medium')
        config['platforms']['whatsapp']['enabled'] = True
        self.assertEqual(drift(config, 'owner'), ['platforms.whatsapp.enabled'])
        self.assertEqual(config['model_aliases'], {'existing': 'catalog-id'})


import test_plugin_tools as secretary_helpers


class SecretaryConcurrencyTests(unittest.TestCase):
    setUpClass = classmethod(secretary_helpers.PluginToolTests.setUpClass.__func__)
    setUp = secretary_helpers.PluginToolTests.setUp
    run_tool = secretary_helpers.PluginToolTests.run_tool

    def test_held_technical_worker_does_not_lock_business_tools_or_reminders(self):
        from john.agenda import AgendaCron, emit_agenda, revision
        from john.store import Store
        home = Path(self.home.name)
        queue = Workflow(home / 'technical.db')
        self.addCleanup(queue.close)
        owner = Caller('90001@lid', ('90001@lid',), True)
        queue.enqueue(owner, 'hold', 'Held engineering task', 'Wait at safe boundary')
        queue.claim()  # Deliberately held; no worker completion.
        task = self.run_tool('john_tasks', {'action': 'add', 'task': 'Secretary remains available'})
        self.assertTrue(task['ok'], task)
        changed = self.run_tool('john_tasks', {'action': 'update', 'id': task['result']['id'],
                                             'changes': {'done': True}})
        self.assertTrue(changed['ok'], changed)
        self.assertIsNone(queue.claim())
        store = Store(self.path)
        self.addCleanup(store.close)
        reminder = store.add_reminder(owner, 'Concurrent reminder', 1900000000000)
        output = emit_agenda(self.path, reminder['id'], owner.aliases, revision(reminder), 'due',
                             now=1900000000000)
        self.assertIn('Concurrent reminder', output)
