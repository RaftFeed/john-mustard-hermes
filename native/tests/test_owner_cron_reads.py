from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.identity import resolve_owner_cron_reader


class OwnerCronReadTests(unittest.TestCase):
    def setUp(self):
        self.session = {'HERMES_CRON_SESSION': '1', 'HERMES_CRON_AUTO_DELIVER_PLATFORM': 'whatsapp',
                        'HERMES_CRON_AUTO_DELIVER_CHAT_ID': '15551230001@s.whatsapp.net'}
        self.config = {'JOHN_OWNER_IDS': '15551230001', 'JOHN_ALLOW_OWNER_CRON_READS': 'true'}

    def resolve(self, name='john_tasks', action='list'):
        return resolve_owner_cron_reader(name, {'action': action}, self.session.get, self.config.get)

    def test_explicit_owner_digest_scope_can_read_without_owner_privilege(self):
        result = self.resolve()
        self.assertFalse(result.owner)
        self.assertIn(self.session['HERMES_CRON_AUTO_DELIVER_CHAT_ID'], result.aliases)

    def test_mutations_and_private_tools_are_never_permitted(self):
        for name, action in [('john_tasks', 'add'), ('john_notes', 'list'),
                             ('john_logbook', 'status'), ('john_contacts', 'list')]:
            with self.assertRaises(PermissionError):
                self.resolve(name, action)

    def test_group_or_unbound_delivery_cannot_read_owner(self):
        for target in ['12345@g.us', '15559999999@s.whatsapp.net', '']:
            self.session['HERMES_CRON_AUTO_DELIVER_CHAT_ID'] = target
            with self.assertRaises(PermissionError):
                self.resolve()

    def test_live_chat_or_missing_opt_in_cannot_use_cron_scope(self):
        for key, value in [('HERMES_SESSION_PLATFORM', 'whatsapp'), ('HERMES_SESSION_USER_ID', '15551230001')]:
            self.session[key] = value
            with self.assertRaises(PermissionError):
                self.resolve()
            self.session.pop(key)
        self.config.pop('JOHN_ALLOW_OWNER_CRON_READS')
        with self.assertRaises(PermissionError):
            self.resolve()
