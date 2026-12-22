"""Unit tests for Route B standalone VPS Judge loop CLI (`native/scripts/vps_judge_loop.py`)."""

import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import vps_judge_loop as loop


def _res(stdout='', returncode=0, stderr=''):
    return SimpleNamespace(stdout=stdout, returncode=returncode, stderr=stderr)


class VpsJudgeLoopTests(unittest.TestCase):
    def _make_mock_runner(self, judge_outputs, *, mutate_on_judge=False):
        calls = []
        judge_idx = {'i': 0}

        def runner(argv, **kwargs):
            calls.append((list(argv), kwargs.get('input')))
            if argv[0] == 'git' and 'status' in argv:
                if mutate_on_judge and judge_idx['i'] > 0:
                    return _res(stdout=' M dirty.py\n')
                return _res(stdout='')
            if '# Independent Read-Only Audit' in (kwargs.get('input') or ''):
                out = judge_outputs[judge_idx['i']]
                judge_idx['i'] += 1
                return _res(stdout=out)
            return _res(stdout='implementer ok')

        return runner, calls

    def test_approve_on_round_1(self):
        approve = json.dumps({
            'approved': True, 'summary': 'Clean.', 'findings': [], 'revision_instructions': '',
        })
        runner, calls = self._make_mock_runner([approve])
        with tempfile.TemporaryDirectory() as tmp:
            result = loop.run_loop(tmp, '## Plan\nBuild X cleanly.', engine='codex', runner=runner, is_linux=False)
        self.assertTrue(result['ok'])
        self.assertTrue(result['approved'])
        self.assertEqual(result['status'], 'approved')
        self.assertEqual(result['rounds_run'], 1)
        # Zero-leakage check on Judge prompt sent via stdin.
        judge_prompt = calls[2][1]
        self.assertIn('## Accepted Plan', judge_prompt)
        self.assertIn('## Rubric', judge_prompt)
        self.assertNotIn('Round 1', judge_prompt)
        self.assertNotIn('Revision Feedback', judge_prompt)

    def test_revise_then_approve(self):
        reject = json.dumps({
            'approved': False,
            'summary': 'Missing test.',
            'findings': [{'severity': 'blocker', 'file': 'app.py', 'line': 3, 'issue': 'bug', 'fix': 'fix bug'}],
            'revision_instructions': 'Fix line 3.',
        })
        approve = json.dumps({
            'approved': True, 'summary': 'Fixed.', 'findings': [], 'revision_instructions': '',
        })
        runner, calls = self._make_mock_runner([reject, approve])
        with tempfile.TemporaryDirectory() as tmp:
            result = loop.run_loop(tmp, '## Plan\nBuild Y.', engine='codex', max_rounds=3, runner=runner, is_linux=False)
        self.assertTrue(result['ok'])
        self.assertEqual(result['rounds_run'], 2)
        self.assertEqual(len(result['history']), 2)
        # Second Implementer call receives revision feedback; second Judge call MUST NOT.
        impl_prompts = [stdin for argv, stdin in calls if argv[0] == 'codex' and stdin and '# Implementer Task' in stdin]
        judge_prompts = [stdin for argv, stdin in calls if argv[0] == 'codex' and stdin and '# Independent Read-Only Audit' in stdin]
        self.assertEqual(len(impl_prompts), 2)
        self.assertIn('Fix line 3.', impl_prompts[1])
        self.assertEqual(len(judge_prompts), 2)
        self.assertNotIn('Fix line 3.', judge_prompts[1])
        self.assertNotIn('Missing test.', judge_prompts[1])
        self.assertNotIn('Round 2', judge_prompts[1])

    def test_max_rounds_stop(self):
        reject = json.dumps({
            'approved': False,
            'summary': 'Still broken.',
            'findings': [{'severity': 'major', 'file': 'app.py', 'line': 1, 'issue': 'broken', 'fix': 'fix'}],
            'revision_instructions': 'Fix it.',
        })
        runner, _ = self._make_mock_runner([reject, reject])
        with tempfile.TemporaryDirectory() as tmp:
            result = loop.run_loop(tmp, '## Plan\nBuild Z.', engine='codex', max_rounds=2, runner=runner, is_linux=False)
        self.assertFalse(result['ok'])
        self.assertFalse(result['approved'])
        self.assertEqual(result['status'], 'max_rounds_reached')
        self.assertEqual(result['rounds_run'], 2)

    def test_post_judge_mutation_guard_fails_closed(self):
        approve = json.dumps({
            'approved': True, 'summary': 'Clean.', 'findings': [], 'revision_instructions': '',
        })
        runner, _ = self._make_mock_runner([approve], mutate_on_judge=True)
        with tempfile.TemporaryDirectory() as tmp:
            result = loop.run_loop(tmp, '## Plan\nBuild M.', engine='codex', runner=runner, is_linux=False)
        self.assertFalse(result['ok'])
        self.assertEqual(result['status'], 'judge_mutated_repo')

    def test_build_judge_bwrap_argv_mounts_repo_ro_with_cli_auth_and_fresh_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / 'repo'
            repo.mkdir()
            fake_home = base / 'host-home'
            auth = fake_home / '.codex/auth.json'
            auth.parent.mkdir(parents=True)
            auth.write_text('{"token":"fixture"}')
            node_prefix = base / 'node-runtime/v24.0.0'
            (node_prefix / 'bin').mkdir(parents=True)
            (node_prefix / 'bin/node').write_text('node')
            codex_exe = node_prefix / 'bin/codex'
            codex_exe.write_text('codex')
            prompt = base / 'judge-1.md'
            prompt.write_text('plan')
            state_dir = base / 'state'
            state_dir.mkdir()
            argv = loop.build_judge_bwrap_argv(
                repo, [str(codex_exe), 'exec', '-'], prompt,
                engine='codex', home_dir=fake_home, state_dir=state_dir, round_num=2,
            )
            ro_binds = [(argv[i + 1], argv[i + 2]) for i, a in enumerate(argv) if a == '--ro-bind']
            rw_binds = [(argv[i + 1], argv[i + 2]) for i, a in enumerate(argv) if a == '--bind']
            self.assertIn((str(repo.resolve()), str(repo.resolve())), ro_binds)
            self.assertNotIn((str(repo.resolve()), str(repo.resolve())), rw_binds)
            self.assertIn((str(prompt.resolve()), str(prompt.resolve())), ro_binds)
            self.assertIn((str(node_prefix.resolve()), str(node_prefix.resolve())), ro_binds)
            self.assertIn((str(auth), '/var/tmp/john-codex-home/auth.json'), ro_binds)
            self.assertIn((str(state_dir / 'codex-home-judge-2'), '/var/tmp/john-codex-home'), rw_binds)
            self.assertTrue((state_dir / 'codex-home-judge-2').is_dir())
            self.assertIn('CODEX_HOME', argv)

    def test_build_judge_bwrap_argv_agy_mounts_gemini_ro_and_fresh_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / 'repo'
            repo.mkdir()
            fake_home = base / 'host-home'
            tok = fake_home / '.gemini/antigravity-cli/antigravity-oauth-token-unified'
            tok.parent.mkdir(parents=True)
            tok.write_text('fixture')
            agy_exe = base / 'local-bin/agy'
            agy_exe.parent.mkdir(parents=True)
            agy_exe.write_text('agy')
            prompt = base / 'judge-1.md'
            prompt.write_text('plan')
            state_dir = base / 'state'
            state_dir.mkdir()
            argv = loop.build_judge_bwrap_argv(
                repo, [str(agy_exe), '--model', 'gemini-helium-high', '-p=audit'], prompt,
                engine='agy', home_dir=fake_home, state_dir=state_dir, round_num=1,
            )
            ro_binds = [(argv[i + 1], argv[i + 2]) for i, a in enumerate(argv) if a == '--ro-bind']
            rw_binds = [(argv[i + 1], argv[i + 2]) for i, a in enumerate(argv) if a == '--bind']
            self.assertIn((str(repo.resolve()), str(repo.resolve())), ro_binds)
            self.assertNotIn((str(repo.resolve()), str(repo.resolve())), rw_binds)
            self.assertIn((str(agy_exe.resolve()), str(agy_exe.resolve())), ro_binds)
            self.assertIn((str(tok), '/tmp/home/.gemini/antigravity-cli/antigravity-oauth-token-unified'), ro_binds)
            self.assertIn((str(state_dir / 'agy-state-judge-1'), '/var/tmp/john-agy-state'), rw_binds)
            self.assertIn((str(state_dir / 'agy-gemini-judge-1'), '/tmp/home/.gemini'), rw_binds)

    def test_codex_engine_argv_sandbox_modes_and_bwrap_bytecode_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / 'repo'
            repo.mkdir()
            prompt = base / 'prompt.md'
            prompt.write_text('plan')

            impl_argv = loop._engine_argv('codex', None, repo, prompt, sandbox_mode='implementer')
            self.assertIn('--full-auto', impl_argv)
            self.assertNotIn('--dangerously-bypass-approvals-and-sandbox', impl_argv)

            bwrap_judge_argv = loop._engine_argv('codex', None, repo, prompt, sandbox_mode='judge_bwrap')
            self.assertIn('--dangerously-bypass-approvals-and-sandbox', bwrap_judge_argv)
            self.assertNotIn('--full-auto', bwrap_judge_argv)

            plain_judge_argv = loop._engine_argv('codex', None, repo, prompt, sandbox_mode='judge')
            self.assertNotIn('--full-auto', plain_judge_argv)
            self.assertNotIn('--dangerously-bypass-approvals-and-sandbox', plain_judge_argv)

            # Verify bwrap sets PYTHONDONTWRITEBYTECODE=1.
            fake_home = base / 'host-home'
            auth = fake_home / '.codex/auth.json'
            auth.parent.mkdir(parents=True)
            auth.write_text('{"token":"fixture"}')
            codex_exe = base / 'bin/codex'
            codex_exe.parent.mkdir(parents=True)
            codex_exe.write_text('codex')
            state_dir = base / 'state'
            state_dir.mkdir()
            bwrap_argv = loop.build_judge_bwrap_argv(
                repo, [str(codex_exe), 'exec', '-'], prompt,
                engine='codex', home_dir=fake_home, state_dir=state_dir, round_num=1,
            )
            envs = {bwrap_argv[i + 1]: bwrap_argv[i + 2] for i, a in enumerate(bwrap_argv) if a == '--setenv'}
            self.assertEqual(envs.get('PYTHONDONTWRITEBYTECODE'), '1')

    def test_run_loop_passes_full_auto_to_implementer(self):
        approve = json.dumps({
            'approved': True, 'summary': 'Clean.', 'findings': [], 'revision_instructions': '',
        })
        runner, calls = self._make_mock_runner([approve])
        with tempfile.TemporaryDirectory() as tmp:
            result = loop.run_loop(tmp, '## Plan\nBuild X.', engine='codex', runner=runner, is_linux=False)
        self.assertTrue(result['ok'])
        impl_argv = calls[0][0]
        judge_argv = calls[2][0]
        self.assertIn('--full-auto', impl_argv)
        self.assertNotIn('--full-auto', judge_argv)
        self.assertNotIn('--dangerously-bypass-approvals-and-sandbox', judge_argv)


if __name__ == '__main__':
    unittest.main()
