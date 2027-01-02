"""Owner technical workflow extension on the native Kanban store.

Native tasks stay blocked: its default dispatcher retries interrupted mutations.
Only the native-cron-driven John supervisor may hand off one worker at a time.
"""

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import tempfile
import time
import uuid
import re
import sqlite3


PLAN_LIMIT = 256 * 1024


def save_markdown(target, data):
    stream = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def display(value, limit=240):
    """Bounded data-only summaries: omit credentials, URLs and host paths."""
    from .quick_lists import plain
    text = plain(value)
    text = re.sub(r'https?://\S+|(?:[∕/](?:home|tmp|etc|var|root|mnt)/)\S*', '[redacted]', text, flags=re.I)
    text = re.sub(r'(?i)\b(?:token|password|secret|api[_ -]?key|credential)\s*[:=]\s*\S+', '[redacted]', text)
    return text[:limit]


STATE_LABELS = {'queued': 'Mengantre', 'starting': 'Menyiapkan worker', 'running': 'Dikerjakan',
                'judging': 'Diaudit judge',
                'interrupted': 'Menunggu lanjut eksplisit', 'blocked': 'Menunggu rekonsiliasi',
                'awaiting_plan': 'Menunggu persetujuan rencana',
                'awaiting_approval': 'Menunggu persetujuan', 'approved': 'Disetujui',
                'publishing': 'Menerbitkan ke main', 'deploying': 'Menunggu deploy resmi',
                'completed': 'Selesai terverifikasi', 'cancelled': 'Dibatalkan'}
PLAN_FAILURES = {
    'plan_worker_failed': 'Worker perencanaan gagal',
    'plan_output_missing': 'Worker belum mengembalikan rencana',
    'plan_output_invalid': 'Format rencana tidak valid',
    'plan_stale': 'Arahan berubah saat rencana disusun',
    'plan_workspace_changed': 'Isi repo berubah atau tidak bisa diverifikasi',
    'plan_artifact_failed': 'Rencana gagal disimpan',
}
STAGE_LABELS = {**PLAN_FAILURES, 'plan_ready': 'Rencana siap ditinjau', 'planning': 'Menyusun rencana',
                'autonomous': 'Antrean otomatis', 'john_audited': 'Lulus audit John',
                'audit_revision': 'John meminta revisi', 'audit_unavailable': 'Audit John belum tersedia',
                'audit_retry_pending': 'Menunggu tes dan audit ulang',
                'audit_rejected': 'Kandidat ditolak John', 'audit_stale': 'Arahan berubah saat audit',
                'queued': 'Antrean tersimpan', 'handoff': 'Menyerahkan ke worker',
                'review': 'Kandidat lulus tes', 'approved': 'Izin sekali pakai',
                'publishing': 'Izin telah dipakai', 'deploying': 'Push terverifikasi',
                'approval_invalid': 'Persetujuan sudah tidak berlaku',
                'publish_failed': 'Push belum terverifikasi',
                'rebase_conflict': 'Bentrok dengan perubahan baru di main',
                'network_retry_pending': 'Menunggu pemeriksaan jaringan ulang',
                'network_recovered': 'Menunggu pemeriksaan ulang sebelum push',
                'retest_pending': 'Menunggu main terbaru live sebelum dites ulang',
                'deploy_failed': 'Deploy belum terverifikasi',
                'revision': 'Revisi diminta', 'plan_review': 'Rencana siap ditinjau',
                'plan_approved': 'Rencana disetujui', 'auto_approved': 'Sesuai rencana yang disetujui',
                'judge_failed': 'Proses judge gagal', 'judge_review': 'Audit independen', 'judge_revision': 'Revisi dari judge',
                'judge_approved': 'Lulus audit judge', 'judge_exhausted': 'Batas ronde judge tercapai',
                'engineering': 'Implementasi', 'preparing': 'Persiapan',
                'independent_verification': 'Verifikasi independen', 'verified': 'Hasil terverifikasi',
                'resume_authorized': 'Lanjut diizinkan', 'auto_resumed': 'Dilanjutkan otomatis', 'cancelled': 'Dibatalkan',
                'auto_closed': 'Ditutup otomatis karena mentok',
                'gateway_restarted': 'Restart; efek perlu diperiksa',
                'worker_stopped_wait_resume': 'Worker berhenti',
                'stagnant_stop_reconcile': 'Kemajuan terhenti', 'handoff_failed': 'Worker gagal dimulai'}


AUDIT_STAGE = 'audit_retry_pending'
AUDIT_PROBLEMS = {'verifier': 'Tes belum bisa dijalankan', 'unauditable': 'Ada berkas yang tidak bisa diaudit'}
APPROVAL_SECONDS = 24 * 60 * 60
PLAN_SECTIONS = ('tujuan', 'contoh gagal', 'hasil yang diharapkan', 'dipertahankan',
                 'berkas', 'langkah', 'tes penerimaan', 'risiko')


class PlanRejected(ValueError):
    """The plan cannot run unattended; `problems` says why, before any worker starts."""

    def __init__(self, problems):
        super().__init__('Rencana ditolak.')
        self.problems = problems


def scope_paths(text):
    """One repo path per line; tolerate bullets and backticks."""
    return [re.sub(r'^[-*]\s+', '', line.strip()).strip('`') for line in text.splitlines() if line.strip()]


