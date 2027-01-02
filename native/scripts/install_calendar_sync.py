"""Install the owner Calendar maintenance job in the native scheduler."""
import os
from pathlib import Path
from sync_calendar import TaskCron, connect, dispatch_business_cron, enabled, owner
from john.locks import exclusive_lock

NAME = 'john.calendar.sync'


def install(home, source, *, dispatch):
    cron = TaskCron(None, home, dispatch)
    script = Path(home) / 'scripts/john-calendar-sync.py'
    script.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    target = str(Path(__file__).resolve().with_name('sync_calendar.py'))
    with exclusive_lock(script.with_suffix('.lock')):
        temporary = script.with_suffix('.new')
        temporary.write_text('import sys,runpy\n' + f'sys.path.insert(0,{str(source)!r})\n' +
                             'import hermes_bootstrap\n' + f'runpy.run_path({target!r},run_name="__main__")\n')
        temporary.chmod(0o600)
        temporary.replace(script)
        for job in cron.call({'action': 'list', 'include_disabled': True}).get('jobs', []):
            if job.get('name') == NAME:
                return job.get('id') or job['job_id']
        return cron.call({'action': 'create', 'name': NAME, 'schedule': '*/5 * * * *',
                          'script': script.name, 'no_agent': True, 'deliver': 'local',
                          'failure_deliver': 'local'})['job_id']


def main():
    from agent.secret_scope import get_secret
    from dotenv import load_dotenv
    from hermes_constants import get_hermes_home
    from gateway.session_context import set_session_vars, clear_session_vars
    home = get_hermes_home()
    load_dotenv(home / '.env')
    if not enabled():
        raise ValueError()
    caller = owner(get_secret)
    connect().validate()
    session = set_session_vars(platform='whatsapp', chat_id=caller.chat_id, user_id=caller.chat_id, chat_type='dm')
    try:
        print(install(home, os.environ['JOHN_HERMES_SOURCE'], dispatch=dispatch_business_cron))
    finally:
        clear_session_vars(session)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        raise SystemExit('Calendar job installation failed.') from None
