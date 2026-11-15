"""One business agenda backed by SQLite and native cron delivery."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
from urllib.parse import urlsplit

from .jobs import TaskCron
from .locks import exclusive_lock
from .store import local_day, now_ms, record_id

WIB = timezone(timedelta(hours=7))
DAYS = ('Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu')
MONTHS = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli',
          'Agustus', 'September', 'Oktober', 'November', 'Desember')


def revision(row):
    fields = ('message', 'remind_at', 'event_at', 'recurrence', 'status', 'deleted_at')
    return hashlib.sha256(json.dumps([row.get(key) for key in fields]).encode()).hexdigest()[:16]


def agenda_rows(store, caller, *, target_date=None, category=None, include_completed=True, include_deleted=False):
    clause, aliases = store._scope(caller)
    rows = store._rows(f'SELECT * FROM reminders WHERE {clause} ORDER BY COALESCE(event_at,remind_at),id', aliases)
    if target_date is not None:
        start, end = local_day(target_date)
        local = timezone(timedelta(hours=7))
        target = datetime.fromtimestamp(start / 1000, local)
        selected = []
        for row in rows:
            when = row['event_at'] or row['remind_at']
            original = datetime.fromtimestamp(when / 1000, local)
            repeats = row['recurrence']
            matches = (repeats == 'daily' or
                       repeats == 'weekly' and target.weekday() == original.weekday() or
                       repeats == 'monthly' and target.day == original.day or
                       repeats == 'yearly' and (target.month, target.day) == (original.month, original.day))
            if start <= when < end or (matches and target.date() >= original.date()):
                if repeats:
                    row['occurrence_at'] = int(target.replace(hour=original.hour, minute=original.minute,
                                                             second=original.second).timestamp() * 1000)
                selected.append(row)
        rows = selected
    if category is not None:
        if category not in {'event', 'reminder'}:
            raise ValueError('Kategori harus event atau reminder.')
        rows = [row for row in rows if bool(row['event_at']) == (category == 'event')]
    return [row for row in rows if (include_deleted or row['deleted_at'] is None)
            and (include_completed or row['status'] == 'pending')]


class AgendaCron(TaskCron):
    def sync(self, caller, row):
        try:
            database = self.store.db.execute('PRAGMA database_list').fetchone()[2]
            from pathlib import Path
            with exclusive_lock(Path(database).with_suffix('.cron.lock')):
                clause, aliases = self.store._scope(caller)
                current = self.store.db.execute(f'SELECT * FROM reminders WHERE id=? AND {clause}',
                                                (record_id(row['id']), *aliases)).fetchone()
                if current is None:
                    raise LookupError('Agenda tidak ditemukan.')
                return self._sync(caller, dict(current), database)
        except Exception:
            return {'ok': False, 'error': 'Agenda tersimpan, tetapi pengingat native belum terverifikasi. '
                    'Jangan mengklaim pengingat aktif; gunakan reconcile untuk mencoba lagi.'}

    def _sync(self, caller, row, database):
        active = row['status'] == 'pending' and row['deleted_at'] is None
        if active and row['task_type'] == 'scheduled_action':
            raise ValueError('Pekerjaan agent terjadwal dikelola melalui cron native, bukan agenda.')
        jobs = self.call({'action': 'list', 'include_disabled': True}).get('jobs', [])
        prefix = f"john.reminder.{row['id']}."
        key = f"john_native_agenda:{row['id']}"
        previous = json.loads(self.store.get_setting(key, '{}'))
        generation = int(previous.get('generation', 0)) + int(previous.get('active') is False and active)
        version = prefix + revision(row) + f'.{generation}.'
        for job in jobs:
            if job.get('name', '').startswith(prefix) and (not active or not job['name'].startswith(version)):
                if job.get('enabled', True):
                    self.call({'action': 'pause', 'job_id': job.get('id') or job['job_id'],
                               'reason': 'John agenda changed or inactive'})
        if not active:
            self.store.set_setting(key, json.dumps({'active': False, 'generation': generation}))
            return {'ok': True, 'enabled': False, 'job_ids': []}
        stages = [('due', row['remind_at'])]
        if row['event_at']:
            h1_at = row['event_at'] - 3600000
            custom_at = row['remind_at']
            custom_stage = [('early', custom_at)] if custom_at < row['event_at'] else []
            # Mandatory independent H-1: always schedule at event_at-3600000.
            # No duplicate when custom remind_at is exactly the H-1 moment.
            if custom_at == h1_at:
                h1_stage = []  # custom_stage already covers it
            else:
                h1_stage = [('h1', h1_at)] if h1_at > 0 else []
            stages = custom_stage + h1_stage + [('due', row['event_at'])]
        ids = []
        for stage, when in stages:
            if not row['recurrence'] and when < self.clock():
                continue  # never replay old alerts or deliver a missed H-1 after the event
            name = version + stage
            matches = [job for job in jobs if job.get('name') == name]
            if len(matches) > 1:
                raise ValueError('Ada duplikat job agenda.')
            if matches:
                # Do not silently resume an intentional native pause or claim it is active.
                if matches[0].get('enabled', True) and matches[0].get('state') != 'exhausted':
                    ids.append(matches[0].get('id') or matches[0]['job_id'])
                continue
            local = datetime.fromtimestamp(when / 1000, timezone(timedelta(hours=7)))
            schedule = local.isoformat()
            recurrence = row['recurrence']
            if recurrence:
                day = str(local.day) if recurrence in {'monthly', 'yearly'} else '*'
                month = str(local.month) if recurrence == 'yearly' else '*'
                weekday = str((local.weekday() + 1) % 7) if recurrence == 'weekly' else '*'
                schedule = f'{local.minute} {local.hour} {day} {month} {weekday}'
                if stage in {'early', 'h1'} and recurrence in {'monthly', 'yearly'}:
                    # A lead alert may fall in the previous month/year. A small
                    # no-agent daily calendar check handles variable month lengths.
                    schedule = f'{local.minute} {local.hour} * * *'
            filename = f'john-agenda-{row["id"]}-{revision(row)}-{stage}.py'
            root = self.home / 'scripts'
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            payload = ('import sys\n' + f'sys.path.insert(0, {str(self.home / "plugins")!r})\n'
                       'from john.agenda import emit_agenda\n' +
                       f'print(emit_agenda({database!r}, {row["id"]!r}, {caller.aliases!r}, '
                       f'{revision(row)!r}, {stage!r}), end="")\n')
            path = root / filename
            path.write_text(payload, encoding='utf-8')
            path.chmod(0o600)
            fields = {'action': 'create', 'name': name, 'schedule': schedule,
                      'no_agent': True, 'script': filename, 'deliver': 'whatsapp:' + caller.chat_id}
            if not recurrence:
                fields['repeat'] = 1
            ids.append(self.call(fields)['job_id'])
        self.store.set_setting(key, json.dumps({'active': True, 'generation': generation}))
        return {'ok': True, 'enabled': bool(ids), 'job_ids': ids}


def emit_agenda(database, ident, aliases, expected_revision, stage, *, now=None):
    from contextlib import closing
    from pathlib import Path
    import sqlite3
    now = now_ms() if now is None else now
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute('SELECT * FROM reminders WHERE id=?', (record_id(ident),)).fetchone()
        if row is None:
            return ''
        row = dict(row)
    # 'h1' is the mandatory independent H-1 stage at event_at-3600000.
    if (row['chat_id'] not in aliases or row['status'] != 'pending' or row['deleted_at'] is not None
            or revision(row) != expected_revision or stage not in {'early', 'h1', 'due'}):
        return ''
    is_h1 = stage == 'h1' or (
        stage == 'early' and bool(row['event_at'])
        and row['remind_at'] == row['event_at'] - 3600000)
    is_early = stage in {'early', 'h1'}
    if is_h1:
        when = row['event_at'] - 3600000 if row['event_at'] else row['remind_at']
    elif stage == 'early':
        when = row['remind_at']
    else:
        when = row['event_at'] or row['remind_at']
    if not row['recurrence'] and (now < when or (is_early and row['event_at'] and now >= row['event_at'])):
        return ''
    if row['recurrence']:
        local = timezone(timedelta(hours=7))
        original = datetime.fromtimestamp((row['event_at'] or row['remind_at']) / 1000, local)
        lead = (row['event_at'] - when) if row['event_at'] and is_early else 0
        candidate = datetime.fromtimestamp((now + lead) / 1000, local)
        kind = row['recurrence']
        if (candidate.date() < original.date() or
                kind == 'weekly' and candidate.weekday() != original.weekday() or
                kind == 'monthly' and candidate.day != original.day or
                kind == 'yearly' and (candidate.month, candidate.day) != (original.month, original.day)):
            return ''
    target_ts = row['event_at'] or row['remind_at']
    dt = datetime.fromtimestamp(target_ts / 1000, WIB)
    recurrence = row.get('recurrence')
    relative = ''
    if recurrence:
        desc = {'daily': 'harian', 'weekly': 'mingguan', 'monthly': 'bulanan', 'yearly': 'tahunan'}.get(recurrence, str(recurrence))
        relative = f' • Berulang {desc}'
    time_label = f'{DAYS[dt.weekday()]}, {dt.day} {MONTHS[dt.month - 1]} {dt.year} • {dt:%H.%M} WIB{relative}'

    from .quick_lists import plain
    raw_msg = (row.get('message') or '').strip()
    links = []

    def extract_url(m):
        url = m.group(1).rstrip('.,;!?')
        try:
            host = urlsplit(url).hostname or ''
        except ValueError:
            host = ''
        label = 'Link Meet' if host == 'meet.google.com' else 'Link Zoom' if host == 'zoom.us' or host.endswith('.zoom.us') else 'Link'
        links.append(f'{label}: {url}')
        return ''

    clean_title = re.sub(r'(?:\[[^\]\n]*\]\(|\(\s*(?:(?:Meet|Zoom|Link)\s*:\s*)?)?<?(https?://[^\s<>\)]+)>?\)?', extract_url, raw_msg, flags=re.I)
    clean_title = plain(' '.join(clean_title.split()).strip(' -–|') or 'Tanpa judul')

    branches = [time_label]
    if row.get('event_at') and is_early:
        branches.append('Acara segera dimulai')
    branches.extend(links)

    header = '⏰ H-1 Jam _Waktunya jadwal kegiatan!_' if is_h1 else '⏰ _Waktunya jadwal kegiatan!_'
    lines = [header, f'🔔 *{clean_title}*']
    for i, b in enumerate(branches):
        prefix = '└── ' if i == len(branches) - 1 else '├── '
        lines.append(prefix + b)
    return '\n'.join(lines)
