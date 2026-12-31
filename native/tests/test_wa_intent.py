import json
from types import SimpleNamespace
from unittest.mock import patch

from test_outbound_wa_inbound import WASetup, wa


class IntentTests(WASetup):
    def test_strict_response(self):
        valid = dict(intent='explicit_send', recipient_matches=True, message_matches=True)
        with patch('agent.auxiliary_client.call_llm') as model:
            message = SimpleNamespace(content=json.dumps(valid))
            choice = SimpleNamespace(finish_reason='stop', message=message)
            model.return_value = SimpleNamespace(choices=[choice])
            text = 'WA-in 081234567890 dong, bilang halo'
            self.assertTrue(wa.wa_intent.matches(text, self.args))
            kwargs = model.call_args.kwargs
            self.assertIsNone(kwargs['tools'])
            self.assertEqual(kwargs['extra_body']['max_tokens'], 160)
            self.assertEqual(kwargs['timeout'], 10)
            self.assertEqual([m['role'] for m in kwargs['messages']], ['system', 'user'])
            self.assertEqual(json.loads(kwargs['messages'][1]['content']),
                             dict(owner_text=text, delivered_draft=None, contact_card=None,
                                  recipient_type='phone', recipient='081234567890', message='halo'))
            for changes in [dict(intent=i) for i in ('ambiguous', 'not_requested', 'draft_approval', 'other')] + [
                    dict(recipient_matches=1), dict(message_matches=False), dict(extra=True)]:
                message.content = json.dumps({**valid, **changes})
                self.assertFalse(wa.wa_intent.matches(text, self.args))
            for content in ['garbage', '{"intent":1,"intent":2}']:
                message.content = content
                with self.assertRaises(ValueError):
                    wa.wa_intent.matches(text, self.args)

    def test_ungrounded_arguments_never_reach_model(self):
        with patch('agent.auxiliary_client.call_llm') as model:
            for text in ('kirim WA 0812345678901: halo', 'kirim WA 081234567890: pesan lain'):
                self.assertFalse(wa.wa_intent.matches(text, self.args))
            model.assert_not_called()

    def test_dm_natural_requires_grounded_arguments_and_clear_intent(self):
        self.disabled.return_value = {'pesan'}
        with patch('agent.auxiliary_client.call_llm') as model:
            message = SimpleNamespace(content='')
            model.return_value = SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=message)])
            self.dm('Tolong WA-in 081234567890 dong, bilang halo')
            message.content = json.dumps(dict(intent='explicit_send', recipient_matches=True, message_matches=True))
            self.assertTrue(self.tool()['result']['sent'])
            model.assert_called_once()
            self.dm('jangan kirim ke 081234567890 pesan pagi', 'b')
            message.content = json.dumps(dict(intent='not_requested', recipient_matches=True, message_matches=True))
            self.assertFalse(self.tool(message='pagi')['result']['sent'])
            self.opener.assert_called_once()

    def test_dm_invalid_or_stale_request_never_delivers(self):
        self.disabled.return_value = {'pesan'}
        self.dm('Tolong WA-in 081234567890 dong, bilang halo')
        with patch('agent.auxiliary_client.call_llm') as model:
            self.assertFalse(self.tool(approved=True)['ok'])
            self.assertFalse(self.tool(recipient_type='other')['ok'])
            model.assert_not_called()

            def invalidate(**kwargs):
                self.assertFalse(wa._lock.locked())
                self.dm('pesan lain', admit=False)
                content = json.dumps(dict(intent='explicit_send', recipient_matches=True, message_matches=True))
                return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop',
                                                                message=SimpleNamespace(content=content))])

            model.side_effect = invalidate
            self.assertFalse(self.tool()['ok'])
            model.assert_called_once()
            self.opener.assert_not_called()
