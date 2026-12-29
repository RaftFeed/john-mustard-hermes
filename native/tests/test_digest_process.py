"""Run the generated digest through native cron's fresh-process launcher."""
import json
import os
from pathlib import Path
import subprocess
import sys

import upstream
from test_briefing import BriefingTestBase
from john.briefing import _install_digest_script, _KEY_BRIEFING_CHAT
from cron.scheduler_script import _posix_cron_script_argv


class DigestProcessTests(BriefingTestBase):
    def launch(self, success):
        primary = self.root / 'hermes'
        owner = primary / 'profiles/owner'
        owner.mkdir(parents=True, exist_ok=True)
        chat = '15551230001@s.whatsapp.net'
        self.store.set_setting(_KEY_BRIEFING_CHAT, chat)
        (primary / 'config.yaml').write_text(json.dumps({
            'platforms': {'whatsapp': {'enabled': True, 'extra': {'bridge_port': 3010}}},
            'profile_routes': [{'platform': 'whatsapp', 'profile': 'owner', 'chat_id': chat}]}))
        (owner / 'config.yaml').write_text(json.dumps({
            'platforms': {'whatsapp': {'enabled': False}}}))
        (owner / '.env').write_text(f'JOHN_OWNER_IDS=15551230001\nJOHN_DB_PATH={self.path}\n')
        generated = _install_digest_script(owner, str(self.path), (chat,))
        observations = self.root / 'observations.jsonl'
        wrapper = self.root / 'run-fixture.py'
        plugins = Path(__file__).parents[1] / 'plugins'
        wrapper.write_text(f"""
import sys,json,runpy
from pathlib import Path
sys.path.insert(0, {str(plugins)!r})
from agent.secret_scope import build_profile_secret_scope,set_secret_scope
set_secret_scope(build_profile_secret_scope(Path({str(owner)!r})),profile_home={str(owner)!r})
from tools import send_message_tool as sender
from hermes_constants import get_hermes_home
async def fixture_send(platform,pconfig,chat_id,message,**kwargs):
    with open({str(observations)!r},'a') as log:
        log.write(json.dumps({{'primary_home':str(get_hermes_home())=={str(primary)!r},'enabled':pconfig.enabled}})+'\\n')
    return {{'success':True,'message_id':'fixture'}} if {success!r} else {{'success':False,'error':'fixture private error must not leak'}}
sender._send_to_platform=fixture_send
sender._mirror_sent_message=lambda *args,**kwargs:False
# No plugin discovery or shared sender installation here: the entrypoint must do it.
runpy.run_path({str(owner/'scripts'/generated)!r},run_name='__main__')
""")
        argv, extra = _posix_cron_script_argv(wrapper)
        # Discovery can put the fixture under ~/.hermes/cache/scratch. Keep
        # Hermes from resolving the fixture's primary profile to the runner's.
        env = {**os.environ, **extra, 'HOME': str(self.root), 'HERMES_HOME': str(owner)}
        result = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=30)
        calls = [json.loads(line) for line in observations.read_text().splitlines()] if observations.exists() else []
        return result, calls

    def test_first_fresh_process_delivers_both_parts_then_does_not_duplicate(self):
        first, calls = self.launch(True)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(c['primary_home'] and c['enabled'] for c in calls))
        second, calls = self.launch(True)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(len(calls), 2, 'Already sent: no additional transport calls')

    def test_failed_process_exits_nonzero_and_unknown_retry_stays_blocked(self):
        first, calls = self.launch(False)
        self.assertNotEqual(first.returncode, 0)
        self.assertIn('SEND_NOT_CONFIRMED', first.stderr)
        self.assertNotIn('fixture private error', first.stderr)
        self.assertEqual(len(calls), 1)
        second, calls = self.launch(True)
        self.assertNotEqual(second.returncode, 0)
        self.assertIn('SEND_OUTCOME_UNKNOWN', second.stderr)
        self.assertEqual(len(calls), 1, 'Unknown outcome must never be replayed')
