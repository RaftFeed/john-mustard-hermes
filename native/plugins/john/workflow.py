"""Owner technical workflow extension on the native Kanban store.

Native tasks stay blocked: its default dispatcher retries interrupted mutations.
Only the native-cron-driven John supervisor may hand off one worker at a time.
"""

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import time
import uuid
import re
import sqlite3


def display(value, limit=240):
    """Bounded data-only summaries: omit credentials, URLs and host paths."""
    from .quick_lists import plain
    text = plain(value)
    text = re.sub(r'https?://\S+|(?:[∕/](?:home|tmp|etc|var|root|mnt)/)\S*', '[redacted]', text, flags=re.I)
    text = re.sub(r'(?i)\b(?:token|password|secret|api[_ -]?key|credential)\s*[:=]\s*\S+', '[redacted]', text)
    return text[:limit]


STATE_LABELS = {'queued': 'Mengantre', 'starting': 'Menyiapkan worker', 'running': 'Dikerjakan',
                'interrupted': 'Menunggu lanjut eksplisit', 'blocked': 'Menunggu rekonsiliasi',
                'completed': 'Selesai terverifikasi', 'cancelled': 'Dibatalkan'}
STAGE_LABELS = {'queued': 'Antrean tersimpan', 'handoff': 'Menyerahkan ke worker',
                'engineering': 'Implementasi', 'preparing': 'Persiapan',
                'independent_verification': 'Verifikasi independen', 'verified': 'Hasil terverifikasi',
                'resume_authorized': 'Lanjut diizinkan', 'cancelled': 'Dibatalkan',
                'gateway_restarted': 'Restart; efek perlu diperiksa',
                'worker_stopped_wait_resume': 'Worker berhenti',
                'stagnant_stop_reconcile': 'Kemajuan terhenti', 'handoff_failed': 'Worker gagal dimulai'}


