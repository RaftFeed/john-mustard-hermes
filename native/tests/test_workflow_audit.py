"""The final review must independently read the same candidate before and after."""

import contextlib
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john import reflection, workflow_evidence as facts, workflow_notice as notice, workflow_audit as review
from john import workflow_supervisor as supervisor
from john.identity import Caller
from john.workflow import Workflow


def _connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, title TEXT, body TEXT)')
    return db


def _create_task(db, *, title, body, **kwargs):
    ident = 't_' + str(1 + db.execute('SELECT count(*) FROM tasks').fetchone()[0])
    db.execute('INSERT INTO tasks VALUES (?, ?, ?)', (ident, title, body))
    return ident


BOARD = {
    'hermes_cli': SimpleNamespace(kanban_db=SimpleNamespace(
        create_task=_create_task, get_task=lambda db, ident: SimpleNamespace(
            **db.execute('SELECT * FROM tasks WHERE id=?', (ident,)).fetchone()))),
    'hermes_cli.kanban_db_connect': SimpleNamespace(connect=_connect),
}
FONT = b'\0\1\0\0' + b'glyphs\0' * 60_000  # Larger than the text limit.


class JohnAuditTests(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], text=True).strip()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'owner'
        self.home.mkdir()
        (self.home / '.env').write_text('OPENAI_API_KEY=fixture-credential\n')
        (self.home / 'config.yaml').write_text(
            'model:\n  default: ag/test-chat\nauxiliary:\n  approval:\n'
            '    model: cx/test-approval\n    base_url: http://127.0.0.1:20128/v1\n')
        self.repo = self.root / 't_abc' / 'worktree'
        self.repo.mkdir(parents=True)
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Audit')
        self.git('config', 'user.email', 'audit@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        self.tracked = self.repo / 'main.py'
        self.tracked.write_text('old')
        self.git('add', 'main.py')
        self.git('commit', '-qm', 'base')
        self.row = {'task_id': 't_abc', 'repo_mode': 'vps_repo', 'repo_path': str(self.repo),
                    'steering': 'Keep existing output', 'attempt': 1}
        self.proof = {'baseline_sha': self.git('rev-parse', 'HEAD'),
                      'tests': [{'exit': 0, 'argv': ['npm test'], 'count': 42}],
                      'judge_approved': True, 'judge_summary': 'Looks good'}
        mocked = patch.object(review, '_call_reflection_llm',
                              return_value='{"approved":true,"summary":"Lulus"}')
        self.model = mocked.start()
        self.addCleanup(mocked.stop)

    def audit(self):
        return review.audit(self.home, self.root, self.row, self.proof, 'Implement task')

    def test_public_endpoint_is_auditable_but_signed_url_is_not(self):
        endpoint = 'https://oauth2.googleapis.com/token'
        name = 'TOKEN'
        self.tracked.write_text(f'{name} = {endpoint!r}')
        self.assertTrue(self.audit()['approved'])
        self.tracked.write_text(name + ' = ' + repr(endpoint + '?sig=private'))
        with self.assertRaises(review.Unauditable):
            self.audit()
        self.model.assert_called_once()

    def test_fast_path_requires_entire_diff_to_be_low_risk(self):
        from john.workflow_scope import low_risk_diff
        self.assertTrue(low_risk_diff(['docs/example.md', 'FEATURES.md']))
        for path in ('native/plugins/john/permission_gate.py', 'native/host/PERSONALITY.md',
                     'docs/auth.md', 'docs/deploy.md', 'native/scripts/unknown.py', 'docs/credentials.md'):
            self.assertFalse(low_risk_diff(['docs/example.md', path]))

    def test_self_update_uses_chat_model_and_real_diff_after_judge(self):
        self.row['repo_mode'] = 'john_self'
        self.tracked.write_text('implemented')
        self.git('commit', '-qam', 'candidate')
        self.proof['local_sha'] = self.git('rev-parse', 'HEAD')
        self.model.return_value = '{"approved":false,"summary":"Tes belum cukup"}'
        result = self.audit()
        self.assertFalse(result['approved'])
        self.assertEqual(result['summary'], 'Tes belum cukup')
        self.assertEqual(self.model.call_count, 1)
        payload = self.model.call_args.args[0]
        self.assertEqual(result['digest'], hashlib.sha256(payload.encode()).hexdigest())
        self.assertNotIn('fixture-credential', payload)
        body = json.loads(payload)
        self.assertIn('+implemented', body['patch'])
        self.assertIn('-old', body['patch'])
        self.assertEqual(body['tests'], self.proof['tests'])
        self.assertEqual(body['plan'], 'Implement task')
        self.assertEqual(body['steering'], self.row['steering'])
        self.assertTrue(body['judge_approved'])
        self.assertEqual(body['judge_summary'], 'Looks good')
        self.assertEqual(self.model.call_args.kwargs['model'], 'ag/test-chat')
        self.assertEqual(self.model.call_args.kwargs['api_url'], 'http://127.0.0.1:20128/v1/chat/completions')
        self.tracked.write_text('post-commit mutation')
        with self.assertRaises(RuntimeError):
            self.audit()
        self.assertEqual(self.model.call_count, 1)

    def test_vps_staged_unstaged_and_new_files_rechecked_after_model_call(self):
        self.tracked.write_text('unstaged')
        (self.repo / 'added.py').write_text('staged')
        self.git('add', 'added.py')
        new = self.repo / 'test with spaces.py'
        new.write_text('new test')
        self.assertTrue(self.audit()['approved'])
        body = json.loads(self.model.call_args.args[0])
        self.assertIn('+staged', body['patch'])
        self.assertIn('+unstaged', body['patch'])
        self.assertEqual(body['untracked'][new.name]['content'], 'new test')

        def mutate(*args, **kwargs):
            new.write_text('different test')
            return '{"approved":true,"summary":"Lulus"}'

        self.model.side_effect = mutate
        with self.assertRaises(RuntimeError):
            self.audit()

    def test_changed_since_tests_or_no_tests_never_go_to_model(self):
        self.row['autonomous'] = True
        self.tracked.write_text('tested')
        self.proof['tested_digest'] = review.candidate_digest(self.root, self.row)
        self.tracked.write_text('untested')
        with self.assertRaises(RuntimeError):
            self.audit()
        self.tracked.write_text('tested')
        self.proof['tests'] = []
        with self.assertRaises(RuntimeError):
            self.audit()
        self.model.assert_not_called()

    def test_missing_config_malformed_verdict_and_model_error_never_approve(self):
        self.tracked.write_text('candidate')
        for response in ('', '{}', '{"approved":"true","summary":"bad"}',
                         '{"approved":true,"summary":"fixture-credential"}'):
            self.model.return_value = response
            with self.assertRaises(RuntimeError):
                self.audit()
        self.model.side_effect = TimeoutError('private response')
        with self.assertRaises(RuntimeError) as error:
            self.audit()
        self.assertNotIn('private response', str(error.exception))
        self.model.reset_mock()
        (self.home / '.env').unlink()
        with self.assertRaises(RuntimeError):
            self.audit()
        self.model.assert_not_called()

    def test_empty_secret_binary_or_oversized_diff_never_leaves_host(self):
        with self.assertRaises(RuntimeError):
            self.audit()
        for name, content in (('.env', b'private'), ('settings', b'API_KEY="not-a-real-value"'),
                              ('blob', b'a\x00b'), ('huge', b'a' * (review._LIMIT + 1))):
            with self.subTest(name=name):
                path = self.repo / name
                path.write_bytes(content)
                with self.assertRaises(RuntimeError):
                    self.audit()
                path.unlink()
        self.model.assert_not_called()

    def test_font_and_image_files_are_audited_as_metadata(self):
        logo = self.repo / 'logo.png'
        logo.write_bytes(b'\x89PNG\r\n\x1a\n\0old')
        self.git('add', 'logo.png')
        self.git('commit', '-qm', 'logo')
        logo.write_bytes(b'\x89PNG\r\n\x1a\n\0new')
        font = self.repo / 'press start.ttf'
        font.write_bytes(FONT)
        self.assertTrue(self.audit()['approved'])
        assets = json.loads(self.model.call_args.args[0])['binary_assets']
        self.assertEqual(sorted(assets), ['logo.png', 'press start.ttf'])
        self.assertEqual(assets[font.name], {'type': 'ttf', 'size': len(FONT),
                                             'sha256': hashlib.sha256(FONT).hexdigest()})
        self.assertNotIn('glyphs', self.model.call_args.args[0])
        before = review.candidate_digest(self.root, self.row)
        font.write_bytes(FONT[:-1] + b'x')
        self.assertNotEqual(review.candidate_digest(self.root, self.row), before)

    def test_disguised_or_executable_binaries_stay_rejected(self):
        self.tracked.write_text('candidate')
        for name, content, mode in (('fake.ttf', b'\x7fELF\0', 0o644), ('tool.png', b'\x89PNG\r\n\x1a\n\0', 0o755),
                                    ('huge.ttf', FONT + bytes(review._ASSET_LIMIT), 0o644)):
            with self.subTest(name=name):
                path = self.repo / name
                path.write_bytes(content)
                path.chmod(mode)
                with self.assertRaises(review.Unauditable):
                    self.audit()
                path.unlink()
        self.model.assert_not_called()

    def test_publishable_john_changes_never_carry_binary_files(self):
        self.row['repo_mode'] = 'john_self'
        (self.repo / 'font.ttf').write_bytes(FONT)
        self.git('add', 'font.ttf')
        self.git('commit', '-qm', 'font')
        self.proof['local_sha'] = self.git('rev-parse', 'HEAD')
        with self.assertRaises(review.Unauditable):
            self.audit()

    def test_changed_files_keep_exact_names(self):
        (self.repo / 'index.html').write_text('old')
        (self.repo / 'before.txt').write_text('same content, renamed')
        self.git('add', '.')
        self.git('commit', '-qm', 'site')
        (self.repo / 'index.html').write_text('new')
        self.git('mv', 'before.txt', 'z after.txt')
        (self.repo / 'art.js').write_text('x')
        (self.repo / ' lead é.js').write_text('x')
        self.assertTrue(subprocess.check_output(
            ['git', '-C', str(self.repo), 'status', '--porcelain']).startswith(b' M index.html'))
        self.assertEqual(sorted(supervisor.changed_files(self.repo)),
                         [' lead é.js', 'art.js', 'index.html', 'z after.txt'])

    def vps_job(self, *, attempt=2, judge=False):
        self.enterContext(patch.dict(sys.modules, BOARD))
        self.now = 1_000_000.0
        workflow = Workflow(self.home / 'john-workflow.db', clock=lambda: self.now)
        self.addCleanup(workflow.close)
        self.owner = Caller('12345', ('12345',), True)
        with patch('john.workflow_repo.validate_vps_repo', return_value=self.repo):
            ident = workflow.enqueue(self.owner, 'k', 'Redesign portfolio', 'Build it', judge=judge, autonomous=True,
                                     repo_mode='vps_repo', repo_path=str(self.repo), test_cmd='npm test')['task_id']
        workflow.db.execute('UPDATE john_workflow SET attempt=? WHERE task_id=?', (attempt - 1, ident))
        workflow.db.commit()
        row = workflow.claim()
        task = self.root / ident
        task.mkdir()
        (task / f'worker-ok-{attempt}').touch()
        (task / 'started-steering.json').write_text(row['steering'])
        self.tracked.write_text('implemented')
        self.settings = {**supervisor.policy(self.home), 'max_attempts': 2, 'judge_max_rounds': 4}
        self.tests = self.enterContext(patch.object(supervisor, 'run_vps_test', return_value=(0, 'ok')))
        return workflow, row

    def at(self, workflow, ident):
        row = workflow.owned(self.owner, ident)
        return row['state'], row['stage'], row['attempt']

    def retry(self, workflow, seconds):
        self.now += seconds
        supervisor.retry_audits(workflow, self.home, self.root, self.settings)
        supervisor.unblock_queue(workflow, self.settings)

    def notices(self, workflow):
        with patch.object(notice, '_load_relay_config', return_value=None):
            return supervisor.owner_notices(workflow, self.home, '12345', 2)

    def test_auditor_outage_retries_the_audit_without_the_worker(self):
        for attempt in (1, 2):
            with self.subTest(attempt=attempt):
                self.setUp()
                workflow, row = self.vps_job(attempt=attempt)
                ident = row['task_id']
                self.model.side_effect = TimeoutError()
                supervisor.settle_vps_job(workflow, self.home, self.root, row, self.settings)
                supervisor.unblock_queue(workflow, self.settings)
                self.assertEqual(self.at(workflow, ident), ('blocked', 'audit_retry_pending', attempt))
                proof = json.loads(workflow.owned(self.owner, ident)['evidence'])
                self.assertEqual([test['exit'] for test in proof['tests']], [0])
                self.assertEqual(self.notices(workflow), '')
                summary = workflow.summary(workflow.owned(self.owner, ident), 2)
                self.assertNotIn('Batas percobaan', summary['blocker'])
                self.assertFalse(summary['can_resume'])
                self.retry(workflow, 60)
                self.assertEqual(self.tests.call_count, 1)
                self.model.side_effect = None
                self.retry(workflow, 60)
                self.assertEqual(self.at(workflow, ident), ('completed', 'verified', attempt))
                self.assertIn('selesai', self.notices(workflow))

    def test_audit_retries_are_bounded_and_owner_can_ask_again(self):
        workflow, row = self.vps_job()
        ident = row['task_id']
        self.model.side_effect = TimeoutError()
        supervisor.settle_vps_job(workflow, self.home, self.root, row, self.settings)
        self.retry(workflow, 120)
        self.assertEqual(self.at(workflow, ident), ('blocked', 'audit_retry_pending', 2))
        self.retry(workflow, 600)
        self.assertEqual(self.at(workflow, ident), ('blocked', 'audit_unavailable', 2))
        text = self.notices(workflow)
        self.assertIn('audit', text)
        self.assertNotIn('selesai', text)
        self.assertNotIn('Batas percobaan', workflow.summary(workflow.owned(self.owner, ident), 2)['blocker'])
        self.retry(workflow, 9999)
        self.assertEqual(self.tests.call_count, 3)
        self.model.side_effect = None
        workflow.control(self.owner, ident, 'resume', max_attempts=2)
        self.assertEqual(self.at(workflow, ident), ('blocked', 'audit_retry_pending', 2))
        self.retry(workflow, 120)
        self.assertEqual(self.at(workflow, ident), ('completed', 'verified', 2))

    def test_broken_test_runner_is_not_a_failed_test(self):
        workflow, row = self.vps_job(attempt=1)
        self.tests.side_effect = OSError('sandbox missing')
        supervisor.settle_vps_job(workflow, self.home, self.root, row, self.settings)
        self.assertEqual(self.at(workflow, row['task_id']), ('blocked', 'audit_retry_pending', 1))
        self.tests.side_effect = subprocess.TimeoutExpired('npm test', 1)
        self.retry(workflow, 120)
        self.assertEqual(self.at(workflow, row['task_id']), ('queued', 'alternate_model_reconciled', 1))

    def test_unauditable_files_still_run_tests_and_stop_once(self):
        workflow, row = self.vps_job(attempt=1)
        (self.repo / 'blob').write_bytes(b'a\0b')
        supervisor.settle_vps_job(workflow, self.home, self.root, row, self.settings)
        self.retry(workflow, 9999)
        self.assertEqual(self.at(workflow, row['task_id']), ('blocked', 'audit_unavailable', 1))
        self.assertEqual(self.tests.call_count, 1)
        self.assertEqual(json.loads(workflow.owned(self.owner, row['task_id'])['evidence'])['tests'][0]['exit'], 0)
        self.assertIn('berkas', self.notices(workflow))

    def test_retry_never_runs_with_uncertain_effects_or_new_instructions(self):
        workflow, row = self.vps_job()
        ident = row['task_id']
        self.model.side_effect = TimeoutError()
        supervisor.settle_vps_job(workflow, self.home, self.root, row, self.settings)
        proof = json.loads(workflow.owned(self.owner, ident)['evidence'])
        workflow.reconcile(ident, {**proof, 'uncertain_effects': True})
        self.retry(workflow, 9999)
        self.assertEqual(self.tests.call_count, 1)
        workflow.reconcile(ident, proof)
        workflow.control(self.owner, ident, 'steer', 'Ganti warnanya')
        self.retry(workflow, 0)
        self.assertEqual(self.tests.call_count, 1)
        self.assertEqual(self.at(workflow, ident), ('blocked', 'audit_stale', 2))

    def test_audit_outage_after_the_judge_keeps_the_verdict(self):
        workflow, row = self.vps_job(judge=True)
        ident = row['task_id']
        with patch.object(supervisor, 'launch_judge') as launched:
            supervisor.settle_vps_job(workflow, self.home, self.root, row, self.settings)
            verdict = json.dumps({'approved': True, 'summary': 'Good.', 'findings': [], 'revision_instructions': ''})
            (self.root / ident / 'judge-events-2-r1.jsonl').write_text(verdict)
            (self.root / ident / 'judge-ok-2-r1').touch()
            self.model.side_effect = TimeoutError()
            supervisor.settle_judge(workflow, self.home, self.root, workflow.owned(self.owner, ident), self.settings)
            self.assertEqual(self.at(workflow, ident), ('blocked', 'audit_retry_pending', 2))
            self.model.side_effect = None
            self.retry(workflow, 120)
        self.assertEqual(self.at(workflow, ident), ('completed', 'verified', 2))
        self.assertEqual((launched.call_count, self.tests.call_count), (1, 1))

    def test_success_is_only_claimed_with_audit_and_acceptance(self):
        ok = {'approved': True}
        for audit, accepted, passed in ((ok, True, True), ({}, True, False), (ok, False, False),
                                        ({'approved': False}, True, False), ({'approved': 'true'}, True, False)):
            row = {'task_id': 't_abc', 'state': 'completed', 'stage': 'verified', 'evidence': json.dumps(
                {'john_audit': audit, 'acceptance_verified': accepted})}
            payload = notice.payload_from_summary(row, {'repo_mode': 'vps_repo', 'repo_name': 'demo', 'title': 'Web'})
            with self.subTest(audit=audit, accepted=accepted), \
                    patch.object(notice, '_load_relay_config', return_value={'model': 'm'}), \
                    patch.object(notice, '_call_relay_llm', return_value='Web selesai! Audit lulus.') as relay:
                text = notice.owner_notice(payload, self.home)
                self.assertEqual('Audit lulus' in text, passed)
                self.assertEqual(relay.called, passed)
                self.assertEqual('udah selesai' in text or 'selesai!' in text, passed)
        for kind, stage in (('approved', 'john_audited'), ('publishing', 'publishing')):
            self.assertNotIn('lolos audit', notice.owner_notice({'kind': kind, 'stage': stage}, None))
            self.assertIn('lolos audit', notice.owner_notice(
                {'kind': kind, 'stage': stage, 'audit_approved': True}, None))
        with patch.object(notice, '_load_relay_config', return_value={'model': 'm'}), \
                patch.object(notice, '_call_relay_llm', return_value='Audit lulus, siap publish.'):
            self.assertNotIn('Audit lulus', notice.render_milestone_notice({'kind': 'awaiting_approval'}))

    def test_optional_notes_are_cleaned_and_never_fatal(self):
        self.tracked.write_text('candidate')
        self.model.return_value = json.dumps({'approved': True, 'summary': 'Lulus', 'ui_summary': 'Rapi',
                                              'lesson': 'Pakai lock.\nTanpa itu data hilang.'})
        result = review.audit(self.home, self.root, self.row, self.proof, 'Task', images=[b'png'])
        self.assertEqual(result['lesson'], 'Pakai lock. Tanpa itu data hilang.')
        self.assertEqual(result['ui_summary'], 'Rapi')
        self.assertEqual(self.model.call_args.kwargs['images'], [b'png'])
        # A claim about screenshots that were never attached is dropped.
        self.assertEqual(self.audit()['ui_summary'], '')
        for lesson in (7, None, 'fixture-credential', 'API_KEY="not-a-real-value"'):
            self.model.return_value = json.dumps({'approved': True, 'summary': 'Lulus', 'lesson': lesson})
            self.assertEqual(self.audit()['lesson'], '')

    def test_images_reach_the_model_request(self):
        sent = []

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def read(self, limit):
                return b'{"choices":[{"message":{"content":"ok"}}]}'

        opener = type('Opener', (), {'open': lambda _, req, timeout: sent.append(json.loads(req.data)) or Response()})
        self.doCleanups()  # Use the real model helper.
        with patch.object(reflection.urllib.request, 'build_opener', return_value=opener()):
            reflection._call_reflection_llm('json', images=[b'abc'])
            reflection._call_reflection_llm('json')
        content = sent[0]['messages'][1]['content']
        self.assertEqual(content[1]['image_url']['url'], 'data:image/png;base64,YWJj')
        self.assertEqual(sent[1]['messages'][1]['content'], 'json')

    def test_skills_come_from_tool_calls_of_every_engine(self):
        task = self.root / 'events'
        task.mkdir()
        base = '/tmp/home/.john-worker-skills/'
        (task / 'events-1.jsonl').write_text('\n'.join([
            json.dumps({'type': 'item.completed', 'item': {
                'type': 'command_execution', 'aggregated_output': '---\nname: impeccable\ndescription: x',
                'command': f'D={base}impeccable; cat $D/SKILL.md {base}motion/SKILL.md'}}),
            json.dumps({'type': 'item.completed', 'item': {
                'type': 'agent_message', 'text': base + 'claimed/SKILL.md'}}),
            'not json', '[]']))
        (task / 'events-2.jsonl').write_text('\n'.join([
            json.dumps({'type': 'tool_use', 'part': {'tool': 'read', 'state': {
                'status': 'completed', 'input': {'filePath': '/tmp/home/.agents/skills/ponytail.md'},
                'output': base + 'mentioned/SKILL.md'}}}),
            json.dumps({'event': 'step_update', 'step_update': {'step_type': 'tool', 'state': 'DONE', 'tool_info': {
                'parameters': {'Path': base + 'test-driven-development/SKILL.md'}, 'output': '3 lines'}}})]))
        self.assertEqual(facts.skills_used(task), ['impeccable', 'motion', 'ponytail', 'test-driven-development'])

    def test_ui_pages_prefer_fresh_builds_and_skip_unrenderable_sources(self):
        self.assertEqual(facts.ui_pages(self.repo, ['main.py', 'tests/page.html']), (False, None, []))
        site = self.repo / 'web'
        site.mkdir()
        (site / 'index.html').write_text('<link href="/style.css">')
        (site / 'style.css').write_text('a{}')
        self.assertEqual(facts.ui_pages(self.repo, ['web/style.css']), (True, site, ['index.html']))
        (site / 'index.html').write_text('<link href="/web/style.css">')
        self.assertEqual(facts.ui_pages(self.repo, ['web/style.css']), (True, self.repo, ['web/index.html']))
        (site / 'index.html').write_text('<script type="module" src="/src/main.tsx"></script>')
        self.assertEqual(facts.ui_pages(self.repo, ['web/index.html']), (True, None, []))
        (self.repo / 'dist').mkdir()
        build = self.repo / 'dist/index.html'
        build.write_text('built')
        os.utime(build, (1, 1))  # A stale build says nothing about this change.
        self.assertEqual(facts.ui_pages(self.repo, ['web/index.html']), (True, None, []))
        os.utime(build)
        self.assertEqual(facts.ui_pages(self.repo, ['web/index.html']), (True, build.parent, ['index.html']))

    def test_ui_check_reports_a_failed_render_instead_of_passing(self):
        self.assertEqual(facts.ui_check(self.repo, 'HEAD', self.root), (None, []))
        (self.repo / 'index.html').write_text('<h1>x</h1>')
        receipt, images = facts.ui_check(self.repo, 'HEAD', self.root)  # No Chromium in this install.
        self.assertEqual((receipt, images), ({'status': 'unavailable', 'reason': 'render_failed'}, []))

    def review(self, audit, shots):
        board = SimpleNamespace(get_task=lambda db, ident: SimpleNamespace(body='Task', title='Task'))
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.execute('CREATE TABLE john_workflow (task_id, state, token, steering, origin, evidence, sequence, repo_key)')
        db.execute("INSERT INTO john_workflow VALUES ('t_abc','blocked','k','[]','o','{}',1,'r')")
        workflow = SimpleNamespace(board=board, db=db, transaction=contextlib.nullcontext)
        row = {**self.row, 'token': 'k', 'steering': '[]'}
        with patch.object(review, 'audit', side_effect=audit) as call, \
                patch.object(facts, 'ui_check', return_value=shots):
            self.assertTrue(supervisor.john_review(workflow, self.home, self.root, row, {}, self.proof))
        return workflow, call

    def test_review_records_ui_result_and_only_completed_lessons_return(self):
        ok = {'approved': True, 'summary': 'OK', 'lesson': 'Pakai lock.', 'ui_summary': 'Rapi'}
        (self.root / 't_abc/revision.md').write_text('test_x failed')
        workflow, call = self.review([dict(ok)], ({'status': 'rendered', 'pages': ['index.html']}, [b'png']))
        self.assertEqual(call.call_args.args[3]['previous_failure'], 'test_x failed')
        self.assertEqual(self.proof['ui_check']['status'], 'reviewed')
        self.assertNotIn('previous_failure', self.proof)
        self.assertEqual(facts.coding_lessons(workflow, 'r'), [])
        workflow.db.execute("UPDATE john_workflow SET state='completed'")
        self.assertEqual(facts.coding_lessons(workflow, 'r'), ['Pakai lock.'])
        self.assertEqual(facts.coding_lessons(workflow, 'other'), [])
        self.assertIn('- Pakai lock.', facts.lessons_section(['Pakai lock.']))
        self.assertEqual(facts.lessons_section([]), '')

    def test_vision_failure_falls_back_to_code_audit_and_tells_the_owner(self):
        (self.root / 't_abc/revision.md').write_text('"token": "not-a-real-value"')
        _, call = self.review([RuntimeError(), {'approved': True, 'summary': 'OK'}],
                              ({'status': 'rendered', 'pages': ['index.html']}, [b'png']))
        self.assertEqual(call.call_args.args[3]['previous_failure'], '')
        self.assertEqual(self.proof['ui_check'], {'status': 'unavailable', 'reason': 'review_failed'})
        row = {'task_id': 't_abc', 'state': 'completed', 'stage': 'verified', 'evidence': json.dumps(self.proof)}
        payload = notice.payload_from_summary(row, {'repo_mode': 'vps_repo', 'repo_name': 'demo'})
        self.assertIn(notice.UI_UNSEEN, notice.owner_notice(payload, None))
        self.proof['ui_check']['status'] = 'reviewed'
        row['evidence'] = json.dumps(self.proof)
        self.assertNotIn(notice.UI_UNSEEN, notice.owner_notice(
            notice.payload_from_summary(row, {'repo_mode': 'vps_repo'}), None))
