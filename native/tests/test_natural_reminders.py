"""Native scheduled messages contain the reminder, without technical wrappers."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import upstream
import hermes_yaml as yaml
from gateway.run import _profile_runtime_scope
from hermes_cli.config import load_config_readonly
from cron import scheduler, scheduler_delivery

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from natural_reminders import apply


class NaturalReminderTests(unittest.TestCase):
    def test_both_profiles_keep_other_settings_and_native_delivery_has_no_wrapper(self):
        with tempfile.TemporaryDirectory() as directory:
            for label in ('default', 'owner'):
                home = Path(directory) / label
                home.mkdir()
                path = home / 'config.yaml'
                original = 'cron: {wrap_response: true, fixture: keep}\nmodel: {default: keep}\n'
                path.write_text(original)
                backups = []
                apply(home, upstream.SOURCE, backups)
                self.assertEqual(backups, [(path, original.encode())])
                config = yaml.safe_load(path.read_text())
                self.assertEqual(config, {'cron': {'wrap_response': False, 'fixture': 'keep'},
                                          'model': {'default': 'keep'}})
                content = 'Waktunya ngerjain PR Bahasa Indonesia dan Informatika!'
                captured = []
                def redact(text, category):
                    if category == 'delivery content':
                        captured.append(text)
                    return text
                with _profile_runtime_scope(home, prepared_secret_scope={}), \
                        patch.object(scheduler, 'load_config', side_effect=load_config_readonly), \
                        patch.object(scheduler_delivery, '_resolve_delivery_targets', return_value=[
                            {'platform': 'whatsapp', 'chat_id': '15551230001@s.whatsapp.net'}]), \
                        patch.object(scheduler_delivery, '_prepare_target_delivery', return_value=None), \
                        patch.object(scheduler_delivery, '_record_delivery_verification'), \
                        patch.object(scheduler_delivery, '_redact_cron_payload', side_effect=redact), \
                        patch.object(scheduler_delivery, '_deliver_standalone') as send:
                    scheduler_delivery._deliver_result({'id': 'fixture', 'name': 'john.reminder.fixture'}, content)
                    send.assert_not_called()
                self.assertEqual(captured, [content])
