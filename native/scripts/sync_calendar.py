"""No-agent Calendar worker. Scheduled runs have no delivery output."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugins'))
from john.agenda import AgendaCron
from john.calendar_api import connect
from john.calendar_sync import CalendarSync
from john.identity import Caller, owner_aliases
from john.jobs import TaskCron
from john.locks import exclusive_lock
from john.store import Store
from john.tools import dispatch_business_cron


def enabled(name='ENABLED'):
    return os.getenv('GOOGLE_CALENDAR_' + name, '').lower() in ('1', 'true')


def owner(secret):
    aliases = sorted(owner_aliases(secret('JOHN_OWNER_IDS', '')))
    return Caller(next(a for a in aliases if a.endswith('@s.whatsapp.net')), tuple(aliases), True)


def main():
    from agent.secret_scope import get_secret
    from dotenv import load_dotenv
    from gateway.session_context import set_session_vars, clear_session_vars
    from hermes_constants import get_hermes_home
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--conflicts', action='store_true')
    mode.add_argument('--resolve', nargs=2, metavar=('EVENT_ID', 'SIDE'))
    args = parser.parse_args()
    home = get_hermes_home()
    load_dotenv(home / '.env')
    if not enabled():
        return
    caller = owner(get_secret)
    path = Path(get_secret('JOHN_DB_PATH', '')).resolve()
    with exclusive_lock(path.with_suffix('.calendar.lock')):
        store = Store(path)
        session = set_session_vars(platform='whatsapp', chat_id=caller.chat_id, user_id=caller.chat_id, chat_type='dm')
        try:
            if args.dry_run:
                replica = sqlite3.connect(':memory:')
                replica.row_factory = sqlite3.Row
                store.db.backup(replica)
                store.close()
                store.db = replica
            sync = CalendarSync(store, caller, connect(), TaskCron(store, home, dispatch_business_cron),
                                AgendaCron(store, home, dispatch_business_cron), dry=args.dry_run,
                                timezone=os.getenv('GOOGLE_CALENDAR_TIMEZONE', 'Asia/Jakarta'),
                                reminders=enabled('SYNC_REMINDERS'), history=enabled('IMPORT_HISTORY'))
            if args.conflicts:
                print(json.dumps(sync.conflicts()))
            elif args.resolve:
                sync.resolve(*args.resolve)
            else:
                result = sync.run()
                if args.dry_run:
                    print(json.dumps(result))
                elif result['failed']:
                    raise RuntimeError()
        finally:
            store.close()
            clear_session_vars(session)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        raise SystemExit('Calendar sync failed. Check configuration or retry.') from None
