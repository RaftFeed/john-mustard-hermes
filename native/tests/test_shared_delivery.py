"""Owner-disabled scheduled delivery uses one authorized primary bridge."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import upstream
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.shared_delivery import install, primary_whatsapp_config
from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.profile_routing import parse_profile_routes
from hermes_constants import (get_hermes_home, set_hermes_home_override,
                             reset_hermes_home_override)


class SharedDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.owner = self.home / 'profiles/owner'
        token = set_hermes_home_override(self.owner)
        self.addCleanup(reset_hermes_home_override, token)
        self.primary = PlatformConfig(enabled=True, extra={'bridge_port': 3010})
        self.config = GatewayConfig(platforms={Platform.WHATSAPP: self.primary})
        self.routes = parse_profile_routes([{'platform': 'whatsapp', 'profile': 'owner',
                                             'chat_id': '15551230001@c.us'}])
        for name, value in [
            ('hermes_constants.get_default_hermes_root', self.home),
            ('agent.secret_scope.get_secret', '15551230001'),
            ('cron.scheduler_preflight._primary_profile_routes_for_current_home', self.routes),
            ('gateway.config.load_gateway_config', self.config),
        ]:
            mock = patch(name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def test_requires_owner_home_current_identity_exact_route_and_enabled_primary(self):
        self.assertIs(primary_whatsapp_config('15551230001@c.us'), self.primary)
        self.assertEqual(get_hermes_home(), self.owner)
        for target in ['15559990001@c.us', '15551230001@g.us', '']:
            self.assertIsNone(primary_whatsapp_config(target))
        with patch('cron.scheduler_preflight._primary_profile_routes_for_current_home', return_value=[]):
            self.assertIsNone(primary_whatsapp_config('15551230001@c.us'))
        with patch('agent.secret_scope.get_secret', return_value='15559990001'):
            self.assertIsNone(primary_whatsapp_config('15551230001@c.us'))
        self.primary.enabled = False
        self.assertIsNone(primary_whatsapp_config('15551230001@c.us'))
        self.primary.enabled = True
        self.primary.extra['bridge_port'] = 9999
        self.assertIsNone(primary_whatsapp_config('15551230001@c.us'))
        token = set_hermes_home_override(self.home)
        try:
            self.assertIsNone(primary_whatsapp_config('15551230001@c.us'))
        finally:
            reset_hermes_home_override(token)

    def test_cron_and_digest_use_primary_without_enabling_owner_and_reset_on_error(self):
        from cron import scheduler_delivery
        from tools import send_message_tool
        installed = scheduler_delivery._resolve_target_transport
        original = getattr(installed, '__wrapped__', installed)
        original_send = send_message_tool._handle_send
        self.addCleanup(setattr, scheduler_delivery, '_resolve_target_transport', installed)
        self.addCleanup(setattr, send_message_tool, '_handle_send', original_send)
        scheduler_delivery._resolve_target_transport = original
        seen = []
        def native_send(args):
            seen.append(get_hermes_home())
            raise RuntimeError('synthetic failure')
        send_message_tool._handle_send = native_send
        install()
        wrapped = scheduler_delivery._resolve_target_transport
        install()
        self.assertIs(wrapped, scheduler_delivery._resolve_target_transport)
        own = PlatformConfig(enabled=False, extra={'bridge_port': 3010})
        config = GatewayConfig(platforms={Platform.WHATSAPP: own})
        # Exact production symptom without the outbound-only fix.
        failed, before_error = original({}, Platform.WHATSAPP, 'whatsapp',
                                        {'chat_id': '15551230001@c.us'}, None, config)
        self.assertIsNone(failed)
        self.assertIn('not configured/enabled', before_error)
        result, error = wrapped({}, Platform.WHATSAPP, 'whatsapp',
                                {'chat_id': '15551230001@c.us'}, None, config)
        self.assertIsNone(error)
        self.assertIs(result[1], self.primary)
        self.assertFalse(config.platforms[Platform.WHATSAPP].enabled)
        result, error = wrapped({}, Platform.WHATSAPP, 'whatsapp',
                                {'chat_id': '15559990001@c.us'}, None, config)
        self.assertIsNone(result)
        self.assertIn('not configured/enabled', error)
        with self.assertRaises(RuntimeError):
            send_message_tool._handle_send({'target': 'whatsapp:15551230001@c.us', 'message': 'fixture'})
        self.assertEqual(seen, [self.home])
        self.assertEqual(get_hermes_home(), self.owner)
