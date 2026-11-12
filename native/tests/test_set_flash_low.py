import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from set_flash_low import apply


class FlashLowSetterTests(unittest.TestCase):
    def test_only_native_default_setter_for_both_existing_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            homes = [root / 'home', root / 'home/profiles/owner']
            for home in homes:
                home.mkdir(parents=True, exist_ok=True)
                (home / 'config.yaml').write_text('fixture untouched')
            with patch('set_flash_low.subprocess.run') as run:
                apply(root)
            self.assertEqual(run.call_count, 2)
            for call, home in zip(run.call_args_list, homes):
                self.assertEqual(call.kwargs['env']['HERMES_HOME'], str(home))
                program = call.args[0][2]
                self.assertIn('from hermes_cli.config import set_config_value', program)
                self.assertIn('set_config_value("model.default","ag/gemini-3.8-flash-low")', program)
                self.assertEqual((home / 'config.yaml').read_text(), 'fixture untouched')
