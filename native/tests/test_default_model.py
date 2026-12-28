import json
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
        self.assertEqual(default_model.DEFAULT_MODEL, 'ag/gemini-helium-medium')

    def test_provision_and_repeat_deploy_agree_for_both_profiles(self):
        import default_model
        import media_models
        from operational_config import profile_settings

        for profile in ('default', 'owner'):
            with self.subTest(profile=profile):
                settings = profile_settings(profile)
                self.assertEqual(settings['model.default'], 'ag/gemini-helium-medium')
                self.assertEqual(settings['auxiliary.video.model'], 'ag/gemini-helium-medium')
                config = {'model': {'default': 'ag/gemini-4-hydrogen-medium'},
                          'auxiliary': {'video': {'model': 'ag/gemini-4-hydrogen-medium'}}}

                def write(key, value):
                    node = config
                    *parts, field = key.split('.')
                    for part in parts:
                        node = node.setdefault(part, {})
                    node[field] = value

                cfg = SimpleNamespace(load_config_readonly=lambda: config, set_config_value=write)
                with patch.dict(sys.modules, {'hermes_cli': SimpleNamespace(config=cfg), 'hermes_cli.config': cfg}):
                    for _ in range(2):
                        default_model.configure()
                        media_models.configure()
                        self.assertEqual(config['model']['default'], settings['model.default'])
                        self.assertEqual(config['auxiliary']['video']['model'], settings['auxiliary.video.model'])
                        self.assertEqual(config['auxiliary']['vision']['model'], 'cx/gpt-6-luna')

    def test_configure_sets_helium_medium_and_preserves_custom_base_url(self):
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
                ('model.default', 'ag/gemini-helium-medium'),
                ('model.base_url', 'http://127.0.0.1:20128/v1'),
                ('model.api_mode', 'chat_completions'),
            ],
        )
        self.assertFalse(any(key.startswith('auxiliary.') for key, _ in writes))

    def test_deploy_replaces_retired_spare_models_and_keeps_the_live_endpoint(self):
        import default_model

        old = [{'provider': 'custom', 'model': 'qd/dfmodel', 'base_url': 'http://localhost:20128/v1',
                'api_mode': 'chat_completions', 'key_env': 'LIVE_KEY'}]
        writes = {}
        default_model.sync_spares({
            'fallback_providers': old,
            'delegation': {'model': 'ag/gemini-3.8-flash-high', 'fallback_providers': old},
        }, writes.__setitem__)
        spare = [{**old[0], 'model': 'cx/gpt-6-luna'}]
        self.assertEqual(json.loads(writes['fallback_providers']), spare)
        self.assertEqual(json.loads(writes['delegation.fallback_providers']), spare)
        self.assertEqual(writes['delegation.model'], 'ag/gemini-helium-high')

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
        self.assertEqual(dict(writes)['model.default'], 'ag/gemini-helium-medium')


if __name__ == '__main__':
    unittest.main()
