"""Native Hermes handlers with transport-derived identity and verified mutations."""

import json
from pathlib import Path
import sqlite3
import uuid

from .identity import resolve_caller, resolve_owner_cron_reader
from .schemas import SCHEMAS
from .store import Store, now_ms, record_id


def execute(name, args, *, read_session=None, read_config=None, dispatch_native=None):
    if read_session is None:
        # Explicitly documented in the upstream plugin guide, "Current session":
        # use this task-local API rather than ambient os.environ for caller identity.
        from gateway.session_context import get_session_env
        read_session = get_session_env
    if read_config is None:
        from agent.secret_scope import get_secret
        read_config = get_secret
    try:
        definition = next((item for item in SCHEMAS if item['name'] == name), None)
        if definition is None or not isinstance(args, dict):
            raise ValueError('Tool John tidak valid.')
        properties = definition['parameters']['properties']
        if args.keys() - properties.keys() or args.get('action') not in properties['action']['enum']:
            raise ValueError('Argumen tool John tidak valid.')
        if not read_session('HERMES_SESSION_PLATFORM', ''):
            caller = resolve_owner_cron_reader(name, args, read_session, read_config)
        else:
            caller = resolve_caller(read_session, read_config('JOHN_OWNER_IDS', '') or '')
        if name in {'john_contacts', 'john_vault', 'john_logbook'}:
            caller.require_owner()
        database = read_config('JOHN_DB_PATH', '')
        if not database:
            raise ValueError('Database John belum dikonfigurasi.')
        store = Store(database)
        try:
            result = dispatch(store, caller, name, args, read_config, read_session)
            if name == 'john_tasks' and args['action'] != 'list':
                if not caller.owner:
                    result['native_reminders'] = {'ok': True, 'enabled': False}
                elif dispatch_native is None:
                    result['native_reminders'] = {'ok': False, 'error': 'Native cron tidak terhubung dalam konteks ini.'}
                else:
                    from hermes_constants import get_hermes_home
                    from .jobs import TaskCron
                    result['native_reminders'] = TaskCron(store, get_hermes_home(), dispatch_native).sync_task(caller, result)
        finally:
            store.close()
        return json.dumps({'ok': True, 'result': result}, ensure_ascii=False)
    except (ValueError, LookupError, PermissionError, TypeError) as error:
        return json.dumps({'ok': False, 'error_type': type(error).__name__, 'error': str(error)}, ensure_ascii=False)
    except sqlite3.Error:
        return json.dumps({'ok': False, 'error_type': 'StorageError',
                           'error': 'Operasi database belum berhasil. Jangan konfirmasi perubahan sebagai sukses.'})
    except OSError:
        return json.dumps({'ok': False, 'error_type': 'FileError',
                           'error': 'Berkas belum dapat diakses. Jangan mengklaim bukti atau ekspor sudah tersimpan.'})


def configured_vault(store, read_config):
    from .vault import Vault
    root = read_config('JOHN_VAULT_ROOT', '')
    if not root:
        raise ValueError('Vault John belum dikonfigurasi.')
    roots = [item for item in (read_config('JOHN_MEDIA_CACHE_ROOTS', '') or '').split(',') if item]
    legacy = (read_config('JOHN_LEGACY_VAULT_ROOTS', '/app/vault') or '').split(',')
    return Vault(store, root, roots, legacy)


