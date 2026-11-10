"""Native no-agent cron maintenance. Empty stdout prevents unsolicited delivery."""

import json
from pathlib import Path
import sys

from agent.secret_scope import get_secret
from dotenv import load_dotenv
from hermes_constants import get_hermes_home

sys.path.insert(0, str(get_hermes_home() / 'plugins'))
from john.identity import Caller, owner_aliases
from john.store import Store
from john.tools import configured_vault
from john.logbook import Logbook
from john.sheets import GoogleClient, sync_logbooks


def sync():
    load_dotenv(get_hermes_home() / '.env')
    store = Store(get_secret('JOHN_DB_PATH', ''))
    try:
        if store.get_setting('logbook_dirty') != '1':
            return
        aliases = owner_aliases(get_secret('JOHN_OWNER_IDS', ''))
        chat = next(value for value in sorted(aliases) if value.endswith('@s.whatsapp.net'))
        caller = Caller(chat, tuple(sorted(aliases)), True)
        credentials = Path(get_secret('LOGBOOK_GOOGLE_CREDENTIALS', ''))
        client = GoogleClient(json.loads(credentials.read_text()))
        sync_logbooks(Logbook(store, configured_vault(store, get_secret)), caller, client,
                      folder_id=get_secret('LOGBOOK_FOLDER_ID', '') or '',
                      sheet_id=get_secret('LOGBOOK_SHEET_ID', '') or '',
                      owner_folder_id=get_secret('LOGBOOK_OWNER_FOLDER_ID', '') or '',
                      finance_folder_id=get_secret('FINANCE_FOLDER_ID', '') or '',
                      finance_owner_folder_id=get_secret('FINANCE_OWNER_FOLDER_ID', '') or '')
    finally:
        store.close()


if __name__ == '__main__':
    try:
        sync()
    except Exception:
        raise SystemExit('John Sheets sync failed; dirty state is retained for retry.') from None
