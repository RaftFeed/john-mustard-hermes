from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))

WIB = timezone(timedelta(hours=7))


def _init_db(db_path):
    conn = sqlite3.connect(db_path)
    conn.executescript('''
        CREATE TABLE todos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT, task TEXT, deadline INTEGER,
            done INTEGER DEFAULT 0, deleted_at INTEGER
        );
        CREATE TABLE notes (id INTEGER PRIMARY KEY, chat_id TEXT, key TEXT, content TEXT);
        CREATE TABLE reminders (id INTEGER PRIMARY KEY, chat_id TEXT, message TEXT);
        CREATE TABLE bot_settings (key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER);
        CREATE TABLE logbook_books (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE logbook_entries (id INTEGER PRIMARY KEY, book_id INTEGER);
    ''')
    conn.commit()
    conn.close()


class EvolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.kroot = self.root / 'knowledge'
        for sub in ('people', 'facts', 'preferences', 'tools', 'world', 'learned', 'episodes', 'proposals', 'skill_drafts'):
            (self.kroot / sub).mkdir(parents=True)
        self.db = self.root / 'john.db'
        _init_db(self.db)
        self.owner_chat = '628111@s.whatsapp.net'
        self.owner_aliases = (self.owner_chat, '628111')
        self.now_dt = datetime(2026, 11, 30, 18, 0, tzinfo=WIB)
        self.now_ms = int(self.now_dt.timestamp() * 1000)

    def tearDown(self):
        self.tmp.cleanup()

    def test_core_proposals_accept_only_frozen_targets_deduplicate_and_never_touch_frozen_files(self):
        from john.evolution import create_core_proposal, list_proposals, mark_proposal

        for target in ('native/host/PERSONALITY.md', 'native/host/SECRETARY_RULES.md',
                       'native/host/SOUL.md', 'native/plugins/john/quick_lists.py'):
            p = create_core_proposal(
                self.kroot,
                target_file=target,
                slug=f'tweak-{Path(target).stem}',
                evidence='Owner asked twice for shorter cards',
                rationale='Reduce WA message clutter',
                suggested_change='Limit card bullets to 2 lines',
                now=self.now_ms,
            )
            self.assertEqual(p['status'], 'pending')
            self.assertEqual(p['target_file'], target)

        # Deduplicate same pending target + slug
        dup = create_core_proposal(
            self.kroot,
            target_file='native/host/PERSONALITY.md',
            slug='tweak-PERSONALITY',
            evidence='Duplicate check',
            rationale='Duplicate check',
            suggested_change='Duplicate check',
            now=self.now_ms,
        )
        self.assertEqual(len(list_proposals(self.kroot, status='pending')), 4)
        self.assertEqual(dup['status'], 'pending')

        # Reject non-frozen target
        with self.assertRaises(ValueError):
            create_core_proposal(
                self.kroot,
                target_file='native/plugins/john/heartbeat.py',
                slug='non-frozen',
                evidence='x',
                rationale='y',
                suggested_change='z',
                now=self.now_ms,
            )

        updated = mark_proposal(self.kroot, dup['id'], 'applied_by_owner')
        self.assertEqual(updated['status'], 'applied_by_owner')
        self.assertEqual(len(list_proposals(self.kroot, status='pending')), 3)

    def test_skill_drafts_stage_promote_and_dismiss(self):
        from john.evolution import dismiss_skill_draft, list_skill_drafts, promote_skill_draft, save_skill_draft

        draft = save_skill_draft(
            self.kroot,
            slug='weekly-expense-audit',
            description='Audit logbook entries and flag missing categories',
            instructions='1. Call john_logbook list\n2. Summarize missing categories',
            now=self.now_ms,
        )
        self.assertEqual(draft['status'], 'draft')
        self.assertEqual(len(list_skill_drafts(self.kroot, status='draft')), 1)

        skills_dir = self.root / 'owner_skills'
        skills_dir.mkdir()
        promoted = promote_skill_draft(self.kroot, 'weekly-expense-audit', skills_dir)
        self.assertEqual(promoted['status'], 'promoted')
        live_skill = skills_dir / 'weekly-expense-audit' / 'SKILL.md'
        self.assertTrue(live_skill.is_file())
        self.assertIn('john_logbook list', live_skill.read_text(encoding='utf-8'))
        self.assertEqual(list_skill_drafts(self.kroot, status='draft'), [])

        save_skill_draft(self.kroot, slug='discard-me', description='temp', instructions='noop', now=self.now_ms)
        dismissed = dismiss_skill_draft(self.kroot, 'discard-me')
        self.assertEqual(dismissed['status'], 'dismissed')

    def test_commitments_lifecycle_and_due_window(self):
        from john.evolution import close_commitment, due_commitments, list_commitments, record_commitment

        old_ms = int((self.now_dt - timedelta(hours=24)).timestamp() * 1000)
        fresh_ms = int((self.now_dt - timedelta(hours=2)).timestamp() * 1000)
        record_commitment(self.kroot, 'nanti malam gw kirim draft proposal ke dosen', now=old_ms)
        record_commitment(self.kroot, 'nanti malam gw kirim draft proposal ke dosen', now=old_ms)  # dedupe
        record_commitment(self.kroot, 'besok gw cek tagihan listrik', now=fresh_ms)

        open_list = list_commitments(self.kroot, status='open')
        self.assertEqual(len(open_list), 2)

        due = due_commitments(self.kroot, now_sec=self.now_dt.timestamp())
        self.assertEqual(len(due), 1)
        self.assertIn('draft proposal', due[0]['text'])

        closed = close_commitment(self.kroot, due[0]['id'], status='done')
        self.assertEqual(closed['status'], 'done')
        self.assertEqual(due_commitments(self.kroot, now_sec=self.now_dt.timestamp()), [])

    def test_weekly_review_synthesizes_and_idle_spends_zero_llm(self):
        from john.evolution import create_core_proposal, record_commitment, run_weekly_review, save_skill_draft
        from john.store import Store

        store = Store(self.db)
        try:
            idle = run_weekly_review(
                store, self.owner_aliases, self.kroot, now=self.now_ms,
                llm_call=lambda _p: self.fail('idle review must not call LLM'),
            )
            self.assertEqual(idle['status'], 'idle')

            (self.kroot / 'episodes' / '2026-11-29.md').write_text('# Ep\n- Deploy v1\n', encoding='utf-8')
            conn = sqlite3.connect(self.db)
            conn.execute('INSERT INTO todos(chat_id,task,deadline,done) VALUES (?,?,?,0)',
                         (self.owner_chat, 'Submit revisi bab 4', self.now_ms - 3600_000))
            conn.commit()
            conn.close()
            record_commitment(self.kroot, 'besok gw kabarin Karimah soal jadwal', now=self.now_ms)
            save_skill_draft(self.kroot, slug='auto-rekap', description='rekap', instructions='step 1', now=self.now_ms)
            create_core_proposal(
                self.kroot, target_file='native/host/SOUL.md', slug='short-greet',
                evidence='e', rationale='r', suggested_change='s', now=self.now_ms,
            )

            captured = []
            res = run_weekly_review(
                store, self.owner_aliases, self.kroot, now=self.now_ms,
                llm_call=lambda payload: captured.append(json.loads(payload)) or '- Progres bagus \u2014 bab 4 masih molor.',
            )
            self.assertEqual(res['status'], 'completed')
            self.assertNotIn('\u2014', res['summary'])
            self.assertTrue(Path(res['path']).is_file())
            self.assertEqual(len(captured[0]['overdue_todos']), 1)
            self.assertEqual(len(captured[0]['pending_core_proposals']), 1)
        finally:
            store.close()

    def test_execute_evolve_and_tools_dispatch_owner_only(self):
        from john.evolution import execute_evolve
        from john.identity import Caller
        from john.tools import execute as execute_tool

        cfg = lambda k, d='': str(self.db) if k == 'JOHN_DB_PATH' else (str(self.kroot) if k == 'JOHN_KNOWLEDGE_ROOT' else d)
        non_owner = Caller(chat_id='628999@s.whatsapp.net', owner=False, aliases=('628999@s.whatsapp.net',))
        with self.assertRaises(PermissionError):
            execute_evolve('john_evolve', {'action': 'status'}, caller=non_owner, read_config=cfg)

        owner_group = Caller(chat_id='12345@g.us', owner=True, aliases=self.owner_aliases)
        with self.assertRaises(PermissionError):
            execute_evolve('john_evolve', {'action': 'status'}, caller=owner_group, read_config=cfg)

        session = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': self.owner_chat,
            'HERMES_SESSION_CHAT_TYPE': 'dm',
            'HERMES_SESSION_USER_ID': self.owner_chat,
        }
        cfg_full = lambda k, d='': (
            str(self.db) if k == 'JOHN_DB_PATH'
            else str(self.kroot) if k == 'JOHN_KNOWLEDGE_ROOT'
            else self.owner_chat if k == 'JOHN_OWNER_IDS'
            else d
        )
        raw = execute_tool(
            'john_evolve',
            {
                'action': 'propose_core_change',
                'target_file': 'native/host/PERSONALITY.md',
                'slug': 'jarvis-concise',
                'evidence': 'Owner prefers 1-line check-ins',
                'rationale': 'Match JARVIS brevity',
                'suggested_change': 'Keep replies <=2 sentences in DM',
            },
            read_session=session.get,
            read_config=cfg_full,
        )
        parsed = json.loads(raw)
        self.assertTrue(parsed['ok'])
        self.assertEqual(parsed['result']['status'], 'pending')

    def test_frozen_filenames_derived_dynamically_include_all_six(self):
        from john import evolution, frozen, reflection

        expected_names = sorted(Path(p).name for p in frozen.FROZEN_PATTERNS)
        self.assertEqual(len(expected_names), 6)
        self.assertIn('agenda.py', expected_names)
        self.assertIn('jobs.py', expected_names)

        summary = evolution.evolution_context_summary(self.kroot)
        for name in expected_names:
            self.assertIn(name, summary)

        with self.assertRaises(ValueError) as ctx:
            evolution.create_core_proposal(
                self.kroot,
                target_file='native/plugins/john/heartbeat.py',
                slug='not-frozen',
                evidence='e',
                rationale='r',
                suggested_change='s',
                now=self.now_ms,
            )
        for name in expected_names:
            self.assertIn(name, str(ctx.exception))

        for rel_path in frozen.FROZEN_PATTERNS:
            self.assertIn(rel_path, reflection._REFLECTION_SYSTEM_PROMPT)

        hb_md = (Path(__file__).parents[1] / 'host' / 'HEARTBEAT.md').read_text(encoding='utf-8')
        for name in expected_names:
            self.assertIn(name, hb_md)

    def test_commitments_acquire_exclusive_lock_on_record_and_close(self):
        from john import evolution

        locked_paths = []
        real_lock = evolution.exclusive_lock

        def spy_lock(path):
            locked_paths.append(Path(path))
            return real_lock(path)

        orig_lock = evolution.exclusive_lock
        evolution.exclusive_lock = spy_lock
        try:
            evolution.record_commitment(self.kroot, 'nanti gw cek lock', now=self.now_ms)
            items = evolution.list_commitments(self.kroot, status='open')
            self.assertEqual(len(items), 1)
            evolution.close_commitment(self.kroot, items[0]['id'], status='done')
        finally:
            evolution.exclusive_lock = orig_lock

        expected_lock = self.kroot.resolve() / '.commitments.lock'
        self.assertEqual(locked_paths, [expected_lock, expected_lock])

    def test_long_proposal_slug_is_closable_preserves_body_status_and_protects_promoted_draft(self):
        from john.evolution import (
            create_core_proposal,
            mark_proposal,
            promote_skill_draft,
            save_skill_draft,
        )
        from john.learning import apply_hook
        from types import SimpleNamespace

        long_slug = 'very-long-proposal-slug-exceeding-forty-eight-characters-total'
        prop = create_core_proposal(
            self.kroot,
            target_file='native/host/SOUL.md',
            slug=long_slug,
            evidence='Status: tetap terlihat di evidence',
            rationale='Rasional panjang',
            suggested_change='Ubah aturan',
            now=self.now_ms,
        )
        closed = mark_proposal(self.kroot, prop['id'], 'applied_by_owner')
        self.assertEqual(closed['status'], 'applied_by_owner')
        self.assertIn('Status: tetap terlihat di evidence', closed['evidence'])

        # Promoted draft must not be silently overwritten back to draft
        save_skill_draft(self.kroot, slug='keep-promoted', description='d', instructions='Status: kept\nStep 1', now=self.now_ms)
        skills_dir = self.root / 'skills_out'
        skills_dir.mkdir()
        promote_skill_draft(self.kroot, 'keep-promoted', skills_dir)
        after = save_skill_draft(self.kroot, slug='keep-promoted', description='d2', instructions='Step 2', now=self.now_ms)
        self.assertEqual(after['status'], 'promoted')
        self.assertIn('Status: kept', (skills_dir / 'keep-promoted' / 'SKILL.md').read_text(encoding='utf-8'))

        # learning.apply_hook passing datetime now into record_commitment must not TypeError
        ev = SimpleNamespace(
            text='besok gw beresin laporan',
            source=SimpleNamespace(user_id='rafid', user_name='Rafid'),
        )
        written = apply_hook(ev, knowledge_root=self.kroot, enabled=True, now=self.now_dt, allow_commitments=True)
        self.assertTrue(written)


if __name__ == '__main__':
    unittest.main()
