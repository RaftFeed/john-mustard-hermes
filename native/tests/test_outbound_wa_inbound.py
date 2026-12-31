import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import upstream  # noqa: F401
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john import outbound_wa as wa
from john.tools import execute
import test_plugin_tools as fixtures


class WASetup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.legacy.LegacyStoreTests.setUpClass()
        cls.addClassCleanup(fixtures.legacy.LegacyStoreTests.doClassCleanups)

    def setUp(self):
        fixtures.PluginToolTests.setUp(self)
        root = self.path.parent
        self.enterContext(patch('hermes_constants.get_default_hermes_root', return_value=root))
        self.enterContext(patch('hermes_constants.get_hermes_home', return_value=root / 'profiles/owner'))
        self.enterContext(patch.dict(wa._events, clear=True))
        self.disabled = self.enterContext(patch('john.permission_gate._disabled_categories', return_value=set()))
        self.enterContext(patch('agent.auxiliary_client.call_llm', side_effect=TimeoutError))
        self.opener = self.enterContext(patch('urllib.request.build_opener')).return_value.open
        self.response = self.opener.return_value.__enter__.return_value
        self.response.read.return_value = b'{"success":true,"messageId":"sent-id"}'
        self.args = dict(action='send', recipient_type='phone', recipient='081234567890', message='halo')
        self.source = dict(platform='whatsapp', chat_id='90001@lid', user_id='90001@lid', chat_type='dm')

    def dm(self, text='kirim WA 081234567890: halo', mid='a', admit=True, **changes):
        self.session['HERMES_SESSION_MESSAGE_ID'] = mid
        raw = dict(messageId=mid, chatId=self.source['chat_id'], senderId=self.source['user_id'],
                   nativeType='conversation', body=text, isForwarded=False, fromOwner=False, hasMedia=False,
                   hasQuotedMessage=False, isGroup=False, botIds=['628888888888@s.whatsapp.net'],
                   readReceiptKey={'id': mid, 'fromMe': False})
        raw.update(changes)
        source = SimpleNamespace(**self.source)
        source.platform = SimpleNamespace(value='whatsapp')
        wa.capture_wa(SimpleNamespace(source=source, message_id=mid, text=text, raw_message=raw))
        if admit:
            return wa.admit_wa(source=self.source, message_id=mid, text=text, read_config=self.config.get)

    def tool(self, args=None, **changes):
        return json.loads(execute('john_send_wa', {**(args or self.args), **changes},
                                  read_session=self.session.get, read_config=self.config.get))