def plan_problems(text, paths, root, *, autonomous=False):
    from .workflow_scope import check_scope
    headings = [re.sub(r'^#+\s*', '', line).strip().lower() for line in text.splitlines() if line.startswith('#')]
    missing = [name for name in PLAN_SECTIONS if not any(h.startswith(name) for h in headings)]
    problems = [{'path': '', 'reason': 'rencana kurang bagian: ' + ', '.join(missing)}] if missing else []
    if not 400 <= len(text) <= 12000:
        problems.append({'path': '', 'reason': 'panjang rencana harus 400-12000 karakter'})
    return problems + check_scope(paths, root, autonomous=autonomous)


def text_sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def tests_passed(tests):
    return isinstance(tests, list) and bool(tests) and all(
        isinstance(t, dict) and type(t.get('exit')) is int and t['exit'] == 0 for t in tests)


def audit_only(row, proof):
    """The worker finished safely. Only the tests and John's audit are left to run."""
    if (row['state'] != 'blocked' or proof.get('uncertain_effects') is not False
            or proof.get('worker_stopped') is not True):
        return False
    if row['stage'] == 'worker_exit_verifying':  # The supervisor itself was interrupted.
        return proof.get('candidate_verified') is True or (
            row['repo_mode'] == 'vps_repo' and not proof.get('blocker'))
    return row['stage'] in (AUDIT_STAGE, 'audit_unavailable')


def candidate_ready(proof):
    sha, base = proof.get('local_sha'), proof.get('baseline_sha')
    return (proof.get('candidate_verified') is True and proof.get('worker_stopped') is True and
            proof.get('uncertain_effects') is False and proof.get('dirty') is False and
            proof.get('has_change') is True and sha != base == proof.get('remote_main_sha') and
            all(isinstance(s, str) and re.fullmatch('[a-f0-9]{40}', s) for s in (sha, base)) and
            isinstance(proof.get('files'), list) and bool(proof['files']) and
            all(isinstance(path, str) and path.strip() for path in proof['files']) and
            tests_passed(proof.get('tests')))


def approval_binding(row, proof):
    fields = (row['origin'], row['task_id'], row['token'], row['steering'],
              proof.get('local_sha'), proof.get('baseline_sha'))
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


