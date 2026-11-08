"""Contract probes, not acceptance of fail-open behavior for John's # commands.

The real gateway runs; only the final agent and external transport are replaced.
No provider request or WhatsApp send is made.
"""

import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import upstream  # noqa: F401
from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.platforms.event import MessageEvent
from gateway.run import GatewayRunner, _profile_runtime_scope
from gateway.session import SessionSource
from hermes_cli.plugins import get_plugin_manager


class FastCommandGatewayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory(prefix="john-native-contract-")
        self.addCleanup(self.home.cleanup)
        self.scope = _profile_runtime_scope(Path(self.home.name))
        self.scope.__enter__()
        self.addCleanup(self.scope.__exit__, None, None, None)
        self.env = patch.dict("os.environ", {"WHATSAPP_ALLOWED_USERS": "*"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.manager = get_plugin_manager()
        self.manager._discovered = True
        self.runner = object.__new__(GatewayRunner)
        self.runner.config = GatewayConfig(platforms={Platform.WHATSAPP: PlatformConfig(enabled=True)},
                                           multiplex_profiles=False)
        self.adapter = SimpleNamespace(send=AsyncMock())
        self.runner.adapters = {Platform.WHATSAPP: self.adapter}
        self.runner.pairing_store = MagicMock()
        self.runner.session_store = MagicMock()
        self.runner._is_user_authorized_for_source = lambda source: True
        self.runner._admit_bot_message_for_source = lambda source: True
        self.runner._delivery_adapter_for = lambda source: self.adapter
        self.runner._intake_adapter_for = lambda source: self.adapter
        self.runner._rescue_orphaned_overflow = lambda key, adapter: None
        self.runner._enqueue_fifo = MagicMock()
        self.runner._handle_message_with_agent = AsyncMock(return_value="agent-spy")
        self.runner._run_post_turn_hooks = AsyncMock()

    def event(self, text="#ping"):
        source = SessionSource(platform=Platform.WHATSAPP, chat_type="dm",
                               chat_id="15551230001@s.whatsapp.net",
                               user_id="15551230001@s.whatsapp.net")
        return MessageEvent(text=text, message_id="fixture-message", source=source)

    def register(self, hook, callback):
        self.manager._hooks.setdefault(hook, []).append(callback)

    def test_hash_prefix_is_not_native_command(self):
        self.assertIsNone(self.event("#ping").get_command())
        self.assertEqual(self.event("/ping").get_command(), "ping")

    def test_missing_routed_profile_is_rejected(self):
        from gateway.profile_routing import ProfileRoute, ProfileRouteRejected

        event = self.event()
        self.runner.config.multiplex_profiles = True
        self.runner.config.profile_routes = [ProfileRoute(
            name="owner-dm", platform="whatsapp", profile="john-owner",
            chat_id=event.source.chat_id)]
        with patch("gateway.run._multiplex_profile_homes", return_value=[]):
            with self.assertRaises(ProfileRouteRejected):
                self.runner._profile_name_for_source(event.source)

    async def test_unhandled_hash_reaches_agent(self):
        self.assertEqual(await self.runner._handle_message(self.event()), "agent-spy")
        self.runner._handle_message_with_agent.assert_awaited_once()

    async def test_successful_consumer_avoids_agent(self):
        self.register("post_gateway_admission",
                      lambda **kwargs: {"action": "handled", "reply": "pong"})
        self.assertEqual(await self.runner._handle_message(self.event()), "pong")
        self.runner._handle_message_with_agent.assert_not_awaited()

    async def test_consumer_storage_error_reaches_agent(self):
        def broken(**kwargs):
            raise RuntimeError("synthetic storage failure")

        self.register("post_gateway_admission", broken)
        self.assertEqual(await self.runner._handle_message(self.event()), "agent-spy")
        self.runner._handle_message_with_agent.assert_awaited_once()

    async def test_consumer_dispatch_timeout_reaches_agent(self):
        from hermes_cli.lifecycle import ainvoke_hook

        self.register("post_gateway_admission", lambda **kwargs: None)
        # Inject a timeout at the lifecycle boundary; do not sleep or leave a worker running.
        async def timeout_consumer(hook, **kwargs):
            if hook == "post_gateway_admission":
                raise TimeoutError("synthetic timeout")
            return await ainvoke_hook(hook, **kwargs)

        with patch("hermes_cli.lifecycle.ainvoke_hook", side_effect=timeout_consumer):
            self.assertEqual(await self.runner._handle_message(self.event()), "agent-spy")
        self.runner._handle_message_with_agent.assert_awaited_once()

    async def test_unregistered_slash_does_not_reach_agent(self):
        reply = await self.runner._handle_message(self.event("/john ping"))
        self.assertIsInstance(reply, str)
        self.assertNotEqual(reply, "agent-spy")
        self.runner._handle_message_with_agent.assert_not_awaited()

    async def test_registered_slash_dispatches_without_agent(self):
        async def handler(raw_args, **kwargs):
            self.assertEqual(raw_args, "ping")
            self.assertEqual(kwargs["source"].chat_type, "dm")
            return "pong"

        self.manager._plugin_commands["john"] = {"handler": handler}
        self.runner.session_store = None
        self.assertEqual(await self.runner._handle_message(self.event("/john ping")), "pong")
        self.runner._handle_message_with_agent.assert_not_awaited()

    async def test_registered_slash_failure_does_not_reach_agent(self):
        async def handler(raw_args, **kwargs):
            raise RuntimeError("synthetic storage failure")

        self.manager._plugin_commands["john"] = {"handler": handler}
        self.runner.session_store = None
        reply = await self.runner._handle_message(self.event("/john ping"))
        self.assertIsInstance(reply, str)
        self.assertNotEqual(reply, "agent-spy")
        self.runner._handle_message_with_agent.assert_not_awaited()

    async def test_pre_dispatch_failure_reaches_agent(self):
        def broken(**kwargs):
            raise RuntimeError("synthetic pre-dispatch failure")

        self.register("pre_gateway_dispatch", broken)
        self.assertEqual(await self.runner._handle_message(self.event()), "agent-spy")
        self.runner._handle_message_with_agent.assert_awaited_once()

    async def test_pre_dispatch_skip_avoids_agent(self):
        self.register("pre_gateway_dispatch", lambda **kwargs: {"action": "skip"})
        self.assertIsNone(await self.runner._handle_message(self.event()))
        self.runner._handle_message_with_agent.assert_not_awaited()

    async def test_pre_dispatch_can_rewrite_to_slash(self):
        self.register("pre_gateway_dispatch",
                      lambda **kwargs: {"action": "rewrite", "text": "/ping"})
        event = self.event()
        rewritten = await self.runner._hm_pre_gateway_dispatch_hook(event, event.source)
        self.assertEqual(rewritten.get_command(), "ping")
        self.assertEqual(event.text, "#ping")

    async def test_routed_consumer_uses_target_profile(self):
        from hermes_constants import get_hermes_home

        routed = Path(self.home.name) / "profiles" / "restricted"
        routed.mkdir(parents=True)
        seen = []
        with _profile_runtime_scope(routed):
            manager = get_plugin_manager()
            manager._discovered = True
            manager._hooks.setdefault("post_gateway_admission", []).append(
                lambda **kwargs: seen.append(get_hermes_home()) or
                {"action": "handled", "reply": "restricted-profile"})
        self.runner.config.multiplex_profiles = True
        self.runner._resolve_profile_home_for_source = lambda source: routed
        event = self.event("hello")
        event.source.profile = "restricted"
        self.assertEqual(await self.runner._handle_message(event), "restricted-profile")
        self.assertEqual(seen, [routed])
        self.assertEqual(get_hermes_home(), Path(self.home.name))
        self.runner._handle_message_with_agent.assert_not_awaited()

    async def test_short_native_lists_complete_without_starting_agent(self):
        import subprocess
        from john.quick_lists import quick_lists
        database = Path(self.home.name) / 'quick-lists.db'
        subprocess.run(['node', str(Path(__file__).parent / 'fixtures/create_legacy_db.mjs'),
                        str(database)], check=True, capture_output=True)
        config = {'JOHN_DB_PATH': str(database), 'JOHN_OWNER_IDS': '15551230001'}
        self.register('post_gateway_admission', lambda **kw: quick_lists(read_config=config.get, **kw))
        reply = await self.runner._handle_message(self.event('todo'))
        self.assertIn('Existing task', reply)
        second = self.event('acara')
        second.message_id = 'fixture-quick-agenda'
        self.assertIn('Daftar Acara', await self.runner._handle_message(second))
        self.runner._handle_message_with_agent.assert_not_awaited()
