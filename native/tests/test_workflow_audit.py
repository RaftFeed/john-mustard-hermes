"""The final review must independently read the same candidate before and after."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john import workflow_audit as review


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
