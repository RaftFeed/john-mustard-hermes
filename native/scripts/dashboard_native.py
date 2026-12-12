"""Fixed operations behind the original dashboard's authenticated owner boundary."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

MEMORY_ERRORS = {
    400: 'Permintaan memori tidak valid.',
    403: 'Catatan ini tidak dapat diubah.',
    404: 'Catatan atau endpoint memori tidak ditemukan.',
    409: 'Catatan berubah. Muat ulang sebelum menyimpan.',
    503: 'Operasi memori belum terverifikasi. Muat ulang catatan sebelum mencoba lagi.',
}


def _resolve_knowledge_root(home):
    from agent.secret_scope import get_secret
    from john.knowledge import DEFAULT_ROOT
    configured = (get_secret('JOHN_KNOWLEDGE_ROOT', '') or '').strip()
    if configured:
        return Path(configured)
    if home.name == 'owner' and home.parent.name == 'profiles':
        candidate = home.parents[2] / 'knowledge'
        if candidate.is_dir():
            return candidate
    return DEFAULT_ROOT


def _memory_sync(home, root):
    from agent.secret_scope import get_secret
    from john.identity import owner_aliases
    from john.memory_index import ensure_index_fresh, sync_business_knowledge
    from john.store import Store
    db_path = (get_secret('JOHN_DB_PATH', '') or '').strip()
    if db_path and Path(db_path).is_file():
        owner_ids = (get_secret('JOHN_OWNER_IDS', '') or '').strip()
        aliases = owner_aliases(owner_ids) if owner_ids else ()
        store = Store(db_path)
        try:
            return sync_business_knowledge(store, root, owner_aliases_set=aliases)
        finally:
            store.close()
    idx = ensure_index_fresh(root, force=True)
    return {'synced_contacts': 0, 'synced_owner_notes': 0, 'synced_group_notes': 0,
            'synced_vault': 0, 'index': idx, 'total': idx['total']}


def _memory_operation(payload, home):
    from john.memory_index import (build_memory_graph, search_memory, read_note_with_backlinks,
                                   save_note_content, create_note_content, delete_note_content,
                                   restore_note_active, mark_superseded, ensure_index_fresh)
    root = _resolve_knowledge_root(home)
    action = payload['action']
    include = payload.get('include_superseded', False)
    if type(include) is not bool:
        raise ValueError('Filter status tidak valid.')
    if action == 'memory_graph':
        return build_memory_graph(root, include_superseded=include, include_inferred=True)
    if action == 'memory_search':
        query = payload.get('query')
        if not isinstance(query, str) or not query.strip() or len(query) > 4096:
            raise ValueError('Pencarian tidak valid.')
        return {'matches': search_memory(root, query, folders=payload.get('folders'),
            limit=payload.get('limit', 8), include_superseded=include)}
    if action == 'memory_note':
        return read_note_with_backlinks(root, payload.get('path'))
    if action == 'memory_save':
        revision = payload.get('revision')
        if not isinstance(revision, str) or len(revision) != 64 or any(c not in '0123456789abcdef' for c in revision.casefold()):
            raise ValueError('Revisi catatan diperlukan.')
        return save_note_content(root, payload.get('path'), payload.get('content'), expected_revision=revision)
    if action == 'memory_create':
        return create_note_content(root, payload.get('folder'), payload.get('slug'),
                                   payload.get('content') or '', title=payload.get('title') or '')
    if action == 'memory_restore':
        note = read_note_with_backlinks(root, payload.get('path'))
        if not note.get('editable'):
            raise PermissionError('Catatan hanya dapat dibaca.')
        return restore_note_active(root, payload.get('path'))
    if action == 'memory_delete':
        revision = payload.get('revision')
        if not isinstance(revision, str) or len(revision) != 64 or any(c not in '0123456789abcdef' for c in revision.casefold()):
            raise ValueError('Revisi catatan diperlukan.')
        return delete_note_content(root, payload.get('path'), expected_revision=revision)
    if action == 'memory_supersede':
        note = read_note_with_backlinks(root, payload.get('path'))
        if not note.get('editable'):
            raise PermissionError('Catatan hanya dapat dibaca.')
        return mark_superseded(root, payload.get('path'), superseded_by=payload.get('superseded_by') or '')
    if action == 'memory_sync':
        return _memory_sync(home, root)
    if action == 'memory_reindex':
        _memory_sync(home, root)
        return ensure_index_fresh(root, force=True)
    raise LookupError('Endpoint memori tidak dikenal.')


def response(payload, home):
    try:
        return {'ok': True, 'result': main(payload, home)}
    except Exception as error:
        if isinstance(payload, dict) and str(payload.get('action') or '').startswith('memory_'):
            status = (403 if isinstance(error, PermissionError) else 404 if isinstance(error, LookupError)
                      else (409 if str(error) in {'REVISION_CONFLICT', 'NOTE_EXISTS'} else 400) if isinstance(error, ValueError) else 503)
            return {'ok': False, 'error_status': status, 'error_message': MEMORY_ERRORS[status]}
        return {'ok': False, 'error': 'Operasi native belum berhasil. Data bisnis mungkin sudah tersimpan; periksa jadwal sebelum mengulang.'}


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


def _get_config_value(name, default=''):
    value = (os.environ.get(name, '') or '').strip()
    if value:
        return value
    try:
        from agent.secret_scope import get_secret
        return (get_secret(name, default) or default).strip()
    except Exception:
        return default


def _resolve_backup_root(home):
    configured = _get_config_value('JOHN_BACKUP_DIR')
    if configured:
        return Path(configured).resolve()
    if home.name == 'owner' and home.parent.name == 'profiles':
        return (home.parents[2] / 'backups').resolve()
    return (home / 'backups').resolve()


_BACKUP_ID_RE = re.compile(r'^[a-zA-Z0-9_-]{1,80}$')


def _backup_operation(payload, home):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from backup import create_backup
    from verify_backup import verify_backup

    action = payload['action']
    backup_root = _resolve_backup_root(home)

    if action == 'backup_list':
        if not backup_root.is_dir():
            return {'backups': []}
        items = []
        for entry in backup_root.iterdir():
            if not entry.is_dir() or not _BACKUP_ID_RE.fullmatch(entry.name):
                continue
            manifest_file = entry / 'manifest.json'
            if not manifest_file.is_file():
                continue
            try:
                manifest = json.loads(manifest_file.read_text(encoding='utf-8'))
                files = manifest.get('files', {})
                total_bytes = sum(int(meta.get('size', 0)) for meta in files.values())
                created_at = manifest.get('created_at') or datetime.fromtimestamp(
                    manifest_file.stat().st_mtime, tz=timezone.utc
                ).strftime('%Y-%m-%dT%H:%M:%SZ')
                items.append({
                    'id': entry.name,
                    'created_at': created_at,
                    'version': manifest.get('version', 1),
                    'files': len(files),
                    'total_bytes': total_bytes,
                    'has_archive': (backup_root / f'{entry.name}.tar.gz').is_file(),
                    'verified': True,
                })
            except Exception:
                continue
        items.sort(key=lambda item: (item['created_at'], item['id']), reverse=True)
        return {'backups': items[:20]}

    if action == 'backup_create':
        db_raw = _get_config_value('JOHN_DB_PATH')
        if not db_raw:
            raise ValueError('JOHN_DB_PATH belum dikonfigurasi.')
        db_path = Path(db_raw).resolve(strict=True)
        vault_raw = _get_config_value('JOHN_VAULT_PATH')
        vault_path = Path(vault_raw).resolve() if vault_raw else (db_path.parent / 'vault')
        vault_path.mkdir(mode=0o700, parents=True, exist_ok=True)
        knowledge_raw = _get_config_value('JOHN_KNOWLEDGE_ROOT')
        if knowledge_raw:
            knowledge_root = Path(knowledge_raw).resolve()
        elif home.name == 'owner' and home.parent.name == 'profiles' and (home.parents[2] / 'knowledge').is_dir():
            knowledge_root = (home.parents[2] / 'knowledge').resolve()
        else:
            knowledge_root = _resolve_knowledge_root(home)
        knowledge_arg = knowledge_root if knowledge_root.is_dir() else None
        state_dbs = {}
        for label, candidate in (('owner', home / 'state.db'), ('default', home.parent / 'default' / 'state.db')):
            if candidate.is_file():
                state_dbs[label] = candidate
        backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
        backup_id = f'john-backup-{stamp}'
        suffix = 1
        while (backup_root / backup_id).exists() or (backup_root / f'{backup_id}.tar.gz').exists():
            backup_id = f'john-backup-{stamp}-{suffix}'
            suffix += 1
        dest = backup_root / backup_id
        created = create_backup(
            db_path,
            vault_path,
            dest,
            knowledge=knowledge_arg,
            state_dbs=state_dbs or None,
            archive=True,
        )
        verified = verify_backup(dest)
        return {
            'id': backup_id,
            'created_at': created.get('created_at', ''),
            'version': verified.get('version', 2),
            'files': verified['files'],
            'total_bytes': verified['total_bytes'],
            'has_archive': True,
            'verified': bool(verified.get('ok')),
        }

    if action == 'backup_archive':
        ident = payload.get('id')
        if not isinstance(ident, str) or not _BACKUP_ID_RE.fullmatch(ident):
            raise ValueError('ID backup tidak valid.')
        archive_path = (backup_root / f'{ident}.tar.gz').resolve(strict=True)
        if not archive_path.is_relative_to(backup_root) or not archive_path.is_file():
            raise LookupError('Arsip backup tidak ditemukan.')
        return {'file': str(archive_path), 'name': archive_path.name}

    raise LookupError('Operasi backup tidak dikenal.')


def _local_machine_operation(payload):
    plugins_dir = str(Path(__file__).parents[1] / 'plugins')
    if plugins_dir not in sys.path:
        sys.path.insert(0, plugins_dir)
    from john.local_machine import APPROVAL_ID_RE, bridge_request, validate_bridge_url

    action = payload['action']
    raw_url = _get_config_value('JOHN_LOCAL_BRIDGE_URL')
    token = _get_config_value('JOHN_LOCAL_BRIDGE_TOKEN')

    if action == 'local_machine_status':
        if not raw_url or not token:
            return {'configured': False, 'connected': False, 'pending': [], 'recent': []}
        validate_bridge_url(raw_url)
        try:
            health = bridge_request(raw_url, token, 'GET', '/health')
            approvals = bridge_request(raw_url, token, 'GET', '/approvals')
            return {
                'configured': True,
                'connected': True,
                'health': health,
                'pending': approvals.get('pending', []),
                'recent': approvals.get('recent', []),
            }
        except ConnectionError as exc:
            return {'configured': True, 'connected': False, 'error': str(exc), 'pending': [], 'recent': []}

    if not raw_url or not token:
        raise ValueError('Local machine bridge belum dikonfigurasi.')

    if action in {'local_machine_approve', 'local_machine_reject'}:
        aid = payload.get('approval_id')
        if not isinstance(aid, str) or not APPROVAL_ID_RE.fullmatch(aid):
            raise ValueError('approval_id tidak valid.')
        op = 'approve' if action == 'local_machine_approve' else 'reject'
        return bridge_request(raw_url, token, 'POST', f'/approvals/{aid}/{op}', {})

    if action == 'local_machine_policy':
        if type(payload.get('read_only_auto')) is not bool:
            raise ValueError('read_only_auto harus boolean.')
        body = {'read_only_auto': payload['read_only_auto']}
        if 'ttl_minutes' in payload:
            body['ttl_minutes'] = payload['ttl_minutes']
        return bridge_request(raw_url, token, 'POST', '/policy', body)

    raise LookupError('Operasi local machine tidak dikenal.')


def main(payload, home):
    if not isinstance(payload, dict):
        raise ValueError('Payload tidak valid.')
    action = payload.get('action')
    if isinstance(action, str) and action.startswith('memory_'):
        return _memory_operation(payload, home)
    if isinstance(action, str) and action.startswith('backup_'):
        return _backup_operation(payload, home)
    if isinstance(action, str) and action.startswith('local_machine_'):
        return _local_machine_operation(payload)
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
        raw = sys.stdin.read(400001)
        payload = json.loads(raw) if len(raw) <= 400000 else None
    except ValueError:
        payload = None
    result = response(payload, home)
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result['ok'] else 1)
