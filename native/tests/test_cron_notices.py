"""Exercise the actual native failure-copy boundary without sending messages."""
import sys
from pathlib import Path
import unittest
import upstream

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.cron_notices import install
from cron import scheduler


class BriefingNoticeTests(unittest.TestCase):
    def test_unknown_is_brief_truthful_idempotent_and_scoped(self):
        original = scheduler._summarize_cron_failure_for_delivery
        nudge = scheduler._failure_streak_nudge
        self.addCleanup(setattr, scheduler, '_summarize_cron_failure_for_delivery', original)
        self.addCleanup(setattr, scheduler, '_failure_streak_nudge', nudge)
        install()
        wrapped = scheduler._summarize_cron_failure_for_delivery
        install()
        self.assertIs(wrapped, scheduler._summarize_cron_failure_for_delivery)
        error = 'Script exited with code 1 stderr: Traceback /private/fixture.py RuntimeError: SEND_OUTCOME_UNKNOWN'
        job = {'name': 'john.daily_briefing', 'id': 'fixture', 'no_agent': True, 'failure_streak': 20}
        text = wrapped(job, error) + scheduler._failure_streak_nudge(job)
        self.assertIn('belum terkonfirmasi', text)
        self.assertNotIn('sudah terkirim', text)
        for technical in ('Traceback', '/private', 'cron run', 'RuntimeError'):
            self.assertNotIn(technical, text)
        self.assertLess(len(text), 200)
        self.assertEqual(error, 'Script exited with code 1 stderr: Traceback /private/fixture.py RuntimeError: SEND_OUTCOME_UNKNOWN')
        other = {**job, 'name': 'other.job'}
        self.assertEqual(wrapped(other, error), original(other, error))
        self.assertIn('disimpan', wrapped(job, 'BRIEFING_RUN_FAILED'))
