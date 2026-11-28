import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest

import upstream
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from john_hour.policy import select_hour, key
from session_policy import idle_reset_reason, install_idle_policy


class HourContextTests(unittest.TestCase):
    def test_rolling_window_preserves_complete_recent_tool_turn_and_system(self):
        messages = [{'role': 'system', 'content': 'persona and permanent memory'},
                    {'role': 'user', 'content': 'old', 'timestamp': 1000},
                    {'role': 'assistant', 'content': 'old answer'},
                    {'role': 'user', 'content': 'recent', 'timestamp': 6401},
                    {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'call'}]},
                    {'role': 'tool', 'tool_call_id': 'call', 'content': 'actual result'},
                    {'role': 'assistant', 'content': 'recent answer'},
                    {'role': 'user', 'content': 'now'}]
        before = copy.deepcopy(messages)
        result = select_hour(messages, messages, now=10000)
        self.assertEqual(result, [messages[0], *messages[3:]])
        self.assertEqual(messages, before)

    def test_idle_boundary_and_running_job_safety(self):
        now = datetime(2026, 11, 5, tzinfo=timezone.utc)
        entry = SimpleNamespace(platform='whatsapp', updated_at=now-timedelta(seconds=3600),
                                active_turn_token=None, resume_pending=False)
        self.assertEqual(idle_reset_reason(entry, now=now), 'john_idle_1h')
        entry.updated_at += timedelta(seconds=1)
        self.assertIsNone(idle_reset_reason(entry, now=now))
        entry.updated_at -= timedelta(hours=2)
        for patch in [{'active_turn_token': 'running'}, {'resume_pending': True}, {'platform': 'local'}]:
            candidate = SimpleNamespace(**{**vars(entry), **patch})
            self.assertIsNone(idle_reset_reason(candidate, now=now))

    def test_current_turn_is_kept_even_when_a_long_tool_job_exceeds_hour(self):
        messages = [{'role': 'system', 'content': 's'}, {'role': 'user', 'content': 'long task', 'timestamp': 1},
                    {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'x'}]},
                    {'role': 'tool', 'tool_call_id': 'x', 'content': 'done'}]
        self.assertEqual(select_hour(messages, messages, now=10000), messages)

    def test_unknown_age_history_and_summaries_are_not_reintroduced(self):
        messages = [{'role': 'system', 'content': 's'}, {'role': 'user', 'content': 'ancient unknown'},
                    {'role': 'assistant', 'content': 'old'},
                    {'role': 'user', 'content': 'summary', 'timestamp': 9999, '_compressed_summary': True},
                    {'role': 'assistant', 'content': 'ack'}, {'role': 'user', 'content': 'current'}]
        self.assertEqual(select_hour(messages, messages, now=10000), [messages[0], messages[-1]])

    def test_identical_messages_keep_independent_ages_and_exact_boundary(self):
        messages = [{'role': 'system', 'content': 's'}, {'role': 'user', 'content': 'todo'},
                    {'role': 'assistant', 'content': 'old'}, {'role': 'user', 'content': 'todo'},
                    {'role': 'assistant', 'content': 'recent'}, {'role': 'user', 'content': 'new'}]
        observed = {(key(messages[1]), 0): 6399, (key(messages[3]), 1): 6400}
        self.assertEqual(select_hour(messages, [], now=10000, observed=observed), [messages[0], *messages[3:]])

    def test_api_content_sidecar_still_resolves_recorded_timestamp(self):
        messages = [{'role': 'system', 'content': 's'},
                    {'role': 'user', 'content': 'rewritten api message'},
                    {'role': 'assistant', 'content': 'ok'},
                    {'role': 'user', 'content': 'now'}]
        history = [{'role': 'user', 'content': 'raw message', 'api_content': 'rewritten api message', 'timestamp': 6401}]
        self.assertEqual(select_hour(messages, history, now=10000), messages)

    def test_real_engine_discovery_and_provider_hook(self):
        from gateway.run import _profile_runtime_scope
        from plugins.context_engine import load_context_engine
        from agent.conversation_loop import _apply_context_engine_selection
        import logging
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            shutil.copytree(Path(__file__).parents[1] / 'plugins/john_hour', home / 'plugins/john_hour')
            with _profile_runtime_scope(home, prepared_secret_scope={}):
                engine = load_context_engine('john_hour')
                self.assertIsNotNone(engine)
                engine.on_session_start('fixture', hermes_home=str(home), platform='whatsapp')
                messages = [{'role': 'system', 'content': 's'},
                            {'role': 'user', 'content': 'old', 'timestamp': 1},
                            {'role': 'assistant', 'content': 'old'}, {'role': 'user', 'content': 'current'}]
                agent = SimpleNamespace(context_compressor=engine, session_id='fixture')
                result = _apply_context_engine_selection(agent, copy.deepcopy(messages), messages, messages[-1], logger=logging.getLogger('test'))
                self.assertEqual([row['content'] for row in result], ['s', 'current'])
                engine.on_session_start('cron', hermes_home=str(home), platform='cron')
                self.assertIsNone(engine.select_context(messages, conversation_messages=messages))

    def test_idle_shim_uses_native_rollover_seam_and_is_idempotent(self):
        from gateway.session_lifecycle import SessionLifecycleMixin
        original = SessionLifecycleMixin._route_reset_reason
        try:
            install_idle_policy()
            once = SessionLifecycleMixin._route_reset_reason
            install_idle_policy()
            self.assertIs(once, SessionLifecycleMixin._route_reset_reason)
            entry = SimpleNamespace(platform='whatsapp', updated_at=datetime.now(timezone.utc)-timedelta(hours=2),
                                    active_turn_token=None, resume_pending=False, suspended=False)
            self.assertEqual(once(None, entry), 'john_idle_1h')
            entry.suspended=True
            self.assertEqual(once(None, entry), 'suspended')
        finally:
            SessionLifecycleMixin._route_reset_reason = original

    def test_real_session_store_rolls_over_without_deleting_history(self):
        from gateway.run import _profile_runtime_scope
        from gateway.config import GatewayConfig, Platform
        from gateway.session import SessionStore, SessionSource
        from gateway.session_lifecycle import SessionLifecycleMixin
        original = SessionLifecycleMixin._route_reset_reason
        try:
            install_idle_policy()
            with tempfile.TemporaryDirectory() as directory:
                home = Path(directory)
                with _profile_runtime_scope(home, prepared_secret_scope={}):
                    store = SessionStore(home / 'sessions', GatewayConfig(multiplex_profiles=False))
                    source = SessionSource(platform=Platform.WHATSAPP, chat_id='15551230001@s.whatsapp.net',
                                           user_id='15551230001@s.whatsapp.net', chat_type='dm')
                    first = store.get_or_create_session(source)
                    db = store._db
                    db.append_message(first.session_id, 'user', 'archived fixture')
                    store._update_entry(first.session_key, lambda entry: setattr(
                        entry, 'updated_at', datetime.now(timezone.utc)-timedelta(hours=2)))
                    second = store.get_or_create_session(source)
                    self.assertNotEqual(first.session_id, second.session_id)
                    self.assertEqual(db.get_session(first.session_id)['end_reason'], 'john_idle_1h')
                    self.assertEqual(db.get_messages_as_conversation(first.session_id)[0]['content'], 'archived fixture')
                    for handle in set(store._db_handles.values()):
                        handle.close()
        finally:
            SessionLifecycleMixin._route_reset_reason = original
