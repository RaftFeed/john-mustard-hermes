import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import upstream
spec = importlib.util.spec_from_file_location('dashboard_native', Path(__file__).parents[1] / 'scripts/dashboard_native.py')
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)


class DashboardNativeTests(unittest.TestCase):
    def test_snapshot_allowlists_configuration_and_tolerates_empty_state(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch('hermes_cli.config.load_config', return_value={
                    'model': {'default': 'fixture', 'api_key': 'do-not-expose'},
                    'plugins': {'enabled': ['john']}, 'secret': 'do-not-expose'}), \
                    patch('tools.cronjob_tools.cronjob', return_value=json.dumps({'success': True, 'jobs': []})):
                result = adapter.snapshot(Path(directory))
            self.assertEqual(result['model'], 'fixture')
            self.assertEqual(result['sessions'], [])
            self.assertNotIn('do-not-expose', json.dumps(result))

    def test_cron_only_accepts_bounded_operations(self):
        with patch('tools.cronjob_tools.cronjob') as cron:
            for operation in ('remove', 'create', 'terminal', None):
                with self.assertRaises(ValueError):
                    adapter.main({'action': 'cron', 'operation': operation, 'job_id': 'fixture'}, Path('/unused'))
            cron.assert_not_called()
        with patch('tools.cronjob_tools.cronjob', return_value=json.dumps({'success': False})):
            with self.assertRaises(ValueError):
                adapter.main({'action': 'cron', 'operation': 'pause', 'job_id': 'fixture'}, Path('/unused'))
