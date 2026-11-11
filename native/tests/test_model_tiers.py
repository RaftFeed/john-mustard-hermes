import json
from pathlib import Path
from types import SimpleNamespace
import unittest

import upstream
from tools.delegate_tool_config import _resolve_delegation_credentials, _resolve_child_fallback_chain
from tools.delegate_tool_toolsets import _resolve_child_toolsets, DELEGATE_BLOCKED_TOOLS


class ModelTierTests(unittest.TestCase):
    def setUp(self):
        self.settings = json.loads((Path(__file__).parents[1] / 'model_tiers.json').read_text())
        self.delegation = {key.removeprefix('delegation.'): value for key, value in self.settings.items() if key.startswith('delegation.')}

    def test_worker_is_high_not_the_medium_parent_and_inherits_secret(self):
        parent = SimpleNamespace(model=self.settings['model.default'], request_overrides=None)
        # Direct endpoint credentials return key=None, which the native child
        # builder resolves from the authenticated parent instead of inline secrets.
        config = {**self.delegation, 'provider': ''}
        child = _resolve_delegation_credentials(config, parent)
        self.assertEqual(parent.model, 'ag/gemini-3.8-flash-medium')
        self.assertEqual(child['model'], 'ag/gemini-3.8-flash-high')
        self.assertEqual(child['api_mode'], 'chat_completions')
        self.assertIsNone(child['api_key'])
        self.assertNotIn('api_key', json.dumps(self.settings))
        self.assertNotIn('ag/gemini-3.8-flash-low', [row['model'] for row in self.delegation['fallback_providers']])

    def test_restricted_child_cannot_gain_host_tools_or_recursive_delegation(self):
        parent = SimpleNamespace(enabled_toolsets=['john', 'web', 'clarify', 'delegation'], disabled_toolsets=[])
        enabled, disabled = _resolve_child_toolsets(parent, None, 'worker')
        self.assertNotIn('terminal', enabled)
        self.assertNotIn('file', enabled)
        self.assertNotIn('delegation', enabled)
        self.assertTrue({'delegate_task', 'memory', 'send_message', 'cronjob_manage'} <= DELEGATE_BLOCKED_TOOLS)
        self.assertEqual(self.settings['delegation.max_spawn_depth'], 1)
        self.assertEqual(self.settings['delegation.max_concurrent_children'], 1)
