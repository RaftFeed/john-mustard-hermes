"""Core logic may be planned and changed, but only with the owner's approval of the exact candidate."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import test_workflow_plan as base
from john.workflow import text_sha
from john.workflow_scope import REVIEW_FILES, check_scope, review_paths

ROOT = Path(__file__).parents[2]
CORE = ('native/plugins/john/tools.py', 'native/plugins/john/schemas.py', 'native/plugins/john/store.py')
LOGIC = ('native/plugins/john_hour/policy.py', 'native/plugins/john/heartbeat.py',
         'native/plugins/john/briefing.py')
# Whoever edits these can weaken a limit on John itself: identity, approval, ingress,
# the gate and workflow engine, the verifier, deploy and CI, frozen files.
CLOSED = (
    'native/plugins/john/identity.py', 'native/plugins/john/inbound.py', 'native/plugins/john/wa_hooks.py',
    'native/plugins/john/locks.py', 'native/plugins/john/local_machine.py', 'native/plugins/john/frozen.py',
    'native/plugins/john/workflow.py', 'native/plugins/john/workflow_scope.py',
    'native/plugins/john/workflow_verify.py', 'native/plugins/john/workflow_supervisor.py',
    'native/plugins/john/jobs.py', 'native/plugins/john/agenda.py', 'native/plugins/john/quick_lists.py',
    'native/plugins/john/__init__.py', 'native/plugins/john/plugin.yaml', 'native/plugins/john_hour/__init__.py',
    'native/scripts/self_update_gate.py', 'native/scripts/workflow_sandbox.py', 'native/scripts/workflow_operator.py',
    'native/scripts/owner_approvals.py', 'native/scripts/owner_transport_identity.py',
    'native/scripts/operational_config.py', 'native/scripts/test_runtime.py', 'native/scripts/deploy_host.py',
    'native/scripts/receive_deploy.py', 'native/scripts/release_guard.py', 'native/scripts/sync_sheets.py',
    'native/host/PERSONALITY.md', 'native/host/SOUL.md', 'native/host/SECRETARY_RULES.md',
    'native/worker_skills/ponytail.md', 'skills/john-self-update/SKILL.md',
    'skills/john-coding-router/SKILL.md', '.github/workflows/deploy-native.yml',
    'docs/AI_RULES.md', 'package.json',
)


class ScopeTiers(unittest.TestCase):
    def test_core_and_logic_modules_can_be_planned(self):
        self.assertEqual(check_scope([*CORE, *LOGIC, base.SAMPLE_TEST], ROOT), [])

    def test_review_tier_files_and_logic_paths(self):
        # Owner-approved Tier-2 expansion: core modules plus model_tiers.json, bridge_resilience.py, and HEARTBEAT.md.
        self.assertEqual(
            REVIEW_FILES,
            set(CORE) | {'native/model_tiers.json', 'native/scripts/bridge_resilience.py', 'native/host/HEARTBEAT.md'},
        )
        self.assertEqual(review_paths([*LOGIC, base.SAMPLE, *CORE]), sorted(CORE))
        self.assertEqual(review_paths([*LOGIC, base.SAMPLE_TEST]), [])

    def test_files_that_could_weaken_the_limits_stay_closed(self):
        for path in CLOSED:
            with self.subTest(path=path):
                self.assertTrue(check_scope([path], ROOT), path)
                self.assertEqual(review_paths([path]), [])

    def test_planned_existing_tests_require_tier2_setujui_review(self):
        # Planned edits to existing tests pass plan pre-flight but always require Tier-2 `setujui`.
        self.assertEqual(check_scope([CORE[0], 'native/tests/test_workflow.py'], ROOT), [])
        self.assertEqual(review_paths([CORE[0], 'native/tests/test_workflow.py'], ROOT),
                         sorted([CORE[0], 'native/tests/test_workflow.py']))


class CoreCandidates(unittest.TestCase):
    # Borrow the plan fixtures without inheriting (and re-running) their test cases.
    setUp = base.PlanTests.setUp
    state = base.PlanTests.state
    plan = base.PlanTests.plan
    finished_worker = base.PlanTests.finished_worker

    def core_job(self, files):
        ident = self.w.plan(self.owner, 'core', 'Ubah logika', base.PLAN, '\n'.join(files))['task_id']
        self.w.approve_plan(self.owner, ident, text_sha(base.PLAN)[:12], 'wa-core')
        return ident

    def test_core_plan_tells_the_owner_a_second_command_is_coming(self):
        ident = self.w.plan(self.owner, 'c1', 'Ubah logika', base.PLAN, '\n'.join([CORE[0], base.SAMPLE_TEST]))['task_id']
        summary = self.w.summary(self.w.owned(self.owner, ident))
        self.assertEqual(summary['core_files'], [CORE[0]])
        self.assertIn('setujui', summary['next_action'])
        plain = self.w.plan(self.owner, 'c2', 'Biasa', base.PLAN, base.SAMPLE + '\n' + base.SAMPLE_TEST)['task_id']
        summary = self.w.summary(self.w.owned(self.owner, plain))
        self.assertEqual(summary['core_files'], [])
        self.assertNotIn('setujui', summary['next_action'])

    def test_core_candidate_inside_the_approved_plan_still_waits_for_setujui(self):
        files = [CORE[0], base.SAMPLE_TEST]
        ident = self.core_job(files)
        claim, proof = self.finished_worker(ident, files)
        self.assertTrue(self.w.offer(claim, proof))
        self.assertEqual(self.state(ident), 'awaiting_approval')
        self.assertIsNone(self.w.take_approval())  # Nothing is published without the owner's command.
        self.assertEqual(self.state(ident), 'awaiting_approval')
        notices = ' '.join(n['body'] for n in self.w.take_notices('12345'))
        self.assertIn(f"setujui {ident} {proof['local_sha'][:12]}", notices)
        self.assertIn('kode inti (tools.py)', notices)  # The owner is told which core file changed.
        self.w.approve(self.owner, ident, proof['local_sha'][:12], 'wa-ok')
        self.assertEqual(self.w.take_approval()['task_id'], ident)
        self.assertEqual(self.state(ident), 'publishing')

    def test_core_candidate_cannot_be_approved_by_a_stranger_or_a_wrong_sha(self):
        files = [CORE[2], base.SAMPLE_TEST]
        ident = self.core_job(files)
        claim, proof = self.finished_worker(ident, files)
        self.assertTrue(self.w.offer(claim, proof))
        with self.assertRaises(ValueError):
            self.w.approve(self.owner, ident, '0' * 12, 'wa-bad')
        with self.assertRaises(PermissionError):
            self.w.approve(base.Caller('999', ('999',), False), ident, proof['local_sha'][:12], 'wa-x')
        self.assertIsNone(self.w.take_approval())
        self.assertEqual(self.state(ident), 'awaiting_approval')

    def test_logic_candidate_inside_the_plan_still_publishes_without_setujui(self):
        files = [LOGIC[0], base.SAMPLE_TEST]
        ident = self.core_job(files)
        claim, proof = self.finished_worker(ident, files)
        self.assertTrue(self.w.offer(claim, proof))
        self.assertEqual(self.state(ident), 'approved')
        self.assertEqual(self.w.take_approval()['task_id'], ident)


if __name__ == '__main__':
    unittest.main()
