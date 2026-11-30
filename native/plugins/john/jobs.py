"""Business job reconciliation using native cron; no timer, transport or agent loop."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

from .store import now_ms, record_id
from .locks import exclusive_lock


def emit_record(database, entity, ident, stage, aliases, *, now=None, expected_deadline=None):
    """Native no-agent script stdout. Native cron owns durable delivery/retries."""
    from .quick_lists import plain
    ident = record_id(ident)
    if entity not in {'todo', 'reminder'} or stage not in {'early', 'due'}:
        raise ValueError('Jenis pengingat tidak valid.')
    now = now_ms() if now is None else now
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        table = 'todos' if entity == 'todo' else 'reminders'
        row = connection.execute(f'SELECT * FROM {table} WHERE id=?', (ident,)).fetchone()
        if row is None or row['chat_id'] not in aliases or row['deleted_at'] is not None:
            return ''
        if entity == 'todo':
            if row['done'] or not row['deadline']:
                return ''
            if expected_deadline is not None and row['deadline'] != expected_deadline:
                return ''
            if stage == 'early' and not row['deadline'] - 3600000 <= now < row['deadline']:
                return ''
            if stage == 'due' and now < row['deadline']:
                return ''
            title = plain(row['task']) or 'Tanpa judul'
            description = plain(row['description']) if 'description' in row.keys() else ''
            local = datetime.fromtimestamp(row['deadline'] / 1000, timezone.utc).astimezone(
                timezone(timedelta(hours=7)))
            days = ('Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab', 'Min')
            months = ('Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des')
            when = f'{days[local.weekday()]}, {local.day} {months[local.month - 1]} {local.year} {local:%H:%M}'
            raw_tag = plain(row['tag']) if 'tag' in row.keys() and row['tag'] else ''
            tag_base = raw_tag.strip() or '#tugas'
            tag_tokens = []
            for token in tag_base.split():
                clean = token.strip('`')
                if not clean:
                    continue
                tag_tokens.append(clean if clean.startswith(('#', '[')) else f'#{clean}')
            if not tag_tokens:
                tag_tokens.append('#tugas')
            if stage == 'early':
                diff_minutes = max(0, round((row['deadline'] - now) / 60000))
                if diff_minutes >= 60:
                    time_until = f'{round(diff_minutes / 60)} jam lagi'
                elif diff_minutes > 0:
                    time_until = f'{diff_minutes} menit lagi'
                else:
                    time_until = 'segera'
                lines = [
                    '⏰ [Pengingat Deadline Tugas]',
                    '_Tenggat waktu 1 jam lagi!_\n',
                    f'🟡 *[SEGERA] {title}*',
                    f'├── Tenggat: {when} ({time_until})',
                ]
            else:
                tag_tokens.append('[Terlewat]')
                lines = [
                    '⏰ [Pengingat Deadline Tugas]',
                    '_Tenggat waktu sudah tiba!_\n',
                    f'🔴 *[TERLEWAT] {title}*',
                    f'├── Terlewat ({when})',
                ]
            if description:
                lines.append('├── ' + description[:90])
            lines.append(f"└── `{' '.join(tag_tokens)}`\n")
            lines.append(f'_Tandai selesai: ketik #done {ident}_')
            return '\n'.join(lines)
        if row['status'] == 'completed' or now < row['remind_at']:
            return ''
        return f"Pengingat #{ident}: {plain(row['message'])}"


class TaskCron:
    def __init__(self, store, home, dispatch, *, clock=now_ms):
        self.store, self.home, self.dispatch, self.clock = store, Path(home), dispatch, clock

    def call(self, args):
        result = self.dispatch('cronjob_manage', args)
        result = json.loads(result) if isinstance(result, str) else result
        if not isinstance(result, dict) or result.get('success') is not True:
            raise RuntimeError('Native cron belum mengonfirmasi operasi.')
        return result

    def script(self, caller, entity, ident, stage, *, deadline=None, generation=0):
        database = self.store.db.execute('PRAGMA database_list').fetchone()[2]
        root = self.home / 'scripts'
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        filename = f'john-{entity}-{record_id(ident)}-{deadline}-{generation}-{stage}.py'
        # Only validated IDs/stages and operator paths enter generated Python.
        # User-authored text is read as data at fire time, never interpolated as code.
        payload = ('import sys\n' +
                   f'sys.path.insert(0, {str(self.home / "plugins")!r})\n' +
                   'from john.jobs import emit_record\n' +
                   f'print(emit_record({database!r}, {entity!r}, {ident!r}, {stage!r}, {caller.aliases!r}, '
                   f'expected_deadline={deadline!r}), end="")\n')
        path = root / filename
        temporary = root / (filename + '.new')
        temporary.write_text(payload, encoding='utf-8')
        temporary.chmod(0o600)
        temporary.replace(path)
        return filename

    def sync_task(self, caller, task):
        try:
            database = self.store.db.execute('PRAGMA database_list').fetchone()[2]
            with exclusive_lock(Path(database).with_suffix('.cron.lock')):
                clause, aliases = self.store._scope(caller)
                row = self.store.db.execute(f'SELECT * FROM todos WHERE id=? AND {clause}',
                                            (record_id(task['id']), *aliases)).fetchone()
                if row is None:
                    raise LookupError('Tugas tidak ditemukan.')
                return self._sync_task(caller, dict(row))
        except Exception:
            return self.failure()

    @staticmethod
    def failure():
        return {'ok': False, 'error': 'Tugas tersimpan, tetapi jadwal pengingat native belum terverifikasi. '
                'Jangan mengklaim pengingat aktif; periksa cronjob_manage dan coba rekonsiliasi lagi.'}

    def _sync_task(self, caller, task):
        try:
            ident = record_id(task['id'])
            if task['chat_id'] not in caller.aliases:
                raise PermissionError('Tugas berada di luar scope chat.')
            jobs = self.call({'action': 'list', 'include_disabled': True}).get('jobs', [])
            jobs = [{**job, 'id': job.get('id') or job.get('job_id')} for job in jobs]
            key = f'john_native_task:{ident}'
            previous = json.loads(self.store.get_setting(key, '{}'))
            current = {name: task.get(name) for name in ('deadline', 'done', 'deleted_at')}
            active = bool(task.get('deadline') and not task.get('done') and not task.get('deleted_at'))
            reopened = ((previous.get('done') and not current['done']) or
                        (previous.get('deleted_at') and not current['deleted_at']))
            generation = int(previous.get('generation', 0)) + int(bool(reopened))
            current['generation'] = generation
            prefix = f'john.todo.{ident}.'
            version = f'{prefix}{task.get("deadline")}.{generation}.'
            # Never revive an exhausted one-shot: native cron retains its dispatch
            # count on update. New deadline/reopen generations get fresh native jobs.
            for job in jobs:
                if job.get('name', '').startswith(prefix) and (not active or not job['name'].startswith(version)):
                    if job.get('enabled', True):
                        self.call({'action': 'pause', 'job_id': job['id'], 'reason': 'John task inactive or rescheduled'})
            managed = []
            for stage, offset in [('early', 3600000), ('due', 0)]:
                name = version + stage
                matches = [job for job in jobs if job.get('name') == name]
                if len(matches) > 1:
                    raise ValueError('Ada duplikat job tugas; perlu pemeriksaan manual.')
                existing = matches[0] if matches else None
                if not active:
                    if existing and existing.get('enabled', True):
                        self.call({'action': 'pause', 'job_id': existing['id'], 'reason': 'John task inactive'})
                    continue
                # Preserve delivered stages and intentional native pauses on an unchanged deadline.
                if existing:
                    if existing.get('enabled', True) and existing.get('state') != 'exhausted':
                        managed.append(existing['id'])
                    continue
                if stage == 'early' and (task['deadline'] <= self.clock() or task.get('reminded', 0) >= 1):
                    continue
                if stage == 'early' and task['deadline'] - offset < self.clock():
                    # H-1 window already passed (deadline ≤ 1 hour away); skip stale early creation.
                    continue
                if stage == 'due' and task.get('reminded', 0) >= 2:
                    continue
                fire = task['deadline'] - offset if stage == 'early' else max(self.clock() + 5000, task['deadline'])
                schedule = datetime.fromtimestamp(fire / 1000, timezone.utc).isoformat()
                fields = {'schedule': schedule, 'name': name, 'no_agent': True,
                          'script': self.script(caller, 'todo', ident, stage, deadline=task['deadline'], generation=generation),
                          'deliver': 'whatsapp:' + caller.chat_id, 'repeat': 1}
                managed.append(self.call({'action': 'create', **fields})['job_id'])
            self.store.set_setting(key, json.dumps(current))
            return {'ok': True, 'enabled': bool(managed), 'job_ids': managed}
        except Exception:
            return self.failure()
