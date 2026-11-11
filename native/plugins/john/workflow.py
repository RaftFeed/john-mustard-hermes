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


class Workflow:
    def __init__(self, path, *, clock=time.time):
        from hermes_cli import kanban_db as board
        from hermes_cli.kanban_db_connect import connect
        self.board, self.clock = board, clock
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
        self.db.execute('INSERT OR IGNORE INTO john_workflow_notices(transition,task_id,origin,body) VALUES(?,?,?,?)',
            (key, row['task_id'], row['origin'], f"Pekerjaan {row['task_id']}: {state} / {stage}"))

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
