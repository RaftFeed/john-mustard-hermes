import copy
from datetime import datetime, timedelta, timezone
import importlib.util
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
if 'agent' in sys.modules or importlib.util.find_spec('agent') is not None:
    from john_hour.policy import MAX_DAILY_TURNS, key, select_hour
else:
    _policy_spec = importlib.util.spec_from_file_location(
        'john_hour_policy', Path(__file__).parents[1] / 'plugins/john_hour/policy.py'
    )
    _policy_mod = importlib.util.module_from_spec(_policy_spec)
    _policy_spec.loader.exec_module(_policy_mod)
    MAX_DAILY_TURNS = _policy_mod.MAX_DAILY_TURNS
    key = _policy_mod.key
    select_hour = _policy_mod.select_hour
from session_policy import idle_reset_reason, install_idle_policy

WIB = timezone(timedelta(hours=7))


class HourContextTests(unittest.TestCase):
    def test_daily_window_keeps_same_day_turns_beyond_one_hour_and_preserves_tool_turn(self):
        morning = datetime(2026, 12, 3, 9, 0, tzinfo=WIB).timestamp()
        noon = datetime(2026, 12, 3, 12, 0, tzinfo=WIB).timestamp()
        yesterday = datetime(2026, 12, 2, 22, 0, tzinfo=WIB).timestamp()
        messages = [{'role': 'system', 'content': 'persona and permanent memory'},
                    {'role': 'user', 'content': 'yesterday', 'timestamp': yesterday},
                    {'role': 'assistant', 'content': 'yesterday answer'},
                    {'role': 'user', 'content': 'morning', 'timestamp': morning},
                    {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'call'}]},
                    {'role': 'tool', 'tool_call_id': 'call', 'content': 'actual result'},
                    {'role': 'assistant', 'content': 'morning answer'},
                    {'role': 'user', 'content': 'now'}]
        before = copy.deepcopy(messages)
        result = select_hour(messages, messages, now=noon)
        self.assertEqual(result, [messages[0], *messages[3:]])
        self.assertEqual(messages, before)

    def test_midnight_grace_retains_2355_at_0010_and_drops_at_0035(self):
        late_night = datetime(2026, 12, 2, 23, 55, tzinfo=WIB).timestamp()
        after_0010 = datetime(2026, 12, 3, 0, 10, tzinfo=WIB).timestamp()
        after_0035 = datetime(2026, 12, 3, 0, 35, tzinfo=WIB).timestamp()
        messages = [
            {'role': 'system', 'content': 's'},
            {'role': 'user', 'content': 'late msg', 'timestamp': late_night},
            {'role': 'assistant', 'content': 'late reply'},
            {'role': 'user', 'content': 'current'},
        ]
        self.assertEqual(select_hour(messages, messages, now=after_0010), messages)
        self.assertEqual(select_hour(messages, messages, now=after_0035), [messages[0], messages[-1]])

    def test_daily_turn_cap_limits_to_newest_max_daily_turns(self):
        base = datetime(2026, 12, 3, 8, 0, tzinfo=WIB).timestamp()
        now = datetime(2026, 12, 3, 20, 0, tzinfo=WIB).timestamp()
        messages = [{'role': 'system', 'content': 's'}]
        total_turns = MAX_DAILY_TURNS + 5
        for idx in range(total_turns):
            messages.append({'role': 'user', 'content': f'msg-{idx}', 'timestamp': base + idx * 60})
            messages.append({'role': 'assistant', 'content': f'rep-{idx}'})
        messages.append({'role': 'user', 'content': 'latest'})
        result = select_hour(messages, messages, now=now)
        user_contents = [m['content'] for m in result if m['role'] == 'user']
        self.assertEqual(len(user_contents), MAX_DAILY_TURNS)
        self.assertEqual(user_contents[-1], 'latest')
        self.assertNotIn('msg-0', user_contents)

    def test_daily_rollover_boundary_and_running_job_safety(self):
        # 23:55 WIB -> 00:10 WIB (15 min) stays in session; 00:35 WIB (40 min) rolls over.
        late = datetime(2026, 12, 2, 23, 55, tzinfo=WIB)
        early_next = datetime(2026, 12, 3, 0, 10, tzinfo=WIB)
        settled_next = datetime(2026, 12, 3, 0, 35, tzinfo=WIB)
        entry = SimpleNamespace(platform='whatsapp', updated_at=late,
                                active_turn_token=None, resume_pending=False)
        self.assertIsNone(idle_reset_reason(entry, now=early_next))
        self.assertEqual(idle_reset_reason(entry, now=settled_next), 'john_daily_reset')
        # Same calendar day never resets even after >1h idle
        entry.updated_at = datetime(2026, 12, 3, 8, 0, tzinfo=WIB)
        self.assertIsNone(idle_reset_reason(entry, now=datetime(2026, 12, 3, 22, 0, tzinfo=WIB)))
        # Active turn / resume_pending / non-whatsapp stay protected
        entry.updated_at = late
        for patch in [{'active_turn_token': 'running'}, {'resume_pending': True}, {'platform': 'local'}]:
            candidate = SimpleNamespace(**{**vars(entry), **patch})
            self.assertIsNone(idle_reset_reason(candidate, now=settled_next))

    def test_current_turn_is_kept_even_when_a_long_tool_job_crosses_midnight(self):
        messages = [{'role': 'system', 'content': 's'}, {'role': 'user', 'content': 'long task', 'timestamp': 1},
                    {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'x'}]},
                    {'role': 'tool', 'tool_call_id': 'x', 'content': 'done'}]
        now = datetime(2026, 12, 3, 12, 0, tzinfo=WIB).timestamp()
        self.assertEqual(select_hour(messages, messages, now=now), messages)

    def test_unknown_age_history_and_summaries_are_not_reintroduced(self):
        now = datetime(2026, 12, 3, 12, 0, tzinfo=WIB).timestamp()
        messages = [{'role': 'system', 'content': 's'}, {'role': 'user', 'content': 'ancient unknown'},
                    {'role': 'assistant', 'content': 'old'},
                    {'role': 'user', 'content': 'summary', 'timestamp': now - 10, '_compressed_summary': True},
                    {'role': 'assistant', 'content': 'ack'}, {'role': 'user', 'content': 'current'}]
        self.assertEqual(select_hour(messages, messages, now=now), [messages[0], messages[-1]])

    def test_identical_messages_keep_independent_ages_and_exact_boundary(self):
        now = datetime(2026, 12, 3, 12, 0, tzinfo=WIB).timestamp()
        midnight = datetime(2026, 12, 3, 0, 0, tzinfo=WIB).timestamp()
        messages = [{'role': 'system', 'content': 's'}, {'role': 'user', 'content': 'todo'},
                    {'role': 'assistant', 'content': 'old'}, {'role': 'user', 'content': 'todo'},
                    {'role': 'assistant', 'content': 'recent'}, {'role': 'user', 'content': 'new'}]
        observed = {(key(messages[1]), 0): midnight - 1, (key(messages[3]), 1): midnight}
        self.assertEqual(select_hour(messages, [], now=now, observed=observed), [messages[0], *messages[3:]])

    def test_api_content_sidecar_still_resolves_recorded_timestamp(self):
        now = datetime(2026, 12, 3, 12, 0, tzinfo=WIB).timestamp()
        messages = [{'role': 'system', 'content': 's'},
                    {'role': 'user', 'content': 'rewritten api message'},
                    {'role': 'assistant', 'content': 'ok'},
                    {'role': 'user', 'content': 'now'}]
        history = [{'role': 'user', 'content': 'raw message', 'api_content': 'rewritten api message', 'timestamp': now - 7200}]
        self.assertEqual(select_hour(messages, history, now=now), messages)

    @unittest.skipUnless(os.environ.get('HERMES_SOURCE'), 'Requires pinned HERMES_SOURCE')
    def test_real_engine_discovery_and_provider_hook(self):
        import upstream  # noqa: F401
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

    @unittest.skipUnless(os.environ.get('HERMES_SOURCE'), 'Requires pinned HERMES_SOURCE')
    def test_idle_shim_uses_native_rollover_seam_and_is_idempotent(self):
        import upstream  # noqa: F401
        from gateway.session_lifecycle import SessionLifecycleMixin
        original = SessionLifecycleMixin._route_reset_reason
        try:
            install_idle_policy()
            once = SessionLifecycleMixin._route_reset_reason
            install_idle_policy()
            self.assertIs(once, SessionLifecycleMixin._route_reset_reason)
            entry = SimpleNamespace(platform='whatsapp', updated_at=datetime.now(timezone.utc)-timedelta(days=1),
                                    active_turn_token=None, resume_pending=False, suspended=False)
            self.assertEqual(once(None, entry), 'john_daily_reset')
            entry.suspended=True
            self.assertEqual(once(None, entry), 'suspended')
        finally:
            SessionLifecycleMixin._route_reset_reason = original

    @unittest.skipUnless(os.environ.get('HERMES_SOURCE'), 'Requires pinned HERMES_SOURCE')
    def test_real_session_store_rolls_over_without_deleting_history(self):
        import upstream  # noqa: F401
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
                        entry, 'updated_at', datetime.now(timezone.utc)-timedelta(days=1)))
                    second = store.get_or_create_session(source)
                    self.assertNotEqual(first.session_id, second.session_id)
                    self.assertEqual(db.get_session(first.session_id)['end_reason'], 'john_daily_reset')
                    self.assertEqual(db.get_messages_as_conversation(first.session_id)[0]['content'], 'archived fixture')
                    for handle in set(store._db_handles.values()):
                        handle.close()
        finally:
            SessionLifecycleMixin._route_reset_reason = original

    def test_select_hour_drops_poisoned_bare_silence_turns_and_preserves_prose(self):
        morning = datetime(2026, 12, 6, 9, 0, tzinfo=WIB).timestamp()
        noon = datetime(2026, 12, 6, 12, 0, tzinfo=WIB).timestamp()
        messages = [
            {'role': 'system', 'content': 's'},
            {'role': 'user', 'content': '[Rafid] Ye ga john', 'timestamp': morning},
            {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'c1', 'function': {'name': 'vision_analyze'}}]},
            {'role': 'tool', 'tool_call_id': 'c1', 'name': 'vision_analyze', 'content': '{"success": true}'},
            {'role': 'user', 'content': '[OUT-OF-BAND USER MESSAGE]\njohn shut up', 'timestamp': morning + 20},
            {'role': 'assistant', 'content': '[NO_REPLY]'},
            {'role': 'user', 'content': '[Adillah] john jangan kirim pesan', 'timestamp': morning + 35},
            {'role': 'assistant', 'content': 'NO_REPLY'},
            {'role': 'user', 'content': 'tes silent', 'timestamp': morning + 60},
            {'role': 'assistant', 'content': '[SILENT]'},
            {'role': 'user', 'content': 'kemarin keluar [NO_REPLY] ya', 'timestamp': morning + 90},
            {'role': 'assistant', 'content': 'Iya, kemarin sempat ada [NO_REPLY] di log.'},
            {'role': 'user', 'content': 'halo john', 'timestamp': noon},
        ]
        before = copy.deepcopy(messages)
        result = select_hour(messages, messages, now=noon)
        self.assertEqual(messages, before)
        contents = [m.get('content') for m in result]
        self.assertIn('[Rafid] Ye ga john', contents)
        self.assertIn('Iya, kemarin sempat ada [NO_REPLY] di log.', contents)
        self.assertIn('halo john', contents)
        self.assertNotIn('[NO_REPLY]', contents)
        self.assertNotIn('NO_REPLY', contents)
        self.assertNotIn('[SILENT]', contents)
        self.assertNotIn('[Adillah] john jangan kirim pesan', contents)
        self.assertNotIn('[OUT-OF-BAND USER MESSAGE]\njohn shut up', contents)

    def test_select_hour_keeps_tag_members_turn_with_sanitized_summary_and_unmutated_input(self):
        morning = datetime(2026, 12, 6, 9, 0, tzinfo=WIB).timestamp()
        noon = datetime(2026, 12, 6, 12, 0, tzinfo=WIB).timestamp()
        messages = [
            {'role': 'system', 'content': 's'},
            {'role': 'user', 'content': 'tag semua dong john', 'timestamp': morning},
            {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 't1', 'function': {'name': 'john_tag_members'}}]},
            {'role': 'tool', 'tool_call_id': 't1', 'name': 'john_tag_members', 'content': '{"ok": true}'},
            {'role': 'assistant', 'content': '[NO_REPLY]'},
            {'role': 'user', 'content': 'thanks', 'timestamp': noon},
        ]
        before = copy.deepcopy(messages)
        result = select_hour(messages, messages, now=noon)
        self.assertEqual(messages, before)
        contents = [m.get('content') for m in result]
        self.assertIn('tag semua dong john', contents)
        self.assertIn('[Tag terkirim langsung ke grup]', contents)
        self.assertNotIn('[NO_REPLY]', contents)
        self.assertEqual(result[-1]['content'], 'thanks')

    def test_multimodal_list_api_content_preserves_today_turn_and_failed_tag_not_rewritten(self):
        morning = datetime(2026, 12, 6, 9, 0, tzinfo=WIB).timestamp()
        noon = datetime(2026, 12, 6, 12, 0, tzinfo=WIB).timestamp()
        multi = [{'type': 'text', 'text': 'lihat foto ini'}, {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,abc'}}]
        history = [
            {'role': 'user', 'content': 'lihat foto ini', 'api_content': multi, 'timestamp': morning},
            {'role': 'assistant', 'content': 'itu foto kucing'},
        ]
        request = [
            {'role': 'system', 'content': 's'},
            {'role': 'user', 'content': multi},
            {'role': 'assistant', 'content': 'itu foto kucing'},
            {'role': 'user', 'content': 'list member', 'timestamp': morning + 30},
            {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 't2', 'function': {'name': 'john_tag_members', 'arguments': '{"action":"list"}'}}]},
            {'role': 'tool', 'tool_call_id': 't2', 'name': 'john_tag_members', 'content': '{"ok": true, "result": {"members": []}}'},
            {'role': 'assistant', 'content': '[NO_REPLY]'},
            {'role': 'user', 'content': 'sekarang', 'timestamp': noon},
        ]
        result = select_hour(request, history, now=noon)
        contents = [m.get('content') for m in result]
        self.assertIn(multi, contents)
        self.assertNotIn('[Tag terkirim langsung ke grup]', contents)
        self.assertEqual(contents[-1], 'sekarang')
