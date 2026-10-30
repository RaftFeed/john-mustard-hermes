from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.identity import resolve_caller


class IdentityTests(unittest.TestCase):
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
