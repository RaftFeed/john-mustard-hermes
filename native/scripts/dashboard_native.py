"""Fixed operations behind the original dashboard's authenticated owner boundary."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys


def snapshot(home):
    from hermes_cli.config import load_config
    from tools.cronjob_tools import cronjob
    config = load_config()
    sessions = []
    if (home / 'state.db').is_file():
        with closing(sqlite3.connect((home / 'state.db').as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            columns = {row[1] for row in db.execute('PRAGMA table_info(sessions)')}
            selected = [name for name in ('id', 'title', 'source', 'model', 'started_at', 'ended_at', 'message_count') if name in columns]
            if selected:
                sessions = [dict(row) for row in db.execute('SELECT ' + ','.join(selected) + ' FROM sessions ORDER BY started_at DESC LIMIT 100')]
    memories = {}
    for name in ('MEMORY.md', 'USER.md'):
        file = home / 'memories' / name
        content = file.read_text() if file.is_file() else ''
        memories[name] = {'content': content[:50000], 'revision': hashlib.sha256(content.encode()).hexdigest()}
    model = config.get('model', {})
    # Explicit fields only: never serialize config, .env, provider keys or OAuth state.
    return {'sessions': sessions, 'jobs': json.loads(cronjob(action='list', include_disabled=True)).get('jobs', []),
            'memories': memories, 'model': model.get('default') if isinstance(model, dict) else model,
            'plugins': config.get('plugins', {}).get('enabled', []), 'profile': 'owner',
            'conflicts': [
                'System prompt John adalah instruksi persona; prompt inti Hermes tetap milik upstream.',
                'Riwayat aktivitas lama berbeda dari sesi native; keduanya dipertahankan.',
                'Engine hanya Hermes native; scheduler atau consumer WhatsApp lama tidak boleh dihidupkan.',
                'Editor MCP lama belum mengubah konfigurasi MCP native. Adapter masih diperlukan.',
                'Skills lama dan native mempunyai registry/riwayat berbeda. Sinkronisasi perlu adapter, bukan salin otomatis.',
            ]}


def main(payload, home):
    action = payload.get('action')
    if action == 'snapshot':
        return snapshot(home)
    if action == 'cron':
        from tools.cronjob_tools import cronjob
        operation = payload.get('operation')
        if operation not in {'pause', 'resume', 'run'} or not isinstance(payload.get('job_id'), str):
            raise ValueError('Aksi jadwal tidak valid.')
        result = json.loads(cronjob(action=operation, job_id=payload['job_id']))
        if not result.get('success'):
            raise ValueError('Cron belum mengonfirmasi aksi.')
        return {'ok': True}
    if action == 'reconcile':
        from agent.secret_scope import get_secret
        from john.identity import Caller, owner_aliases
        from john.store import Store
        from john.jobs import TaskCron
        from john.agenda import AgendaCron
        from tools.cronjob_tools import cronjob
        aliases = owner_aliases(get_secret('JOHN_OWNER_IDS', '') or '')
        chat = next(value for value in sorted(aliases) if value.endswith('@s.whatsapp.net'))
        caller = Caller(chat, tuple(sorted(aliases)), True)
        store = Store(get_secret('JOHN_DB_PATH', ''))
        try:
            resource, ident = payload.get('resource'), payload.get('id')
            if resource not in {'todos', 'agenda'} or not isinstance(ident, int) or isinstance(ident, bool) or ident < 1:
                raise ValueError('Record tidak valid.')
            table = 'todos' if resource == 'todos' else 'reminders'
            clause, params = store._scope(caller)
            row = store.db.execute(f'SELECT * FROM {table} WHERE id=? AND {clause}', (ident, *params)).fetchone()
            if row is None:
                return {'ok': True, 'enabled': False}
            dispatch = lambda name, args: cronjob(**args)
            scheduler = TaskCron(store, home, dispatch) if resource == 'todos' else AgendaCron(store, home, dispatch)
            result = scheduler.sync_task(caller, dict(row)) if resource == 'todos' else scheduler.sync(caller, dict(row))
            if not result.get('ok'):
                raise ValueError('Jadwal belum terverifikasi.')
            return result
        finally:
            store.close()
    raise ValueError('Operasi native tidak dikenal.')


if __name__ == '__main__':
    sys.path.insert(0, os.environ['JOHN_HERMES_SOURCE'])
    import hermes_bootstrap
    from dotenv import load_dotenv
    home = Path(os.environ['HERMES_HOME']).resolve()
    load_dotenv(home / '.env')
    sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
    try:
        result = main(json.loads(sys.stdin.read(100000)), home)
        print(json.dumps({'ok': True, 'result': result}, ensure_ascii=False))
    except Exception:
        print(json.dumps({'ok': False, 'error': 'Operasi native belum berhasil. Data bisnis mungkin sudah tersimpan; periksa jadwal sebelum mengulang.'}))
        raise SystemExit(1)
