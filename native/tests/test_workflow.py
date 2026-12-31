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

    def tool(self, args, home=None, **kwargs):
        from john.workflow_tool import execute
        session = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_ID': '12345',
                   'HERMES_SESSION_CHAT_TYPE': 'dm', 'HERMES_SESSION_USER_ID': '12345',
                   'HERMES_SESSION_MESSAGE_ID': 'fixture-message'}
        return json.loads(execute(args, read_session=session.get,
            read_config=lambda key, default='': '12345', home=home or self.path.parent, **kwargs))

    def test_status_missing_profile_does_not_create_store(self):
        home = Path(self.tmp.name) / 'missing-profile'
        self.assertEqual(self.tool({'action': 'status'}, home)['result'], [])
        self.assertFalse(home.exists())

    def test_safe_target_resolution_never_chooses_latest(self):
        first, second = self.add(), self.add('two')
        row, candidates = self.w.resolve(self.owner)
        self.assertIsNone(row)
        self.assertEqual([c['id'] for c in candidates], [first['task_id'], second['task_id']])
        self.assertIsNone(self.w.resolve(self.owner, title='Implement scoped task')[0])
        self.assertEqual(self.w.resolve(self.owner, first['task_id'])[0]['task_id'], first['task_id'])
        self.w.control(self.owner, second['task_id'], 'cancel')
        self.assertEqual(self.w.resolve(self.owner)[0]['task_id'], first['task_id'])
        self.assertEqual(len(self.w.status(self.owner, recent=True)), 2)
        self.assertEqual(len(self.w.status(self.owner)), 1)

    def test_status_keeps_queue_head_and_never_attests_baseline(self):
        first = self.add()
        claim = self.w.claim()
        baseline = {'local_sha': 'a' * 40, 'remote_main_sha': 'a' * 40, 'dirty': False,
                    'baseline_sha': 'a' * 40, 'has_change': False,
                    'blocker': 'no_verified_change', 'uncertain_effects': False}
        self.w.observe(claim['task_id'], claim['token'], baseline, alive=False, max_attempts=1, stagnant_limit=3)
        for i in range(25):
            self.add(str(i))
        status = self.w.status(self.owner, max_attempts=1)
        self.assertEqual(len(status), 20)
        self.assertEqual(status[0]['task_id'], first['task_id'])
        self.assertFalse(status[0]['evidence']['commit'])
        self.assertFalse(status[0]['evidence']['push'])
        self.assertFalse(status[0]['can_resume'])
        self.assertIn('Batas percobaan', status[0]['blocker'])

    def test_status_is_bounded_sanitized_and_delivery_unknown(self):
        row = self.w.enqueue(self.owner, 'unsafe', 'MEDIA:/etc/passwd',
            'token=private-secret /home/private/a https://user:pass@example.org ' + 'x' * 1000)
        self.w.control(self.owner, row['task_id'], 'steer', 'password=private-secret MEDIA:/tmp/a')
        claim = self.w.claim()
        proof = {'tests': [{'exit': 0}], 'local_sha': 'a' * 40, 'remote_main_sha': 'a' * 40,
                 'dirty': False, 'deploy_verified': True, 'token': 'private-secret', 'unit': '/home/private',
                 'delivery': True, 'uncertain_effects': False}
        self.w.observe(claim['task_id'], claim['token'], proof, alive=False, max_attempts=2, stagnant_limit=3)
        status = self.w.status(self.owner)[0]
        text = json.dumps(status)
        for forbidden in ('private-secret', 'MEDIA:', '/home/', '/etc/', 'https://', claim['token']):
            self.assertNotIn(forbidden, text)
        self.assertLessEqual(len(status['goal']), 600)
        self.assertEqual(status['evidence']['delivery'], 'unknown')
        self.assertTrue(status['evidence']['tests'])
        notices = self.w.take_notices(self.owner.chat_id)
        self.assertNotIn('MEDIA:', json.dumps(notices))
        from gateway.platforms.whatsapp_common import WhatsAppBehaviorMixin
        formatted = WhatsAppBehaviorMixin().format_message(notices[-1]['body'])
        self.assertNotIn('MEDIA:', formatted)
        self.assertNotIn('file://', formatted)
        self.assertIn('Menunggu lanjut eksplisit', notices[-1]['body'])
        self.assertEqual(self.w.take_notices(self.owner.chat_id), [])

    def test_tool_partial_schedule_failure_saved_once_and_readonly_status(self):
        home = Path(self.tmp.name) / 'tool-profile'
        with patch('john.workflow_tool.ensure_supervisor', side_effect=RuntimeError('cron failed')):
            result = self.tool({'action': 'start', 'title': 'Fixture', 'instructions': 'Scoped'}, home)
            duplicate = self.tool({'action': 'start', 'title': 'Fixture', 'instructions': 'Scoped'}, home)
        self.assertTrue(result['saved'])
        self.assertFalse(result['supervisor_active'])
        self.assertEqual(result['result']['task_id'], duplicate['result']['task_id'])
        with patch('john.workflow.Workflow.transaction', side_effect=AssertionError('read only')):
            status = self.tool({'action': 'status', 'recent': True}, home)
        self.assertEqual(len(status['result']), 1)
        bad = self.tool({'action': 'status', 'home': '/other-profile'}, home)
        self.assertFalse(bad['ok'])

    def test_recent_status_is_compact_and_id_keeps_the_details(self):
        home = Path(self.tmp.name) / 'compact'
        w = Workflow(home / 'runtime/john-workflow.db')
        self.addCleanup(w.close)
        for i in range(20):
            row = w.enqueue(self.owner, str(i), f'Job {i} ' + 'judul ' * 20, 'Tujuan panjang. ' * 200, engine='codex')
            w.control(self.owner, row['task_id'], 'steer', 'Arahan panjang. ' * 30)
            w.db.execute('UPDATE john_workflow SET evidence=? WHERE task_id=?', (json.dumps(
                {'john_audit': {'approved': True, 'summary': 'Ringkasan audit. ' * 60}}), row['task_id']))
        w.db.commit()
        listed = self.tool({'action': 'status', 'recent': True}, home)
        self.assertEqual(len(listed['result']), 20)
        self.assertLess(len(json.dumps(listed, ensure_ascii=False)), 12_000)
        entry = listed['result'][-1]
        self.assertEqual(entry['task_id'], row['task_id'])
        for key in ('title', 'state', 'stage', 'engine', 'job_mode', 'repo_name', 'attempts', 'can_resume',
                    'next_action', 'updated'):
            self.assertIn(key, entry)
        for key in ('goal', 'steering', 'john_audit', 'evidence', 'judge_findings'):
            self.assertNotIn(key, entry)
        detail = self.tool({'action': 'status', 'id': row['task_id'], 'recent': True}, home)['result']
        self.assertTrue(detail['goal'] and detail['steering'] and detail['john_audit']['summary'])
        w.control(self.owner, row['task_id'], 'cancel')
        self.assertNotIn('next_action', self.tool({'action': 'status', 'recent': True}, home)['result'][-1])

    def test_supervisor_setup_persists_blocker_and_success_clears_it(self):
        # Failure path: supervisor_active=False must survive in evidence and show blocker in status.
        home = Path(self.tmp.name) / 'sv-setup'
        with patch('john.workflow_tool.ensure_supervisor', side_effect=RuntimeError('cron failed')):
            result = self.tool({'action': 'start', 'title': 'Sv task', 'instructions': 'Scoped'}, home)
        self.assertFalse(result['supervisor_active'])
        status = self.tool({'action': 'status'}, home)
        entry = status['result'][0]
        self.assertEqual(entry['task_id'], result['result']['task_id'])
        self.assertIn('supervisor', entry['blocker'].lower())
        self.assertFalse(entry['supervisor_active'])
        # Dedup: same message-id returns same job, supervisor_active still False.
        with patch('john.workflow_tool.ensure_supervisor', side_effect=RuntimeError('cron failed')):
            dup = self.tool({'action': 'start', 'title': 'Sv task', 'instructions': 'Scoped'}, home)
        self.assertEqual(dup['result']['task_id'], result['result']['task_id'])
        # Existing job evidence survives supervisor_setup: add extra evidence field first.
        from john.workflow import Workflow
        w = Workflow(home / 'runtime/john-workflow.db')
        self.addCleanup(w.close)
        tid = result['result']['task_id']
        import json
        existing = json.loads(w.db.execute('SELECT evidence FROM john_workflow WHERE task_id=?', (tid,)).fetchone()[0])
        existing['custom_field'] = 'preserved'
        w.db.execute('UPDATE john_workflow SET evidence=? WHERE task_id=?', (json.dumps(existing), tid))
        w.db.commit()
        w.supervisor_setup(self.owner, tid, True)
        after = json.loads(w.db.execute('SELECT evidence FROM john_workflow WHERE task_id=?', (tid,)).fetchone()[0])
        self.assertTrue(after['supervisor_active'])
        self.assertEqual(after.get('custom_field'), 'preserved')

    def test_tool_clarifies_and_resume_uses_actual_policy(self):
        home = Path(self.tmp.name) / 'controls'
        path = home / 'runtime/john-workflow.db'
        w = Workflow(path)
        self.addCleanup(w.close)
        first = w.enqueue(self.owner, 'one', 'First', 'Scoped')
        w.enqueue(self.owner, 'two', 'Second', 'Scoped')
        ambiguous = self.tool({'action': 'steer', 'instructions': 'New direction'}, home)
        self.assertTrue(ambiguous['needs_clarification'])
        self.assertEqual(len(ambiguous['candidates']), 2)
        steered = self.tool({'action': 'steer', 'title': 'First', 'instructions': 'New direction'}, home)
        self.assertEqual(steered['result']['task_id'], first['task_id'])
        claim = w.claim()
        w.observe(claim['task_id'], claim['token'], {'uncertain_effects': False},
                  alive=False, max_attempts=3, stagnant_limit=3)
        w.db.execute('UPDATE john_workflow SET attempt=2 WHERE task_id=?', (first['task_id'],))
        w.db.commit()
        with patch('john.workflow_supervisor.policy', return_value={'max_attempts': 3}):
            resumed = self.tool({'action': 'resume', 'id': first['task_id']}, home)
        self.assertTrue(resumed['ok'], resumed)
        self.assertEqual(resumed['result']['state'], 'queued')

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

    def stopped(self, title, stage, *, attempt=1, autonomous=1, **proof):
        row = self.add(title)
        self.w.db.execute('UPDATE john_workflow SET state=?,stage=?,attempt=?,autonomous=?,evidence=? WHERE task_id=?',
                          ('blocked', stage, attempt, autonomous,
                           json.dumps({'uncertain_effects': False, 'worker_stopped': True, **proof}), row['task_id']))
        self.w.db.commit()
        return row['task_id']

    def test_safe_stopped_job_resumes_once(self):
        from john.workflow_supervisor import unblock_queue
        safe = self.stopped('safe', 'publish_failed')
        held = [self.stopped('uncertain', 'publish_failed', uncertain_effects=True),
                self.stopped('manual', 'publish_failed', autonomous=0),
                self.stopped('network', 'network_retry_pending'),
                self.stopped('approval', 'approval_invalid'),
                self.stopped('outage', 'publish_failed', publish_error_code='network_transient')]
        state = lambda ident: tuple(self.w.owned(self.owner, ident)[key] for key in ('state', 'stage'))
        before = [state(ident) for ident in held]
        unblock_queue(self.w, {'max_attempts': 2})
        self.assertEqual(state(safe), ('queued', 'auto_resumed'))
        self.assertEqual([state(ident) for ident in held], before)
        # A second stop is reported to the owner, even with attempts left.
        self.w.db.execute("UPDATE john_workflow SET state='blocked',stage='publish_failed' WHERE task_id=?", (safe,))
        self.w.db.commit()
        unblock_queue(self.w, {'max_attempts': 5})
        self.assertEqual(state(safe), ('blocked', 'publish_failed'))

    def test_stuck_job_closes_and_frees_the_queue(self):
        from john.workflow_supervisor import owner_notices, unblock_queue
        stuck = [self.stopped('failed', 'worker_exit_verifying', attempt=2, blocker='verification_tests_failed'),
                 self.stopped('conflict', 'rebase_conflict'),
                 self.stopped('rejected', 'audit_rejected')]
        waiting = self.add('waiting')
        self.w.take_notices(self.owner.chat_id)
        unblock_queue(self.w, {'max_attempts': 2})
        for ident in stuck:
            row = self.w.owned(self.owner, ident)
            self.assertEqual((row['state'], row['stage']), ('cancelled', 'auto_closed'))
        text = owner_notices(self.w, Path(self.tmp.name), self.owner.chat_id, 2)
        self.assertEqual(text.count('gw tutup'), 3)
        self.assertIn('tes belum lulus', text)
        self.assertIn('bentrok', text)
        self.assertNotIn('?', text)
        self.assertEqual(owner_notices(self.w, Path(self.tmp.name), self.owner.chat_id, 2), '')
        self.assertEqual(self.w.claim()['task_id'], waiting['task_id'])

    def test_unsafe_or_undecided_jobs_stay_open(self):
        from john.workflow_supervisor import unblock_queue
        held = [self.stopped('uncertain', 'publish_failed', attempt=2, uncertain_effects=True),
                self.stopped('alive', 'rebase_conflict', worker_stopped=False),
                self.stopped('manual', 'rebase_conflict', autonomous=0),
                self.stopped('approval', 'approval_invalid', attempt=2),
                self.stopped('steered', 'audit_stale', attempt=2),
                self.stopped('audit outage', 'audit_unavailable', attempt=2),
                self.stopped('retest', 'retest_pending', attempt=2),
                self.stopped('network', 'publish_failed', attempt=2, publish_error_code='network_transient')]
        external = self.stopped('external', 'audit_rejected', attempt=2)
        self.w.db.execute("UPDATE john_workflow SET repo_mode='vps_repo' WHERE task_id=?", (external,))
        judged = self.stopped('judged', 'worker_exit_verifying', attempt=2)
        self.w.db.execute('UPDATE john_workflow SET judge=1,auto_resumed=1 WHERE task_id=?', (judged,))
        self.w.db.commit()
        unblock_queue(self.w, {'max_attempts': 2, 'judge_max_rounds': 4})
        for ident in (*held, external, judged):
            self.assertEqual(self.w.owned(self.owner, ident)['state'], 'blocked')

    def test_second_stop_is_reported_without_asking(self):
        from john.workflow_supervisor import owner_notices, unblock_queue
        ident = self.stopped('stops twice', 'worker_stopped_wait_resume')
        unblock_queue(self.w, {'max_attempts': 3})
        self.assertEqual(owner_notices(self.w, Path(self.tmp.name), self.owner.chat_id, 3), '')
        row = self.w.claim()
        self.w.observe(ident, row['token'], {'uncertain_effects': False}, alive=False,
                       max_attempts=3, stagnant_limit=3)
        unblock_queue(self.w, {'max_attempts': 3})
        text = owner_notices(self.w, Path(self.tmp.name), self.owner.chat_id, 3)
        self.assertIn('berhenti lagi', text)
        self.assertNotIn('?', text)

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
        for kind, chat in [('group', '12345@g.us'), ('dm', '99999')]:
            session.update(HERMES_SESSION_CHAT_TYPE=kind, HERMES_SESSION_CHAT_ID=chat,
                           HERMES_SESSION_USER_ID='12345' if kind == 'group' else chat)
            with patch('john.workflow_tool.Path', side_effect=AssertionError('Auth before home access')):
                result = json.loads(execute({'action': 'status', 'recent': True},
                    read_session=session.get, read_config=lambda key, default='': '12345'))
            self.assertFalse(result['ok'])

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
        self.assertEqual(config['model']['default'], 'ag/gemini-helium-medium')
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
        queue.enqueue(owner, 'second', 'Queued engineering task', 'Wait behind first')
        queue.claim()  # Deliberately held; no worker completion.
        self.assertEqual([r['state'] for r in queue.status(owner)], ['starting', 'queued'])
        self.assertTrue(self.run_tool('john_tasks', {'action': 'list'})['ok'])
        self.assertTrue(self.run_tool('john_agenda', {'action': 'list'})['ok'])
        task = self.run_tool('john_tasks', {'action': 'add', 'task': 'Secretary remains available'})
        self.assertTrue(task['ok'], task)
        changed = self.run_tool('john_tasks', {'action': 'update', 'id': task['result']['id'],
                                             'changes': {'done': True}})
        self.assertTrue(changed['ok'], changed)
        restored = self.run_tool('john_tasks', {'action': 'update', 'id': task['result']['id'],
                                               'changes': {'done': False}})
        self.assertTrue(restored['ok'], restored)
        self.assertIsNone(queue.claim())
        store = Store(self.path)
        self.addCleanup(store.close)
        reminder = store.add_reminder(owner, 'Concurrent reminder', 1900000000000)
        output = emit_agenda(self.path, reminder['id'], owner.aliases, revision(reminder), 'due',
                             now=1900000000000)
        self.assertIn('Concurrent reminder', output)
