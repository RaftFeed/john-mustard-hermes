"""Reproduce the real ingress guard's equal-specificity route conflict."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import upstream
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from provision_host import owner_routes
from owner_transport_identity import link_owner_mapping
from gateway.config import Platform
from gateway.profile_routing import parse_profile_routes
from gateway.session_ingress_context import _binding
from hermes_state_runtime import RuntimeStoreError


class OwnerAdmissionTests(unittest.TestCase):
    def test_phone_and_verified_lid_have_one_binding_but_groups_do_not(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            owner = home / 'profiles/owner'
            owner.mkdir(parents=True)
            session = home / 'platforms/whatsapp/session'
            session.mkdir(parents=True)
            (session / 'lid-mapping-15551230001.json').write_text(json.dumps('90001'))
            (session / 'lid-mapping-90001_reverse.json').write_text(json.dumps('15551230001'))
            adapter = object()
            runner = SimpleNamespace(adapters={Platform.WHATSAPP: adapter}, _profile_adapters={},
                _native_transport_homes={None: home},
                _adapter_credential_fingerprint=lambda value: 'fixture-fingerprint',
                config=SimpleNamespace(multiplex_profiles=True,
                    _runtime_profile_homes=[('default', home), ('owner', owner)],
                    profile_routes=[]))
            source = SimpleNamespace(platform=Platform.WHATSAPP, delivered_via_upstream_relay=False,
                profile='owner', scope_id=None, chat_id='90001@lid', thread_id=None,
                parent_chat_id=None, user_id='90001@lid')
            with patch('hermes_constants.get_process_hermes_home', return_value=home), \
                    patch('gateway.whatsapp_identity.get_hermes_dir', return_value=session), \
                    patch('gateway.session_authorities.authority_for_home', return_value=object()):
                # Old provisioning generated one rule for every equivalent alias.
                runner.config.profile_routes=parse_profile_routes([
                    {**owner_routes('15551230001')[0], 'name': 'phone'},
                    {**owner_routes('15551230001')[0], 'name': 'lid', 'chat_id': '90001@lid'}])
                with self.assertRaisesRegex(RuntimeStoreError, 'admission_conflict'):
                    _binding(runner, source, None)
                runner.config.profile_routes=parse_profile_routes(owner_routes('15551230001'))
                # Admission reruns route matching INSIDE the routed owner scope.
                # A primary-only test masks the real missing-mapping failure.
                with patch('gateway.whatsapp_identity.get_hermes_dir', return_value=owner / 'platforms/whatsapp/session'):
                    with self.assertRaisesRegex(RuntimeStoreError, 'profile_mismatch'):
                        _binding(runner, source, None)
                    link_owner_mapping(home, '15551230001')
                    self.assertEqual(_binding(runner, source, None)[2], owner)
                for chat in ['15551230001', '15551230001@c.us', '15551230001@s.whatsapp.net', '90001@lid']:
                    source.chat_id=chat
                    source.user_id=chat
                    self.assertEqual(_binding(runner, source, None)[2], owner)
                for chat in ['12345@g.us', '99999@lid']:
                    source.profile=None
                    source.chat_id=chat
                    self.assertEqual(_binding(runner, source, None)[2], home)
                source.profile='owner'
                source.chat_id='12345@g.us'
                with self.assertRaisesRegex(RuntimeStoreError, 'profile_mismatch'):
                    _binding(runner, source, None)
