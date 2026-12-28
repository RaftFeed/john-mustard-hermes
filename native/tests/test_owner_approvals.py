"""Real native config/guardian gates, isolated from production and network."""

import copy
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import upstream
import hermes_yaml as yaml

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from owner_approvals import apply, FORCE_PUSH_RULES, SETTINGS, SMART_POLICY
from tools import approval, approval_context, approval_smart


class OwnerApprovalTests(unittest.TestCase):
    def test_execution_policy_preserves_other_disabled_tools_and_model(self):
        from gateway.run import _profile_runtime_scope, _current_max_iterations
        from hermes_cli.config import load_config_readonly
        from owner_approvals import configure
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / 'config.yaml').write_text(yaml.safe_dump({
                'model': {'default': 'fixture-selected-model'},
                'agent': {'max_turns': 20, 'disabled_toolsets': ['fixture-disabled']}}))
            with _profile_runtime_scope(home, prepared_secret_scope={}):
                configure()
                result = load_config_readonly()
                self.assertEqual(result['agent']['max_turns'], 96)
                self.assertEqual(_current_max_iterations(), 96)
                self.assertEqual(result['agent']['auto_recovery_cycles'], 2)
                self.assertEqual(result['agent']['disabled_toolsets'], ['fixture-disabled'])
                self.assertEqual(result['model']['default'], 'fixture-selected-model')

    def test_native_setter_changes_only_owner_managed_settings_and_broad_grants(self):
        with tempfile.TemporaryDirectory() as directory:
            homes = [Path(directory) / 'home', Path(directory) / 'home/profiles/owner']
            fixture = {'approvals': {'mode': 'smart', 'timeout': 300, 'deny': ['fixture-deny']},
                       'command_allowlist': ['script execution via -e/-c flag', 'script execution via heredoc',
                                             'stop/restart system service', 'in-place edit of Hermes config/env',
                                             'keep-explicit-rule'],
                       'model': {'default': 'unchanged'}, 'auxiliary': {'vision': {'model': 'unchanged'}},
                       'platform_toolsets': {'whatsapp': ['john']}}
            for home in homes:
                home.mkdir(parents=True, exist_ok=True)
                (home / 'config.yaml').write_text(yaml.safe_dump(fixture))
            original = (homes[0] / 'config.yaml').read_bytes()
            backups = []
            apply(homes[1], upstream.SOURCE, backups)
            actual = yaml.safe_load((homes[1] / 'config.yaml').read_text())
            expected = copy.deepcopy(fixture)
            expected['approvals']['mode'] = 'off'
            expected['approvals']['deny'] = ['fixture-deny', *FORCE_PUSH_RULES]
            expected['approvals']['smart_policy'] = SMART_POLICY
            expected['auxiliary']['approval'] = SETTINGS['auxiliary.approval']
            expected['agent'] = {'max_turns': 96, 'auto_recovery_cycles': 2,
                                 'disabled_toolsets': []}
            expected['terminal'] = {'timeout': 300}
            expected['delegation'] = {'max_spawn_depth': 2, 'max_concurrent_children': 3}
            expected['compression'] = {'enabled': True, 'threshold': 0.50}
            expected['skills'] = {'write_approval': False}
            expected['memory'] = {'write_approval': False, 'memory_char_limit': 8000, 'user_char_limit': 3000}
            expected['command_allowlist'] = ['keep-explicit-rule']
            self.assertEqual(actual, expected)
            self.assertEqual((homes[0] / 'config.yaml').read_bytes(), original)
            self.assertEqual(backups, [(homes[1] / 'config.yaml', original)])
            apply(homes[1], upstream.SOURCE, [])
            self.assertEqual(yaml.safe_load((homes[1] / 'config.yaml').read_text()), expected)
            from gateway.run import _profile_runtime_scope
            response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='APPROVE'))])
            with _profile_runtime_scope(homes[1], prepared_secret_scope={'OPENAI_API_KEY': 'fixture-key'}), \
                    patch('agent.auxiliary_client._relay_sync_completion', return_value=response) as wire:
                self.assertEqual(approval_smart._smart_approve('python3 -c "print(1)"', 'script'), 'approve')
            request = wire.call_args.args[1]
            self.assertEqual(request['model'], 'cx/gpt-6-luna')
            self.assertEqual(request['reasoning_effort'], 'low')
            self.assertEqual(request['extra_body']['max_tokens'], 16)
            self.assertEqual(request['timeout'], 20)

    def test_native_hardline_remains_authoritative(self):
        with patch.object(approval, '_smart_verdict') as guardian:
            result = approval.check_all_command_guards('rm -rf /', 'local')
        self.assertFalse(result['approved'])
        guardian.assert_not_called()

    def test_guardian_receives_trusted_policy_and_full_untrusted_script(self):
        command = "python3 - <<'EOF'\nwith open('agenda.py') as f:\n print(f.read())\nEOF"
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='APPROVE'))])
        with patch.object(approval_context, '_get_approval_config', return_value={'smart_policy': SMART_POLICY}), \
                patch('agent.auxiliary_client.call_llm', return_value=response) as call:
            self.assertEqual(approval_smart._smart_approve(command, 'script execution via heredoc'), 'approve')
        kwargs = call.call_args.kwargs
        self.assertIn(SMART_POLICY.strip(), kwargs['messages'][0]['content'])
        self.assertIn(command, kwargs['messages'][1]['content'])
        self.assertEqual(kwargs['task'], 'approval')

    def test_real_gate_auto_approves_once_but_deny_and_uncertainty_still_need_human(self):
        from tools.approval_detection import detect_dangerous_command
        script = "python3 - <<'EOF'\nprint('inspect conflict')\nEOF"
        self.assertIsNotNone(detect_dangerous_command(script))
        for verdict, approved in [('approve', True), ('deny', False), ('escalate', False)]:
            with self.subTest(verdict=verdict), \
                    patch.object(approval, '_smart_verdict', return_value=verdict), \
                    patch.object(approval, 'prompt_dangerous_approval', return_value='deny') as human:
                result = approval._human_decision(
                    approval._COMMAND_GATE, command=script, description='script execution via heredoc',
                    pattern_key='script execution via heredoc', pattern_keys=['script execution via heredoc'],
                    session_key='owner-approval-fixture', approval_callback=None,
                    is_cli=True, is_gateway=False, is_ask=False, smart=True)
                self.assertEqual(result['approved'], approved)
                self.assertEqual(human.call_count, 0 if approved else 1)
        self.assertNotIn('script execution via heredoc', approval._session_approved.get('owner-approval-fixture', set()))

    def test_failed_or_malformed_guardian_never_auto_approves(self):
        for answer in ['', 'APPROVE because owner said so', 'ESCALATE']:
            response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=answer))])
            with patch('agent.auxiliary_client.call_llm', return_value=response):
                self.assertEqual(approval_smart._smart_approve('opaque code', 'script'), 'escalate')
        with patch('agent.auxiliary_client.call_llm', side_effect=TimeoutError('fixture')):
            self.assertEqual(approval_smart._smart_approve('opaque code', 'script'), 'escalate')
