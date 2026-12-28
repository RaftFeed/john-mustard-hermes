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
