"""Hybrid LLM persona relay, deterministic command invariant, fallback, and deploy mirroring."""

import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from john import workflow_notice as wn


class _FakeResponse:
    def __init__(self, body, status=200):
        self._body = body
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class WorkflowNoticeRelayTests(unittest.TestCase):
    def _setup_owner_home(self, root, *, base_url='http://127.0.0.1:20128/v1', api_key='sk-fixture'):
        owner_home = root / 'home/profiles/owner'
        owner_home.mkdir(parents=True, exist_ok=True)
        if api_key is not None:
            (owner_home / '.env').write_text(f'OPENAI_API_KEY="{api_key}"\n', encoding='utf-8')
        (owner_home / 'config.yaml').write_text(
            'auxiliary:\n'
            '  approval:\n'
            f'    base_url: {base_url}\n'
            '    model: cx/gpt-6-luna\n',
            encoding='utf-8',
        )
        return owner_home

    def test_owner_only_hears_about_decisions_stops_and_results(self):
        for state in ('queued', 'starting', 'running', 'judging', 'approved', 'publishing', 'deploying', 'cancelled'):
            self.assertEqual(wn.owner_notice({'kind': state}, None), '')
        self.assertEqual(wn.owner_notice({'kind': 'completed', 'deploy_verified': True}, None), '')
        with patch.object(wn, '_load_relay_config', return_value=None):
            self.assertIn('demo', wn.owner_notice(dict(kind='completed', repo_mode='vps_repo', repo_name='demo'), None))
            review = wn.owner_notice(dict(kind='awaiting_approval', commands=['setujui t_123 012345abcdef']), None)
            self.assertIn('setujui t_123 012345abcdef', review)
        for state in ('blocked', 'interrupted'):
            msg = wn.owner_notice(dict(kind=state, stage='publish_failed', judge_stderr='raw error'), None)
            self.assertEqual(msg, 'Lord Rafid, gw belum bisa pastiin perubahannya udah terkirim.')

    def test_owner_job_titles_and_empty_fallback(self):
        msg = wn.owner_notice(dict(kind='interrupted', title='Agenda'), None)
        self.assertIn('soal *Agenda*, kerjaannya berhenti.', msg)
        title = '*Perbaiki*\nagenda t_a1234567 deadbeef token=t_private'
        self.assertEqual(wn._job_title(title), 'Perbaiki agenda [redacted]')
        self.assertEqual(len(wn._job_title('x' * 120)), 90)
        with patch.object(wn, '_load_relay_config', return_value=None):
            for kind in ('blocked', 'interrupted', 'completed'):
                payload = dict(kind=kind, stage='publish_failed', title=title)
                self.assertIn('Perbaiki agenda [redacted]', wn.owner_notice(payload, None))
                payload['title'] = ' *t_abcd* 0123456789ab '
                self.assertEqual(wn.owner_notice(payload, None),
                                 wn.owner_notice(dict(kind=kind, stage='publish_failed'), None))

    def test_deploy_subject_survives_fallback_and_generic_relay(self):
        for success in (True, False):
            for config in (None, {}):
                with patch.object(wn, '_load_relay_config', return_value=config), \
                        patch.object(wn, '_call_relay_llm', return_value='Lord Rafid, ada kabar.'):
                    msg = wn.render_deploy_notice('abc123', success=success, title='*Agenda* t_1234')
                    self.assertIn('Agenda', msg)
                    self.assertNotIn('t_1234', msg)

    @unittest.skipIf(os.name == 'nt', 'deploy_host uses Linux fcntl.')
    def test_notify_passes_matching_head_subject_only_to_compatible_renderer(self):
        import deploy_host

        def legacy(sha, *, success, home):
            return 'rollback'

        sha = 'a' * 40
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'home').mkdir()
            (root / 'home/.env').write_text('JOHN_OWNER_IDS=123\n', encoding='utf-8')
            with patch.object(deploy_host, '_load_workflow_notice', return_value=wn), \
                    patch.object(deploy_host.subprocess, 'check_output', return_value=sha + '\nAgenda') as git, \
                    patch.object(deploy_host.urllib.request, 'urlopen') as send:
                send.return_value.__enter__.return_value.status = 200
                self.assertTrue(deploy_host.notify_owner(root, sha, success=True))
                self.assertIn('Agenda', json.loads(send.call_args.args[0].data)['message'])
                git.return_value = 'b' * 40 + '\nAgenda'
                self.assertTrue(deploy_host.notify_owner(root, sha, success=False))
                self.assertNotIn('Agenda', json.loads(send.call_args.args[0].data)['message'])
                git.reset_mock()
                with patch.object(wn, 'render_deploy_notice', legacy):
                    self.assertTrue(deploy_host.notify_owner(root, sha, success=False))
                    git.assert_not_called()

    def test_log_shaped_relay_falls_back_to_human_copy(self):
        with patch.object(wn, '_load_relay_config', return_value={}), \
                patch.object(wn, '_call_relay_llm', return_value='*Update job t_123*\nStatus: Selesai'):
            self.assertEqual(wn.render_deploy_notice('abc123', success=True),
                             'Lord Rafid, versi baru gw udah aktif dan bisa dipakai.')

    def test_non_milestone_states_make_zero_llm_calls_and_clean_cancelled_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            owner_home = self._setup_owner_home(Path(tmp))
            called = []

            def fail_if_called(*args, **kwargs):
                called.append(args)
                raise AssertionError('Non-milestone state must not invoke LLM')

            for kind in ('queued', 'starting', 'running', 'cancelled'):
                text = wn.render_milestone_notice(
                    {'kind': kind, 'task_id': 't_1', 'title': 'Fix parser',
                     'state_label': 'Dibatalkan', 'stage_label': 'Dibatalkan'},
                    home=owner_home, opener=fail_if_called,
                )
                self.assertNotIn('\u2014', text)
                self.assertNotIn('\u2013', text)
                self.assertNotIn('Dibatalkan (Dibatalkan)', text)
            self.assertEqual(called, [])

    def test_awaiting_approval_relay_sanitizes_dashes_and_appends_exact_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            owner_home = self._setup_owner_home(Path(tmp))
            llm_body = json.dumps({
                'choices': [{'message': {
                    'content': 'Lord Rafid — kandidat udah kelar dites – cek dulu ya! token=leak123'
                }}]
            }).encode('utf-8')
            seen_requests = []

            def fake_opener(req, timeout=None):
                seen_requests.append((req.full_url, timeout))
                return _FakeResponse(llm_body)

            payload = {
                'kind': 'awaiting_approval',
                'task_id': 't_cafe1234',
                'title': 'Perbaiki parser',
                'goal': 'Perbaiki MIME_MAP pptx',
                'sha12': '012345abcdef',
                'files': ['native/scripts/bridge_resilience.py'],
                'file_count': 1,
                'checks': 'Node lulus 42, Hermes dijalankan 788',
                'risk': 'Menyentuh kode inti (bridge_resilience.py), jadi wajib ditinjau.',
                'commands': [
                    'setujui t_cafe1234 012345abcdef',
                    'revisi t_cafe1234 <catatan>',
                    'batal t_cafe1234',
                ],
            }
            out = wn.render_milestone_notice(payload, home=owner_home, opener=fake_opener)
            self.assertEqual(len(seen_requests), 1)
            self.assertEqual(seen_requests[0][0], 'http://127.0.0.1:20128/v1/chat/completions')
            self.assertEqual(seen_requests[0][1], wn.DEFAULT_RELAY_TIMEOUT)
            # LLM prose sanitized: zero em/en dashes, zero leaked secrets
            self.assertNotIn('\u2014', out)
            self.assertNotIn('\u2013', out)
            self.assertNotIn('leak123', out)
            # Deterministic footer always preserved verbatim outside LLM prose
            self.assertIn('setujui t_cafe1234 012345abcdef', out)
            self.assertIn('revisi t_cafe1234 <catatan>', out)
            self.assertIn('batal t_cafe1234', out)
            self.assertIn('bridge_resilience.py', out)

    def test_timeout_error_or_non_loopback_falls_back_to_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            owner_home = self._setup_owner_home(root)
            payload = {'kind': 'deploy_done', 'sha12': 'abcdef123456', 'title': 'Deploy'}

            def timeout_opener(req, timeout=None):
                raise TimeoutError('9router timed out')

            fallback = wn.render_milestone_notice(payload, home=owner_home, opener=timeout_opener)
            self.assertIn('Lord Rafid', fallback)
            self.assertEqual(fallback, 'Lord Rafid, versi baru gw udah aktif dan bisa dipakai.')
            self.assertNotIn('\u2014', fallback)

            # Non-loopback URL must be rejected without making any HTTP request.
            remote_home = self._setup_owner_home(root / 'remote', base_url='https://evil.example/v1')
            called = []
            out = wn.render_milestone_notice(payload, home=remote_home, opener=lambda *a, **k: called.append(a))
            self.assertEqual(called, [])
            self.assertEqual(out, fallback)

    def _init_min_business_db(self, db_path):
        conn = sqlite3.connect(db_path)
        for table in ('todos', 'notes', 'reminders', 'logbook_books', 'logbook_entries'):
            conn.execute(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY)')
        conn.execute('CREATE TABLE bot_settings (key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER)')
        conn.commit()
        conn.close()

    def test_mirror_owner_delivery_writes_bounded_john_sent_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / 'bot.db'
            self._init_min_business_db(db_path)
            owner_home = root / 'home/profiles/owner'
            owner_home.mkdir(parents=True)
            (owner_home / '.env').write_text(f'JOHN_DB_PATH={json.dumps(str(db_path))}\n', encoding='utf-8')

            for idx in range(6):
                self.assertTrue(wn.mirror_owner_delivery(root, '628111@s.whatsapp.net', f'deploy msg {idx}'))

            conn = sqlite3.connect(db_path)
            rows = conn.execute("SELECT key, value FROM bot_settings WHERE key GLOB 'john.sent.628111@s.whatsapp.net:*' ORDER BY rowid").fetchall()
            conn.close()
            self.assertEqual(len(rows), 4)
            self.assertEqual([r[1] for r in rows], ['deploy msg 2', 'deploy msg 3', 'deploy msg 4', 'deploy msg 5'])

    @unittest.skipIf(os.name == 'nt', 'deploy_host uses Linux fcntl.')
    def test_deploy_notify_uses_dynamic_bridge_port_and_mirrors_context(self):
        import deploy_host
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'home/profiles/owner').mkdir(parents=True)
            (root / 'home/config.yaml').write_text(
                'platforms:\n  whatsapp:\n    extra:\n      bridge_port: 3099\n',
                encoding='utf-8',
            )
            db_path = root / 'bot.db'
            self._init_min_business_db(db_path)
            (root / 'home/profiles/owner/.env').write_text(
                f'JOHN_OWNER_IDS="62812345"\nJOHN_DB_PATH={json.dumps(str(db_path))}\n',
                encoding='utf-8',
            )
            sent_urls = []

            def fake_urlopen(req, timeout=None):
                sent_urls.append((req.full_url, json.loads(req.data.decode('utf-8'))))
                return _FakeResponse(b'{"success":true}', status=200)

            with patch.object(deploy_host.urllib.request, 'urlopen', side_effect=fake_urlopen):
                ok = deploy_host.notify_owner(root, '1234567890abcdef' + '0' * 24, success=True)

            self.assertTrue(ok)
            self.assertEqual(sent_urls[0][0], 'http://127.0.0.1:3099/send')
            self.assertEqual(sent_urls[0][1]['message'], 'Lord Rafid, versi baru gw udah aktif dan bisa dipakai.')
            conn = sqlite3.connect(db_path)
            rows = conn.execute("SELECT value FROM bot_settings WHERE key GLOB 'john.sent.*'").fetchall()
            conn.close()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][0], sent_urls[0][1]['message'])

    def test_concise_completed_deploying_and_awaiting_approval_notices(self):
        completed = wn.render_deterministic({
            'kind': 'completed',
            'task_id': 't_1234',
            'title': 'Perbaiki shortcut',
            'sha12': 'abcdef123456',
        })
        self.assertIn('Lord Rafid', completed)
        self.assertNotIn('Job `t_1234`', completed)
        self.assertNotIn('SHA `abcdef123456`', completed)

        deploying = wn.render_deterministic({
            'kind': 'deploying',
            'task_id': 't_1234',
            'title': 'Perbaiki shortcut',
            'sha12': 'abcdef123456',
        })
        self.assertIn('Lord Rafid', deploying)
        self.assertNotIn('Job `t_1234`', deploying)
        self.assertNotIn('SHA `abcdef123456`', deploying)

        awaiting = wn.render_deterministic({
            'kind': 'awaiting_approval',
            'task_id': 't_cafe1234',
            'sha12': '012345abcdef',
            'goal': '## Tujuan\nRapikan notifikasi DM.\n## Langkah\nUbah template.',
            'files': [
                'native/plugins/john/workflow_notice.py',
                'native/plugins/john/workflow_dm.py',
                'native/plugins/john/tools.py',
                'native/tests/test_workflow_notice_relay.py',
            ],
            'file_count': 4,
            'checks': 'Node lulus 42, Hermes dijalankan 865',
            'risk': 'Menyentuh kode inti (tools.py), jadi wajib ditinjau. Push ke main memicu deploy dan restart John.',
            'commands': [
                'setujui t_cafe1234 012345abcdef',
                'revisi t_cafe1234 <catatan>',
                'batal t_cafe1234',
            ],
        })
        self.assertNotIn('Tujuan:', awaiting)
        self.assertNotIn('## Tujuan', awaiting)
        self.assertNotIn('Node lulus 42', awaiting)
        self.assertNotIn('Push ke main memicu deploy', awaiting)
        self.assertIn('workflow_notice.py', awaiting)
        self.assertIn('+1 lainnya', awaiting)
        self.assertIn('kode inti (tools.py)', awaiting)
        self.assertIn('setujui t_cafe1234 012345abcdef', awaiting)
        self.assertIn('revisi t_cafe1234 <catatan>', awaiting)
        self.assertIn('batal t_cafe1234', awaiting)

        # Relay footer on completed/deploying is empty (no Job | SHA footer).
        self.assertEqual(wn._deterministic_footer({'kind': 'completed', 'task_id': 't_1', 'sha12': 'abcdef123456'}), '')
        self.assertEqual(wn._deterministic_footer({'kind': 'deploying', 'task_id': 't_1', 'sha12': 'abcdef123456'}), '')

    def test_judge_approved_guard_never_renders_blocked_or_exhausted(self):
        out_stage = wn.render_deterministic({
            'kind': 'blocked',
            'stage': 'judge_approved',
            'task_id': 't_j1',
            'sha12': 'abcdef123456',
        })
        self.assertIn('lulus audit judge', out_stage)
        self.assertNotIn('tertahan', out_stage)
        self.assertNotIn('judge_exhausted', out_stage)

        out_flag = wn.render_deterministic({
            'kind': 'blocked',
            'stage': '',
            'judge_approved': True,
            'task_id': 't_j2',
            'sha12': '123456abcdef',
        })
        self.assertIn('lulus audit judge', out_flag)
        self.assertNotIn('tertahan', out_flag)
        self.assertEqual(wn._deterministic_footer({'kind': 'blocked', 'stage': 'judge_approved', 'task_id': 't_j1'}), '')


if __name__ == '__main__':
    unittest.main()
