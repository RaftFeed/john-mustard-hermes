"""Owner permission rules. Runs without Hermes."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugins'))
from john import permission_gate as gate  # noqa: E402

OWNER = '628111111111'
CONFIG = OWNER + ',99887766554433@lid'
ALIASES = {OWNER, OWNER + '@s.whatsapp.net', OWNER + '@c.us', '99887766554433@lid', '99887766554433'}
DM = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_TYPE': 'dm',
      'HERMES_SESSION_CHAT_ID': OWNER + '@s.whatsapp.net', 'HERMES_SESSION_USER_ID': OWNER + '@s.whatsapp.net'}
OWNER_HOME = Path('/srv/home/profiles/owner')


def reader(values):
    return lambda key, default='': values.get(key, default)


def kinds(tool, args, session_id=''):
    return {item.kind for item in gate.classify(tool, args, ALIASES, session_id)}


def shell(command, **extra):
    return kinds('terminal', {'command': command, **extra})


def call(tool, args, *, session=DM, home=OWNER_HOME, ready=True):
    return gate.guard(tool, args, home=home, read_session=reader(session), owner_config=CONFIG, gate_ready=ready)


class CommandTests(unittest.TestCase):
    def check(self, expected, commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(shell(command), expected)

    def test_access_changes_need_permission(self):
        self.check({'akses'}, [
            'sudo ufw allow 22', 'sudo /usr/sbin/ufw delete 3', 'sudo iptables -A INPUT -j DROP',
            'sudo tailscale up --ssh', 'ssh-keygen -t ed25519 -f ~/.ssh/new',
            'echo "ssh-ed25519 AAA" >> ~/.ssh/authorized_keys',
            'echo "ubuntu ALL=(ALL) NOPASSWD:ALL" | sudo tee /etc/sudoers.d/x',
            "sed -i 's/a/b/' /etc/ssh/sshd_config", 'gh auth login', 'gh secret set KEY',
            "bash -c 'ufw disable'", 'sudo systemctl stop ssh', 'sudo passwd ubuntu',
            "sed -i 's/x/y/' ~/.local/share/john-native/home/profiles/owner/.env"])

    # The worker's real home can be under the exempt /tmp tree.
    @patch.dict(os.environ, {'HOME': '/home/test-owner'})
    def test_permanent_deletion_needs_permission(self):
        self.check({'hapus'}, [
            'sqlite3 bot.db "DROP TABLE todos"', 'psql -c "DELETE FROM users;"', 'docker volume rm data',
            'docker compose down -v', 'gh repo delete RaftFeed/x --yes', 'rm data/bot.db',
            'rm -rf ~/john-mustard-hermes/vault', 'cd ~/john-mustard-hermes && rm -rf data/bot.db',
            'rm -rf ~', 'find ~/john-mustard-hermes/vault -name "*.pdf" -delete',
            'rm -rf ~/.local/share/john-native/backups/snapshots'])

    def test_root_commands(self):
        for command, kind in (
                ('sudo rm -rf /srv/data', 'hapus'), ('sudo bash -c "rm -rf /srv/data"', 'hapus'),
                ('sudo -u root rm -r /etc/nginx', 'hapus'), ('sudo find /srv -delete', 'hapus'),
                ('sudo truncate -s 0 /srv/a.db', 'hapus'), ('sudo dd if=/dev/zero of=/dev/sda', 'hapus'),
                ('sudo apt purge nginx', 'hapus'), ('sudo crontab -r', 'hapus'),
                ('sudo python3 -c "import shutil; shutil.rmtree(\'/srv/x\')"', 'hapus'),
                ('sudo -i', 'akses'), ('sudo su -', 'akses'), ('echo x | sudo bash', 'akses'),
                ('sudo chattr -i /etc/x', 'akses'), ('sudo john-admin install', 'akses'),
                ('docker run -v /:/host alpine ls', 'akses'),
                ('sudo cp /tmp/x /etc/john-native/policy.json', 'akses'),
                ('sudo mv /tmp/x /usr/local/lib/john-native/boot_watchdog.py', 'akses')):
            self.assertIn(kind, shell(command), command)
        for command in ('sudo apt install -y ffmpeg', 'sudo apt-get update', 'sudo systemctl restart nginx',
                        'sudo -n true', 'sudo ls /root', 'sudo nginx -t', 'sudo docker ps',
                        'sudo cp site.conf /etc/nginx/sites-available/', 'sudo rm -rf /tmp/x',
                        'sudo bash install.sh', 'docker run -v /srv/app:/app alpine ls'):
            self.assertEqual(shell(command), set(), command)

    def test_repository_directory_is_recognized_on_disk(self):
        # Keep /tmp and john-native/home ancestors out of the paths being classified.
        with tempfile.TemporaryDirectory(dir='.') as directory:
            root = os.path.relpath(directory)
            (Path(root) / 'proj/.git').mkdir(parents=True)
            (Path(root) / 'proj/build').mkdir()
            self.assertEqual(shell('rm -rf proj', workdir=root), {'hapus'})
            self.assertEqual(shell('rm -rf proj/build', workdir=root), set())

    def test_messages_and_money_need_permission(self):
        self.check({'pesan'}, [
            "curl -s localhost:3010/send -d '{\"chatId\":\"628222222222@s.whatsapp.net\",\"message\":\"hai\"}'",
            "curl -s http://127.0.0.1:3010/send -d @pesan.json", 'mail -s halo a@b.c < x',
            'curl https://api.telegram.org/bot1:x/sendMessage -d a=b', 'xurl post "halo"'])
        self.check({'uang'}, ['terraform apply -auto-approve', 'aws ec2 run-instances --image-id x',
                              'curl https://api.stripe.com/v1/charges -d amount=5'])

    def test_message_to_the_owner_is_free(self):
        self.check(set(), [
            f"curl -s localhost:3010/send -d '{{\"chatId\":\"{OWNER}@s.whatsapp.net\",\"message\":\"beres\"}}'",
            "curl -s localhost:3010/send -d '{\"chatId\":\"99887766554433@lid\"}'",
            'curl -s localhost:3010/health'])

    def test_owner_and_stranger_together_still_ask(self):
        self.assertEqual(shell(f'curl localhost:3010/send -d "{OWNER}@c.us 628222222222@c.us"'), {'pesan'})

    def test_routine_work_is_free(self):
        self.check(set(), [
            'git push origin main', 'npm test', 'grep -rn "ufw allow" docs', 'git commit -m "drop table docs"',
            'sudo ufw status', 'sudo iptables -L -n', 'tailscale status', 'cat /etc/ssh/sshd_config',
            'ssh -i ~/.ssh/id rafid@laptop hostname', 'rm -rf /tmp/x', 'rm -rf node_modules dist',
            'sudo apt install -y jq', 'docker ps', 'docker compose up -d', 'sqlite3 bot.db "SELECT 1"',
            'sudo systemctl restart nginx', 'ssh-keygen -l -f ~/.ssh/id.pub', 'rm /tmp/copy.db',
            'cat ~/.local/share/john-native/home/config.yaml', 'cp .env.example .env', 'pip install x',
            'find ~/.local/share/john-native -name __pycache__ -exec rm -rf {} +',
            'rm -f ~/.local/share/john-native/home/profiles/owner/cache/scratch/a.mp4'])


class OtherToolTests(unittest.TestCase):
    def test_code_is_read_like_a_command(self):
        for expected, code in (
                ('akses', "subprocess.run(['sudo', 'ufw', 'allow', '22'])"),
                ('akses', "Path('/home/ubuntu/.ssh/authorized_keys').write_text(key)"),
                ('hapus', "import shutil\nshutil.rmtree('/home/ubuntu/john-mustard-hermes/vault')"),
                ('pesan', "requests.post('http://127.0.0.1:3010' + '/send', json={'chatId': target})"),
                ('pesan', "with smtplib.SMTP('smtp.gmail.com') as s: s.send_message(m)")):
            with self.subTest(code=code):
                self.assertEqual(kinds('execute_code', {'code': code}), {expected})
                self.assertIn(expected, shell("python3 - <<'PY'\n" + code + '\nPY'))
        self.assertEqual(kinds('execute_code', {'code': "print(open('/etc/ssh/sshd_config').read())"}), set())

    def test_files_and_cron(self):
        self.assertEqual(kinds('write_file', {'path': '/home/ubuntu/.ssh/config'}), {'akses'})
        self.assertEqual(kinds('patch', {'patch': '*** Begin Patch\n*** Update File: native/host/PERSONALITY.md\n'}),
                         {'beku'})
        self.assertEqual(kinds('write_file', {'path': '/home/ubuntu/projects/app/main.py'}), set())
        self.assertEqual(kinds('cronjob_manage', {'action': 'create', 'deliver': 'whatsapp:628222222222@c.us'}), {'pesan'})
        for deliver in (None, 'origin', 'local', f'whatsapp:{OWNER}@s.whatsapp.net'):
            self.assertEqual(kinds('cronjob_manage', {'action': 'create', 'deliver': deliver}), set())
        self.assertEqual(kinds('cronjob_manage', {'action': 'list'}), set())

    def test_browser_buttons_are_named_by_the_last_page(self):
        gate.remember_page('browser_snapshot', {}, '- button "Bayar" [ref=e5]\\n- link "Detail" [ref=e6]\\n'
                                                   '- button "Kirim" [ref=e55]', 's1')
        self.assertEqual(kinds('browser_click', {'ref': '@e5'}, 's1'), {'uang'})
        self.assertEqual(kinds('browser_click', {'ref': '@e6'}, 's1'), set())
        self.assertEqual(kinds('browser_click', {'ref': '@e55'}, 's1'), {'pesan'})
        self.assertEqual(kinds('browser_click', {'ref': '@e5'}, 'other'), set())

    def test_browser_scripts(self):
        self.assertEqual(kinds('browser_exec', {'code': 'click(find("Place order"))'}), {'uang'})
        self.assertEqual(kinds('browser_exec', {'code': "btn.innerText === 'Send'; btn.click()"}), {'pesan'})
        self.assertEqual(kinds('browser_exec', {'code': "print(js('document.title')); click(3, 4)"}), set())
        self.assertEqual(kinds('browser_exec', {'code': 'print("Place order")'}), set())

    def test_wrapped_calls_are_opened(self):
        calls = {'calls': [{'name': 'web_search', 'arguments': {}},
                           {'name': 'terminal', 'arguments': json.dumps({'command': 'sudo ufw disable'})}]}
        self.assertEqual(kinds('tool_call', calls), {'akses'})
        self.assertEqual(kinds('tool_call', {'name': 'terminal', 'arguments': {'command': 'dropdb x'}}), {'hapus'})

    def test_mcp_names(self):
        self.assertEqual(kinds('mcp_gmail_send_email', {}), {'pesan'})
        self.assertEqual(kinds('mcp_shop_list_items', {}), set())


class ToggleTests(unittest.TestCase):
    def test_all_optional_off_still_asks_for_deletion_only(self):
        self.load.return_value = {'john_permission_gate': dict(uang=False, pesan=False, akses=False)}
        calls = [{'name': name} for name in ('mcp_shop_pay', 'mcp_mail_send', 'mcp_team_invite')]
        self.assertIsNone(call('tool_call', {'calls': calls}, ready=False))
        calls.append({'name': 'mcp_mail_delete'})
        self.assertEqual(call('tool_call', {'calls': calls})['rule_key'], 'john_gate:hapus')

    def test_wa_owns_challenge_even_in_mixed_wrapper(self):
        self.load.return_value = {}
        calls = [{'name': 'john_send_wa', 'args': {'action': 'send'}}, {'name': 'mcp_mail_delete'}]
        self.assertTrue(gate.wa_requires_confirmation({'action': 'send'}))
        self.assertEqual(call('tool_call', {'calls': calls})['rule_key'], 'john_gate:hapus')

    def setUp(self):
        config = Mock()
        self.load = config.load_config_readonly
        self.enterContext(patch.dict(sys.modules, {'hermes_cli.config': config}))

    def test_independent_defaults_and_reload(self):
        tools = {'uang': 'mcp_shop_pay', 'pesan': 'mcp_mail_send', 'akses': 'mcp_team_invite'}
        for disabled in tools:
            config = {'john_permission_gate': {disabled: False}}
            self.load.return_value = config
            for kind, tool in tools.items():
                if kind == disabled:
                    self.assertIsNone(call(tool, {}, ready=False))
                else:
                    self.assertEqual(call(tool, {})['rule_key'], 'john_gate:' + kind)
            self.assertEqual(config, {'john_permission_gate': {disabled: False}})
        self.load.return_value = {}
        self.assertEqual(call('mcp_team_invite', {})['action'], 'approve')

    def test_invalid_section_or_load_failure_keeps_every_gate(self):
        for section in (None, [], {'uang': False, 'pesan': 'false'}, {'uang': False, 'akses': 0},
                        {'uang': False, 'akses': None}, {'uang': False, 'private-marker': True},
                        {'uang': False, 'hapus': False}, {'uang': False, 'hapus': True}):
            self.load.return_value = {'john_permission_gate': section}
            with self.assertLogs(gate.logger, 'WARNING') as logs:
                self.assertEqual(call('mcp_shop_pay', {})['rule_key'], 'john_gate:uang')
            self.assertNotIn('private-marker', str(logs.output))

        self.load.side_effect = RuntimeError('private-marker')
        with self.assertLogs(gate.logger, 'WARNING') as logs:
            self.assertEqual(call('mcp_shop_pay', {})['rule_key'], 'john_gate:uang')
        self.assertNotIn('private-marker', str(logs.output))

    def test_mixed_deletion_survives_filter_and_prompt_stays_ordered(self):
        self.load.return_value = {'john_permission_gate': {'uang': False, 'pesan': False, 'akses': True}}
        args = {'calls': [{'name': 'mcp_shop_pay'}, {'name': 'mcp_mail_send_delete'},
                          {'name': 'mcp_team_invite'}, {'name': 'mcp_shop_pay_drop'}]}
        result = call('tool_call', args)
        self.assertEqual(result['rule_key'], 'john_gate:hapus+akses')
        self.assertEqual(result['message'].splitlines()[0], 'hapus data permanen dan ubah akses atau kredensial')
        self.assertNotIn('mcp_shop_pay {}', result['message'])
        self.assertEqual(call('tool_call', args, ready=False)['message'], gate.ERROR_MESSAGE)

    def test_explicit_laptop_target_keeps_full_policy(self):
        self.load.return_value = {'john_permission_gate': {'akses': False}}
        desktop = {'HERMES_SESSION_SOURCE': 'desktop', 'HERMES_SESSION_PROFILE': 'owner',
                   'HERMES_BROWSER_CONTROL_PRINCIPAL': 'principal:dashboard:abc'}
        with patch.dict(os.environ, {'JOHN_DESKTOP_PRINCIPAL': 'principal:dashboard:abc'}):
            for session in (DM, desktop):
                self.assertIsNone(call('terminal', {'command': 'laptop status --host rajidut'}, session=session))
                for command, kind in (('Remove-Item C:/a', 'hapus'), ('net user x /add', 'akses')):
                    args = {'command': f"laptop run --host rajidut '{command}'"}
                    wrapped = {'name': 'terminal', 'arguments': json.dumps(args)}
                    self.assertEqual(call('tool_call', wrapped, session=session)['rule_key'], 'john_gate:' + kind)
            for session in ({}, {**DM, 'HERMES_SESSION_CHAT_TYPE': 'group'}, {**DM, 'HERMES_CRON_SESSION': '1'},
                            {**desktop, 'HERMES_BROWSER_CONTROL_PRINCIPAL': ''}):
                self.assertEqual(call('tool_call', wrapped, session=session)['action'], 'block')
        for tool in ('ssh', 'scp'):
            args = {'command': f'{tool} -i ~/.ssh/tafu-chan_ed25519 rajidut'}
            self.assertEqual(call('terminal', args)['message'], gate.LAPTOP_DIRECT_MESSAGE)

    def test_full_policy_outside_interactive_owner_and_on_laptop(self):
        self.load.return_value = {'john_permission_gate': {'akses': False, 'pesan': False}}
        for session in ({}, {**DM, 'HERMES_CRON_SESSION': '1'}):
            self.assertEqual(call('mcp_team_invite', {}, session=session)['action'], 'approve')
        self.assertEqual(call('mcp_team_invite', {}, home=Path('/srv/home'))['message'], gate.OUTSIDE_MESSAGE)
        self.assertEqual(call('write_file', {'path': gate.FROZEN_FILE})['message'], gate.FROZEN_MESSAGE)
        self.assertEqual(call('cronjob_manage', {'action': 'create', 'deliver': 'other'})['action'], 'approve')
        laptop = {'command': "laptop run 'net user x /add'"}
        wrapped = {'name': 'terminal', 'arguments': json.dumps(laptop)}
        for tool, args in (('terminal', laptop), ('tool_call', wrapped),
                           ('tool_call', {'name': 'tool_call', 'args': wrapped})):
            self.assertEqual(call(tool, args)['rule_key'], 'john_gate:akses')
        self.load.assert_not_called()


class GuardTests(unittest.TestCase):
    def test_owner_dm_asks_and_routine_work_passes(self):
        self.assertIsNone(call('terminal', {'command': 'ls'}))
        asked = call('terminal', {'command': 'sudo ufw allow 22; docker volume rm x'})
        self.assertEqual((asked['action'], asked['rule_key']), ('approve', 'john_gate:akses+hapus'))
        self.assertIn('sudo ufw allow 22', asked['message'])

    def test_host_tools_stay_out_of_groups_strangers_and_default_profile(self):
        group = {**DM, 'HERMES_SESSION_CHAT_TYPE': 'group', 'HERMES_SESSION_CHAT_ID': '1203630@g.us'}
        stranger = {**DM, 'HERMES_SESSION_CHAT_ID': '628222222222@s.whatsapp.net',
                    'HERMES_SESSION_USER_ID': '628222222222@s.whatsapp.net'}
        forged = {**DM, 'HERMES_SESSION_USER_ID': '628222222222@s.whatsapp.net'}
        for tool in ('terminal', 'write_file', 'execute_code', 'cronjob_manage', 'delegate_task', 'browser_exec'):
            for session in (group, stranger, forged):
                self.assertEqual(call(tool, {}, session=session)['message'], gate.OUTSIDE_MESSAGE)
            self.assertEqual(call(tool, {}, home=Path('/srv/home'))['message'], gate.OUTSIDE_MESSAGE)
        wrapped = {'calls': [{'name': 'terminal', 'arguments': {'command': 'ls'}}]}
        self.assertEqual(call('tool_call', wrapped, session=group)['action'], 'block')
        for tool in ('john_tasks', 'web_search', 'vision_analyze', 'clarify'):
            self.assertIsNone(call(tool, {}, session=group, home=Path('/srv/home')))

    def test_desktop_needs_the_owner_login_for_every_host_tool(self):
        desktop = {'HERMES_SESSION_SOURCE': 'desktop', 'HERMES_SESSION_PROFILE': 'owner',
                   'HERMES_BROWSER_CONTROL_PRINCIPAL': 'principal:dashboard:abc'}
        laptop = {'command': "laptop run 'Get-Process'"}
        second_window = {**desktop, 'HERMES_BROWSER_CONTROL_PRINCIPAL': ''}
        with patch.dict(os.environ, {'JOHN_DESKTOP_PRINCIPAL': 'principal:dashboard:abc'}):
            for args in ({'command': 'ls'}, laptop):
                self.assertIsNone(call('terminal', args, session=desktop))
            self.assertEqual(call('terminal', {'command': 'docker volume rm x'}, session=desktop)['action'], 'approve')
            self.assertEqual(call('terminal', laptop, session={**desktop, 'HERMES_CRON_SESSION': '1'})['message'],
                             gate.LAPTOP_OUTSIDE_MESSAGE)
            self.assertEqual(call('terminal', {}, session=desktop, home=Path('/srv/home'))['action'], 'block')
            for tool in sorted(gate.HOST_TOOLS) + ['browser_exec', 'mcp_x_read']:
                for session in (second_window, {**desktop, 'HERMES_SESSION_PROFILE': 'default'}):
                    self.assertIn('dua jendela', call(tool, {}, session=session)['message'])
        with patch.dict(os.environ, {'JOHN_DESKTOP_PRINCIPAL': ''}):
            self.assertEqual(call('terminal', {'command': 'ls'}, session=desktop)['action'], 'block')
        with patch.object(sys, 'argv', ['host_runtime.py', 'serve']):
            self.assertEqual(call('terminal', {'command': 'ls'}, session={})['action'], 'block')
            self.assertEqual(call('terminal', {'command': 'ls'}, session={'HERMES_SESSION_SOURCE': 'tui'})['action'], 'block')
        for worker in ({}, {'HERMES_SESSION_SOURCE': 'kanban'}, {'HERMES_CRON_SESSION': '1'}):
            self.assertIsNone(call('terminal', {'command': 'ls'}, session=worker))

    def test_laptop_is_for_the_owner_dm_through_one_door(self):
        command = {'command': "laptop run 'Get-Process'"}
        self.assertIsNone(call('terminal', command))
        for session in ({**DM, 'HERMES_CRON_SESSION': '1'}, {}):
            self.assertEqual(call('terminal', command, session=session)['message'], gate.LAPTOP_OUTSIDE_MESSAGE)
        for tool, args in (('terminal', {'command': 'ssh -i ~/.ssh/tafu-chan_ed25519 a@b whoami'}),
                           ('execute_code', {'code': "subprocess.run(['ssh', '-i', '/k/tafu-chan_ed25519', 'a@b'])"}),
                           ('tool_call', {'calls': [{'name': 'terminal', 'arguments': {
                               'command': 'scp -i ~/.ssh/tafu-chan_ed25519 x a@b:y'}}]})):
            self.assertEqual(call(tool, args)['message'], gate.LAPTOP_DIRECT_MESSAGE)

    def test_laptop_deletions_and_access_changes_ask(self):
        for command, kind in (("Remove-Item C:/a -Recurse", 'hapus'), ('cmd /c del a.txt', 'hapus'),
                              ('git -C x clean -fdx', 'hapus'), ('[IO.File]::Delete("a")', 'hapus'),
                              ('Get-ChildItem | rm', 'hapus'), ('net user x /add', 'akses'),
                              ('Set-MpPreference -DisableRealtimeMonitoring 1', 'akses'),
                              ('Get-Content ~/.ssh/id', 'akses'), ('Start-Service sshd', 'akses'),
                              ('New-NetFirewallRule -Name x', 'akses')):
            for tool, args in (('terminal', {'command': f"laptop run '{command}'"}),
                               ('execute_code', {'code': f"subprocess.run(['laptop', 'run', '''{command}'''])"})):
                asked = call(tool, args)
                self.assertEqual((asked or {}).get('action'), 'approve', command)
                self.assertIn(kind, asked['rule_key'], command)
        for command in ("laptop run 'Get-ChildItem C:/x; git status; npm run format'", 'laptop recall "model"',
                        "laptop get 'C:/x/a.pdf' /tmp/a.pdf", "laptop run 'Start-Process notepad'"):
            self.assertIsNone(call('terminal', {'command': command}), command)

    def test_owner_cron_may_work_but_cannot_answer_a_prompt(self):
        cron = {**DM, 'HERMES_CRON_SESSION': '1'}
        self.assertIsNone(call('terminal', {'command': 'ls'}, session=cron))
        self.assertFalse(gate.owner_present(reader(cron), CONFIG))
        self.assertTrue(gate.owner_present(reader(DM), CONFIG))

    def test_frozen_file_is_refused_without_asking(self):
        for tool, args in (('write_file', {'path': '/x/native/host/PERSONALITY.md'}),
                           ('terminal', {'command': "sed -i 's/a/b/' native/host/PERSONALITY.md"})):
            self.assertEqual(call(tool, args), {'action': 'block', 'message': gate.FROZEN_MESSAGE})
        self.assertIsNone(call('terminal', {'command': 'cat native/host/PERSONALITY.md'}))

    def test_missing_prompt_or_internal_error_blocks(self):
        self.assertEqual(call('terminal', {'command': 'dropdb x'}, ready=False)['action'], 'block')
        broken = gate.guard('terminal', {'command': 'ls'}, home=OWNER_HOME, owner_config=CONFIG,
                            read_session=lambda *_: 1 / 0)
        self.assertEqual(broken, {'action': 'block', 'message': gate.ERROR_MESSAGE})


if __name__ == '__main__':
    unittest.main()
