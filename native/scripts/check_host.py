"""Read-only post-cutover checks; never send a message or change business data."""

import argparse
import json
from pathlib import Path
import sqlite3
import subprocess
import urllib.request


def check(root):
    root = Path(root).resolve(strict=True)
    result = {'native_active': subprocess.run(['systemctl', '--user', 'is-active', '--quiet', 'john-native']).returncode == 0}
    for container in ['john-mustard-hermes-bot', 'john-mustard-hermes-scheduler', 'john-mustard-hermes-whatsapp-1']:
        value = subprocess.check_output(['docker', 'inspect', '-f', '{{.State.Running}}', container], text=True).strip()
        result[container + '_stopped'] = value == 'false'
    with urllib.request.urlopen('http://127.0.0.1:3010/health', timeout=5) as response:
        health = json.load(response)
    result['whatsapp_connected'] = health.get('status') == 'connected'
    result['session_matches'] = health.get('session') == str(root / 'home/platforms/whatsapp/session')
    from dotenv import dotenv_values
    config = dotenv_values(root / 'home/profiles/owner/.env')
    with sqlite3.connect(Path(config['JOHN_DB_PATH']).resolve().as_uri() + '?mode=ro', uri=True) as database:
        result['database_integrity'] = database.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        result['database_wal'] = database.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
        result['counts'] = {table: database.execute('SELECT count(*) FROM ' + table).fetchone()[0]
                            for table in ['todos', 'notes', 'reminders', 'logbook_books', 'logbook_entries']}
    result['passed'] = all(value for name, value in result.items() if name != 'counts')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    args = parser.parse_args()
    result = check(args.root)
    print(json.dumps(result))
    raise SystemExit(0 if result['passed'] else 1)
