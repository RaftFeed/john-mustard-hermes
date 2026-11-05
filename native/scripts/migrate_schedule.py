"""Translate pending legacy owner schedules into native cron, without running them."""

from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.identity import Caller, owner_aliases
from john.jobs import TaskCron
from john.store import Store


def reminder_plan(row, now):
    if row['status'] != 'pending' or row.get('deleted_at'):
        return []
    recurrence = row.get('recurrence')
    if recurrence not in (None, '', 'daily', 'weekly', 'monthly'):
        raise ValueError('Unsupported reminder recurrence; migration must not drop it.')
    event = row.get('event_at') if row.get('task_type') in ('event', 'acara') else None
    stages = [('due', row['remind_at'])]
    if event:
        stages = ([('early', row['remind_at'])] if row['remind_at'] < event else []) + [('due', event)]
    result = []
    for stage, when in stages:
        if not recurrence and when <= now:
            # Do not replay missed stages during cutover. Keep the row for review.
            continue
        local = datetime.fromtimestamp(when / 1000, ZoneInfo('Asia/Jakarta'))
        schedule = local.isoformat()
        if recurrence:
            day = str(local.day) if recurrence == 'monthly' else '*'
            weekday = str((local.weekday() + 1) % 7) if recurrence == 'weekly' else '*'
            schedule = f'{local.minute} {local.hour} {day} * {weekday}'
        result.append({'stage': stage, 'schedule': schedule,
                       'repeat': None if recurrence else 1,
                       'agent': row.get('task_type') == 'scheduled_action'})
    return result


def migrate(database, home, owner_ids, *, dispatch, now=None):
    now = int(time.time() * 1000) if now is None else now
    home = Path(home)
    aliases = owner_aliases(owner_ids)
    # Phone JID is the stable destination; configured LIDs remain valid DB aliases.
    chat = next((value for value in sorted(aliases) if value.endswith('@s.whatsapp.net')), None)
    if not chat:
        raise ValueError('Native schedule migration requires the configured phone JID.')
    caller = Caller(chat, tuple(sorted(aliases)), True)
    store = Store(database)
    try:
        cron = TaskCron(store, home, dispatch)
        jobs = cron.call({'action': 'list', 'include_disabled': True}).get('jobs', [])
        names = {job.get('name'): {**job, 'id': job.get('id') or job.get('job_id')} for job in jobs}
        migrated, overdue = [], []
        for task in store.tasks(caller):
            if task.get('deadline') and not task.get('done'):
                result = cron.sync_task(caller, task)
                if not result.get('ok'):
                    raise RuntimeError('Task cron reconciliation failed.')
                migrated.extend(result.get('job_ids', []))
        for row in store.reminders(caller):
            if row['status'] != 'pending':
                continue
            plan = reminder_plan(row, now)
            if not plan:
                overdue.append(row['id'])
            for entry in plan:
                name = f"john.reminder.{row['id']}.{entry['stage']}"
                if name in names:
                    migrated.append(names[name]['id'])
                    continue
                fields = {'action': 'create', 'name': name, 'schedule': entry['schedule'],
                          'deliver': 'whatsapp:' + chat, 'failure_deliver': 'local'}
                if entry['repeat'] is not None:
                    fields['repeat'] = entry['repeat']
                if entry['agent']:
                    fields['prompt'] = row['message'] + (
                        '\nGunakan john_tasks/john_agenda untuk data aktual. '
                        'Kembalikan ringkasan untuk delivery native; jangan mengirim pesan sendiri.')
                    fields['enabled_toolsets'] = ['john']
                else:
                    filename = cron.script(caller, 'reminder', row['id'], entry['stage'])
                    fields.update(no_agent=True, script=filename)
                migrated.append(cron.call(fields)['job_id'])
        if os.environ.get('LOGBOOK_GOOGLE_CREDENTIALS'):
            name = 'john.sheets.retry'
            if name not in names:
                script = home / 'scripts/john-sheets-retry.py'
                script.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                source = os.environ['JOHN_HERMES_SOURCE']
                target = str(Path(__file__).with_name('sync_sheets.py'))
                script.write_text('import sys,runpy\n' + f'sys.path.insert(0,{source!r})\n' +
                                  'import hermes_bootstrap\n' + f'runpy.run_path({target!r},run_name="__main__")\n')
                script.chmod(0o600)
                migrated.append(cron.call({'action': 'create', 'name': name, 'schedule': '*/5 * * * *',
                    'script': script.name, 'no_agent': True, 'deliver': 'local', 'failure_deliver': 'local'})['job_id'])
        return {'job_ids': migrated, 'overdue_reminder_ids': overdue}
    finally:
        store.close()


if __name__ == '__main__':
    from agent.secret_scope import get_secret
    from hermes_constants import get_hermes_home
    from gateway.session_context import set_session_vars, clear_session_vars
    from tools.cronjob_tools import cronjob
    from dotenv import load_dotenv
    load_dotenv(get_hermes_home() / '.env')
    ids = get_secret('JOHN_OWNER_IDS', '')
    phone = next(value for value in sorted(owner_aliases(ids)) if value.endswith('@s.whatsapp.net'))
    tokens = set_session_vars(platform='whatsapp', chat_id=phone, user_id=phone, chat_type='dm')
    try:
        result = migrate(get_secret('JOHN_DB_PATH', ''), get_hermes_home(), ids,
                         dispatch=lambda name, args: cronjob(**args))
        print(json.dumps(result))
    finally:
        clear_session_vars(tokens)
