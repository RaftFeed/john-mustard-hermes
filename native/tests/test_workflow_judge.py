"""Route A opt-in Fresh Zero-Memory Judge loop, zero-leakage prompt, RO sandbox, and Tier-2 HEARTBEAT/pair_* scope."""

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from john.identity import Caller
from john.workflow import Workflow, text_sha
from john.workflow_scope import check_scope, is_review_path, review_paths
from john import workflow_supervisor as supervisor
from john import workflow_tool
import workflow_sandbox as sandbox

ROOT = Path(__file__).parents[2]
SAMPLE = 'native/plugins/john/sample.py'
SAMPLE_TEST = 'native/tests/test_sample_judge.py'
SECTIONS = ('Tujuan', 'Contoh gagal', 'Hasil yang diharapkan', 'Dipertahankan', 'Berkas', 'Langkah',
            'Tes penerimaan', 'Risiko')
PLAN = '\n\n'.join(f'## {name}\n' + 'Isi rencana terperinci untuk audit judge independen. ' * 3
                   for name in SECTIONS)


def _connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, title TEXT, body TEXT)')
    return db


def _create_task(db, *, title, body, **kwargs):
    ident = 't_' + str(1 + db.execute('SELECT count(*) FROM tasks').fetchone()[0])
    db.execute('INSERT INTO tasks VALUES (?, ?, ?)', (ident, title, body))
    return ident


def _get_task(db, ident):
    return SimpleNamespace(**db.execute('SELECT * FROM tasks WHERE id=?', (ident,)).fetchone())


BOARD = {
    'hermes_cli': SimpleNamespace(kanban_db=SimpleNamespace(create_task=_create_task, get_task=_get_task)),
    'hermes_cli.kanban_db_connect': SimpleNamespace(connect=_connect),
}


class Tier2HeartbeatAndPairScopeTests(unittest.TestCase):
    def test_heartbeat_and_pair_scripts_allowed_as_tier2(self):
        for path in ('native/host/HEARTBEAT.md', 'native/scripts/pair_email.py', 'native/scripts/pair_wa_2.py'):
            with self.subTest(path=path):
                self.assertEqual(check_scope([path], ROOT), [])
                self.assertTrue(is_review_path(path, ROOT))
                self.assertEqual(review_paths([path], ROOT), [path])

    def test_non_pair_scripts_and_other_host_files_stay_blocked(self):
        for path in (
            'native/scripts/deploy_host.py',
            'native/scripts/vps_judge_loop.py',
            'native/scripts/pair.py',
            'native/scripts/unpair_email.py',
            'native/host/PERSONALITY.md',
            'native/host/SOUL.md',
            'native/host/SECRETARY_RULES.md',
            'native/host/john-native.service',
            'native/worker_skills/judge-rubric.md',
        ):
            with self.subTest(path=path):
                self.assertTrue(check_scope([path], ROOT), path)
                self.assertFalse(is_review_path(path, ROOT))


