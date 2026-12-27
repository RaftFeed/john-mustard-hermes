"""Install the owner's native cron job that retries pending Google Sheets syncs."""

import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.identity import owner_aliases
from john.jobs import TaskCron

NAME = 'john.sheets.retry'


def install(home, source, *, dispatch):
    """Create the job once and return its ID."""
    cron = TaskCron(None, home, dispatch)
    for job in cron.call({'action': 'list', 'include_disabled': True}).get('jobs', []):
        if job.get('name') == NAME:
            return job.get('id') or job.get('job_id')
    script = Path(home) / 'scripts/john-sheets-retry.py'
    script.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    target = str(Path(__file__).with_name('sync_sheets.py'))
    script.write_text('import sys,runpy\n' + f'sys.path.insert(0,{source!r})\n' +
                      'import hermes_bootstrap\n' + f'runpy.run_path({target!r},run_name="__main__")\n')
    script.chmod(0o600)
    return cron.call({'action': 'create', 'name': NAME, 'schedule': '*/5 * * * *',
                      'script': script.name, 'no_agent': True, 'deliver': 'local',
                      'failure_deliver': 'local'})['job_id']


if __name__ == '__main__':
    from agent.secret_scope import get_secret
    from hermes_constants import get_hermes_home
    from gateway.session_context import set_session_vars, clear_session_vars
    from tools.cronjob_tools import cronjob
    from dotenv import load_dotenv
    load_dotenv(get_hermes_home() / '.env')
    if not os.environ.get('LOGBOOK_GOOGLE_CREDENTIALS'):
        raise SystemExit('LOGBOOK_GOOGLE_CREDENTIALS is not configured.')
    phone = next(value for value in sorted(owner_aliases(get_secret('JOHN_OWNER_IDS', '')))
                 if value.endswith('@s.whatsapp.net'))
    tokens = set_session_vars(platform='whatsapp', chat_id=phone, user_id=phone, chat_type='dm')
    try:
        print(json.dumps({'job_id': install(get_hermes_home(), os.environ['JOHN_HERMES_SOURCE'],
                                            dispatch=lambda name, args: cronjob(**args))}))
    finally:
        clear_session_vars(tokens)
