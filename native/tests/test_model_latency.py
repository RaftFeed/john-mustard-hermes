from pathlib import Path
import os
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from model_latency import Cooldowns, install_latency_policy, managed, account_managed


class ModelLatencyTests(unittest.TestCase):
    def test_account_managed_flash_tiers_ignore_stale_model_ban_on_router_hosts(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Cooldowns(Path(tmp)/'latency.db', clock=lambda: 1000)
            for base in ['http://localhost:20128/v1/', 'http://127.0.0.1:20128/v1',
                         'https://ai.raftfeed.dev/v1']:
                for model_id in ['ag/gemini-3.8-flash-low', 'ag/gemini-3.8-flash-high', 'ag/gemini-4-hydrogen-medium', 'ag/gemini-helium-medium']:
                    agent = SimpleNamespace(base_url=base, model=model_id)
                    with state.connect() as db:
                        db.execute('INSERT OR REPLACE INTO cooldowns VALUES (?,?,?,?)',
                                   (state.key(agent), 999999, 1000, 2))
                    self.assertTrue(account_managed(agent))
                    self.assertFalse(managed(agent))
                    self.assertEqual(state.remaining(agent), 0)
                    self.assertEqual(state.flag(agent), 0)
                other = SimpleNamespace(base_url=base, model='ag/gemini-3.8-flash-medium')
                self.assertTrue(managed(other))
                self.assertEqual(state.flag(other), 10800)
                self.assertEqual(state.remaining(other), 10800)

    def test_public_gateway_keeps_cooldown_and_rejects_lookalike_hosts(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Cooldowns(Path(tmp)/'latency.db', clock=lambda: 1000)
            agent = SimpleNamespace(base_url='https://ai.raftfeed.dev/v1/', model='ag/low')
            self.assertTrue(managed(agent))
            self.assertEqual(state.flag(agent), 10800)
            self.assertEqual(state.remaining(agent), 10800)
            local = SimpleNamespace(base_url='http://127.0.0.1:20128/v1', model=agent.model)
            self.assertEqual(state.key(agent), state.key(local))
            self.assertEqual(state.remaining(local), 10800)
            localhost = SimpleNamespace(base_url='http://localhost:20128/v1/', model=agent.model)
            self.assertTrue(managed(localhost))
            self.assertEqual(state.key(localhost), state.key(local))
            self.assertEqual(state.remaining(localhost), 10800)
            agent.base_url = 'https://ai.raftfeed.dev.evil.example/v1'
            self.assertFalse(managed(agent))
            self.assertEqual(state.remaining(agent), 0)

    def test_persistent_expiry_escalation_and_duplicate_incident(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = [1000.0]
            path = Path(tmp)/'latency.db'
            state = Cooldowns(path, clock=lambda: now[0])
            low = SimpleNamespace(base_url='http://127.0.0.1:20128/v1', model='ag/low')
            high = SimpleNamespace(base_url=low.base_url, model='ag/high')
            self.assertEqual(state.flag(low), 10800)
            now[0] += 60
            self.assertEqual(state.flag(low), 10740)
            self.assertEqual(Cooldowns(path, clock=lambda: now[0]).remaining(low), 10740)
            self.assertEqual(state.remaining(high), 0)
            now[0] += 10741
            self.assertEqual(state.remaining(low), 0)
            self.assertEqual(state.flag(low), 86400)
            now[0] += 49*3600
            self.assertEqual(state.flag(low), 10800)

    def test_other_endpoints_are_not_benched(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Cooldowns(Path(tmp)/'latency.db')
            other = SimpleNamespace(base_url='http://127.0.0.1:9999/v1', model='ag/low')
            self.assertFalse(managed(other))
            self.assertEqual(state.flag(other), 0)
            self.assertEqual(state.remaining(other), 0)

    @unittest.skipUnless(os.environ.get('HERMES_SOURCE'), 'requires pinned Hermes')
    def test_native_stale_hooks_guard_requests_and_skip_cooled_fallback(self):
        from agent import chat_completion_helpers as helpers, conversation_loop
        from run_agent import AIAgent
        low = SimpleNamespace(base_url='http://127.0.0.1:20128/v1', model='ag/low')
        high = SimpleNamespace(base_url=low.base_url, model='ag/high')
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(conversation_loop, 'perform_api_call', return_value='model response') as call, \
                patch.object(helpers._StreamingCall, '_resolve_stale_timeout',
                             lambda stream: setattr(stream, '_stream_stale_timeout', 900)), \
                patch.object(AIAgent, '_compute_non_stream_stale_timeout', return_value=900), \
                patch.object(helpers._StreamingCall, '_kill_stale_stream') as kill, \
                patch.object(helpers, '_report_stale_nonstream_kill') as report, \
                patch.object(helpers._StreamingCall, '_handle_stream_error', return_value=True), \
                patch.object(helpers, '_should_skip_fallback_candidate', return_value=False):
            state, uninstall = install_latency_policy(Path(tmp)/'state.db')
            try:
                now = [1000]
                state.clock = lambda: now[0]
                stream = SimpleNamespace(agent=low, result={})
                helpers._StreamingCall._resolve_stale_timeout(stream)
                self.assertEqual(stream._stream_stale_timeout, 120)
                self.assertEqual(AIAgent._compute_non_stream_stale_timeout(low, {}), 120)
                # Tool time / successful calls are not a latency incident.
                self.assertEqual(conversation_loop.perform_api_call(low), 'model response')
                self.assertEqual(state.remaining(low), 0)
                helpers._StreamingCall._kill_stale_stream(stream, 120)
                kill.assert_called_once_with(stream, 120)
                with self.assertRaises(TimeoutError):
                    conversation_loop.perform_api_call(low)
                self.assertEqual(call.call_count, 1)
                self.assertFalse(helpers._StreamingCall._handle_stream_error(stream, TimeoutError(), 0, 2))
                self.assertTrue(helpers._should_skip_fallback_candidate(
                    high, {'base_url': low.base_url}, (), 'custom', low.model, set()))
                self.assertFalse(helpers._should_skip_fallback_candidate(
                    low, {'base_url': high.base_url}, (), 'custom', high.model, set()))
                helpers._report_stale_nonstream_kill(high, {}, 120, 120, inline=True)
                report.assert_called_once()
                self.assertEqual(state.remaining(high), 10800)
                now[0] += 10801
                self.assertEqual(conversation_loop.perform_api_call(low), 'model response')
                self.assertFalse(helpers._should_skip_fallback_candidate(
                    high, {'base_url': low.base_url}, (), 'custom', low.model, set()))
            finally:
                uninstall()


if __name__ == '__main__':
    unittest.main()