class EvidenceTests(WASetup):
    def test_transport_and_admission_required_before_store(self):
        with patch.object(wa, 'Store') as store:
            for change in (dict(fromMe=True), dict(fromOwner=True), dict(isForwarded=True), dict(isForwarded=None),
                           dict(admit=False), dict(botIds=[]), dict(senderId='other'), dict(synthetic=True),
                           dict(readReceiptKey={'id': 'a', 'fromMe': True}), dict(text=''), dict(text='ok', hasQuotedMessage=True)):
                self.dm(**change)
                self.assertFalse(self.tool()['ok'])
            self.dm()
            for field, value in [('PLATFORM', 'desktop'), ('CHAT_TYPE', 'group'), ('USER_ID', '9@lid'),
                                 ('MESSAGE_ID', ''), ('SOURCE', 'heartbeat')]:
                with patch.dict(self.session, {'HERMES_SESSION_' + field: value}):
                    self.assertFalse(self.tool()['ok'])
            with patch('agent.delegation_context.is_delegated_child_context', return_value=True):
                self.assertFalse(self.tool()['ok'])
            with patch.dict(self.session, HERMES_CRON_SESSION='1'):
                self.assertFalse(self.tool()['ok'])
            with patch.dict(self.session, HERMES_SESSION_CHAT_TYPE='group', HERMES_SESSION_CHAT_ID='123@g.us'):
                self.assertNotIn('0812', str(self.tool()))
            store.assert_not_called()
        self.opener.assert_not_called()

    def test_only_fresh_dm_can_approve(self):
        self.dm()
        draft = self.tool()['result']
        self.assertEqual(draft['status'], 'pending_confirmation')
        code = draft['request_id']
        for key in ('owner_id', 'sender_id', 'approved', 'confirmed', 'headers', 'mentionAll', 'bridge_url'):
            self.assertFalse(self.tool(**{key: True})['ok'])
        self.assertFalse(self.tool(dict(action='send', request_id=code))['ok'])
        for change in (dict(hasQuotedMessage=True), dict(isForwarded=True), dict(fromOwner=True)):
            self.dm('kirim WA ' + code, 'b', **change)
        self.opener.assert_not_called()
        for mid in ('b', 'c'):
            self.assertIn('sent', self.dm('kirim WA ' + code, mid)['reply'])
        self.opener.assert_called_once()

    def test_context_cannot_skip_confirmation(self):
        self.disabled.return_value = {'pesan'}
        self.dm(hasQuotedMessage=True)
        self.assertEqual(self.tool()['result']['status'], 'pending_confirmation')
        self.dm('tolong kirim ke dia', 'b')
        self.assertEqual(self.tool(message='beda')['result']['status'], 'pending_confirmation')
        self.opener.assert_not_called()

    def test_owner_identity_cannot_be_inferred_from_mapping_or_profile(self):
        self.dm()
        self.config['JOHN_WHATSAPP_SESSION'] = str(self.path.parent)
        (self.path.parent / 'lid-mapping-15551230001.json').write_text('"90001"')
        (self.path.parent / 'lid-mapping-90001_reverse.json').write_text('"15551230001"')
        with patch.object(wa, 'Store') as store:
            with patch.dict(self.config, JOHN_OWNER_IDS='15551230001'):
                self.assertFalse(self.tool()['ok'])
            with patch('hermes_constants.get_hermes_home', return_value=self.path.parent):
                self.assertFalse(self.tool()['ok'])
            store.assert_not_called()

    def test_dm_cannot_be_readmitted_as_group(self):
        self.dm(admit=False)
        wa.admit_wa(source={**self.source, 'chat_type': 'group'}, message_id='a',
                    text='kirim WA 081234567890: halo')
        self.assertFalse(self.tool()['ok'])
        self.opener.assert_not_called()

    def test_bridge_only_attests_single_native_tel(self):
        import subprocess
        sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
        from bridge_resilience import patch_bridge_helpers
        helper = patch_bridge_helpers((upstream.SOURCE / 'scripts/whatsapp-bridge/bridge_helpers.js').read_text())
        self.assertEqual(helper, patch_bridge_helpers(helper))
        script = r"""
const card = {displayName:'Nenek', vcard:'BEGIN:VCARD\r\nTEL;type=CELL:081234567890\r\nEND:VCARD'};
for (const quotedMessage of [{contactMessage:card}, {conversation:'[Contact: Nenek 081234567890]'},
    {contactMessage:{...card, vcard:card.vcard.replace('END:', 'item2.TEL:123\nEND:')}},
    {contactsArrayMessage:{contacts:[card, card]}}]) {
  const msg = {key:{id:'a'}, message:{extendedTextMessage:{text:'halo',
      contextInfo:{quotedMessage, stanzaId:'q', participant:'123@lid'}}}};
  const ev = await extractBridgeEvent({msg, chatId:'123@g.us', isGroup:true});
  console.log(JSON.stringify([ev.quotedText, ev.quotedContactPhone]));
}
"""
        output = subprocess.check_output(['node', '--input-type=module'], input=helper+script, text=True)
        native, fake, multi, cards = map(json.loads, output.splitlines())
        self.assertEqual(native, ['[Contact: Nenek 081234567890]', '081234567890'])
        self.assertEqual(fake, [native[0], None])
        self.assertEqual([multi[1], cards[1]], ['', ''])

    def test_dm_quote_needs_owner_same_chat_exact_text(self):
        self.disabled.return_value = {'pesan'}
        quote = dict(hasQuotedMessage=True, quotedParticipant='90001@lid', quotedMessageId='q', quotedText='halo')
        for i, changes in enumerate((dict(quotedParticipant='90002@lid'), dict(quotedRemoteJid='123@g.us'),
                                     dict(quotedText='lain'), dict(quotedMediaType='video'), dict(quotedMessageId=''))):
            self.dm('Kirim ke 081234567890', str(i), **{**quote, **changes})
            self.assertFalse(self.tool()['result']['sent'])
        self.opener.assert_not_called()

    def test_wa_commands_are_not_todo_continuations(self):
        from john.inbound import is_continuation_fragment
        for text in ('Kirim WA Razita: halo', 'Kirim ke Razita', 'batal WA ABCDEF0123'):
            self.assertFalse(is_continuation_fragment(text, previous_ended_with_question=True))
