"""Exercise the actual upstream intake predicate without connecting WhatsApp."""

from types import SimpleNamespace
import unittest

import upstream  # noqa: F401
from gateway.platforms.whatsapp_common import WhatsAppBehaviorMixin


class WhatsAppGroupGateTests(unittest.TestCase):
    def setUp(self):
        self.adapter = WhatsAppBehaviorMixin()
        self.adapter.config = SimpleNamespace(extra={'require_mention': True})
        self.adapter._mention_patterns = []
        self.adapter._is_group_allowed = lambda chat: True
        self.adapter._whatsapp_free_response_chats = lambda: set()
        self.base = {'chatId': '12345@g.us', 'isGroup': True,
                     'botIds': ['15551230000@s.whatsapp.net', '90000@lid']}

    def allowed(self, **fields):
        return self.adapter._should_process_message({**self.base, **fields})

    def test_ordinary_text_reaction_and_sticker_do_not_trigger(self):
        for text in ['🤣🤣🤣', '[Sticker]', 'error lagi ajah', 'John lucu ya']:
            self.assertFalse(self.allowed(body=text))

    def test_real_phone_or_lid_mention_triggers(self):
        for ident in self.base['botIds']:
            self.assertTrue(self.allowed(body='John bantu jawab', mentionedIds=[ident]))

    def test_reply_to_bot_triggers_but_reply_to_other_member_does_not(self):
        self.assertTrue(self.allowed(body='lanjut', quotedParticipant='90000@lid'))
        self.assertFalse(self.allowed(body='lanjut', quotedParticipant='90001@lid'))

    def test_dm_policy_is_independent_of_group_mention_gate(self):
        self.adapter._is_dm_intake_allowed = lambda sender: sender == 'owner'
        self.assertTrue(self.allowed(isGroup=False, senderId='owner', body='halo'))
        self.assertFalse(self.allowed(isGroup=False, senderId='unknown', body='halo'))
