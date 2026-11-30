import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))


class DefaultModelTests(unittest.TestCase):
    def test_default_model_constant(self):
        import default_model
        self.assertEqual(default_model.DEFAULT_MODEL, 'ag/gemini-4-hydrogen-medium')

    def test_configure_sets_hydrogen_medium_and_preserves_custom_base_url(self):
        import default_model

        writes = []
        fake_cfg = SimpleNamespace(
            load_config_readonly=lambda: {'model': {'base_url': 'http://127.0.0.1:20128/v1'}},
            set_config_value=lambda key, value: writes.append((key, value)),
        )
        fake_pkg = SimpleNamespace(config=fake_cfg)
        with patch.dict(sys.modules, {'hermes_cli': fake_pkg, 'hermes_cli.config': fake_cfg}):
            default_model.configure()

        self.assertEqual(
            writes,
            [
                ('model.provider', 'custom'),
                ('model.default', 'ag/gemini-4-hydrogen-medium'),
                ('model.base_url', 'http://127.0.0.1:20128/v1'),
                ('model.api_mode', 'chat_completions'),
            ],
        )
        self.assertFalse(any(key.startswith('auxiliary.') for key, _ in writes))

    def test_configure_uses_default_base_url_when_missing(self):
        import default_model

        writes = []
        fake_cfg = SimpleNamespace(
            load_config_readonly=lambda: {},
            set_config_value=lambda key, value: writes.append((key, value)),
        )
        fake_pkg = SimpleNamespace(config=fake_cfg)
        with patch.dict(sys.modules, {'hermes_cli': fake_pkg, 'hermes_cli.config': fake_cfg}):
            default_model.configure()

        self.assertEqual(dict(writes)['model.base_url'], 'http://localhost:20128/v1')
        self.assertEqual(dict(writes)['model.default'], 'ag/gemini-4-hydrogen-medium')


if __name__ == '__main__':
    unittest.main()
