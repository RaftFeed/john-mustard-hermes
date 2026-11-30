from contextlib import closing
import email.message
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import urllib.error

sys.path.insert(0, str(Path(__file__).parent))
import upstream  # noqa: F401
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.tools import execute
import test_store_compatibility as legacy


class TagMembersTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        legacy.LegacyStoreTests.setUpClass()
        cls.addClassCleanup(legacy.LegacyStoreTests.doClassCleanups)

    def setUp(self):
        self.home = tempfile.TemporaryDirectory(prefix='john-tag-test-')
        self.addCleanup(self.home.cleanup)
        self.path = Path(self.home.name) / 'bot.db'
        with closing(sqlite3.connect(legacy.LegacyStoreTests.fixture)) as source, closing(sqlite3.connect(self.path)) as target:
            source.backup(target)
        self.config = {
            'JOHN_DB_PATH': str(self.path),
            'JOHN_OWNER_IDS': '15551230001,90001@lid',
            'JOHN_WHATSAPP_BRIDGE_URL': 'http://127.0.0.1:3010',
        }
        # Default session is in a group chat
        self.session = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': '120363029582992016@g.us',
            'HERMES_SESSION_USER_ID': '90001@lid',
            'HERMES_SESSION_CHAT_TYPE': 'group',
        }

    def run_tool(self, args):
        return json.loads(execute('john_tag_members', args,
                                  read_session=self.session.get,
                                  read_config=self.config.get))

    def test_rejected_in_dm(self):
        self.session.update(HERMES_SESSION_CHAT_TYPE='dm', HERMES_SESSION_CHAT_ID='90001@lid')
        res = self.run_tool({'action': 'all'})
        self.assertFalse(res['ok'])
        self.assertEqual(res['error_type'], 'ValueError')
        self.assertIn('grup', res['error'].lower())

    @patch('urllib.request.urlopen')
    def test_list_members_success(self, mock_urlopen):
        group_data = {
            'name': 'Test Group',
            'isGroup': True,
            'isBotAdmin': True,
            'announce': False,
            'members': [
                {'id': '111@s.whatsapp.net', 'phoneNumber': '111', 'admin': 'admin'},
                {'id': '222@s.whatsapp.net', 'phoneNumber': '222', 'admin': None},
            ],
            'participants': ['111@s.whatsapp.net', '222@s.whatsapp.net'],
        }
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(group_data).encode('utf-8')
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        res = self.run_tool({'action': 'list'})
        self.assertTrue(res['ok'])
        self.assertEqual(res['result']['group_name'], 'Test Group')
        self.assertEqual(res['result']['total_members'], 2)
        self.assertTrue(res['result']['is_bot_admin'])

    @patch('urllib.request.urlopen')
    def test_tag_all_success(self, mock_urlopen):
        group_data = {
            'name': 'Test Group',
            'isGroup': True,
            'isBotAdmin': False,
            'botId': 'bot@s.whatsapp.net',
            'announce': False,
            'participants': ['111@s.whatsapp.net', '222@s.whatsapp.net', 'bot@s.whatsapp.net'],
        }
        chat_resp = MagicMock()
        chat_resp.read.return_value = json.dumps(group_data).encode('utf-8')

        send_resp = MagicMock()
        send_resp.read.return_value = json.dumps({'success': True, 'messageId': 'msg-123'}).encode('utf-8')

        mock_urlopen.return_value.__enter__.side_effect = [chat_resp, send_resp]

        res = self.run_tool({'action': 'all', 'message': 'Rapat besok jam 8 ya!'})
        self.assertTrue(res['ok'])
        self.assertEqual(res['result']['tagged_count'], 2)
        self.assertEqual(res['result']['tagged_members'], ['111@s.whatsapp.net', '222@s.whatsapp.net'])
        self.assertTrue(res['result']['already_delivered'])
        self.assertIn('[NO_REPLY]', res['result']['instruction'])

        calls = mock_urlopen.call_args_list
        self.assertEqual(len(calls), 2)
        send_req = calls[1][0][0]
        self.assertTrue(send_req.full_url.endswith('/send'))
        send_payload = json.loads(send_req.data.decode('utf-8'))
        self.assertEqual(send_payload['chatId'], '120363029582992016@g.us')
        self.assertEqual(send_payload['mentions'], ['111@s.whatsapp.net', '222@s.whatsapp.net'])
        self.assertTrue(send_payload.get('mentionAll'))
        self.assertIn('Rapat besok jam 8 ya!', send_payload['message'])
        self.assertIn('@all', send_payload['message'])

    @patch('urllib.request.urlopen')
    def test_tag_all_forbidden_admin_required_error(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            url='http://127.0.0.1:3010/chat/120363029582992016@g.us',
            code=403,
            msg='Forbidden',
            hdrs=email.message.Message(),
            fp=io.BytesIO(b'{"error": "Forbidden: admin access required"}')
        )
        res = self.run_tool({'action': 'all'})
        self.assertFalse(res['ok'])
        self.assertEqual(res['error_type'], 'PermissionError')
        self.assertIn('admin', res['error'].lower())

    @patch('urllib.request.urlopen')
    def test_tag_all_announce_only_group_fails_if_not_admin(self, mock_urlopen):
        group_data = {
            'name': 'Announce Group',
            'isGroup': True,
            'isBotAdmin': False,
            'announce': True,
            'participants': ['111@s.whatsapp.net', '222@s.whatsapp.net'],
        }
        chat_resp = MagicMock()
        chat_resp.read.return_value = json.dumps(group_data).encode('utf-8')
        mock_urlopen.return_value.__enter__.return_value = chat_resp

        res = self.run_tool({'action': 'all'})
        self.assertFalse(res['ok'])
        self.assertEqual(res['error_type'], 'PermissionError')
        self.assertIn('admin', res['error'].lower())

    @patch('urllib.request.urlopen')
    def test_tag_specific_members_success(self, mock_urlopen):
        group_data = {
            'name': 'Test Group',
            'isGroup': True,
            'members': [
                {'id': '111@s.whatsapp.net', 'phoneNumber': '111', 'username': 'Alice'},
                {'id': '222@s.whatsapp.net', 'phoneNumber': '222', 'username': 'Bob'},
            ],
            'participants': ['111@s.whatsapp.net', '222@s.whatsapp.net'],
        }
        chat_resp = MagicMock()
        chat_resp.read.return_value = json.dumps(group_data).encode('utf-8')
        send_resp = MagicMock()
        send_resp.read.return_value = json.dumps({'success': True, 'messageId': 'msg-1'}).encode('utf-8')
        mock_urlopen.return_value.__enter__.side_effect = [chat_resp, send_resp]

        res = self.run_tool({'action': 'members', 'targets': ['Alice'], 'message': 'Tolong dicek ya'})
        self.assertTrue(res['ok'])
        self.assertEqual(res['result']['tagged_count'], 1)
        self.assertEqual(res['result']['tagged_members'], ['111@s.whatsapp.net'])

    @patch('urllib.request.urlopen')
    def test_tag_specific_members_not_found(self, mock_urlopen):
        group_data = {
            'name': 'Test Group',
            'isGroup': True,
            'members': [{'id': '111@s.whatsapp.net', 'phoneNumber': '111', 'username': 'Alice'}],
            'participants': ['111@s.whatsapp.net'],
        }
        chat_resp = MagicMock()
        chat_resp.read.return_value = json.dumps(group_data).encode('utf-8')
        mock_urlopen.return_value.__enter__.return_value = chat_resp

        res = self.run_tool({'action': 'members', 'targets': ['Charlie']})
        self.assertFalse(res['ok'])
        self.assertEqual(res['error_type'], 'ValueError')
        self.assertIn('target', res['error'].lower())
