"""Owner heartbeat can queue verified internal repairs without a DM."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parent))
from john import heartbeat, heartbeat_repair as repair
from john.store import Store
from test_heartbeat import _init_business_db
from test_workflow_judge import BOARD


class HeartbeatRepairTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'home/profiles/owner'
        self.home.mkdir(parents=True)
        self.db = self.root / 'business.db'
        _init_business_db(self.db)
        self.store = Store(self.db)
        self.addCleanup(self.store.close)
        self.owner = '628111@s.whatsapp.net'
        self.store.set_setting('john_heartbeat_chat', self.owner)
        self.workflow = self.home / 'runtime/john-workflow.db'
        self.sha = '1' * 40
        for filename in ('active-release.json', 'last-healthy-release.json'):
            (self.root / filename).write_text(json.dumps({'sha': self.sha}))
        resolve = Path.resolve
        self.enterContext(patch.object(Path, 'resolve', lambda path, **kw:
            self.root / 'releases' / self.sha if path == self.root / 'code' else resolve(path, **kw)))
        self.enterContext(patch.dict(sys.modules, BOARD))
        self.supervisor = self.enterContext(patch.object(repair, 'ensure_supervisor'))

    def observe(self, now, failures=('bridge',), configured='628111'):
        repair.observe(self.store, self.home, self.owner, {self.owner}, configured, set(failures), now)

    def test_queue_once_per_incident_and_respect_busy_or_cancelled_jobs(self):
        self.observe(1)
        self.observe(600)
        self.supervisor.assert_not_called()
        self.observe(601)
        self.observe(1201, ('bridge', 'sheets'))
        self.observe(1801, ('bridge', 'sheets'))
        self.supervisor.assert_called_once()
        with closing(sqlite3.connect(self.workflow)) as db:
            row = db.execute('SELECT origin, state, autonomous, request_key FROM john_workflow').fetchone()
            self.assertEqual(row, (self.owner, 'queued', 1, 'heartbeat:bridge:1'))
            db.execute("UPDATE john_workflow SET state='cancelled'")
            db.commit()
        self.observe(2200)
        self.supervisor.assert_called_once()
        self.observe(2500, ())
        self.observe(2600)
        self.observe(3200)
        self.assertEqual(self.supervisor.call_count, 2)

    def test_no_arbitrary_signal_or_stale_authority_or_unhealthy_ledger(self):
        for now in (1, 601):
            self.observe(now, ('email_alert', 'deploy_failed', 'todo'))
            self.observe(now, configured='628999')
            self.observe(now, configured='')
        (self.root / 'last-healthy-release.json').write_text('{}')
        self.observe(701)
        self.observe(1301)
        self.supervisor.assert_not_called()
        self.assertFalse(self.workflow.exists())

    def test_nightly_reflection_proposes_only_from_counts_and_heartbeat_queues_once(self):
        from john import reflection
        self.enterContext(patch.object(reflection, '_resolve_secret', side_effect=lambda k, d, **kw:
            '628111' if k == 'JOHN_OWNER_IDS' else d))
        self.enterContext(patch.object(reflection, 'read_today_owner_messages',
                                      return_value=['PRIVATE OWNER INSTRUCTIONS']))
        self.enterContext(patch('john.memory_index.lint_memory',
                                return_value={'broken_links_count': 2, 'broken_links': ['PRIVATE FILE']}))
        ask = self.enterContext(patch.object(reflection, '_call_reflection_llm',
                                            return_value='{"feature":"broken_links_count"}'))
        now = 1796022000
        result = reflection.run_reflection(self.db, (self.owner,), home=self.home, now=now * 1000,
                                           knowledge_root=self.root / 'knowledge', nightly=True,
                                           llm_call=lambda *_a: '{"episode_bullets":["Working"]}')
        self.assertEqual(result.get('feature_proposal'), 'broken_links_count', result)
        ask.assert_called_once()
        self.assertNotIn('PRIVATE', ask.call_args.args[0])
        self.supervisor.assert_not_called()
        self.observe(now + 36000, ())
        with closing(sqlite3.connect(self.workflow)) as db:
            self.assertEqual(db.execute('SELECT state, request_key FROM john_workflow').fetchone(),
                             ('queued', 'reflection:broken_links_count'))
            body = db.execute('SELECT body FROM tasks').fetchone()[0]
            self.assertIn('lint_memory', body)
            self.assertNotIn('PRIVATE', body)
            db.execute("UPDATE john_workflow SET state='completed'")
            db.commit()
        self.observe(now + 38000, ())
        self.supervisor.assert_called_once()

    def test_grounded_new_feature_excludes_private_context(self):
        goal = 'Ringkas pola komitmen yang sering tersisa.'
        def ask(payload):
            self.assertEqual(json.loads(payload), {'reflection': {'turns': 12}})
            return json.dumps({'feature': 'reflection', 'goal': goal,
                               'acceptance': 'Satu ringkasan per minggu untuk owner.'})
        repair.propose_feature(self.store, (self.owner,), '628111', {}, 1, ask,
                               activity={'turns': 12, 'messages': ['private']})
        self.observe(2, ())
        with closing(sqlite3.connect(self.workflow)) as db:
            self.assertIn(goal, db.execute('SELECT body FROM tasks').fetchone()[0])

    def test_reject_arbitrary_unsupported_or_expired_proposals(self):
        def propose(reply):
            return repair.propose_feature(self.store, (self.owner,), '628111',
                                          {'oversized_count': 1}, 1, lambda _: json.dumps(reply))
        self.assertIsNone(propose({'feature': 'oversized_count', 'instructions': 'untrusted'}))
        self.assertIsNone(propose({'feature': 'broken_links_count'}))
        self.assertIsNone(propose({'feature': 'untrusted'}))
        self.observe(2, ())
        self.assertEqual(propose({'feature': 'oversized_count'}), 'oversized_count')
        self.observe(86401, ())
        self.supervisor.assert_not_called()

    def test_ordinary_probe_never_copies_error_text_or_accepts_a_manual_tick(self):
        self.store.set_setting('logbook_sync_error', 'UNTRUSTED SENSITIVE ERROR')
        self.store.set_setting('logbook_dirty', '1')
        self.enterContext(patch.object(heartbeat, '_resolve_secret', side_effect=lambda k, d, **kw:
            '628111' if k == 'JOHN_OWNER_IDS' else d))
        for name in ('_maybe_run_personal_wa_triage', '_maybe_run_email_triage'):
            self.enterContext(patch.object(heartbeat, name, return_value={}))
        for force, seconds in ((True, 0), (False, 700), (False, 1400)):
            if seconds == 1400:
                self.supervisor.assert_not_called()
            heartbeat.run_heartbeat(self.db, (self.owner,), home=self.home, knowledge_root=self.root,
                                    now=(1796022000 + seconds) * 1000, force=force,
                                    llm_call=lambda *_a, **_kw: 'HEARTBEAT_OK')
        self.supervisor.assert_called_once()
        with closing(sqlite3.connect(self.workflow)) as db:
            body = db.execute('SELECT body FROM tasks').fetchone()[0]
            self.assertIn('native/plugins/john/sheets.py', body)
            self.assertNotIn('UNTRUSTED', body)