class Workflow:
    def __init__(self, path, *, clock=time.time, readonly=False):
        from hermes_cli import kanban_db as board
        from hermes_cli.kanban_db_connect import connect
        self.board, self.clock = board, clock
        self.home = Path(path).parent.parent
        if readonly:
            self.db = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)
            self.db.row_factory = sqlite3.Row
            return
        Path(path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = connect(Path(path))
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS john_workflow (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id),
                origin TEXT NOT NULL, request_key TEXT NOT NULL UNIQUE,
                state TEXT NOT NULL, stage TEXT NOT NULL DEFAULT 'queued',
                token TEXT, unit TEXT, evidence TEXT NOT NULL DEFAULT '{}',
                steering TEXT NOT NULL DEFAULT '[]', attempt INTEGER NOT NULL DEFAULT 0,
                fingerprint TEXT, stagnant INTEGER NOT NULL DEFAULT 0,
                updated REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS john_workflow_notices (
                transition TEXT PRIMARY KEY, task_id TEXT NOT NULL,
                origin TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', body TEXT NOT NULL);
        ''')

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def list(self, caller):
        caller.require_owner()
        return [self.decode(row) for row in self.db.execute(
            'SELECT * FROM john_workflow WHERE origin IN (' + ','.join('?' for _ in caller.aliases) +
            ') ORDER BY sequence', caller.aliases)]

    @staticmethod
    def decode(row):
        result = dict(row)
        for key in ('evidence', 'steering'):
            result[key] = json.loads(result[key])
        result.pop('token', None)  # Worker capability is never returned to the model.
        return result

    def owned(self, caller, ident):
        caller.require_owner()
        row = self.db.execute('SELECT * FROM john_workflow WHERE task_id=?', (ident,)).fetchone()
        if not row or row['origin'] not in caller.aliases:
            raise LookupError('Pekerjaan tidak ditemukan dalam DM ini.')
        return row

    def resolve(self, caller, ident='', title=''):
        caller.require_owner()
        if ident:
            return self.owned(caller, ident), []
        rows = self.db.execute('SELECT w.*,t.title FROM john_workflow w JOIN tasks t ON t.id=w.task_id '
            'WHERE w.origin IN (' + ','.join('?' for _ in caller.aliases) + ') ORDER BY w.sequence', caller.aliases).fetchall()
        matches = [r for r in rows if r['title'] == title] if title else [
            r for r in rows if r['state'] not in {'completed', 'cancelled'}]
        if len(matches) == 1:
            return matches[0], []
        return None, [{'id': r['task_id'], 'title': display(r['title'])} for r in matches[:20]]

    def summary(self, row, max_attempts=None):
        task = self.board.get_task(self.db, row['task_id'])
        proof = json.loads(row['evidence'])
        tests = proof.get('tests', [])
        sha = proof.get('local_sha')
        changed = (proof.get('has_change') is True and bool(proof.get('baseline_sha')) and
                   sha != proof['baseline_sha'] and proof.get('blocker') != 'no_verified_change')
        flags = {'stored': True, 'tests': bool(tests) and all(t.get('exit') == 0 for t in tests),
                 'commit': bool(sha) and changed and proof.get('dirty') is False,
                 'push': bool(sha) and changed and sha == proof.get('remote_main_sha'),
                 'deploy': proof.get('deploy_verified') is True, 'delivery': 'unknown'}
        state = row['state']
        if max_attempts is None:
            from .workflow_supervisor import policy
            max_attempts = policy(self.home)['max_attempts']
        capped = row['attempt'] >= max_attempts
        uncertain = proof.get('uncertain_effects', True)
        blockers = {'uncommitted_changes': 'Perubahan belum di-commit',
                    'verification_tests_failed': 'Tes belum lulus', 'main_not_pushed': 'Main belum di-push',
                    'official_deploy_not_verified': 'Deploy resmi belum terverifikasi',
                    'no_verified_change': 'Belum ada perubahan terverifikasi'}
        blocker = blockers.get(proof.get('blocker'), '')
        if state in {'blocked', 'interrupted'} and not blocker:
            blocker = 'Efek perlu direkonsiliasi operator' if uncertain else 'Menunggu resume eksplisit owner'
        if state in {'blocked', 'interrupted'} and capped:
            blocker = 'Batas percobaan tercapai; owner perlu memutuskan scope baru'
        next_action = ('Operator periksa efek dan pastikan worker berhenti' if uncertain else 'Owner dapat meminta resume') if state in {'blocked', 'interrupted'} else {
            'queued': 'Tunggu supervisor; antrean serial', 'starting': 'Tunggu handoff worker',
            'running': 'Pantau status atau beri arahan pada ID ini', 'completed': 'Hasil terverifikasi; penerimaan WhatsApp belum terbukti',
            'cancelled': 'Tidak dilanjutkan'}.get(state, 'Periksa status')
        if state in {'blocked', 'interrupted'} and capped:
            next_action = 'Rekonsiliasi efek lalu tentukan scope baru bersama owner'
        if proof.get('supervisor_active') is False:
            blocker = 'Pekerjaan tersimpan; supervisor belum aktif'
            next_action = 'Operator periksa dan pulihkan supervisor; jangan buat pekerjaan duplikat'
        return {'task_id': row['task_id'], 'title': display(task.title), 'goal': display(task.body, 600),
                'state': state, 'state_label': STATE_LABELS.get(state, 'Perlu diperiksa'),
                'stage': row['stage'] if row['stage'] in STAGE_LABELS else 'engineering',
                'stage_label': STAGE_LABELS.get(row['stage'], 'Pemeriksaan worker'),
                'evidence': flags, 'blocker': blocker, 'next_action': next_action,
                'attempts': row['attempt'], 'max_attempts': max_attempts,
                'supervisor_active': proof.get('supervisor_active'),
                'can_resume': state in {'blocked', 'interrupted'} and not uncertain and not capped,
                'steering': [display(s, 240) for s in json.loads(row['steering'])[-3:]]}

    def status(self, caller, recent=False, max_attempts=None):
        caller.require_owner()
        rows = self.db.execute('SELECT * FROM john_workflow WHERE origin IN (' +
            ','.join('?' for _ in caller.aliases) + ')' +
            ('' if recent else " AND state NOT IN ('completed','cancelled')") +
            (' ORDER BY sequence DESC LIMIT 20' if recent else ' ORDER BY sequence LIMIT 20'), caller.aliases).fetchall()
        return [self.summary(row, max_attempts) for row in (reversed(rows) if recent else rows)]

    def enqueue(self, caller, request_key, title, body):
        caller.require_owner()
        if (not all(isinstance(item, str) for item in (request_key, title, body)) or
                not request_key or len(request_key) > 256 or not title.strip() or
                len(title) > 240 or not body.strip() or len(body) > 24000):
            raise ValueError('Permintaan pekerjaan tidak valid.')
        # Native create_task has a pre-transaction idempotency lookup; serialize
        # that lookup and our extension insert under its supported outer txn.
        with self.transaction():
            existing = self.db.execute('SELECT task_id FROM john_workflow WHERE request_key=?',
                                       (request_key,)).fetchone()
            if existing:
                return self.decode(self.owned(caller, existing['task_id']))
            ident = self.board.create_task(self.db, title=title, body=body,
                initial_status='blocked', created_by='john-owner-workflow',
                idempotency_key='john:' + request_key, workspace_kind='scratch')
            self.db.execute('INSERT INTO john_workflow(task_id,origin,request_key,state,updated) VALUES(?,?,?,?,?)',
                            (ident, caller.chat_id, request_key, 'queued', self.clock()))
        return self.decode(self.owned(caller, ident))

    def notice(self, row, state, stage):
        key = f"{row['task_id']}:{row['attempt']}:{state}:{stage}"
        current = self.db.execute('SELECT * FROM john_workflow WHERE task_id=?', (row['task_id'],)).fetchone()
        status = self.summary(current)
        flags = status['evidence']
        verified = ', '.join(label for k, label in [('stored', 'tersimpan'), ('tests', 'tes lulus'),
            ('commit', 'commit'), ('push', 'push main'), ('deploy', 'deploy resmi')] if flags[k])
        body = (f"{status['title']} ({row['task_id']}): {status['state_label']} / {status['stage_label']}. "
                f"Bukti: {verified}. {status['blocker']} {status['next_action']}. Penerimaan WhatsApp belum diketahui.")
        self.db.execute('INSERT OR IGNORE INTO john_workflow_notices(transition,task_id,origin,body) VALUES(?,?,?,?)',
            (key, row['task_id'], row['origin'], body))

    def transition(self, row, state, stage):
        self.db.execute('UPDATE john_workflow SET state=?,stage=?,updated=? WHERE task_id=?',
                        (state, stage, self.clock(), row['task_id']))
        self.notice(row, state, stage)

    def control(self, caller, ident, action, text='', *, max_attempts=2):
        with self.transaction():
            row = self.owned(caller, ident)
            if action == 'steer':
                if row['state'] in {'completed', 'cancelled'} or not text.strip() or len(text) > 8000:
                    raise ValueError('Arahan tidak valid untuk pekerjaan ini.')
                messages = json.loads(row['steering'])
                if text not in messages:
                    messages.append(text)
                if len(messages) > 32:
                    raise ValueError('Terlalu banyak arahan; perlu rekonsiliasi worker.')
                self.db.execute('UPDATE john_workflow SET steering=? WHERE task_id=?', (json.dumps(messages), ident))
            elif action == 'resume':
                if row['state'] not in {'interrupted', 'blocked'}:
                    raise ValueError('Pekerjaan tidak menunggu lanjut.')
                if row['attempt'] >= max_attempts:
                    raise ValueError('Batas percobaan tercapai; perlu keputusan owner untuk scope baru.')
                if json.loads(row['evidence']).get('uncertain_effects', True):
                    raise ValueError('Efek belum direkonsiliasi; jangan ulangi mutasi.')
                self.transition(row, 'queued', 'resume_authorized')
            elif action == 'cancel':
                if row['state'] in {'starting', 'running'}:
                    raise ValueError('Hentikan dan rekonsiliasi worker sebelum batal.')
                if row['unit'] and not json.loads(row['evidence']).get('worker_stopped'):
                    raise ValueError('Buktikan worker berhenti sebelum membatalkan antrean.')
                self.transition(row, 'cancelled', 'cancelled')
            else:
                raise ValueError('Kontrol pekerjaan tidak valid.')
        return self.decode(self.owned(caller, ident))

    def claim(self):
        """Head is barrier, including interrupted/blocked. Never skip it."""
        with self.transaction():
            row = self.db.execute("SELECT * FROM john_workflow WHERE state NOT IN ('completed','cancelled') ORDER BY sequence LIMIT 1").fetchone()
            if row is None or row['state'] != 'queued':
                return None
            token = uuid.uuid4().hex
            self.db.execute('UPDATE john_workflow SET token=?,attempt=attempt+1 WHERE task_id=?', (token, row['task_id']))
            self.transition(row, 'starting', 'handoff')
            claimed = dict(self.db.execute('SELECT * FROM john_workflow WHERE task_id=?', (row['task_id'],)).fetchone())
            return claimed

    def observe(self, ident, token, evidence, *, alive, max_attempts, stagnant_limit):
        """Evidence is operator-read receipt, never a chat-supplied success flag."""
        with self.transaction():
            row = self.db.execute('SELECT * FROM john_workflow WHERE task_id=? AND token=?', (ident, token)).fetchone()
            if not row or row['state'] not in {'starting', 'running'}:
                raise ValueError('Worker capability stale.')
            fingerprint = hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()
            stale = row['stagnant'] + 1 if fingerprint == row['fingerprint'] else 0
            self.db.execute('UPDATE john_workflow SET evidence=?,fingerprint=?,stagnant=? WHERE task_id=?',
                            (json.dumps(evidence), fingerprint, stale, ident))
            if not alive:
                # Even a receipt after commit/push cannot restart itself. A later
                # explicit resume sees reconciled effects and preserves SHA proof.
                self.transition(row, 'interrupted', 'worker_stopped_wait_resume')
            elif stale >= stagnant_limit:
                self.transition(row, 'blocked', 'stagnant_stop_reconcile')
            else:
                self.transition(row, 'running', evidence.get('stage', 'engineering'))
        return stale >= stagnant_limit or not alive

    def finish(self, ident, evidence):
        """Operator verification is required; worker prose cannot finish a job."""
        with self.transaction():
            row = self.db.execute('SELECT * FROM john_workflow WHERE task_id=?', (ident,)).fetchone()
            if not row or row['state'] not in {'interrupted', 'blocked'}:
                raise ValueError('Completion requires stopped worker.')
            if evidence.get('uncertain_effects', True) or not evidence.get('acceptance_verified'):
                raise ValueError('Acceptance evidence incomplete.')
            self.db.execute('UPDATE john_workflow SET evidence=? WHERE task_id=?', (json.dumps(evidence), ident))
            self.transition(row, 'completed', 'verified')

    def supervisor_setup(self, caller, ident, active):
        """Persist scheduler setup outcome into evidence; never overwrites concurrent progress."""
        with self.transaction():
            row = self.owned(caller, ident)
            existing = json.loads(row['evidence'])
            existing['supervisor_active'] = active
            self.db.execute('UPDATE john_workflow SET evidence=? WHERE task_id=?',
                            (json.dumps(existing), ident))

    def reconcile(self, ident, evidence):
        """Operator-only after worker is proven stopped; never exposed as model tool."""
        with self.transaction():
            row = self.db.execute('SELECT * FROM john_workflow WHERE task_id=?', (ident,)).fetchone()
            if not row or row['state'] not in {'interrupted', 'blocked'}:
                raise ValueError('Reconcile requires stopped workflow.')
            self.db.execute('UPDATE john_workflow SET evidence=? WHERE task_id=?', (json.dumps(evidence), ident))

    def take_notices(self, origin):
        # Claim BEFORE native delivery. Crash/uncertain send stays claimed, not
        # replayed. Connected health is never a delivery receipt.
        with self.transaction():
            rows = self.db.execute("SELECT * FROM john_workflow_notices WHERE origin=? AND state='pending' ORDER BY rowid", (origin,)).fetchall()
            for row in rows:
                self.db.execute("UPDATE john_workflow_notices SET state='claimed' WHERE transition=?", (row['transition'],))
            return [dict(row) for row in rows]
