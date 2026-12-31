"""Regression tests for the autonomous Jarvis refactor and screenshot fixes."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

NATIVE = Path(__file__).resolve().parents[1]
REPO = NATIVE.parent
sys.path.insert(0, str(NATIVE / 'plugins'))
sys.path.insert(0, str(NATIVE / 'scripts'))

import apply_vps_jarvis  # noqa: E402
import boot_watchdog  # noqa: E402
from john import workflow_supervisor as supervisor  # noqa: E402
from john.identity import Caller  # noqa: E402
from john.workflow import Workflow  # noqa: E402
from john.workflow_verify import git_environment  # noqa: E402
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

    def test_secret_names_are_found_after_any_separator(self):
        value = 'a1B2' * 5
        for text in (f'token={value}', f'x --api-key={value}', f'my.client_secret: "{value}"',
                     f'"password": "{value}"', f'a="{value}"-token="{value}"',
                     f'1https://user:{value}@host/x'):
            with self.subTest(text=text):
                redacted = secret_guard.redact_text(text)
                self.assertIn('[REDACTED:', redacted)
                self.assertNotIn('token="' + value, redacted)
                self.assertNotIn(f'user:{value}', redacted)

    def test_long_lines_are_redacted_quickly(self):
        # A long table border from the laptop once took minutes of CPU. CPU time ignores a busy host.
        for unit in ('-', 'x', 'a1B2', '_.'):
            with self.subTest(unit=unit):
                line = unit * (40_000 // len(unit))
                started = time.process_time()
                self.assertEqual(secret_guard.redact_text(line), line)
                self.assertLess(time.process_time() - started, 2)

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

    def test_owner_prompt_allows_own_passwords_with_limits(self):
        soul = (NATIVE / 'host/OWNER_SOUL.md').read_text(encoding='utf-8')
        rule = soul.split('- **Password dan PIN milik Lord Rafid:**', 1)[1].split('\n- **', 1)[0]
        for text in ('kerjakan langsung', 'tanpa menulis ulang nilainya', 'Jangan simpan nilainya di Git',
                     'PIN bank', 'OTP', 'akun orang lain', 'bukan langsung',
                     '`browser_vault`', '`claude auth login`', 'proses yang sama'):
            self.assertIn(text, rule)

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


if __name__ == '__main__':
    unittest.main()
