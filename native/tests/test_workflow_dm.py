"""Transport evidence before admission, authenticated mutations after admission."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import bridge_resilience
from john import workflow_dm as dm


class WorkflowDMTests(unittest.TestCase):
    command = 'setujui t_cafe1234 012345abcdef'

    def setUp(self):
        self.enterContext(patch.dict(dm._pending, clear=True))
        self.source = dict(platform='whatsapp', chat_type='dm', chat_id='123@lid', user_id='123@lid')
        self.raw = dict(messageId='wa-123', nativeType='extendedTextMessage', body=self.command,
                        chatId='123@lid', senderId='123@lid',
                        isForwarded=False, hasMedia=False, hasQuotedMessage=False)
        self.config = {'JOHN_OWNER_IDS': '123@lid'}
        self.workflow = self.enterContext(patch.object(dm, 'Workflow'))
        self.execute = self.enterContext(patch.object(dm.workflow_tool, 'execute'))
        self.execute.return_value = json.dumps({'ok': True, 'result': {'task_id': 't_cafe1234'}})
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def capture(self, text=None, **changes):
        source = SimpleNamespace(**self.source)
        source.platform = SimpleNamespace(value=source.platform)
        event = dict(source=source, message_id=self.raw['messageId'], text=text or self.command,
                     raw_message={**self.raw, 'body': text or self.command})
        dm.capture_workflow_dm(event=SimpleNamespace(**{**event, **changes}))

    def admit(self, text=None, **changes):
        payload = dict(source=self.source, text=text or self.command, message_id=self.raw['messageId'],
                       read_config=self.config.get, home=self.home)
        return dm.workflow_dm(**{**payload, **changes})

    def test_original_message_required_and_consumed_once(self):
        self.admit()
        self.capture()
        self.workflow.assert_not_called()
        self.assertEqual(self.admit()['action'], 'handled')
        self.admit()
        self.workflow.assert_called_once_with(self.home / 'runtime/john-workflow.db')
        worker = self.workflow.return_value
        worker.approve.assert_called_once()
        owner, *args = worker.approve.call_args.args
        self.assertTrue(owner.owner)
        self.assertEqual(args, ['t_cafe1234', '012345abcdef', 'wa-123'])
        worker.close.assert_called_once()
        self.execute.assert_not_called()

    def test_deny_unverified_or_rewritten_messages(self):
        for extra in [{'media_urls': ['clip']}, {'reply_to_text': 'tadi'}, {'reply_to_message_id': 'quoted'},
                      {'internal': True}, {'message_id': ''}, {'raw_message': None}]:
            self.capture(**extra)
            self.admit()
        for key, value in [('isForwarded', True), ('isForwarded', None), ('hasQuotedMessage', True),
                           ('quotedMessageId', 'q'), ('hasMedia', True), ('nativeType', 'imageMessage'),
                           ('body', 'todo'), ('messageId', 'different'), ('fromOwner', True),
                           ('chatId', '321@lid'), ('senderId', '321@lid')]:
            self.capture(raw_message={**self.raw, key: value})
            self.admit()
        self.capture('setujui t_cafe1234 222222222222')
        self.admit()
        for text in (self.command + ' iya', self.command + '\n', self.command[:-1],
                     'tolong ' + self.command, 'setujui t_cafe1234 012345xyzxyz'):
            self.capture(text)
            self.admit(text)
        self.workflow.assert_not_called()
        self.execute.assert_not_called()

    def test_group_other_sender_other_platform_and_changed_identity_do_not_authorize(self):
        for change in [dict(chat_type='group', chat_id='123@g.us'), dict(platform='telegram'),
                       dict(chat_id='999@lid', user_id='999@lid'), dict(user_id='999@lid')]:
            with patch.dict(self.source, change):
                self.capture()
                self.admit()
        self.capture()
        self.admit(message_id='different')
        self.admit(message_id='')
        self.admit(source={**self.source, 'chat_id': '123', 'user_id': '123'})
        self.workflow.assert_not_called()
        self.execute.assert_not_called()

    def test_approval_error_is_consumed_without_claiming_deploy_or_exposing_exception(self):
        self.workflow.return_value.approve.side_effect = ValueError('secret-value')
        self.capture()
        result = self.admit()
        self.assertEqual(result['action'], 'handled')
        self.assertNotIn('secret-value', result['reply'])
        self.workflow.return_value.close.assert_called_once()

    def test_tool_commands_keep_transport_identity_without_exposing_approval_to_model(self):
        self.assertIsNone(self.admit('tolong cek John'))
        self.assertIsNone(self.admit('batal rapat'))
        for command, action in [('perbaiki john daftar', 'start'), ('update john menu', 'start'),
                                ('batal t_cafe1234', 'cancel'), ('revisi t_cafe1234 jaga jam', 'steer')]:
            self.execute.reset_mock()
            self.capture(command, reply_to_text='quoted')
            self.admit(command)
            self.execute.assert_not_called()
            self.capture(command)
            self.assertEqual(self.admit(command)['action'], 'handled')
            self.execute.assert_called_once()
            args, options = self.execute.call_args
            self.assertEqual(args[0]['action'], action)
            self.assertEqual(options['read_session']('HERMES_SESSION_MESSAGE_ID'), 'wa-123')
            self.assertEqual(options['read_session']('HERMES_SESSION_USER_ID'), '123@lid')
            self.assertEqual(options['home'], self.home)
            if action != 'start':
                self.assertEqual(args[0]['id'], 't_cafe1234')
            if action == 'steer':
                self.assertEqual(args[0]['instructions'], 'jaga jam')
        self.workflow.assert_not_called()

    def test_bridge_preserves_forward_flags_and_backs_up_helper_once(self):
        directory = self.home / 'scripts/whatsapp-bridge'
        directory.mkdir(parents=True)
        (directory / 'bridge.js').write_text('// unchanged')
        helper = directory / 'bridge_helpers.js'
        original = b'function extract(contextInfo, hasQuotedMessage) {\n  return {\n    hasQuotedMessage,\n    botIds,\n  };\n}\n'
        helper.write_bytes(original)
        backups = []
        self.assertTrue(bridge_resilience.apply(self.home, backups))
        self.assertFalse(bridge_resilience.apply(self.home, backups))
        self.assertEqual(backups, [(helper, original)])
        code = 'const botIds = [];\n' + helper.read_text() + '''
const assert = require("node:assert/strict");
assert.equal(extract(undefined, false).isForwarded, false);
assert.equal(extract({isForwarded: true}, false).isForwarded, true);
assert.equal(extract({forwardingScore: 1}, false).isForwarded, true);
'''
        subprocess.run(['node', '--input-type=commonjs', '-e', code], check=True)
