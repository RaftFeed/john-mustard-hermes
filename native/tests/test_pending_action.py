import sys
from pathlib import Path
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))


class FakeStore:
    def __init__(self):
        self.data = {}

    def get_setting(self, key, default=None):
        return self.data.get(key, default)

    def set_setting(self, key, value):
        self.data[key] = value


def event(text, chat_id='c1'):
    return SimpleNamespace(text=text, source=SimpleNamespace(chat_id=chat_id))


class PendingActionTests(unittest.TestCase):
    def test_short_fragment_after_question_is_continuation(self):
        """'beli ayam' after 'tambahin ke todo' should be treated as todo content."""
        from john.inbound import is_continuation_fragment
        self.assertTrue(is_continuation_fragment(
            current_text='beli ayam',
            previous_ended_with_question=True
        ))

    def test_long_message_is_new_intent(self):
        """Long message should not be treated as continuation."""
        from john.inbound import is_continuation_fragment
        self.assertFalse(is_continuation_fragment(
            current_text='a' * 150,
            previous_ended_with_question=True
        ))

    def test_command_prefix_is_new_intent(self):
        """Commands are always new intents."""
        from john.inbound import is_continuation_fragment
        self.assertFalse(is_continuation_fragment(
            current_text='#todo beli ayam',
            previous_ended_with_question=True
        ))

    def test_no_pending_question_is_new_intent(self):
        """Without pending question, treat as new intent."""
        from john.inbound import is_continuation_fragment
        self.assertFalse(is_continuation_fragment(
            current_text='beli ayam',
            previous_ended_with_question=False
        ))

    def test_instruction_only_detection(self):
        from john.inbound import is_instruction_only
        self.assertTrue(is_instruction_only('tambahin ke todo'))
        self.assertTrue(is_instruction_only('catat'))
        self.assertFalse(is_instruction_only('tambahin ke todo beli ayam'))

    def test_pending_action_rewrites_next_fragment(self):
        from john.inbound import remember_instruction, resolve_pending_action
        store = FakeStore()
        remember_instruction(event('tambahin ke todo'), store)
        self.assertEqual(resolve_pending_action(event('beli ayam'), store),
                         'tambahin ke todo: beli ayam')
        self.assertIsNone(resolve_pending_action(event('beli ayam'), store))

    def test_pending_action_expires_after_one_hour(self):
        from john.inbound import read_pending_action, write_pending_action
        from john.store import now_ms
        store = FakeStore()
        write_pending_action(store, 'c1', 'catat')
        self.assertIsNotNone(read_pending_action(store, 'c1'))
        self.assertIsNone(read_pending_action(store, 'c1', now=now_ms() + 3600001))

    def test_new_intent_clears_pending_action(self):
        from john.inbound import read_pending_action, remember_instruction, resolve_pending_action
        store = FakeStore()
        remember_instruction(event('tambahin ke todo'), store)
        self.assertIsNone(resolve_pending_action(event('#todo beli ayam'), store))
        self.assertIsNone(read_pending_action(store, 'c1'))

    def test_pending_action_is_per_chat(self):
        from john.inbound import remember_instruction, resolve_pending_action
        store = FakeStore()
        remember_instruction(event('catat', 'c1'), store)
        self.assertIsNone(resolve_pending_action(event('beli ayam', 'c2'), store))
        self.assertEqual(resolve_pending_action(event('beli ayam', 'c1'), store),
                         'catat: beli ayam')

    def test_group_pending_action_isolates_sender_and_ignores_media_or_quoted_messages(self):
        from john.inbound import remember_instruction, resolve_pending_action
        store = FakeStore()
        g_a = SimpleNamespace(text='catat', source=SimpleNamespace(chat_id='123@g.us', chat_type='group', user_id='u1'))
        g_b = SimpleNamespace(text='halo semua', source=SimpleNamespace(chat_id='123@g.us', chat_type='group', user_id='u2'))
        g_a2 = SimpleNamespace(text='beli susu', source=SimpleNamespace(chat_id='123@g.us', chat_type='group', user_id='u1'))
        remember_instruction(g_a, store)
        self.assertIsNone(resolve_pending_action(g_b, store))
        self.assertEqual(resolve_pending_action(g_a2, store), 'catat: beli susu')

        # Photo or quoted reply with 'catat' already has content and must not arm pending_action
        photo_ev = SimpleNamespace(text='catat', media_urls=['/tmp/struk.jpg'], source=SimpleNamespace(chat_id='dm1'))
        quote_ev = SimpleNamespace(text='catat', reply_to_text='agenda rapat', source=SimpleNamespace(chat_id='dm2'))
        remember_instruction(photo_ev, store)
        remember_instruction(quote_ev, store)
        self.assertIsNone(resolve_pending_action(event('makasih', 'dm1'), store))
        self.assertIsNone(resolve_pending_action(event('makasih', 'dm2'), store))


if __name__ == '__main__':
    unittest.main()