def dispatch(store, caller, name, args, read_config, read_session):
    action = args['action']
    if name == 'john_tasks':
        if action == 'list':
            return store.tasks(caller)
        if action == 'add':
            fields = {key: value for key, value in args.items() if key not in {'action', 'id', 'changes'}}
            return store.add_task(caller, **fields)
        if action == 'delete':
            return store.update_task(caller, args.get('id'), {'deleted_at': now_ms()})
        if action == 'reconcile':
            clause, aliases = store._scope(caller)
            row = store.db.execute(f'SELECT * FROM todos WHERE id=? AND {clause}',
                                    (record_id(args.get('id')), *aliases)).fetchone()
            if row is None:
                raise LookupError('Tugas tidak ditemukan dalam scope sesi ini.')
            return dict(row)
        return store.update_task(caller, args.get('id'), args.get('changes'))
    if name == 'john_notes':
        if action == 'list':
            return store.notes(caller)
        if action == 'save':
            return store.save_note(caller, args.get('key'), args.get('content'))
        return store.delete_note(caller, args.get('id'))
    if name == 'john_contacts':
        if action == 'list':
            return store.contacts(caller)
        return store.save_contact(caller, **{key: value for key, value in args.items() if key != 'action'})
    if name == 'john_agenda':
        if action == 'list':
            return store.reminders(caller)
        clause, aliases = store._scope(caller)
        ident = record_id(args.get('id'))
        with store.db:
            row = store.db.execute(f'SELECT * FROM reminders WHERE id=? AND {clause} AND deleted_at IS NULL',
                                   (ident, *aliases)).fetchone()
            if row is None:
                raise LookupError('Pengingat tidak ditemukan dalam scope sesi ini.')
            if action == 'complete':
                store.db.execute('UPDATE reminders SET status=? WHERE id=?', ('completed', ident))
            else:
                store.db.execute('UPDATE reminders SET deleted_at=? WHERE id=?', (now_ms(), ident))
            return dict(store.db.execute('SELECT * FROM reminders WHERE id=?', (ident,)).fetchone())
    if name == 'john_vault':
        vault = configured_vault(store, read_config)
        return vault.list(caller) if action == 'list' else vault.get(caller, args.get('id'))
    if name == 'john_logbook':
        from .logbook import Logbook
        logbook = Logbook(store, configured_vault(store, read_config))
        if action == 'books':
            return logbook.books(caller)
        if action == 'new':
            return logbook.create_book(caller, args.get('name'))
        if action == 'use':
            return logbook.select(caller, args.get('id'))
        if action == 'list':
            return logbook.entries(caller)
        if action == 'draft':
            return logbook.draft(caller, args.get('path'), read_session('HERMES_SESSION_MESSAGE_ID', ''))
        if action == 'update':
            return logbook.update(caller, args.get('id'), args.get('changes'))
        if action in {'enable', 'disable'}:
            store.set_setting('logbook_enabled', '1' if action == 'enable' else '0')
        if action == 'export':
            root = read_config('JOHN_EXPORT_ROOT', '')
            if not root:
                raise ValueError('Direktori ekspor John belum dikonfigurasi.')
            root = Path(root)
            root.mkdir(parents=True, mode=0o700, exist_ok=True)
            return logbook.export(caller, root / (uuid.uuid4().hex + '.tar.gz'))
        if action == 'sync':
            from .sheets import GoogleClient, sync_logbooks
            credentials = read_config('LOGBOOK_GOOGLE_CREDENTIALS', '')
            if not credentials:
                return {'synced': False, 'reason': 'Google Sheets belum dikonfigurasi.'}
            client = GoogleClient(json.loads(Path(credentials).read_text(encoding='utf-8')))
            return sync_logbooks(logbook, caller, client, folder_id=read_config('LOGBOOK_FOLDER_ID', '') or '',
                                  sheet_id=read_config('LOGBOOK_SHEET_ID', '') or '')
        return {'book': logbook.active(caller), 'entries': logbook.entries(caller),
                'automatic_photos': store.get_setting('logbook_enabled') == '1',
                'sync_pending': store.get_setting('logbook_dirty') == '1',
                'sync_error': store.get_setting('logbook_sync_error', '')}
    raise ValueError('Tool John tidak dikenal.')


def register_tools(ctx):
    for definition in SCHEMAS:
        name = definition['name']

        def handler(args, _name=name):
            return execute(_name, args, dispatch_native=ctx.dispatch_tool)

        ctx.register_tool(name=name, toolset='john', schema=definition, handler=handler,
                          description=definition['description'])
