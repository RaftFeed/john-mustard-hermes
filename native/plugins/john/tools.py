"""Native Hermes handlers with transport-derived identity and verified mutations."""

import json
import sqlite3

from .identity import resolve_caller
from .schemas import SCHEMAS
from .store import Store, now_ms, record_id


def execute(name, args, *, read_session=None, read_config=None):
    if read_session is None:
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
        caller = resolve_caller(read_session, read_config('JOHN_OWNER_IDS', '') or '')
        database = read_config('JOHN_DB_PATH', '')
        if not database:
            raise ValueError('Database John belum dikonfigurasi.')
        store = Store(database)
        try:
            result = dispatch(store, caller, name, args)
        finally:
            store.close()
        return json.dumps({'ok': True, 'result': result}, ensure_ascii=False)
    except (ValueError, LookupError, PermissionError, TypeError) as error:
        return json.dumps({'ok': False, 'error_type': type(error).__name__, 'error': str(error)}, ensure_ascii=False)
    except sqlite3.Error:
        return json.dumps({'ok': False, 'error_type': 'StorageError',
                           'error': 'Operasi database belum berhasil. Jangan konfirmasi perubahan sebagai sukses.'})


def dispatch(store, caller, name, args):
    action = args['action']
    if name == 'john_tasks':
        if action == 'list':
            return store.tasks(caller)
        if action == 'add':
            fields = {key: value for key, value in args.items() if key not in {'action', 'id', 'changes'}}
            return store.add_task(caller, **fields)
        if action == 'delete':
            return store.update_task(caller, args.get('id'), {'deleted_at': now_ms()})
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
    raise ValueError('Tool John tidak dikenal.')


def register_tools(ctx):
    for definition in SCHEMAS:
        name = definition['name']

        def handler(args, _name=name):
            return execute(_name, args)

        ctx.register_tool(name=name, toolset='john', schema=definition, handler=handler,
                          description=definition['description'])