class JudgeSandboxTests(unittest.TestCase):
    def test_build_judge_args_codex_mounts_work_ro_and_fresh_state_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            fake_home = base / 'host-home'
            auth = fake_home / '.codex/auth.json'
            auth.parent.mkdir(parents=True)
            auth.write_text('{"token":"fixture"}')
            node_prefix = base / 'node-runtime/v24.0.0'
            (node_prefix / 'bin').mkdir(parents=True)
            (node_prefix / 'bin/node').write_text('node')
            codex_exe = node_prefix / 'bin/codex'
            codex_exe.write_text('codex')
            task = base / 't_1'
            work = task / 'worktree'
            (work / '.git').mkdir(parents=True)
            (task / 'judge-task.md').write_text('plan only')

            args1, exec_argv, stdin1 = sandbox.build_judge_args(
                work, [str(codex_exe), 'exec', '-'], home_dir=fake_home, round_num=1,
            )
            args2, _, stdin2 = sandbox.build_judge_args(
                work, [str(codex_exe), 'exec', '-'], home_dir=fake_home, round_num=2,
            )
            self.assertEqual(stdin1, task / 'judge-task.md')
            self.assertEqual(stdin2, task / 'judge-task.md')
            self.assertEqual(exec_argv[0], str(codex_exe.resolve()))

            # Worktree MUST be mounted read-only (--ro-bind), never --bind.
            ro_binds = [(args1[i + 1], args1[i + 2]) for i, a in enumerate(args1) if a == '--ro-bind']
            rw_binds = [(args1[i + 1], args1[i + 2]) for i, a in enumerate(args1) if a == '--bind']
            self.assertIn((str(work), str(work)), ro_binds)
            self.assertNotIn((str(work), str(work)), rw_binds)
            self.assertIn((str(task / 'judge-task.md'), str(task / 'judge-task.md')), ro_binds)
            self.assertIn(sandbox.SANDBOX_SKILLS_AGENTS, args1)
            self.assertIn(sandbox.SANDBOX_SKILLS_CODEX, args1)

            # Fresh per-round ephemeral state dir.
            self.assertIn((str(task / 'codex-home-judge-1'), sandbox.SANDBOX_CODEX_HOME), rw_binds)
            rw_binds2 = [(args2[i + 1], args2[i + 2]) for i, a in enumerate(args2) if a == '--bind']
            self.assertIn((str(task / 'codex-home-judge-2'), sandbox.SANDBOX_CODEX_HOME), rw_binds2)
            self.assertTrue((task / 'codex-home-judge-1').is_dir())
            self.assertTrue((task / 'codex-home-judge-2').is_dir())

            # Never mounts implementer task.md or steering.json.
            self.assertNotIn(str(task / 'task.md'), args1)
            self.assertNotIn(str(task / 'steering.json'), args1)

    def test_build_judge_args_agy_mounts_work_ro_and_fresh_state_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            fake_home = base / 'host-home'
            tok = fake_home / '.gemini/antigravity-cli/antigravity-oauth-token-unified'
            tok.parent.mkdir(parents=True)
            tok.write_text('fixture')
            node_prefix = base / 'node-runtime/v24.0.0'
            (node_prefix / 'bin').mkdir(parents=True)
            (node_prefix / 'bin/node').write_text('node')
            agy_exe = node_prefix / 'bin/agy'
            agy_exe.write_text('agy')
            task = base / 't_2'
            work = task / 'worktree'
            (work / '.git').mkdir(parents=True)
            (task / 'judge-task.md').write_text('plan only')

            args, exec_argv, stdin_path = sandbox.build_judge_args(
                work, [str(agy_exe), '--model', 'gemini-helium-high', '-p=audit'],
                home_dir=fake_home, round_num=3,
            )
            self.assertIsNone(stdin_path)
            self.assertEqual(exec_argv[0], str(agy_exe.resolve()))
            ro_binds = [(args[i + 1], args[i + 2]) for i, a in enumerate(args) if a == '--ro-bind']
            rw_binds = [(args[i + 1], args[i + 2]) for i, a in enumerate(args) if a == '--bind']
            self.assertIn((str(work), str(work)), ro_binds)
            self.assertNotIn((str(work), str(work)), rw_binds)
            self.assertIn((str(task / 'agy-state-judge-3'), sandbox.SANDBOX_AGY_STATE), rw_binds)
            self.assertIn((str(task / 'agy-gemini-judge-3'), '/tmp/home/.gemini'), rw_binds)

    def test_build_judge_args_mounts_pinned_python_and_hermes_source_ro(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            fake_home = base / 'host-home'
            auth = fake_home / '.codex/auth.json'
            auth.parent.mkdir(parents=True)
            auth.write_text('{"token":"fixture"}')
            install_root = base / 'install'
            py_env = install_root / 'runtime/venv'
            py_bin = py_env / 'bin/python'
            py_bin.parent.mkdir(parents=True)
            py_bin.write_text('#!/bin/sh\n')
            workspace = install_root / 'runtime/workspace'
            (workspace / 'agent').mkdir(parents=True)
            (workspace / 'agent/__init__.py').write_text('')
            pointer = install_root / 'launchers/receive-deploy-python'
            pointer.parent.mkdir(parents=True)
            pointer.write_text(str(py_bin), encoding='utf-8')
            hermes_src = install_root / 'hermes-source'
            hermes_src.mkdir(parents=True)
            node_prefix = install_root / 'node'
            (node_prefix / 'bin').mkdir(parents=True)
            (node_prefix / 'bin/node').write_text('node')
            codex_exe = node_prefix / 'bin/codex'
            codex_exe.write_text('codex')
            task = base / 't_3'
            work = task / 'worktree'
            (work / '.git').mkdir(parents=True)
            (task / 'judge-task.md').write_text('plan only')

            args, _, _ = sandbox.build_judge_args(
                work, [str(codex_exe), 'exec', '-'],
                home_dir=fake_home, install_root=install_root, round_num=1,
            )
            ro_binds = [(args[i + 1], args[i + 2]) for i, a in enumerate(args) if a == '--ro-bind']
            rw_binds = [(args[i + 1], args[i + 2]) for i, a in enumerate(args) if a == '--bind']
            self.assertIn((str(work), str(work)), ro_binds)
            self.assertNotIn((str(work), str(work)), rw_binds)
            self.assertIn((str(py_env), str(py_env)), ro_binds)
            self.assertIn((str(workspace), str(workspace)), ro_binds)
            self.assertIn((str(hermes_src), str(hermes_src)), ro_binds)
            envs = {args[i + 1]: args[i + 2] for i, a in enumerate(args) if a == '--setenv'}
            self.assertTrue(envs['PATH'].startswith(str(py_bin.parent) + ':'))
            self.assertEqual(envs['HERMES_SOURCE'], str(hermes_src))
            self.assertEqual(envs['PYTHONDONTWRITEBYTECODE'], '1')


class JudgePromptAndParserTests(unittest.TestCase):
    def test_build_judge_task_zero_leakage(self):
        task_text = supervisor.build_judge_task(PLAN)
        self.assertIn('## Accepted Plan', task_text)
        self.assertIn('## Rubric', task_text)
        self.assertIn('"approved"', task_text)
        self.assertIn('"findings"', task_text)
        self.assertIn('"revision_instructions"', task_text)
        # Must not contain round numbers, prior findings, or implementer claims.
        lowered = task_text.lower()
        self.assertNotIn('round 1', lowered)
        self.assertNotIn('round 2', lowered)
        self.assertNotIn('prior verdict', lowered)
        self.assertNotIn('## revision feedback', lowered)
        self.assertNotIn('## steering', lowered)

    def test_agy_terminal_result_requires_success_and_valid_response(self):
        verdict = {'approved': True, 'summary': 'Tested.', 'findings': [], 'revision_instructions': ''}
        step = json.dumps({'event': 'step_update', 'step_update': {'text_delta': json.dumps(verdict)}})
        def stream(status, response):
            return step + '\n' + json.dumps({'event': 'result', 'result': {
                'conversation_id': 'fixture', 'status': status, 'response': response}})
        self.assertEqual(supervisor.parse_judge_verdict(stream('SUCCESS', json.dumps(verdict))), verdict)
        for bad in (stream('ERROR', json.dumps(verdict)), stream('SUCCESS', '{}'),
                    stream('SUCCESS', None), step):
            with self.assertRaises(ValueError):
                supervisor.parse_judge_verdict(bad)

    def test_verdict_parsing_and_approval_rule(self):
        raw_ok = json.dumps({
            'approved': True,
            'summary': 'All requirements met.',
            'findings': [{'severity': 'minor', 'file': 'a.py', 'line': 1, 'issue': 'naming', 'fix': 'optional'}],
            'revision_instructions': '',
        })
        self.assertTrue(supervisor.verdict_approved(supervisor.parse_judge_verdict(raw_ok)))

        # Approved flag true WITH a major finding MUST still be rejected.
        raw_major = json.dumps({
            'approved': True,
            'summary': 'Looks mostly ok.',
            'findings': [{'severity': 'major', 'file': 'a.py', 'line': 5, 'issue': 'missing check', 'fix': 'add check'}],
            'revision_instructions': 'Add check.',
        })
        self.assertFalse(supervisor.verdict_approved(supervisor.parse_judge_verdict(raw_major)))

        # Codex JSONL event stream extraction.
        event_line = json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': raw_ok}})
        self.assertTrue(supervisor.verdict_approved(supervisor.parse_judge_verdict(event_line)))

        with self.assertRaises(ValueError):
            supervisor.parse_judge_verdict('not json at all')


class RouteAJudgeSupervisorTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('john.workflow_audit.audit', return_value={
            'approved': True, 'digest': 'a' * 64, 'summary': 'OK', 'model': 'fixture'}))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / 'owner'
        self.home.mkdir()
        self.root = self.home / 'runtime/engineering'
        self.root.mkdir(parents=True)
        self.owner = Caller('12345', ('12345',), True)
        self.enterContext(patch.dict(sys.modules, BOARD))
        self.w = Workflow(self.home / 'runtime/john-workflow.db')
        self.addCleanup(self.w.close)
        self.proof = dict(
            local_sha='a' * 40, baseline_sha='b' * 40, remote_main_sha='b' * 40,
            files=[SAMPLE, SAMPLE_TEST], tests=[{'exit': 0}, {'exit': 0}],
            dirty=False, has_change=True, candidate_verified=True,
            worker_stopped=True, uncertain_effects=False, blocker='main_not_pushed',
        )

    def test_migration_adds_judge_columns_to_legacy_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy_db = Path(tmp) / 'legacy.db'
            db = sqlite3.connect(legacy_db)
            db.executescript('''
                CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT, body TEXT);
                CREATE TABLE john_workflow (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL UNIQUE, origin TEXT NOT NULL,
                    request_key TEXT NOT NULL UNIQUE, state TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT 'queued', token TEXT, unit TEXT,
                    evidence TEXT NOT NULL DEFAULT '{}', steering TEXT NOT NULL DEFAULT '[]',
                    attempt INTEGER NOT NULL DEFAULT 0, fingerprint TEXT,
                    stagnant INTEGER NOT NULL DEFAULT 0, updated REAL NOT NULL);
                CREATE TABLE john_workflow_plans (
                    task_id TEXT PRIMARY KEY, plan TEXT NOT NULL, scope TEXT NOT NULL,
                    sha TEXT NOT NULL, steer_sha TEXT NOT NULL, approved_hash TEXT UNIQUE,
                    created REAL NOT NULL);
            ''')
            db.close()
            migrated = Workflow(legacy_db)
            try:
                wf_cols = {r['name'] for r in migrated.db.execute('PRAGMA table_info(john_workflow)')}
                pl_cols = {r['name'] for r in migrated.db.execute('PRAGMA table_info(john_workflow_plans)')}
                self.assertTrue({'judge', 'judge_round', 'judge_findings'} <= wf_cols)
                self.assertIn('judge', pl_cols)
            finally:
                migrated.close()

    def test_workflow_tool_defaults_judge_false_and_accepts_true(self):
        env = {'JOHN_OWNER_IDS': '12345'}
        session = lambda k, d='': {'HERMES_SESSION_PLATFORM': 'whatsapp',
                                   'HERMES_SESSION_CHAT_ID': '12345',
                                   'HERMES_SESSION_CHAT_TYPE': 'dm',
                                   'HERMES_SESSION_USER_ID': '12345',
                                   'HERMES_SESSION_MESSAGE_ID': 'm1'}.get(k, d)
        res_default = json.loads(workflow_tool.execute(
            {'action': 'plan', 'title': 'No judge', 'instructions': PLAN, 'scope': f'{SAMPLE}\n{SAMPLE_TEST}'},
            read_session=session, read_config=lambda k, d='': env.get(k, d), home=self.home,
        ))
        self.assertTrue(res_default['ok'], res_default)
        self.assertFalse(res_default['result']['judge'])

        session2 = lambda k, d='': {'HERMES_SESSION_PLATFORM': 'whatsapp',
                                    'HERMES_SESSION_CHAT_ID': '12345',
                                    'HERMES_SESSION_CHAT_TYPE': 'dm',
                                    'HERMES_SESSION_USER_ID': '12345',
                                    'HERMES_SESSION_MESSAGE_ID': 'm2'}.get(k, d)
        res_true = json.loads(workflow_tool.execute(
            {'action': 'plan', 'title': 'With judge', 'instructions': PLAN,
             'scope': f'{SAMPLE}\n{SAMPLE_TEST}', 'judge': True},
            read_session=session2, read_config=lambda k, d='': env.get(k, d), home=self.home,
        ))
        self.assertTrue(res_true['ok'])
        self.assertTrue(res_true['result']['judge'])

    def test_autonomous_judge_pass_cannot_replace_john_review(self):
        settings = supervisor.policy(self.home)
        ident = self.w.enqueue(self.owner, 'auto', 'Judge', 'Review changes',
                               judge=True, autonomous=True)['task_id']
        claim = self.w.claim()
        folder = self.root / ident
        folder.mkdir()
        with patch('john.workflow_verify.verify', return_value=self.proof), patch.object(supervisor, 'launch_judge'):
            supervisor.automatic_settle(self.w, self.home, self.root, claim, settings)
        (folder / 'judge-events-1-r1.jsonl').write_text(json.dumps({
            'approved': True, 'summary': 'Good', 'findings': [], 'revision_instructions': ''}))
        (folder / 'judge-ok-1-r1').touch()
        with patch('john.workflow_audit.audit', return_value={
                'approved': False, 'digest': 'a'*64, 'summary': 'Missing test'}) as review:
            supervisor.settle_judge(self.w, self.home, self.root, self.w.owned(self.owner, ident), settings)
            review.assert_called_once()
            self.assertTrue(review.call_args.args[3]['judge_approved'])
        row = self.w.owned(self.owner, ident)
        self.assertEqual(row['state'], 'queued')
        self.assertFalse(self.w.summary(row)['john_audit']['approved'])
        self.assertIsNone(self.w.take_approval())

    def test_judge_false_keeps_existing_single_pass_flow(self):
        ident = self.w.enqueue(self.owner, 'k0', 'Single pass', 'Body', judge=False)['task_id']
        self.w.claim()
        settings = {**supervisor.policy(self.home), 'judge_max_rounds': 2}
        with patch('john.workflow_verify.verify', return_value=self.proof):
            supervisor.automatic_settle(self.w, self.home, self.root,
                                        self.w.owned(self.owner, ident), settings)
        self.assertEqual(self.w.owned(self.owner, ident)['state'], 'awaiting_approval')

    def test_judge_true_approve_revise_and_exhaust_transitions(self):
        settings = {**supervisor.policy(self.home), 'worker_engine': 'codex', 'judge_max_rounds': 2}

        # Case 1: revise on round 1 -> approve on round 2.
        ident = self.w.plan(self.owner, 'kj1', 'Judge job', PLAN,
                            f'{SAMPLE}\n{SAMPLE_TEST}', judge=True)['task_id']
        self.w.approve_plan(self.owner, ident, text_sha(PLAN)[:12], 'wa-kj1')
        self.w.claim()
        task_dir = self.root / ident
        task_dir.mkdir(parents=True, exist_ok=True)
        with patch('john.workflow_verify.verify', return_value=self.proof), \
                patch.object(supervisor, 'launch_judge', return_value='john-judge-codex-t1-1-r1') as mock_lj:
            supervisor.automatic_settle(self.w, self.home, self.root,
                                        self.w.owned(self.owner, ident), settings)
            mock_lj.assert_called_once()
        row = self.w.owned(self.owner, ident)
        self.assertEqual(row['state'], 'judging')
        self.assertEqual(row['judge_round'], 1)

        # Judge round 1 rejects with a major finding -> queued + revision.md written.
        reject_verdict = json.dumps({
            'approved': False,
            'summary': 'Missing edge check.',
            'findings': [{'severity': 'major', 'file': SAMPLE, 'line': 10, 'issue': 'no None guard', 'fix': 'check None'}],
            'revision_instructions': 'Guard against None.',
        })
        (task_dir / f"judge-events-{row['attempt']}-r1.jsonl").write_text(reject_verdict, encoding='utf-8')
        supervisor.settle_judge(self.w, self.home, self.root, row, settings)
        row = self.w.owned(self.owner, ident)
        self.assertEqual(row['state'], 'queued')
        self.assertEqual(row['stage'], 'judge_revision')
        self.assertIn('Guard against None.', (task_dir / 'revision.md').read_text(encoding='utf-8'))

        # Round 2 runs and judge approves -> transitions to approved (covered by plan).
        self.w.claim()
        with patch('john.workflow_verify.verify', return_value=self.proof), \
                patch.object(supervisor, 'launch_judge', return_value='john-judge-codex-t1-2-r2'):
            supervisor.automatic_settle(self.w, self.home, self.root,
                                        self.w.owned(self.owner, ident), settings)
        row = self.w.owned(self.owner, ident)
        self.assertEqual(row['state'], 'judging')
        self.assertEqual(row['judge_round'], 2)
        approve_verdict = json.dumps({
            'approved': True, 'summary': 'Clean.', 'findings': [], 'revision_instructions': '',
        })
        (task_dir / f"judge-events-{row['attempt']}-r2.jsonl").write_text(approve_verdict, encoding='utf-8')
        supervisor.settle_judge(self.w, self.home, self.root, row, settings)
        self.assertEqual(self.w.owned(self.owner, ident)['state'], 'approved')

        # Exhaustion case: rejected at round == judge_max_rounds -> blocked.
        ident2 = self.w.plan(self.owner, 'kj2', 'Exhaust job', PLAN,
                             f'{SAMPLE}\n{SAMPLE_TEST}', judge=True)['task_id']
        self.w.approve_plan(self.owner, ident2, text_sha(PLAN)[:12], 'wa-kj2')
        self.w.claim()
        self.w.db.execute('UPDATE john_workflow SET state=?, unit=?, judge_round=? WHERE task_id=?',
                          ('judging', 'john-judge-codex-t2-1-r2', 2, ident2))
        self.w.db.commit()
        row2 = self.w.owned(self.owner, ident2)
        td2 = self.root / ident2
        td2.mkdir(parents=True, exist_ok=True)
        (td2 / f"judge-events-{row2['attempt']}-r2.jsonl").write_text(reject_verdict, encoding='utf-8')
        supervisor.settle_judge(self.w, self.home, self.root, row2, settings)
        row2 = self.w.owned(self.owner, ident2)
        self.assertEqual(row2['state'], 'blocked')
        self.assertEqual(row2['stage'], 'judge_exhausted')

    def test_recover_transitions_judging_row_to_interrupted_gateway_restarted(self):
        ident = self.w.plan(self.owner, 'krec', 'Recover judge', PLAN,
                            f'{SAMPLE}\n{SAMPLE_TEST}', judge=True)['task_id']
        self.w.approve_plan(self.owner, ident, text_sha(PLAN)[:12], 'wa-krec')
        self.w.claim()
        unit = 'john-judge-codex-t1-1-r1'
        self.w.db.execute('UPDATE john_workflow SET state=?, unit=?, judge_round=? WHERE task_id=?',
                          ('judging', unit, 1, ident))
        self.w.db.commit()
        summary = self.w.summary(self.w.owned(self.owner, ident))
        self.assertEqual(summary['next_action'], 'Tunggu hasil audit independen judge')
        with patch.object(supervisor, 'unit_alive', side_effect=[True, False]), \
                patch.object(supervisor, 'command') as stop_cmd:
            supervisor.recover(self.home)
        stop_cmd.assert_called_once_with(['systemctl', '--user', 'stop', unit])
        row = self.w.owned(self.owner, ident)
        self.assertEqual(row['state'], 'interrupted')
        self.assertEqual(row['stage'], 'gateway_restarted')

    def test_judge_revision_rounds_exceed_default_max_attempts_2(self):
        settings = {**supervisor.policy(self.home), 'worker_engine': 'codex',
                    'max_attempts': 2, 'judge_max_rounds': 4}
        task = self.root / 't_rounds'
        (task / 'worktree').mkdir(parents=True)
        calls = []

        def fake_cmd(argv, **kwargs):
            calls.append(argv)
            if 'get-url' in argv:
                return 'git@github.com:RaftFeed/john-mustard-hermes.git'
            return ''

        # With judge=True, attempts 1..4 must all be permitted under max_attempts=2, judge_max_rounds=4.
        with patch.object(supervisor, 'command', side_effect=fake_cmd), \
                patch('john.workflow_verify.git_environment', return_value={}), \
                patch.object(Path, 'is_file', return_value=True):
            for attempt in (1, 2, 3, 4):
                row = {'task_id': 't_rounds', 'attempt': attempt, 'body': PLAN,
                       'evidence': '{}', 'steering': '[]', 'judge': 1, 'judge_round': attempt - 1}
                unit = supervisor.launch(self.home, self.root, row, settings)
                self.assertEqual(unit, f'john-codex-workflow-t-rounds-{attempt}')
            # With judge=False, attempt 3 must still be rejected by max_attempts=2.
            with self.assertRaisesRegex(RuntimeError, 'Bounded worker attempts exhausted'):
                supervisor.launch(self.home, self.root, {
                    'task_id': 't_rounds', 'attempt': 3, 'body': PLAN,
                    'evidence': '{}', 'steering': '[]', 'judge': 0,
                }, settings)

    def test_launch_judge_captures_stderr_log(self):
        settings = {**supervisor.policy(self.home), 'worker_engine': 'codex', 'judge_max_rounds': 2}
        task = self.root / 't_jerr'
        (task / 'worktree/.git').mkdir(parents=True)
        row = {'task_id': 't_jerr', 'attempt': 1, 'body': PLAN}
        captured = []

        def fake_cmd(argv, **kwargs):
            captured.append(argv)
            return ''

        with patch.object(supervisor, 'command', side_effect=fake_cmd), \
                patch.object(Path, 'is_file', return_value=True):
            supervisor.launch_judge(self.home, self.root, row, settings, 2)
        self.assertEqual(len(captured), 1)
        expected = f"--property=StandardError=append:{task / 'judge-stderr-1-r2.log'}"
        self.assertIn(expected, captured[0])

    def test_judge_approved_emits_no_blocked_notice_for_tier1_or_tier2(self):
        settings = {**supervisor.policy(self.home), 'worker_engine': 'codex', 'judge_max_rounds': 2}
        approve_verdict = json.dumps({
            'approved': True, 'summary': 'Clean.', 'findings': [], 'revision_instructions': '',
        })
        # Tier-1 (auto-approved).
        ident1 = self.w.plan(self.owner, 'kt1', 'Tier1 job', PLAN,
                             f'{SAMPLE}\n{SAMPLE_TEST}', judge=True)['task_id']
        self.w.approve_plan(self.owner, ident1, text_sha(PLAN)[:12], 'wa-kt1')
        self.w.claim()
        td1 = self.root / ident1
        td1.mkdir(parents=True, exist_ok=True)
        with patch('john.workflow_verify.verify', return_value=self.proof), \
                patch.object(supervisor, 'launch_judge', return_value='john-judge-codex-t1-1-r1'):
            supervisor.automatic_settle(self.w, self.home, self.root, self.w.owned(self.owner, ident1), settings)
        self.w.take_notices(self.owner.chat_id)  # clear prior transition notices
        row1 = self.w.owned(self.owner, ident1)
        (td1 / f"judge-events-{row1['attempt']}-r1.jsonl").write_text(approve_verdict, encoding='utf-8')
        supervisor.settle_judge(self.w, self.home, self.root, row1, settings)
        notices1 = self.w.take_notices(self.owner.chat_id)
        self.assertEqual(self.w.owned(self.owner, ident1)['state'], 'approved')
        self.assertFalse(any(':blocked:' in n['transition'] for n in notices1), notices1)

        # Tier-2 (awaiting_approval).
        self.w.control(self.owner, ident1, 'cancel')
        core_file = 'native/plugins/john/tools.py'
        tier2_proof = {**self.proof, 'files': [core_file, SAMPLE_TEST]}
        ident2 = self.w.plan(self.owner, 'kt2', 'Tier2 job', PLAN,
                             f'{core_file}\n{SAMPLE_TEST}', judge=True)['task_id']
        self.w.approve_plan(self.owner, ident2, text_sha(PLAN)[:12], 'wa-kt2')
        self.w.claim()
        td2 = self.root / ident2
        td2.mkdir(parents=True, exist_ok=True)
        with patch('john.workflow_verify.verify', return_value=tier2_proof), \
                patch.object(supervisor, 'launch_judge', return_value='john-judge-codex-t2-1-r1'):
            supervisor.automatic_settle(self.w, self.home, self.root, self.w.owned(self.owner, ident2), settings)
        self.w.take_notices(self.owner.chat_id)
        row2 = self.w.owned(self.owner, ident2)
        (td2 / f"judge-events-{row2['attempt']}-r1.jsonl").write_text(approve_verdict, encoding='utf-8')
        supervisor.settle_judge(self.w, self.home, self.root, row2, settings)
        notices2 = self.w.take_notices(self.owner.chat_id)
        self.assertEqual(self.w.owned(self.owner, ident2)['state'], 'awaiting_approval')
        self.assertFalse(any(':blocked:' in n['transition'] for n in notices2), notices2)
        self.assertTrue(any(':awaiting_approval:' in n['transition'] for n in notices2), notices2)

    def test_judge_exhausted_stores_sanitized_stderr_excerpt(self):
        settings = {**supervisor.policy(self.home), 'worker_engine': 'codex', 'judge_max_rounds': 1}
        ident = self.w.plan(self.owner, 'kjerr', 'Judge err', PLAN,
                            f'{SAMPLE}\n{SAMPLE_TEST}', judge=True)['task_id']
        self.w.approve_plan(self.owner, ident, text_sha(PLAN)[:12], 'wa-kjerr')
        self.w.claim()
        self.w.db.execute('UPDATE john_workflow SET state=?, unit=?, judge_round=? WHERE task_id=?',
                          ('judging', 'john-judge-codex-t1-1-r1', 1, ident))
        self.w.db.commit()
        row = self.w.owned(self.owner, ident)
        td = self.root / ident
        td.mkdir(parents=True, exist_ok=True)
        (td / f"judge-events-{row['attempt']}-r1.jsonl").write_text('', encoding='utf-8')
        (td / f"judge-stderr-{row['attempt']}-r1.log").write_text(
            'Error at /home/secret/file.py token=supersecret123 timeout waiting for model\n',
            encoding='utf-8',
        )
        supervisor.settle_judge(self.w, self.home, self.root, row, settings)
        after = self.w.owned(self.owner, ident)
        self.assertEqual(after['state'], 'blocked')
        self.assertEqual(after['stage'], 'judge_exhausted')
        evidence = json.loads(after['evidence'])
        self.assertIn('judge_stderr', evidence)
        self.assertNotIn('/home/secret', evidence['judge_stderr'])
        self.assertNotIn('supersecret123', evidence['judge_stderr'])
        self.assertIn('timeout waiting for model', evidence['judge_stderr'])
        notices = self.w.take_notices(self.owner.chat_id)
        self.assertIn('timeout waiting for model', notices[-1]['body'])
        self.assertNotIn('supersecret123', notices[-1]['body'])

    def test_resolve_judge_python_env_handles_root_level_python_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            install_root = Path(tmp) / 'install'
            (install_root / 'launchers').mkdir(parents=True)
            (install_root / 'launchers/receive-deploy-python').write_text('/python\n', encoding='utf-8')
            with patch.object(Path, 'is_file', return_value=True):
                python, ro_dirs, hermes_source = sandbox._resolve_judge_python_env(install_root)
            self.assertEqual(python, Path('/python'))
            self.assertEqual(ro_dirs, [])
            self.assertIsNone(hermes_source)


if __name__ == '__main__':
    unittest.main()
