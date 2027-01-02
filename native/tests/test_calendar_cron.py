import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from install_calendar_sync import install
from sync_calendar import enabled


class CalendarCron(unittest.TestCase):
    def test_idempotent_local_only(self):
        jobs = []

        def dispatch(name, args):
            if args['action'] == 'create':
                jobs.append(dict(args, id='1'))
            return dict(success=True, jobs=jobs, job_id='1')

        with tempfile.TemporaryDirectory(dir='.') as home, patch.dict(os.environ, HOME=home, clear=True):
            self.assertFalse(enabled())
            for _ in range(2):
                self.assertEqual(install(home, 'source', dispatch=dispatch), '1')
            job, = jobs
            self.assertEqual(job['name'], 'john.calendar.sync')
            self.assertEqual(job['schedule'], '*/5 * * * *')
            self.assertTrue(job['no_agent'])
            self.assertEqual((job['deliver'], job['failure_deliver']), ('local', 'local'))
            self.assertTrue((Path(home) / 'scripts' / job['script']).is_file())
