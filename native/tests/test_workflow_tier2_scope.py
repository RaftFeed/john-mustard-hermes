"""Tier-2 scope expansion, hard-blocked boundaries, and planned existing-test gate rules."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import test_workflow_plan as base
import self_update_gate as gate
from john.workflow import text_sha
from john.workflow_scope import check_scope, review_paths

ROOT = Path(__file__).parents[2]

TIER1_PATHS = (
    'native/plugins/john/heartbeat.py',
    'native/plugins/john_hour/policy.py',
    'dashboard/app.js',
    'docs/notes.md',
    'PROJECT_CONTEXT.md',
    'FEATURES.md',
    'native/tests/test_brand_new_regression.py',
    'tests/new-regression.test.js',
)

TIER2_PATHS = (
    'native/plugins/john/tools.py',
    'native/plugins/john/schemas.py',
    'native/plugins/john/store.py',
    'skills/obsidian/SKILL.md',
    'skills/logbook_ipb.md',
    'native/personal_wa/listener.mjs',
    'native/model_tiers.json',
    'native/scripts/bridge_resilience.py',
    'native/tests/test_quick_lists.py',
)

HARD_BLOCKED_PATHS = (
    # Six frozen files
    'native/host/PERSONALITY.md',
    'native/host/SECRETARY_RULES.md',
    'native/host/SOUL.md',
    'native/plugins/john/agenda.py',
    'native/plugins/john/jobs.py',
    'native/plugins/john/quick_lists.py',
    # Workflow, security, ingress, locks
    'native/plugins/john/workflow.py',
    'native/plugins/john/workflow_scope.py',
    'native/plugins/john/workflow_supervisor.py',
    'native/plugins/john/workflow_verify.py',
    'native/plugins/john/workflow_notice.py',
    'native/plugins/john/frozen.py',
    'native/plugins/john/identity.py',
    'native/plugins/john/wa_hooks.py',
    'native/plugins/john/local_machine.py',
    'native/plugins/john/inbound.py',
    'native/plugins/john/pending_action.py',
    'native/plugins/john/locks.py',
    'docs/AI_RULES.md',
    # Protected scripts, infra, worker skills, router/self-update skills
    'native/scripts/deploy_host.py',
    'native/scripts/self_update_gate.py',
    'native/scripts/workflow_sandbox.py',
    'native/scripts/provision_host.py',
    'native/scripts/owner_approvals.py',
    'native/host/john-native.service',
    'native/worker_skills/ponytail.md',
    'skills/john-self-update/SKILL.md',
    'skills/john-self-update.md',
    'skills/john-coding-router/SKILL.md',
    'skills/john-coding-router.md',
    '.github/workflows/deploy-native.yml',
    'package.json',
    'skills/obsidian/.env',
)


class Tier2ScopeTests(unittest.TestCase):
    def test_tier1_paths_allowed_and_not_flagged_for_second_review(self):
        self.assertEqual(check_scope(list(TIER1_PATHS), ROOT), [])
        self.assertEqual(review_paths(list(TIER1_PATHS), ROOT), [])

    def test_tier2_paths_allowed_in_plan_and_always_flagged_for_setujui(self):
        for path in TIER2_PATHS:
            with self.subTest(path=path):
                self.assertEqual(check_scope([path], ROOT), [])
                self.assertEqual(review_paths([path], ROOT), [path])

    def test_hard_blocked_paths_rejected_and_never_tier2(self):
        for path in HARD_BLOCKED_PATHS:
            with self.subTest(path=path):
                self.assertTrue(check_scope([path], ROOT), path)
                self.assertEqual(review_paths([path], ROOT), [])


class Tier2WorkflowApprovalTests(unittest.TestCase):
    setUp = base.PlanTests.setUp
    state = base.PlanTests.state
    finished_worker = base.PlanTests.finished_worker

    def _run_planned_candidate(self, key, files, *, modified_tests=None):
        ident = self.w.plan(self.owner, key, 'Tier 2 job', base.PLAN, '\n'.join(files))['task_id']
        summary = self.w.summary(self.w.owned(self.owner, ident))
        self.w.approve_plan(self.owner, ident, text_sha(base.PLAN)[:12], 'wa-' + key)
        claim, proof = self.finished_worker(ident, files)
        if modified_tests is not None:
            proof['modified_tests'] = list(modified_tests)
            self.w.reconcile(ident, proof)
        self.assertTrue(self.w.offer(claim, proof))
        return ident, summary, proof

    def test_every_tier2_category_waits_for_setujui_even_after_acc(self):
        cases = [
            ('skill', ['skills/obsidian/SKILL.md'], None),
            ('pwa', ['native/personal_wa/listener.mjs', base.SAMPLE_TEST], None),
            ('tiers', ['native/model_tiers.json'], None),
            ('bridge', ['native/scripts/bridge_resilience.py', base.SAMPLE_TEST], None),
            ('existing_test', [base.SAMPLE, 'native/tests/test_quick_lists.py'], ['native/tests/test_quick_lists.py']),
        ]
        for key, files, mod_tests in cases:
            with self.subTest(key=key):
                ident, summary, proof = self._run_planned_candidate(key, files, modified_tests=mod_tests)
                self.assertTrue(summary['core_files'])
                self.assertIn('setujui', summary['next_action'])
                self.assertEqual(self.state(ident), 'awaiting_approval')
                self.assertIsNone(self.w.take_approval())
                self.w.control(self.owner, ident, 'cancel')


class Tier2GateValidationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / 'worktree'
        self.work.mkdir()
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('remote', 'add', 'origin', gate.REPOSITORY)
        self.base = self.commit('native/tests/test_existing.py', 'assert True\n')
        (self.root / 'baseline.sha').write_text(self.base)

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.work), *args], text=True).strip()

    def commit(self, path, content='fixture\n'):
        file = self.work / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(content, encoding='utf-8')
        self.git('add', '--', path)
        self.git('commit', '-qm', 'Fixture ' + path)
        return self.git('rev-parse', 'HEAD')

    def test_gate_allows_planned_existing_test_edit_and_blocks_unplanned(self):
        self.commit('native/plugins/john/example.py', 'x = 1\n')
        sha = self.commit('native/tests/test_existing.py', 'assert 1 == 1\n')
        # Without planned-scope.json, existing test edit stays rejected.
        with self.assertRaisesRegex(RuntimeError, 'existing tests'):
            gate.validate(self.work)
        # With unrelated planned-scope.json, still rejected.
        (self.root / 'planned-scope.json').write_text(json.dumps(['native/plugins/john/example.py']))
        with self.assertRaisesRegex(RuntimeError, 'existing tests'):
            gate.validate(self.work)
        # With exact existing test path in planned-scope.json, allowed.
        (self.root / 'planned-scope.json').write_text(json.dumps([
            'native/plugins/john/example.py', 'native/tests/test_existing.py',
        ]))
        self.assertEqual(gate.validate(self.work), (self.base, sha))

    def test_gate_allows_tier2_paths_and_blocks_protected_siblings(self):
        for ok_paths in (
            [('skills/obsidian/SKILL.md', '# ok\n')],
            [('native/model_tiers.json', '{}\n')],
            [('native/personal_wa/listener.mjs', 'export const x = 1;\n'), ('tests/pwa.test.js', 'test\n')],
            [('native/scripts/bridge_resilience.py', 'x = 1\n'), ('native/tests/test_br.py', 'test\n')],
        ):
            with self.subTest(ok_paths=ok_paths):
                self.git('reset', '--hard', self.base)
                for path, text in ok_paths:
                    sha = self.commit(path, text)
                self.assertEqual(gate.validate(self.work), (self.base, sha))

        for bad_path in (
            'skills/john-coding-router/SKILL.md',
            'skills/john-self-update/SKILL.md',
            'native/scripts/deploy_host.py',
            'native/worker_skills/ponytail.md',
            'native/plugins/john/workflow_notice.py',
        ):
            with self.subTest(bad_path=bad_path):
                self.git('reset', '--hard', self.base)
                self.commit(bad_path, 'blocked\n')
                with self.assertRaises(RuntimeError):
                    gate.validate(self.work)


if __name__ == '__main__':
    unittest.main()
