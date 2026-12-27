"""Regression tests for the autonomous Jarvis refactor, screenshot fixes, and Tailscale brain broker."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

NATIVE = Path(__file__).resolve().parents[1]
REPO = NATIVE.parent
sys.path.insert(0, str(NATIVE / 'plugins'))
sys.path.insert(0, str(NATIVE / 'scripts'))
sys.path.insert(0, str(NATIVE / 'local_machine'))

import apply_vps_jarvis  # noqa: E402
import boot_watchdog  # noqa: E402
from bridge_daemon import LocalBridgeError, LocalMachineDaemon, start_server  # noqa: E402
import evolve_push  # noqa: E402
from john import workflow_supervisor as supervisor  # noqa: E402
from john.identity import Caller  # noqa: E402
from john.local_machine import execute_local_machine, validate_bridge_url  # noqa: E402
from john.workflow import Workflow  # noqa: E402
from john.workflow_verify import git_environment  # noqa: E402
import laptop_broker  # noqa: E402
import secret_guard  # noqa: E402


def _init_repo(repo: Path) -> None:
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(repo)], check=True)
    subprocess.run(['git', '-C', str(repo), 'config', 'user.name', 'Test'], check=True)
    subprocess.run(['git', '-C', str(repo), 'config', 'user.email', 'test@example.invalid'], check=True)


def _workflow_open(path: Path) -> Workflow:
    def connect(p):
        db = sqlite3.connect(p)
        db.row_factory = sqlite3.Row
        db.execute('CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, title TEXT, body TEXT)')
        return db

    def create_task(db, *, title, body, **kwargs):
        ident = 't_' + str(1 + db.execute('SELECT count(*) FROM tasks').fetchone()[0])
        db.execute('INSERT INTO tasks VALUES (?, ?, ?)', (ident, title, body))
        return ident

    def get_task(db, ident):
        return SimpleNamespace(**db.execute('SELECT * FROM tasks WHERE id=?', (ident,)).fetchone())

    board = SimpleNamespace(create_task=create_task, get_task=get_task)
    with patch.dict(sys.modules, {
        'hermes_cli': SimpleNamespace(kanban_db=board),
        'hermes_cli.kanban_db_connect': SimpleNamespace(connect=connect),
    }):
        return Workflow(path, clock=lambda: 1000)


class SecretGuardTests(unittest.TestCase):
    def test_risky_filenames_and_redaction(self):
        self.assertTrue(secret_guard.is_risky_filename('.env'))
        self.assertTrue(secret_guard.is_risky_filename('.env.local'))
        self.assertFalse(secret_guard.is_risky_filename('.env.example'))
        self.assertTrue(secret_guard.is_risky_filename('id_ed25519'))
        self.assertTrue(secret_guard.is_risky_filename('server.pem'))
        self.assertTrue(secret_guard.is_risky_filename('credentials.json'))
        self.assertFalse(secret_guard.is_risky_filename('notes.md'))

        raw = 'token=ghp_' + 'A' * 24 + ' and sk-' + 'b' * 24 + ' and ak-' + 'c' * 20
        redacted = secret_guard.redact_text(raw)
        self.assertNotIn('ghp_', redacted)
        self.assertNotIn('sk-', redacted)
        self.assertNotIn('ak-', redacted)
        self.assertIn('[REDACTED:github_token]', redacted)
        self.assertIn('[REDACTED:openai_anthropic_key]', redacted)
        self.assertIn('[REDACTED:modal_token]', redacted)

    def test_scan_git_staged_blocks_env_and_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_repo(repo)
            (repo / 'README.md').write_text('hello\n', encoding='utf-8')
            subprocess.run(['git', '-C', str(repo), 'add', 'README.md'], check=True)
            subprocess.run(['git', '-C', str(repo), 'commit', '-qm', 'init'], check=True)

            (repo / '.env').write_text('FOO=bar\n', encoding='utf-8')
            (repo / 'leak.py').write_text('KEY = "sk-' + 'X' * 24 + '"\n', encoding='utf-8')
            subprocess.run(['git', '-C', str(repo), 'add', '-A'], check=True)
            findings = secret_guard.blocking_findings(secret_guard.scan_git_staged(repo))
            kinds = {f['kind'] for f in findings}
            self.assertIn('env_file', kinds)
            self.assertIn('openai_anthropic_key', kinds)


PROMPTS = [*(NATIVE / 'host').glob('*.md'), *(REPO / 'skills').glob('john-*/SKILL.md')]


class OwnerPromptIntegrityTests(unittest.TestCase):
    def test_prompts_have_no_control_characters(self):
        # A PowerShell string once turned `terminal` and `file` into tab and form feed.
        for path in PROMPTS:
            with self.subTest(path=str(path)):
                self.assertNotRegex(path.read_text(encoding='utf-8'), r'[\x00-\x09\x0b-\x1f]')

    def test_owner_prompt_names_real_tools_and_home(self):
        soul = (NATIVE / 'host/OWNER_SOUL.md').read_text(encoding='utf-8')
        for name in ('`terminal`', '`file`', '`browser`', '`vision`', '`video`', '`tts`',
                     '`delegate_task`', '`native/host/PERSONALITY.md`', '`john_workflow`'):
            self.assertIn(name, soul)
        self.assertNotIn('~/.hermes/skills', soul)

    def test_coding_router_delegates_substantial_work(self):
        router = (REPO / 'skills/john-coding-router/SKILL.md').read_text(encoding='utf-8')
        for text in ('Always delegate', 'Delegate automatically', 'Do it directly', 'origin/main'):
            self.assertIn(text, router)

    def test_no_guidance_mentions_the_evolution_branch(self):
        for path in PROMPTS:
            with self.subTest(path=str(path)):
                text = path.read_text(encoding='utf-8')
                self.assertNotIn('evolve_push', text)
                self.assertNotRegex(text, r'(?i)`evolution`|evolution branch|branch evolution')


class EvolutionAndOwnerSoulTests(unittest.TestCase):
    def test_owner_soul_preserves_exact_personality_body(self):
        personality = (NATIVE / 'host/PERSONALITY.md').read_text(encoding='utf-8').splitlines()
        body = '\n'.join(personality[1:] if personality[0].startswith('# ') else personality).strip()
        owner_soul = (NATIVE / 'host/OWNER_SOUL.md').read_text(encoding='utf-8')
        self.assertIn(body, owner_soul)
        self.assertIn('john_workflow', owner_soul)
        self.assertIn('john-secretary', owner_soul)

    def test_evolve_push_blocks_personality_and_secrets_and_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_repo(repo)
            (repo / 'native/host').mkdir(parents=True)
            (repo / 'native/host/PERSONALITY.md').write_text('# P\nbody\n', encoding='utf-8')
            subprocess.run(['git', '-C', str(repo), 'add', '-A'], check=True)
            subprocess.run(['git', '-C', str(repo), 'commit', '-qm', 'init'], check=True)

            with self.assertRaises(ValueError):
                evolve_push.evolve_push(repo, branch='main', dry_run=True)

            (repo / 'native/host/PERSONALITY.md').write_text('# P\nmutated\n', encoding='utf-8')
            with self.assertRaises(PermissionError):
                evolve_push.evolve_push(repo, dry_run=True)
            subprocess.run(['git', '-C', str(repo), 'checkout', '--', 'native/host/PERSONALITY.md'], check=True)

            (repo / 'bad.txt').write_text('ghp_' + 'Z' * 24 + '\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                evolve_push.evolve_push(repo, dry_run=True)

    def test_evolve_push_pushes_to_evolution_bare_remote(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote = root / 'remote.git'
            subprocess.run(['git', 'init', '--bare', '-q', str(remote)], check=True)
            repo = root / 'work'
            _init_repo(repo)
            subprocess.run(['git', '-C', str(repo), 'remote', 'add', 'origin', str(remote)], check=True)
            (repo / 'note.md').write_text('v1\n', encoding='utf-8')
            subprocess.run(['git', '-C', str(repo), 'add', '-A'], check=True)
            subprocess.run(['git', '-C', str(repo), 'commit', '-qm', 'base'], check=True)
            subprocess.run(['git', '-C', str(repo), 'push', '-q', 'origin', 'main'], check=True)

            (repo / 'note.md').write_text('v2\n', encoding='utf-8')
            res = evolve_push.evolve_push(repo, message='feat: evolve', branch='evolution')
            self.assertTrue(res['ok'])
            self.assertEqual(res['branch'], 'evolution')
            remote_ref = subprocess.check_output(
                ['git', '--git-dir', str(remote), 'rev-parse', 'refs/heads/evolution'], text=True,
            ).strip()
            self.assertEqual(remote_ref, res['sha'])

    def test_apply_vps_jarvis_ssh_config_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            ssh_dir = Path(tmp) / '.ssh'
            ssh_dir.mkdir()
            (ssh_dir / 'john-native-github').write_text('fixture', encoding='utf-8')
            (ssh_dir / 'config').write_text('Host github.com\n  IdentityFile ~/.ssh/github_deploy\n', encoding='utf-8')
            first = apply_vps_jarvis.ensure_github_ssh_config(ssh_dir)
            second = apply_vps_jarvis.ensure_github_ssh_config(ssh_dir)
            self.assertTrue(first['changed'])
            self.assertFalse(second['changed'])
            content = (ssh_dir / 'config').read_text(encoding='utf-8')
            self.assertIn('john-native-github', content)
            self.assertTrue(list(ssh_dir.glob('config.bak.*')))

    def test_git_environment_includes_known_hosts_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp) / 'john-native-github'
            kh = Path(tmp) / 'github_known_hosts'
            key.write_text('k', encoding='utf-8')
            kh.write_text('github.com ssh-ed25519 AAAA\n', encoding='utf-8')
            with patch.dict(os.environ, {
                'JOHN_GITHUB_SSH_KEY': str(key),
                'JOHN_GITHUB_KNOWN_HOSTS': str(kh),
            }):
                env = git_environment()
            self.assertIn('UserKnownHostsFile=', env['GIT_SSH_COMMAND'])
            self.assertIn('john-native-github', env['GIT_SSH_COMMAND'])


class WorkflowPublishFixTests(unittest.TestCase):
    def test_pre_push_error_keeps_uncertain_effects_false(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = _workflow_open(Path(tmp) / 'wf.db')
            try:
                owner = Caller('12345', ('12345',), True)
                w.enqueue(owner, 'k1', 'Fix', 'Body')
                row = w.claim()
                proof = dict(
                    local_sha='a' * 40, baseline_sha='b' * 40, remote_main_sha='b' * 40,
                    files=['native/plugins/john/sample.py'], tests=[{'exit': 0}, {'exit': 0}],
                    dirty=False, has_change=True, candidate_verified=True, worker_stopped=True,
                    uncertain_effects=False, blocker='main_not_pushed',
                )
                with w.transaction():
                    w.transition(row, 'blocked', 'worker_exit_verifying')
                w.reconcile(row['task_id'], proof)
                self.assertTrue(w.offer(row, proof))
                w.approve(owner, row['task_id'], 'a' * 12, 'msg1')
                with patch.object(supervisor, 'publish', side_effect=supervisor.PrePushError('main_drifted', 'Remote drifted')):
                    supervisor.release_tick(w, Path(tmp), Path(tmp))
                cur = w.owned(owner, row['task_id'])
                ev = json.loads(cur['evidence'])
                self.assertEqual(cur['state'], 'blocked')
                self.assertEqual(cur['stage'], 'publish_failed')
                self.assertFalse(ev['uncertain_effects'])
                self.assertEqual(ev['publish_error'], 'main_drifted')
            finally:
                w.close()

    def test_evolution_branch_publish_completes_without_waiting_for_main_deploy(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = _workflow_open(Path(tmp) / 'wf.db')
            try:
                owner = Caller('12345', ('12345',), True)
                w.enqueue(owner, 'k2', 'Evolve', 'Body')
                row = w.claim()
                proof = dict(
                    local_sha='c' * 40, baseline_sha='b' * 40, remote_main_sha='b' * 40,
                    files=['skills/demo/SKILL.md'], tests=[{'exit': 0}, {'exit': 0}],
                    dirty=False, has_change=True, candidate_verified=True, worker_stopped=True,
                    uncertain_effects=False,
                )
                with w.transaction():
                    w.transition(row, 'blocked', 'worker_exit_verifying')
                w.reconcile(row['task_id'], proof)
                self.assertTrue(w.offer(row, proof))
                w.approve(owner, row['task_id'], 'c' * 12, 'msg2')
                claimed = w.take_approval()
                w.publish_result(claimed, {
                    'local_sha': 'c' * 40,
                    'remote_main_sha': 'c' * 40,
                    'publish_branch': 'evolution',
                    'uncertain_effects': False,
                }, pushed=True)
                cur = w.owned(owner, row['task_id'])
                ev = json.loads(cur['evidence'])
                self.assertEqual(cur['state'], 'completed')
                self.assertEqual(cur['stage'], 'pushed_evolution')
                self.assertEqual(ev['published_branch'], 'evolution')
                self.assertFalse(ev['uncertain_effects'])
            finally:
                w.close()


class TailscaleBrainBrokerTests(unittest.TestCase):
    def test_validate_bridge_url_allows_tailscale_and_blocks_lan_public(self):
        self.assertEqual(validate_bridge_url('http://127.0.0.1:4720'), 'http://127.0.0.1:4720')
        self.assertEqual(validate_bridge_url('http://100.64.12.34:4720'), 'http://100.64.12.34:4720')
        self.assertEqual(validate_bridge_url('http://100.127.255.254:4720'), 'http://100.127.255.254:4720')
        for bad in ('http://192.168.1.50:4720', 'http://10.0.0.5:4720', 'http://8.8.8.8:4720', 'http://0.0.0.0:4720'):
            with self.assertRaises(ValueError):
                validate_bridge_url(bad)

    def test_daemon_blocks_risky_files_redacts_secrets_kill_switch_audit_and_brain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ws = root / 'ws'
            state = root / 'state'
            ws.mkdir()
            state.mkdir()
            (ws / '.env').write_text('SECRET=topsecretvalue123456\n', encoding='utf-8')
            secret_val = 'ghp_' + 'Q' * 24
            (ws / 'notes.txt').write_text(f'hello {secret_val}\n', encoding='utf-8')

            stub_brain = root / 'stub_brain.py'
            stub_brain.write_text(
                'import json, sys\n'
                'action = sys.argv[1]\n'
                'payload = json.loads(sys.stdin.read())\n'
                'print(json.dumps({"action": action, "query": payload["query"], "references": []}))\n',
                encoding='utf-8',
            )

            daemon = LocalMachineDaemon(
                token='fixture-bridge-token-12345678',
                allowed_roots=[ws],
                state_dir=state,
                brain_python=sys.executable,
                brain_script=str(stub_brain),
            )
            with self.assertRaises(ValueError):
                start_server(daemon, port=0, host='0.0.0.0')

            daemon.set_policy({'read_only_auto': True, 'ttl_minutes': 10})
            with self.assertRaises(LocalBridgeError) as ctx:
                daemon.submit_request({'op': 'read_file', 'path': str(ws / '.env')})
            self.assertEqual(ctx.exception.status, 403)

            read_res = daemon.submit_request({'op': 'read_file', 'path': str(ws / 'notes.txt')})
            self.assertTrue(read_res['result']['redacted'])
            self.assertNotIn(secret_val, read_res['result']['content'])
            self.assertIn('[REDACTED:github_token]', read_res['result']['content'])

            brain_res = daemon.submit_request({'op': 'brain_recall', 'query': 'SQLite'})
            self.assertEqual(brain_res['status'], 'executed')
            self.assertTrue(brain_res['result']['untrusted_data'])
            self.assertEqual(brain_res['result']['data']['action'], 'recall')

            # Write approval creates undo snapshot
            q = daemon.submit_request({'op': 'write_file', 'path': str(ws / 'notes.txt'), 'content': 'updated'})
            daemon.approve(q['approval_id'])
            self.assertEqual((ws / 'notes.txt').read_text(encoding='utf-8'), 'updated')
            self.assertTrue(list((state / 'versions').glob('notes.txt.*.bak')))
            self.assertTrue((state / 'audit.jsonl').is_file())

            # Kill switch immediately blocks requests
            (state / 'remote.disabled').write_text('off', encoding='utf-8')
            self.assertTrue(daemon.health()['kill_switch_active'])
            with self.assertRaises(LocalBridgeError) as ks:
                daemon.submit_request({'op': 'read_file', 'path': str(ws / 'notes.txt')})
            self.assertEqual(ks.exception.status, 503)

    def test_laptop_broker_gates_mutations(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            (ws / 'a.txt').write_text('ok', encoding='utf-8')
            daemon = LocalMachineDaemon(token='placeholder-force-command-broker', allowed_roots=[ws])
            ro = laptop_broker.handle_payload(daemon, {'op': 'read_file', 'path': str(ws / 'a.txt')}, allow_mutations=False)
            self.assertTrue(ro['ok'])
            self.assertEqual(ro['result']['content'], 'ok')

            denied = laptop_broker.handle_payload(
                daemon, {'op': 'write_file', 'path': str(ws / 'b.txt'), 'content': 'x', 'confirm': True},
                allow_mutations=False,
            )
            self.assertFalse(denied['ok'])
            needs_confirm = laptop_broker.handle_payload(
                daemon, {'op': 'write_file', 'path': str(ws / 'b.txt'), 'content': 'x'},
                allow_mutations=True,
            )
            self.assertFalse(needs_confirm['ok'])
            allowed = laptop_broker.handle_payload(
                daemon, {'op': 'write_file', 'path': str(ws / 'b.txt'), 'content': 'x', 'confirm': True},
                allow_mutations=True,
            )
            self.assertTrue(allowed['ok'])
            self.assertEqual((ws / 'b.txt').read_text(encoding='utf-8'), 'x')


if __name__ == '__main__':
    unittest.main()
