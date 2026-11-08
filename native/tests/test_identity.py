from pathlib import Path
import json
import tempfile
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.identity import resolve_caller


class IdentityTests(unittest.TestCase):
    def test_nonowner_phone_lid_requires_two_way_transport_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phone, lid = '15551230002', '88888888888'
            session = self.session(chat=phone+'@s.whatsapp.net', user=lid+'@lid')
            with self.assertRaises(PermissionError):
                resolve_caller(session, '15551230001', mapping_dir=root)
            (root/f'lid-mapping-{phone}.json').write_text(json.dumps(lid))
            with self.assertRaises(PermissionError):
                resolve_caller(session, '15551230001', mapping_dir=root)
            (root/f'lid-mapping-{lid}_reverse.json').write_text(json.dumps(phone))
            caller = resolve_caller(session, '15551230001', mapping_dir=root)
            self.assertFalse(caller.owner)
            self.assertIn(phone+'@c.us', caller.aliases)
            self.assertIn(lid+'@lid', caller.aliases)
            self.assertNotIn('15551230001@s.whatsapp.net', caller.aliases)
            other = resolve_caller(self.session(chat=lid+'@lid', user=phone),
                                   '15551230001', mapping_dir=root)
            self.assertEqual(set(caller.aliases), set(other.aliases))
            (root/f'lid-mapping-{lid}_reverse.json').write_text(json.dumps('15551239999'))
            with self.assertRaises(PermissionError):
                resolve_caller(session, '15551230001', mapping_dir=root)

    def test_lid_mapping_cannot_turn_nonowner_into_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'lid-mapping-15551230001.json').write_text(json.dumps('88888888888'))
            (root/'lid-mapping-88888888888_reverse.json').write_text(json.dumps('15551230001'))
            with self.assertRaises(PermissionError):
                resolve_caller(self.session(user='88888888888@lid'), '15551230001', mapping_dir=root)

    def session(self, chat='15551230001@s.whatsapp.net', user='15551230001', kind='dm', platform='whatsapp'):
        values = {'HERMES_SESSION_PLATFORM': platform, 'HERMES_SESSION_CHAT_ID': chat,
                  'HERMES_SESSION_USER_ID': user, 'HERMES_SESSION_CHAT_TYPE': kind}
        return lambda key, default='': values.get(key, default)

    def test_owner_phone_and_configured_lid_share_legacy_scope(self):
        caller = resolve_caller(self.session(), '15551230001,90001@lid')
        self.assertTrue(caller.owner)
        self.assertIn('15551230001@c.us', caller.aliases)
        self.assertIn('90001@lid', caller.aliases)
        self.assertTrue(resolve_caller(self.session(chat='90001@lid', user='90001@lid'),
                                      '15551230001,90001@lid').owner)

    def test_owner_in_group_is_not_owner_scope(self):
        caller = resolve_caller(self.session(chat='12345@g.us', kind='group'), '15551230001')
        self.assertFalse(caller.owner)
        self.assertEqual(caller.aliases, ('12345@g.us',))

    def test_unknown_lid_and_same_phone_suffix_are_not_owner(self):
        for chat, user in [('99999@lid', '99999@lid'), ('25551230001@s.whatsapp.net', '25551230001')]:
            self.assertFalse(resolve_caller(self.session(chat=chat, user=user), '15551230001,90001@lid').owner)

    def test_owner_chat_with_nonowner_sender_does_not_grant_owner(self):
        # Deny the whole operation, including reads of chat-scoped records.
        with self.assertRaises(PermissionError):
            resolve_caller(self.session(user='15551230002'), '15551230001')

    def test_missing_context_or_other_platform_is_denied(self):
        for session in [self.session(user=''), self.session(platform='api_server'), self.session(kind='channel')]:
            with self.assertRaises(PermissionError):
                resolve_caller(session, '15551230001')

    def test_karimah_lid_and_phone_mapping_allowed_in_dm(self):
        # Preserve bidirectional identity compatibility using transport proof,
        # rather than a person-specific authentication exception.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            phone, lid = '6289514718700', '51934979461357'
            session = self.session(chat=lid+'@lid', user=phone+'@s.whatsapp.net')
            with self.assertRaises(PermissionError):
                resolve_caller(session, '15551230001', mapping_dir=root)
            (root/f'lid-mapping-{phone}.json').write_text(json.dumps(lid))
            (root/f'lid-mapping-{lid}_reverse.json').write_text(json.dumps(phone))
            caller = resolve_caller(session, '15551230001', mapping_dir=root)
            self.assertFalse(caller.owner)
            self.assertEqual(caller.chat_id, lid+'@lid')
            caller_rev = resolve_caller(self.session(chat=phone+'@s.whatsapp.net', user=lid+'@lid'),
                                        '15551230001', mapping_dir=root)
            self.assertFalse(caller_rev.owner)
            self.assertEqual(caller_rev.chat_id, phone+'@s.whatsapp.net')
            self.assertEqual(set(caller.aliases), set(caller_rev.aliases))

    def test_mismatched_untrusted_dm_sender_denied(self):
        with self.assertRaises(PermissionError):
            resolve_caller(self.session(chat='6281111111111@s.whatsapp.net', user='6282222222222@s.whatsapp.net'), '15551230001')