class Workflow:
    def __init__(self, path, *, clock=time.time, readonly=False):
        from hermes_cli import kanban_db as board
        from hermes_cli.kanban_db_connect import connect
        self.board, self.clock = board, clock
        db_path = Path(path)
        self.home = db_path.parent.parent if db_path.parent.name == 'runtime' else db_path.parent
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
                updated REAL NOT NULL,
                judge INTEGER NOT NULL DEFAULT 0,
                judge_round INTEGER NOT NULL DEFAULT 0,
                judge_findings TEXT NOT NULL DEFAULT '[]',
                job_mode TEXT NOT NULL DEFAULT 'implement',
                repo_mode TEXT NOT NULL DEFAULT 'john_self',
                repo_path TEXT NOT NULL DEFAULT '',
                repo_key TEXT NOT NULL DEFAULT 'john_self',
                test_cmd TEXT NOT NULL DEFAULT '',
                engine TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS john_workflow_notices (
                transition TEXT PRIMARY KEY, task_id TEXT NOT NULL,
                origin TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS john_workflow_approvals (
                binding TEXT PRIMARY KEY, expires REAL NOT NULL, message_hash TEXT UNIQUE);
            CREATE TABLE IF NOT EXISTS john_workflow_plans (
                task_id TEXT PRIMARY KEY REFERENCES tasks(id), plan TEXT NOT NULL, scope TEXT NOT NULL,
                sha TEXT NOT NULL, steer_sha TEXT NOT NULL, approved_hash TEXT UNIQUE,
                created REAL NOT NULL,
                judge INTEGER NOT NULL DEFAULT 0);
        ''')
        self._migrate_workflow_columns()

    def _migrate_judge_columns(self):
        self._migrate_workflow_columns()

    def _migrate_workflow_columns(self):
        existing_wf = {row['name'] for row in self.db.execute('PRAGMA table_info(john_workflow)')}
        for name, ddl in (
            ('judge', 'INTEGER NOT NULL DEFAULT 0'),
            ('autonomous', 'INTEGER NOT NULL DEFAULT 0'),
            ('judge_round', 'INTEGER NOT NULL DEFAULT 0'),
            ('judge_findings', "TEXT NOT NULL DEFAULT '[]'"),
            ('origin_platform', "TEXT NOT NULL DEFAULT ''"),
            ('job_mode', "TEXT NOT NULL DEFAULT 'implement'"),
            ('repo_mode', "TEXT NOT NULL DEFAULT 'john_self'"),
            ('repo_path', "TEXT NOT NULL DEFAULT ''"),
            ('repo_key', "TEXT NOT NULL DEFAULT 'john_self'"),
            ('test_cmd', "TEXT NOT NULL DEFAULT ''"),
            ('engine', "TEXT NOT NULL DEFAULT ''"),
            ('auto_continue', 'INTEGER NOT NULL DEFAULT 0'),
            ('auto_resumed', 'INTEGER NOT NULL DEFAULT 0'),
            ('audit_retries', 'INTEGER NOT NULL DEFAULT 0'),
        ):
            if name not in existing_wf:
                self.db.execute(f'ALTER TABLE john_workflow ADD COLUMN {name} {ddl}')
        existing_plans = {row['name'] for row in self.db.execute('PRAGMA table_info(john_workflow_plans)')}
        if 'judge' not in existing_plans:
            self.db.execute('ALTER TABLE john_workflow_plans ADD COLUMN judge INTEGER NOT NULL DEFAULT 0')
        self.db.commit()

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
        from .workflow_scope import review_paths
        task = self.board.get_task(self.db, row['task_id'])
        proof = json.loads(row['evidence'])
        tests = proof.get('tests', [])
        sha = proof.get('local_sha')
        changed = (proof.get('has_change') is True and bool(proof.get('baseline_sha')) and
                   sha != proof['baseline_sha'] and proof.get('blocker') != 'no_verified_change')
        flags = {'stored': True, 'tests': tests_passed(tests),
                 'commit': bool(sha) and changed and proof.get('dirty') is False,
                 'push': bool(sha) and changed and sha == proof.get('remote_main_sha'),
                 'deploy': proof.get('deploy_verified') is True, 'delivery': 'unknown'}
        state = row['state']
        if max_attempts is None:
            from .workflow_supervisor import policy
            settings = policy(self.home)
            max_attempts = settings['max_attempts']
            if 'judge' in row.keys() and row['judge']:
                max_attempts = max(max_attempts, int(settings.get('judge_max_rounds', 4)))
        rechecking = audit_only(row, proof)
        # A recheck costs no worker attempt, so the attempt limit does not apply.
        capped = row['attempt'] >= max_attempts and not rechecking
        uncertain = proof.get('uncertain_effects', True)
        blockers = {'uncommitted_changes': 'Perubahan belum di-commit',
                    'verification_tests_failed': 'Tes belum lulus', 'main_not_pushed': 'Main belum di-push',
                    'official_deploy_not_verified': 'Deploy resmi belum terverifikasi',
                    'no_verified_change': 'Belum ada perubahan terverifikasi'}
        blocker = proof.get('validation_error') or blockers.get(proof.get('blocker'), '')
        if state in {'awaiting_approval', 'approved', 'publishing', 'deploying', 'completed'} or (
                proof.get('candidate_verified') and proof.get('blocker') == 'main_not_pushed'):
            blocker = ''
        if row['stage'] in {'audit_stale', 'audit_rejected', 'audit_unavailable', AUDIT_STAGE}:
            blocker = STAGE_LABELS[row['stage']]
        if row['stage'] == 'audit_unavailable':
            blocker = AUDIT_PROBLEMS.get(proof.get('audit_problem'), blocker)
        if row['stage'] == 'auto_closed' and not blocker:
            blocker = STAGE_LABELS.get(proof.get('closed_from'), '')
        if state in {'blocked', 'interrupted'} and not blocker:
            blocker = 'Efek perlu direkonsiliasi operator' if uncertain else 'Menunggu resume eksplisit owner'
        if state in {'blocked', 'interrupted'} and capped:
            blocker = 'Batas percobaan tercapai; owner perlu memutuskan scope baru'
        next_action = ('Operator periksa efek dan pastikan worker berhenti' if uncertain else 'Owner dapat meminta resume') if state in {'blocked', 'interrupted'} else {
            'queued': 'Tunggu supervisor; antrean serial', 'starting': 'Tunggu handoff worker',
            'judging': 'Tunggu hasil audit independen judge',
            'approved': 'Menunggu pemeriksaan ulang SHA sebelum push',
            'publishing': 'Tunggu verifikasi main, jangan ulangi push',
            'deploying': 'Tunggu GitHub Actions dan pemeriksaan layanan',
            'running': 'Pantau status atau beri arahan pada ID ini', 'completed': 'Hasil terverifikasi; penerimaan WhatsApp belum terbukti',
            'cancelled': 'Tidak dilanjutkan'}.get(state, 'Periksa status')
        if state in {'blocked', 'interrupted'} and capped:
            next_action = 'Rekonsiliasi efek lalu tentukan scope baru bersama owner'
        if rechecking:
            next_action = ('Tunggu supervisor mengulang tes dan audit secara otomatis' if row['stage'] == AUDIT_STAGE
                           else 'Owner dapat meminta resume; hanya tes dan audit yang diulang')
        review = {}
        if state == 'awaiting_approval':
            ident = row['task_id']
            files = proof['files']
            review = {'files': [display(path, 120) for path in files[:12]], 'file_count': len(files),
                      'checks_passed': len(tests), 'sha12': sha[:12],
                      'test_summary': ', '.join(f"{name} {test['count']}" for name, test in
                          zip(('Node lulus', 'Hermes dijalankan'), tests) if type(test.get('count')) is int),
                      'risk': 'Push ke main memicu deploy dan restart John. Perilaku WhatsApp belum diuji langsung.'}
            repo_root = Path(__file__).resolve().parents[3]
            core = review_paths(files, repo_root)
            if proof.get('modified_tests'):
                core = sorted(set(core) | set(proof['modified_tests']))
            if core:
                review['risk'] = ('Menyentuh kode inti (' + ', '.join(path.rsplit('/', 1)[-1] for path in core) +
                                  '), jadi wajib ditinjau. ' + review['risk'])
            if self.clock() < row['updated'] + APPROVAL_SECONDS:
                next_action = f"Kirim satu perintah dalam 24 jam sejak penawaran.\nsetujui {ident} {sha[:12]}"
            else:
                blocker = 'Waktu persetujuan habis'
                next_action = 'Minta verifikasi ulang'
            next_action += f"\nrevisi {ident} <catatan>\nbatal {ident}"
        plan = self._plan(row['task_id']) if state == 'awaiting_plan' else None
        keys = row.keys()
        repo_mode = row['repo_mode'] if 'repo_mode' in keys else 'john_self'
        repo_path = row['repo_path'] if 'repo_path' in keys else ''
        repo_key = row['repo_key'] if 'repo_key' in keys else 'john_self'
        test_cmd = row['test_cmd'] if 'test_cmd' in keys else ''
        engine = row['engine'] if 'engine' in keys else ''
        repo_name = Path(repo_path).name if (repo_mode == 'vps_repo' and repo_path) else 'john-mustard-hermes'
        if plan:
            ident = row['task_id']
            planned = json.loads(plan['scope'])
            repo_root = Path(__file__).resolve().parents[3]
            core_files = [] if repo_mode == 'vps_repo' else review_paths(planned, repo_root)
            review = {'plan_sha12': plan['sha'][:12], 'plan_files': planned[:12],
                      'core_files': core_files}
            next_action = (f"Tinjau rencana, lalu kirim satu perintah.\nacc {ident} {plan['sha'][:12]}\n"
                           f"revisi {ident} <catatan>\nbatal {ident}")
            if review['core_files']:
                next_action += ('\nRencana ini menyentuh area Tier 2/kode inti. Setelah tes lulus, kandidat tetap menunggu '
                                'setujui <id> <sha> dari owner sebelum terbit.')
        if state == 'queued':
            try:
                if 'repo_key' in keys:
                    earlier = self.db.execute(
                        "SELECT task_id, state FROM john_workflow "
                        "WHERE repo_key=? AND sequence<? AND state IN ('blocked','interrupted') "
                        "ORDER BY sequence LIMIT 1",
                        (repo_key, row['sequence']),
                    ).fetchone()
                else:
                    earlier = self.db.execute(
                        "SELECT task_id, state FROM john_workflow "
                        "WHERE sequence<? AND state IN ('blocked','interrupted') "
                        "ORDER BY sequence LIMIT 1",
                        (row['sequence'],),
                    ).fetchone()
            except sqlite3.OperationalError:
                earlier = None
            if earlier:
                blocker = (
                    f"Antrean tertahan di belakang {earlier['task_id']} "
                    f"({STATE_LABELS.get(earlier['state'], earlier['state'])})"
                )
                next_action = (
                    f"Selesaikan/batalkan {earlier['task_id']} dulu "
                    f"(batal {earlier['task_id']} atau resume {earlier['task_id']})"
                )
        pending_network = row['stage'] == 'network_retry_pending'
        if row['stage'] in PLAN_FAILURES:
            blocker = PLAN_FAILURES[row['stage']]
        if row['stage'] == 'plan_ready' and state == 'completed':
            review['plan_sha256'] = proof.get('plan_sha256')
            review['plan_continued'] = bool(self.db.execute(
                'SELECT 1 FROM john_workflow WHERE request_key=?', ('plan:' + row['task_id'],)).fetchone())
            if 'origin_platform' in row.keys() and row['origin_platform'] == 'whatsapp':
                receipt = self.db.execute(
                    'SELECT state FROM john_workflow_notices WHERE transition=?',
                    (f"{row['task_id']}:{row['attempt']}:completed:plan_ready",)).fetchone()
                review['plan_delivery'] = receipt[0] if receipt else 'pending'
                next_action = 'Supervisor menangani lampiran .md. Tunggu persetujuan sebelum implementasi'
            else:
                next_action = 'Kirim lampiran .md ke owner dan tunggu persetujuan sebelum implementasi'
            if review['plan_continued']:
                next_action = 'Implementasi sudah masuk antrean. Jangan buat pekerjaan duplikat'
        if pending_network:
            blocker = 'Gangguan koneksi ke repo'
            next_action = 'Tunggu supervisor mencoba lagi secara otomatis'
        if proof.get('supervisor_active') is False:
            blocker = 'Pekerjaan tersimpan; supervisor belum aktif'
            next_action = 'Operator periksa dan pulihkan supervisor; jangan buat pekerjaan duplikat'
        raw_findings = row['judge_findings'] if 'judge_findings' in keys else '[]'
        try:
            findings = json.loads(raw_findings) if raw_findings else []
        except (ValueError, TypeError):
            findings = []
        return {**review, 'task_id': row['task_id'], 'title': display(task.title), 'goal': display(task.body, 600),
                'state': state, 'state_label': STATE_LABELS.get(state, 'Perlu diperiksa'),
                'stage': row['stage'] if row['stage'] in STAGE_LABELS else 'engineering',
                'stage_label': STAGE_LABELS.get(row['stage'], 'Pemeriksaan worker'),
                'evidence': flags, 'blocker': blocker, 'next_action': next_action,
                'attempts': row['attempt'], 'max_attempts': max_attempts,
                'updated': time.strftime('%Y-%m-%d %H:%M WIB', time.gmtime(row['updated'] + 7 * 3600)),
                'supervisor_active': proof.get('supervisor_active'),
                'job_mode': row['job_mode'] if 'job_mode' in keys else 'implement',
                'repo_mode': repo_mode, 'repo_path': repo_path, 'repo_name': repo_name,
                'test_cmd': test_cmd, 'engine': engine,
                'judge': bool(row['judge']) if 'judge' in keys else False,
                'judge_round': int(row['judge_round']) if 'judge_round' in keys else 0,
                'judge_findings': findings,
                'autonomous': bool(row['autonomous']) if 'autonomous' in keys else False,
                'john_audit': {key: proof['john_audit'][key] for key in ('approved', 'digest', 'model', 'summary', 'lesson', 'ui_summary')
                               if key in (proof.get('john_audit') or {})},
                'skills_used': proof.get('skills_used', []), 'ui_check': proof.get('ui_check'),
                'auto_resumed': bool(row['auto_resumed']) if 'auto_resumed' in keys else False,
                'can_resume': state in {'blocked', 'interrupted'} and not uncertain and not capped and not pending_network
                              and row['stage'] not in (AUDIT_STAGE, 'validation_forbidden', 'validation_exhausted'),
                'steering': [display(s, 240) for s in json.loads(row['steering'])[-3:]]}

    def status(self, caller, recent=False, max_attempts=None):
        caller.require_owner()
        rows = self.db.execute('SELECT * FROM john_workflow WHERE origin IN (' +
            ','.join('?' for _ in caller.aliases) + ')' +
            ('' if recent else " AND state NOT IN ('completed','cancelled')") +
            (' ORDER BY sequence DESC LIMIT 20' if recent else ' ORDER BY sequence LIMIT 20'), caller.aliases).fetchall()
        return [self.summary(row, max_attempts) for row in (reversed(rows) if recent else rows)]

    def _install_root(self):
        try:
            resolved = self.home.resolve()
        except OSError:
            return None
        if resolved.name == 'owner' and resolved.parent.name == 'profiles' and len(resolved.parents) >= 3:
            return resolved.parents[2]
        return None

    def enqueue(self, caller, request_key, title, body, *, judge=False, job_mode='implement', origin_platform='',
                repo_mode='john_self', repo_path='', test_cmd='', engine='', allowed_roots=None, autonomous=False,
                auto_continue=False):
        from .workflow_repo import repo_key_for, validate_test_cmd, validate_vps_repo
        caller.require_owner()
        if (not all(isinstance(item, str) for item in (request_key, title, body, repo_mode, repo_path, test_cmd, engine)) or
                not request_key or len(request_key) > 256 or not title.strip() or
                len(title) > 240 or not body.strip() or len(body) > 24000 or
                job_mode not in ('implement', 'plan-only') or
                (job_mode == 'plan-only' and (judge or test_cmd.strip())) or
                not isinstance(judge, bool) or
                repo_mode not in {'john_self', 'vps_repo'} or
                engine not in {'', 'codex', 'agy', 'opencode'}):
            raise ValueError('Permintaan pekerjaan tidak valid.')
        if repo_mode == 'vps_repo':
            resolved_path = str(validate_vps_repo(
                repo_path, home=self.home, allowed_roots=allowed_roots,
                install_root=self._install_root(),
            ))
            clean_test_cmd = validate_test_cmd(test_cmd)
            repo_key = repo_key_for('vps_repo', resolved_path)
        else:
            if repo_path.strip():
                raise ValueError("repo_path hanya untuk repo_mode='vps_repo'.")
            resolved_path = ''
            clean_test_cmd = ''
            repo_key = 'john_self'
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
            self.db.execute(
                'INSERT INTO john_workflow'
                '(task_id,origin,request_key,state,updated,judge,repo_mode,repo_path,repo_key,test_cmd,engine,autonomous,job_mode,origin_platform,'
                'auto_continue) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (ident, caller.chat_id, request_key, 'queued', self.clock(), 1 if judge else 0,
                 repo_mode, resolved_path, repo_key, clean_test_cmd, engine, int(autonomous), job_mode, origin_platform,
                 int(auto_continue)),
            )
        return self.decode(self.owned(caller, ident))

    def plan(self, caller, request_key, title, text, scope, ident='', *, judge=False,
             repo_mode='john_self', repo_path='', test_cmd='', engine='', allowed_roots=None, autonomous=False):
        """Persist an autonomous plan or wait for `approve_plan`."""
        from .workflow_repo import repo_key_for, validate_test_cmd, validate_vps_repo
        caller.require_owner()
        if (not all(isinstance(item, str) for item in (request_key, title, text, scope, repo_mode, repo_path, test_cmd, engine)) or
                not title.strip() or len(title) > 240 or not text.strip() or
                not isinstance(judge, bool) or
                repo_mode not in {'john_self', 'vps_repo'} or
                engine not in {'', 'codex', 'agy', 'opencode'}):
            raise ValueError('Rencana tidak valid.')
        if repo_mode == 'vps_repo':
            resolved_path = str(validate_vps_repo(
                repo_path, home=self.home, allowed_roots=allowed_roots,
                install_root=self._install_root(),
            ))
            clean_test_cmd = validate_test_cmd(test_cmd)
            repo_key = repo_key_for('vps_repo', resolved_path)
            if not 40 <= len(text) <= 12000:
                raise PlanRejected([{'path': '', 'reason': 'panjang rencana harus 40-12000 karakter'}])
            paths = scope_paths(scope) if scope.strip() else []
        else:
            if repo_path.strip():
                raise ValueError("repo_path hanya untuk repo_mode='vps_repo'.")
            resolved_path = ''
            clean_test_cmd = ''
            repo_key = 'john_self'
            paths = scope_paths(scope)
            problems = plan_problems(text, paths, Path(__file__).resolve().parents[3], autonomous=autonomous)
            if problems:
                raise PlanRejected(problems)
        judge_flag = 1 if judge else 0
        with self.transaction():
            if ident:
                row = self.owned(caller, ident)
                if row['state'] != 'awaiting_plan':
                    raise ValueError('Rencana hanya bisa diganti sebelum disetujui.')
                self.db.execute('UPDATE tasks SET title=?, body=? WHERE id=?', (title, text, ident))
                self.db.execute(
                    'UPDATE john_workflow SET judge=?, repo_mode=?, repo_path=?, repo_key=?, test_cmd=?, engine=? '
                    'WHERE task_id=?',
                    (judge_flag, repo_mode, resolved_path, repo_key, clean_test_cmd, engine, ident),
                )
            else:
                existing = self.db.execute('SELECT task_id FROM john_workflow WHERE request_key=?',
                                           (request_key,)).fetchone()
                if existing:
                    return self.decode(self.owned(caller, existing['task_id']))
                ident = self.board.create_task(self.db, title=title, body=text,
                    initial_status='blocked', created_by='john-owner-workflow',
                    idempotency_key='john:' + request_key, workspace_kind='scratch')
                self.db.execute(
                    'INSERT INTO john_workflow'
                    '(task_id,origin,request_key,state,stage,updated,judge,repo_mode,repo_path,repo_key,test_cmd,engine) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (ident, caller.chat_id, request_key, 'awaiting_plan', 'plan_review',
                     self.clock(), judge_flag, repo_mode, resolved_path, repo_key, clean_test_cmd, engine),
                )
            row = self.owned(caller, ident)
            self.db.execute('INSERT OR REPLACE INTO john_workflow_plans'
                            '(task_id,plan,scope,sha,steer_sha,approved_hash,created,judge) VALUES(?,?,?,?,?,NULL,?,?)',
                            (ident, text, json.dumps(paths), text_sha(text), text_sha(row['steering']),
                             self.clock(), judge_flag))
            if autonomous:
                self.db.execute("UPDATE john_workflow SET autonomous=1 WHERE task_id=?", (ident,))
                self.transition(row, 'queued', 'autonomous')
        return self.decode(self.owned(caller, ident))

    def approve_plan(self, caller, ident, sha12, message_id):
        """Only the authenticated original DM text handler calls this. One approval, then run to the end."""
        with self.transaction():
            row = self.owned(caller, ident)
            plan = self._plan(ident)
            if (row['state'] != 'awaiting_plan' or not plan or plan['sha'][:12] != sha12 or
                    not isinstance(message_id, str) or not message_id.strip() or
                    plan['steer_sha'] != text_sha(row['steering'])):
                raise ValueError('Periksa ID pekerjaan, SHA rencana dan pesan persetujuan.')
            granted = self.db.execute('UPDATE OR IGNORE john_workflow_plans SET approved_hash=? '
                                      'WHERE task_id=? AND approved_hash IS NULL',
                                      (text_sha('plan:' + message_id.strip()), ident))
            if granted.rowcount != 1:
                raise ValueError('Persetujuan rencana sudah digunakan.')
            self.transition(row, 'queued', 'plan_approved')
            return self.decode(self.owned(caller, ident))

    def covered_by_plan(self, row, proof):
        """True only if the owner approved a plan whose file list contains every changed file.

        Tier 2 files (`REVIEW_FILES`, `REVIEW_PREFIXES`, modified existing tests) never qualify:
        those candidates wait for `setujui`.
        """
        from .workflow_scope import check_scope, review_paths
        plan = self._plan(row['task_id'])
        repo_root = Path(__file__).resolve().parents[3]
        return bool(plan and plan['approved_hash'] and plan['steer_sha'] == text_sha(row['steering']) and
                    set(proof['files']) <= set(json.loads(plan['scope'])) and not check_scope(proof['files'])
                    and not review_paths(proof['files'], repo_root) and not proof.get('modified_tests'))

    def notice(self, row, state, stage):
        from .workflow_notice import payload_from_summary, render_deterministic
        key = f"{row['task_id']}:{row['attempt']}:{state}:{stage}"
        current = self.db.execute('SELECT * FROM john_workflow WHERE task_id=?', (row['task_id'],)).fetchone()
        status = self.summary(current)
        payload = payload_from_summary(current, status, state=state)
        body = render_deterministic(payload)
        self.db.execute('INSERT OR IGNORE INTO john_workflow_notices(transition,task_id,origin,body) VALUES(?,?,?,?)',
            (key, row['task_id'], row['origin'], body))

    def transition(self, row, state, stage):
        self.db.execute('UPDATE john_workflow SET state=?,stage=?,updated=? WHERE task_id=?',
                        (state, stage, self.clock(), row['task_id']))
        self.notice(row, state, stage)

    def control(self, caller, ident, action, text='', *, max_attempts=2):
        with self.transaction():
            row = self.owned(caller, ident)
            if row['state'] in {'publishing', 'deploying'}:
                raise ValueError('Pekerjaan sedang diterbitkan.')
            if action == 'steer':
                if row['state'] in {'completed', 'cancelled'} or not text.strip() or len(text) > 8000:
                    raise ValueError('Arahan tidak valid untuk pekerjaan ini.')
                messages = json.loads(row['steering'])
                if text not in messages:
                    messages.append(text)
                if len(messages) > 32:
                    raise ValueError('Terlalu banyak arahan; perlu rekonsiliasi worker.')
                self.db.execute('UPDATE john_workflow SET steering=? WHERE task_id=?', (json.dumps(messages), ident))
                if row['state'] in {'approved', 'awaiting_approval'}:
                    self.transition(row, 'queued' if row['attempt'] < max_attempts else 'blocked', 'revision')
            elif action == 'resume':
                if row['state'] not in {'interrupted', 'blocked'}:
                    raise ValueError('Pekerjaan tidak menunggu lanjut.')
                proof = json.loads(row['evidence'])
                if row['stage'] in ('validation_forbidden', 'validation_exhausted'):
                    raise ValueError('Validasi diblokir. Perlu keputusan owner untuk scope baru.')
                if audit_only(row, proof):
                    self.db.execute('UPDATE john_workflow SET audit_retries=0 WHERE task_id=?', (ident,))
                    # Another failure after this request is news again.
                    self.db.execute('DELETE FROM john_workflow_notices WHERE transition=?',
                                    (f"{ident}:{row['attempt']}:blocked:audit_unavailable",))
                    self.transition(row, 'blocked', AUDIT_STAGE)
                    return self.decode(self.owned(caller, ident))
                if row['attempt'] >= max_attempts:
                    raise ValueError('Batas percobaan tercapai; perlu keputusan owner untuk scope baru.')
                if proof.get('uncertain_effects', True):
                    raise ValueError('Efek belum direkonsiliasi; jangan ulangi mutasi.')
                self.transition(row, 'queued', 'resume_authorized')
            elif action == 'cancel':
                if row['state'] in {'starting', 'running', 'judging'}:
                    raise ValueError('Hentikan dan rekonsiliasi worker sebelum batal.')
                if row['unit'] and not json.loads(row['evidence']).get('worker_stopped'):
                    raise ValueError('Buktikan worker berhenti sebelum membatalkan antrean.')
                self.transition(row, 'cancelled', 'cancelled')
            else:
                raise ValueError('Kontrol pekerjaan tidak valid.')
        return self.decode(self.owned(caller, ident))

    def offer(self, row, evidence):
        """Only the stopped, reconciled worker's exact candidate may be reviewed."""
        with self.transaction():
            current = self.db.execute('SELECT * FROM john_workflow WHERE task_id=? AND token=?',
                                      (row['task_id'], row['token'])).fetchone()
            if (not current or current['repo_mode'] != 'john_self'
                    or current['state'] != 'blocked' or current['steering'] != row['steering']
                    or not candidate_ready(evidence) or json.loads(current['evidence']) != evidence):
                return False
            if current['autonomous']:
                receipt = evidence.get('john_audit') or {}
                if receipt.get('approved') is not True or receipt.get('binding') != approval_binding(current, evidence):
                    return False
            created = self.db.execute('INSERT OR IGNORE INTO john_workflow_approvals(binding,expires) VALUES(?,?)',
                                      (approval_binding(current, evidence), self.clock() + APPROVAL_SECONDS))
            if not created.rowcount:
                return False
            if current['autonomous']:
                self.db.execute('UPDATE john_workflow_approvals SET message_hash=? WHERE binding=?',
                                (text_sha('audit:' + receipt['digest']), receipt['binding']))
                self.transition(current, 'approved', 'john_audited')
                return True
            if self.covered_by_plan(current, evidence):
                # The owner already approved this plan and scope; the independent
                # verifier passed. Same grant, same publish gate, no second prompt.
                plan = self._plan(current['task_id'])
                self.db.execute('UPDATE john_workflow_approvals SET message_hash=? WHERE binding=?',
                                (text_sha('auto:' + plan['approved_hash'] + ':' + evidence['local_sha']),
                                 approval_binding(current, evidence)))
                self.transition(current, 'approved', 'auto_approved')
                return True
            self.transition(current, 'awaiting_approval', 'review')
            return True

    def approve(self, caller, ident, sha12, message_id):
        """Called only from the authenticated, original DM text handler."""
        with self.transaction():
            row = self.owned(caller, ident)
            proof = json.loads(row['evidence'])
            if (row['state'] != 'awaiting_approval' or not candidate_ready(proof) or
                    proof['local_sha'][:12] != sha12 or not isinstance(message_id, str) or not message_id.strip()):
                raise ValueError('Periksa ID pekerjaan, SHA dan pesan persetujuan.')
            digest = hashlib.sha256(message_id.strip().encode()).hexdigest()
            granted = self.db.execute('UPDATE OR IGNORE john_workflow_approvals SET message_hash=? '
                                      'WHERE binding=? AND expires>? AND message_hash IS NULL',
                                      (digest, approval_binding(row, proof), self.clock()))
            if granted.rowcount != 1:
                raise ValueError('Persetujuan kedaluwarsa, berubah atau sudah digunakan.')
            self.transition(row, 'approved', 'approved')
            return self.decode(self.owned(caller, ident))

    def _head(self, repo_mode='john_self'):
        # A plan waiting for the owner must not fence the queue.
        # Scoped to repo_mode='john_self' by default so vps_repo never enters publish/deploy.
        return self.db.execute(
            "SELECT * FROM john_workflow WHERE repo_mode=? AND state NOT IN "
            "('completed','cancelled','awaiting_plan') ORDER BY sequence LIMIT 1",
            (repo_mode,),
        ).fetchone()

    def _plan(self, ident):
        try:
            return self.db.execute('SELECT * FROM john_workflow_plans WHERE task_id=?', (ident,)).fetchone()
        except sqlite3.OperationalError:  # Read-only status on a store that predates plans.
            return None

    def take_approval(self):
        """Commit the claim before touching Git. A crash leaves a publishing barrier."""
        with self.transaction():
            row = self._head()
            if not row or row['state'] not in {'approved', 'awaiting_approval'}:
                return None
            proof = json.loads(row['evidence'])
            grant = self.db.execute('SELECT * FROM john_workflow_approvals WHERE binding=?',
                                    (approval_binding(row, proof),)).fetchone()
            if (not candidate_ready(proof) or not grant or self.clock() >= grant['expires'] or
                    (row['state'] == 'approved' and not grant['message_hash'])):
                self.transition(row, 'blocked', 'approval_invalid')
                return None
            if row['state'] != 'approved':
                return None
            self.transition(row, 'publishing', 'publishing')
            return dict(self._head())

    def _record_result(self, row, evidence, expected, verified):
        with self.transaction():
            current = self._head()
            if (not current or current['state'] != expected or current['task_id'] != row['task_id']
                    or current['token'] != row['token']):
                raise ValueError('Hasil publikasi sudah kedaluwarsa.')
            proof = json.loads(current['evidence'])
            sha = evidence.get('local_sha', proof['local_sha'])
            ok = (verified is True and
                  evidence.get('baseline_sha', proof['baseline_sha']) == proof['baseline_sha'] and
                  evidence.get('remote_main_sha', proof.get('remote_main_sha')) == sha and
                  evidence.get('uncertain_effects', False) is False)
            if expected == 'publishing':
                state, stage = ('deploying', 'deploying') if ok else ('blocked', 'publish_failed')
            else:
                ok = ok and evidence.get('deploy_verified') is True
                state, stage = ('completed', 'verified') if ok else ('blocked', 'deploy_failed')
            pre_push_failure = (not ok and expected == 'publishing' and evidence.get('pre_push_failure') is True)
            updated = {
                **proof,
                **evidence,
                'local_sha': sha,
                'baseline_sha': proof['baseline_sha'],
                'uncertain_effects': False if (ok or pre_push_failure) else True,
                'acceptance_verified': state == 'completed',
                'deploy_verified': state == 'completed',
            }
            if ok or updated.get('blocker') == 'main_not_pushed':
                updated.pop('blocker', None)
            self.db.execute('UPDATE john_workflow SET evidence=? WHERE task_id=?',
                            (json.dumps(updated), current['task_id']))
            self.transition(current, state, stage)
            return ok

    def publish_result(self, row, evidence, *, pushed):
        return self._record_result(row, evidence, 'publishing', pushed)

    def deploy_result(self, row, evidence, *, success):
        return self._record_result(row, evidence, 'deploying', success)

    def claim(self, *, max_concurrent=None):
        """Per-repo_key head is a serial barrier; distinct repo_keys run concurrently up to max_concurrent."""
        with self.transaction():
            if max_concurrent is not None:
                active = self.db.execute(
                    "SELECT COUNT(*) FROM john_workflow "
                    "WHERE state IN ('starting','running','judging','publishing','deploying')"
                ).fetchone()[0]
                if active >= int(max_concurrent):
                    return None
            rows = self.db.execute(
                "SELECT * FROM john_workflow "
                "WHERE state NOT IN ('completed','cancelled','awaiting_plan') "
                "ORDER BY sequence ASC"
            ).fetchall()
            seen_keys = set()
            chosen = None
            for candidate in rows:
                rkey = candidate['repo_key']
                if rkey in seen_keys:
                    continue
                seen_keys.add(rkey)
                if candidate['state'] == 'queued':
                    chosen = candidate
                    break
            if chosen is None:
                return None
            token = uuid.uuid4().hex
            self.db.execute('UPDATE john_workflow SET token=?,attempt=attempt+1,audit_retries=0 WHERE task_id=?',
                            (token, chosen['task_id']))
            self.transition(chosen, 'starting', 'handoff')
            claimed = dict(self.db.execute('SELECT * FROM john_workflow WHERE task_id=?',
                                           (chosen['task_id'],)).fetchone())
            return claimed

    def observe(self, ident, token, evidence, *, alive, max_attempts, stagnant_limit):
        """Evidence is operator-read receipt, never a chat-supplied success flag."""
        with self.transaction():
            row = self.db.execute('SELECT * FROM john_workflow WHERE task_id=? AND token=?', (ident, token)).fetchone()
            if not row or row['state'] not in {'starting', 'running', 'judging'}:
                raise ValueError('Worker capability stale.')
            fingerprint = hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()
            stale = row['stagnant'] + 1 if fingerprint == row['fingerprint'] else 0
            self.db.execute('UPDATE john_workflow SET evidence=?,fingerprint=?,stagnant=? WHERE task_id=?',
                            (json.dumps(evidence), fingerprint, stale, ident))
            if not alive:
                # Even a receipt after commit/push cannot restart itself. A later
                # explicit resume sees reconciled effects and preserves SHA proof.
                stopped_stage = 'gateway_restarted' if evidence.get('stage') == 'gateway_restarted' else 'worker_stopped_wait_resume'
                self.transition(row, 'interrupted', stopped_stage)
            elif stale >= stagnant_limit:
                self.transition(row, 'blocked', 'stagnant_stop_reconcile')
            else:
                self.transition(row, 'running', evidence.get('stage', 'engineering'))
        return stale >= stagnant_limit or not alive

    def finish_plan(self, row, directory, *, failure=None, data=None):
        """Fence retries and steering against the same transaction as the receipt."""
        with self.transaction():
            current = self.db.execute('SELECT * FROM john_workflow WHERE task_id=? AND token=?',
                                      (row['task_id'], row['token'])).fetchone()
            if (not current or current['job_mode'] != 'plan-only' or
                    current['state'] not in {'starting', 'running'}):
                return
            if not failure and not data:
                failure = 'plan_output_missing'
            if not failure and current['steering'] != row['steering']:
                failure = 'plan_stale'
            proof = {'worker_stopped': True, 'uncertain_effects': False}
            if not failure:
                try:
                    save_markdown(directory / 'plan.md', data)
                    proof['plan_sha256'] = hashlib.sha256(data).hexdigest()
                except OSError:
                    failure = 'plan_artifact_failed'
            if failure:
                proof['blocker'] = failure
                proof['uncertain_effects'] = failure == 'plan_workspace_changed'
            self.db.execute('UPDATE john_workflow SET evidence=? WHERE task_id=?',
                            (json.dumps(proof), row['task_id']))
            self.transition(current, 'blocked' if failure else 'completed', failure or 'plan_ready')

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
