"""A broken admission policy must not stop the running gateway on deploy."""

import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))


@unittest.skipIf(os.name == 'nt', 'The official deployer uses Linux fcntl.')
class WhatsAppPreflightTests(unittest.TestCase):
    def test_open_groups_require_explicit_opt_in_and_restricted_dms(self):
        from deploy_host import check_whatsapp_policy
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            config = home / 'config.yaml'
            env = home / '.env'
            original = ('platforms:\n  whatsapp:\n    enabled: true\n    extra:\n'
                        '      group_policy: open\n      dm_policy: allowlist\n'
                        '      allow_from: ["12345", "+628123456789"]\n')
            config.write_text(original)
            with self.assertRaisesRegex(RuntimeError, 'opt-in'):
                check_whatsapp_policy(home)
            self.assertFalse(env.exists())
            self.assertEqual(config.read_text(), original)
            env.write_text('WHATSAPP_ALLOW_ALL_USERS="true"\n')
            check_whatsapp_policy(home)
            for bad in (original.replace('allowlist', 'open'), original.replace('12345', '*'),
                        original.replace('["12345", "+628123456789"]', '[]')):
                config.write_text(bad)
                with self.assertRaisesRegex(RuntimeError, 'DM'):
                    check_whatsapp_policy(home)
            config.write_text(original.replace('group_policy: open', 'group_policy: allowlist'))
            env.unlink()
            check_whatsapp_policy(home)
