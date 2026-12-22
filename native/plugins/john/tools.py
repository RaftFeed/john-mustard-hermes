"""Native Hermes handlers with transport-derived identity and verified mutations."""

import json
from pathlib import Path
import re
import sqlite3
import urllib.error
import urllib.request
import uuid

from .identity import resolve_caller, resolve_owner_cron_reader
from .schemas import SCHEMAS
from .store import Store, local_day, now_ms, record_id, timestamp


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
            caller = resolve_caller(
                read_session,
                read_config('JOHN_OWNER_IDS', '') or '',
                mapping_dir=read_config('JOHN_WHATSAPP_SESSION', '') or None,
            )
        if name in {'john_contacts', 'john_vault', 'john_runtime', 'john_heartbeat', 'john_reflection', 'john_evolve', 'john_personal_wa', 'john_email', 'john_proactive', 'john_memory', 'john_local_machine'}:
            caller.require_owner()
        if name == 'john_runtime':
            from .runtime import inspect_runtime
            return json.dumps({'ok': True, 'result': inspect_runtime(caller, read_config)}, ensure_ascii=False)
        if name == 'john_memory':
            from .memory_index import execute_memory
            result = execute_memory(name, args, caller=caller, read_config=read_config)
            return json.dumps({'ok': True, 'result': result}, ensure_ascii=False)
        if name == 'john_local_machine':
            from .local_machine import execute_local_machine
            result = execute_local_machine(name, args, caller=caller, read_config=read_config)
            return json.dumps({'ok': True, 'result': result}, ensure_ascii=False)
        # john_briefing, john_heartbeat, john_reflection, john_evolve manage their own stores.
        if name == 'john_briefing':
            from .briefing import execute_briefing
            result = execute_briefing(name, args, caller=caller, read_config=read_config,
                                      dispatch_native=dispatch_native)
            return json.dumps({'ok': True, 'result': result}, ensure_ascii=False)
        if name == 'john_heartbeat':
            from .heartbeat import execute_heartbeat
            result = execute_heartbeat(name, args, caller=caller, read_config=read_config,
                                       dispatch_native=dispatch_native)
            return json.dumps({'ok': True, 'result': result}, ensure_ascii=False)
        if name == 'john_reflection':
            from .reflection import execute_reflection
            result = execute_reflection(name, args, caller=caller, read_config=read_config,
                                        dispatch_native=dispatch_native)
            return json.dumps({'ok': True, 'result': result}, ensure_ascii=False)
        if name == 'john_evolve':
            from .evolution import execute_evolve
            result = execute_evolve(name, args, caller=caller, read_config=read_config)
            return json.dumps({'ok': True, 'result': result}, ensure_ascii=False)
        if name == 'john_personal_wa':
            from .personal_wa import execute_personal_wa
            result = execute_personal_wa(name, args, caller=caller, read_config=read_config,
                                         dispatch_native=dispatch_native)
            return json.dumps({'ok': True, 'result': result}, ensure_ascii=False)
        if name == 'john_email':
            from .email_triage import execute_email
            result = execute_email(name, args, caller=caller, read_config=read_config)
            return json.dumps({'ok': True, 'result': result}, ensure_ascii=False)
        if name == 'john_proactive':
            from .proactive import execute_proactive
            result = execute_proactive(name, args, caller=caller, read_config=read_config)
            return json.dumps({'ok': True, 'result': result}, ensure_ascii=False)
        database = read_config('JOHN_DB_PATH', '')
        if not database:
            raise ValueError('Database John belum dikonfigurasi.')
        display = None
        store = Store(database)
        try:
            owner_ids = read_config('JOHN_OWNER_IDS', '')
            if owner_ids and store.get_setting('owner_ids_cache') != owner_ids:
                store.set_setting('owner_ids_cache', owner_ids)
            if name == 'john_logbook' and caller.chat_id.endswith('@g.us'):
                raise PermissionError('Fitur logbook dan keuangan hanya tersedia di DM.')
            if not caller.owner and not caller.chat_id.endswith('@g.us'):
                if name == 'john_logbook' and not any(
                    store.is_whitelisted_phone(re.sub(r'\D', '', a.split('@')[0]))
                    for a in caller.aliases
                ):
                    raise PermissionError('Akses ditolak: nomor pengirim belum terdaftar di whitelist kontak.')
            result = dispatch(store, caller, name, args, read_config, read_session, dispatch_native)
            if ((name == 'john_notes' and args['action'] in {'save', 'delete'})
                    or (name in {'john_contacts', 'john_vault'} and args['action'] == 'save')):
                _maybe_sync_knowledge_mirror(store, read_config)
            if name in {'john_tasks', 'john_agenda'} and args['action'] == 'list':
                from . import quick_lists as lists
                current = lists.now_ms()
                date = args.get('target_date')
                if not args.get('include_deleted') and (not date or local_day(date)[1] > current):
                    if name == 'john_tasks' and not args.get('include_done'):
                        result = lists.visible_tasks(result, current)
                    elif name == 'john_agenda' and not args.get('include_completed'):
                        result = lists.upcoming_events(result, current)
                display = lists.list_display(result, name, args.get('category'), current=current, store=store)
            elif name in {'john_tasks', 'john_agenda'} and args['action'] != 'list':
                if dispatch_native is None:
                    result['native_reminders'] = {'ok': False, 'error': 'Native cron tidak terhubung dalam konteks ini.'}
                else:
                    from hermes_constants import get_hermes_home
                    from .jobs import TaskCron
                    if name == 'john_agenda':
                        from .agenda import AgendaCron
                        result['native_reminders'] = AgendaCron(store, get_hermes_home(), dispatch_native).sync(caller, result)
                    else:
                        result['native_reminders'] = TaskCron(store, get_hermes_home(), dispatch_native).sync_task(caller, result)
        finally:
            store.close()
        response = {'ok': True, 'result': result}
        if display is not None:
            response['display'] = display
        return json.dumps(response, ensure_ascii=False)
    except (ValueError, LookupError, PermissionError, TypeError, RuntimeError) as error:
        return json.dumps({'ok': False, 'error_type': type(error).__name__, 'error': str(error)}, ensure_ascii=False)
    except sqlite3.Error:
        return json.dumps({'ok': False, 'error_type': 'StorageError',
                           'error': 'Operasi database belum berhasil. Jangan konfirmasi perubahan sebagai sukses.'})
    except OSError:
        return json.dumps({'ok': False, 'error_type': 'FileError',
                           'error': 'Berkas belum dapat diakses. Jangan mengklaim bukti atau ekspor sudah tersimpan.'})


def _maybe_sync_knowledge_mirror(store, read_config):
    # A committed business mutation must succeed even when its derived mirror fails.
    try:
        from .identity import owner_aliases
        from .knowledge import default_knowledge_root
        from .memory_index import sync_business_knowledge
        configured = (read_config('JOHN_KNOWLEDGE_ROOT', '') or '').strip()
        root = Path(configured) if configured else default_knowledge_root(__file__)
        if root.is_dir():
            aliases = owner_aliases(read_config('JOHN_OWNER_IDS', '') or '')
            sync_business_knowledge(store, root, owner_aliases_set=aliases)
    except Exception:
        pass


def configured_vault(store, read_config):
    from .vault import Vault
    root = read_config('JOHN_VAULT_ROOT', '')
    if not root:
        raise ValueError('Vault John belum dikonfigurasi.')
    roots = [item for item in (read_config('JOHN_MEDIA_CACHE_ROOTS', '') or '').split(',') if item]
    legacy = (read_config('JOHN_LEGACY_VAULT_ROOTS', '/app/vault') or '').split(',')
    return Vault(store, root, roots, legacy)


def dispatch(store, caller, name, args, read_config, read_session, dispatch_native=None):
    action = args['action']
    if name == 'john_tasks':
        if action == 'list':
            return store.tasks(caller, **{key: args[key] for key in
                               ('target_date', 'include_done', 'include_deleted', 'assignee') if key in args})
        if action == 'add':
            fields = {key: value for key, value in args.items() if key in
                      {'task', 'deadline', 'description', 'tag', 'category', 'assignee'}}
            return store.add_task(caller, **fields)
        if action == 'restore':
            return store.restore_task(caller, args.get('id'))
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
            return store.notes(caller, key=args.get('key'))
        if action == 'save':
            return store.save_note(caller, args.get('key'), args.get('content'))
        return store.delete_note(caller, args.get('id'))
    if name == 'john_contacts':
        if action == 'list':
            return store.contacts(caller)
        return store.save_contact(caller, **{key: value for key, value in args.items() if key != 'action'})
    if name == 'john_agenda':
        from .agenda import agenda_rows
        if action == 'list':
            return agenda_rows(store, caller, **{key: args[key] for key in
                               ('target_date', 'category', 'include_completed', 'include_deleted') if key in args})
        if action == 'add':
            event = timestamp(args.get('event_at'))
            alert = timestamp(args.get('remind_at'))
            if event is not None and alert is None:
                alert = event - 3600000
            if alert is None:
                raise ValueError('Waktu pengingat atau mulai acara harus jelas.')
            if event is not None and alert > event:
                raise ValueError('Pengingat acara tidak boleh sesudah waktu mulai; buat pengingat terpisah.')
            return store.add_reminder(caller, args.get('message'), alert, event_at=event,
                                      task_type='acara' if event is not None else 'reminder',
                                      recurrence=args.get('recurrence'))
        clause, aliases = store._scope(caller)
        ident = record_id(args.get('id'))
        row = store.db.execute(f'SELECT * FROM reminders WHERE id=? AND {clause}', (ident, *aliases)).fetchone()
        if row is None or (row['deleted_at'] is not None and action not in {'restore', 'reconcile'}):
            raise LookupError('Agenda tidak ditemukan dalam scope sesi ini.')
        if action == 'reconcile':
            return dict(row)
        if action == 'restore':
            return store.update_reminder(caller, ident, {'deleted_at': None, 'status': 'pending'})
        if action == 'complete':
            return store.update_reminder(caller, ident, {'status': 'completed'})
        if action == 'delete':
            return store.update_reminder(caller, ident, {'deleted_at': now_ms()})
        if row['task_type'] == 'scheduled_action':
            raise ValueError('Ubah pekerjaan agent terjadwal melalui cron native; agenda hanya menyimpan riwayatnya.')
        changes = args.get('changes')
        if not isinstance(changes, dict) or not changes or changes.keys() - {'message', 'event_at', 'remind_at', 'recurrence'}:
            raise ValueError('Perubahan agenda tidak valid.')
        changes = dict(changes)
        for key in ('event_at', 'remind_at'):
            if key in changes:
                changes[key] = timestamp(changes[key], nullable=key != 'remind_at')
        # Preserve an event's custom lead time when the user moves its start.
        if 'event_at' in changes and changes['event_at'] is not None and 'remind_at' not in changes:
            lead = row['event_at'] - row['remind_at'] if row['event_at'] else 3600000
            changes['remind_at'] = changes['event_at'] - lead
        event = changes.get('event_at', row['event_at'])
        alert = changes.get('remind_at', row['remind_at'])
        if event is not None and alert is not None and alert > event:
            raise ValueError('Pengingat acara tidak boleh sesudah mulai acara.')
        return store.update_reminder(caller, ident, changes)
    if name == 'john_vault':
        vault = configured_vault(store, read_config)
        if action == 'save':
            return vault.ingest(caller, args.get('path'))
        if action == 'search':
            from .store import text
            query = text(args.get('query'), 'Pencarian', maximum=200).casefold()
            return [row for row in vault.list(caller) if query in
                    (str(row['filename']) + ' ' + str(row['summary'] or '')).casefold()]
        return vault.list(caller) if action == 'list' else vault.get(caller, args.get('id'))
    if name == 'john_logbook':
        from .logbook import Logbook
        logbook = Logbook(store, configured_vault(store, read_config))
        from .message_evidence import current_message
        message = current_message(read_session)
        if action == 'books':
            return logbook.books(caller)
        if action == 'new':
            return logbook.create_book(caller, args.get('name'))
        if action == 'use':
            return logbook.select(caller, args.get('id'))
        if action == 'list':
            return logbook.entries(caller)
        if action == 'draft':
            return logbook.draft(caller, args.get('path'), read_session('HERMES_SESSION_MESSAGE_ID', ''), message=message)
        if action == 'update':
            return logbook.update(caller, args.get('id'), args.get('changes'), message=message)
        if action in {'record', 'add'}:
            return logbook.record(caller, args.get('changes') or args.get('data') or {}, message=message)
        if action in {'enable', 'disable'}:
            caller.require_owner()
            store.set_setting('logbook_enabled', '1' if action == 'enable' else '0')
        if action == 'export':
            root = read_config('JOHN_EXPORT_ROOT', '')
            if not root:
                raise ValueError('Direktori ekspor John belum dikonfigurasi.')
            root = Path(root)
            root.mkdir(parents=True, mode=0o700, exist_ok=True)
            return logbook.export(caller, root / (uuid.uuid4().hex + '.tar.gz'))
        if action in {'link', 'share'}:
            book = logbook.active(caller)
            ident = book.get('spreadsheet_id')
            if not ident:
                return {'available': False, 'reason': 'Spreadsheet belum disinkronkan. Jalankan sync dulu.'}
            url = f'https://docs.google.com/spreadsheets/d/{ident}/edit'
            if action == 'link':
                return {'available': True, 'url': url, 'sharing_unchanged': True}
            # Sharing is only for the authenticated DM's own finance folder.
            if caller.chat_id.endswith('@g.us') or 'keuangan' not in book['name'].lower():
                raise PermissionError('Akses email hanya untuk folder keuangan pribadi melalui DM.')
            if book['name'].startswith('Keuangan - ') and book['name'].removeprefix('Keuangan - ') not in {caller.chat_id, *caller.aliases}:
                raise PermissionError('Hanya boleh membagikan folder keuangan milik sendiri.')
            from .sheets import GoogleClient, finance_target_folder, validate_email
            email = validate_email(args.get('email'))
            credentials = read_config('LOGBOOK_GOOGLE_CREDENTIALS', '')
            folder = read_config('FINANCE_FOLDER_ID', '')
            if not credentials or not folder:
                raise ValueError('Folder keuangan Google belum dikonfigurasi.')
            client = GoogleClient(json.loads(Path(credentials).read_text(encoding='utf-8')))
            target = finance_target_folder(caller, client, book, folder,
                                           read_config('FINANCE_OWNER_FOLDER_ID', '') or '')
            client.ensure_parent(ident, target)
            permission = client.share_reader(target, email)
            return {'shared': True, 'email': email, 'role': permission['role'],
                    'url': url, 'folder_url': f'https://drive.google.com/drive/folders/{target}'}
        if action == 'sync':
            from .locks import exclusive_lock
            from .sheets import GoogleClient, sync_logbooks, sync_user_finance
            credentials = read_config('LOGBOOK_GOOGLE_CREDENTIALS', '')
            if not credentials:
                return {'synced': False, 'reason': 'Google Sheets belum dikonfigurasi.'}
            client = GoogleClient(json.loads(Path(credentials).read_text(encoding='utf-8')))
            folder_id = read_config('LOGBOOK_FOLDER_ID', '') or ''
            finance_folder = read_config('FINANCE_FOLDER_ID', '') or ''
            db_file = store.db.execute('PRAGMA database_list').fetchone()[2]
            sheets_lock = Path(db_file).with_suffix('.sheets.lock') if db_file else None
            if not caller.owner or 'keuangan' in logbook.active(caller).get('name', '').lower():
                def _sync_finance():
                    url = sync_user_finance(store, caller, client, logbook.entries(caller),
                                            folder_id=finance_folder or folder_id, book=logbook.active(caller),
                                            owner_folder_id=read_config('FINANCE_OWNER_FOLDER_ID', '') or '',
                                            relocate=bool(finance_folder), vault=logbook.vault)
                    store.set_setting('logbook_dirty', '0')
                    store.set_setting('logbook_sync_error', '')
                    store.set_setting('logbook_synced_at', str(now_ms()))
                    return {'synced': True, 'url': url}
                if sheets_lock is not None:
                    with exclusive_lock(sheets_lock):
                        return _sync_finance()
                return _sync_finance()
            return sync_logbooks(logbook, caller, client, folder_id=folder_id,
                                  sheet_id=read_config('LOGBOOK_SHEET_ID', '') or '',
                                  owner_folder_id=read_config('LOGBOOK_OWNER_FOLDER_ID', '') or '',
                                  finance_folder_id=finance_folder,
                                  finance_owner_folder_id=read_config('FINANCE_OWNER_FOLDER_ID', '') or '')
        return {'book': logbook.active(caller), 'entries': logbook.entries(caller),
                'automatic_photos': store.get_setting('logbook_enabled') == '1',
                'sync_pending': store.get_setting('logbook_dirty') == '1',
                'sync_error': store.get_setting('logbook_sync_error', '')}
    if name == 'john_tag_members':
        return dispatch_tag_members(caller, action, args, read_config)
    raise ValueError('Tool John tidak dikenal.')


def dispatch_tag_members(caller, action, args, read_config):
    if not caller.chat_id.endswith('@g.us'):
        raise ValueError('Fitur tag member hanya dapat digunakan di dalam grup WhatsApp.')

    bridge_url = (read_config('JOHN_WHATSAPP_BRIDGE_URL', '') or
                  f"http://127.0.0.1:{read_config('HERMES_WHATSAPP_BRIDGE_PORT', '3010')}").rstrip('/')

    # 1. Fetch group metadata & participants
    req = urllib.request.Request(f"{bridge_url}/chat/{caller.chat_id}")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            chat_info = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        body = err.read().decode('utf-8', errors='ignore') if err.fp else ''
        if err.code in (401, 403) or 'admin' in body.lower() or 'forbidden' in body.lower():
            raise PermissionError('Gagal mengakses anggota grup: bot memerlukan akses admin di grup ini untuk melihat anggota.')
        raise RuntimeError(f"Gagal menghubungi WhatsApp bridge ({err.code}): {body or err.reason}")
    except Exception as err:
        raise RuntimeError(f"Gagal menghubungi WhatsApp bridge: {err}")

    raw_participants = chat_info.get('participants', [])
    members = chat_info.get('members', [])
    announce_only = bool(chat_info.get('announce', False))
    is_bot_admin = bool(chat_info.get('isBotAdmin', False))
    bot_id = chat_info.get('botId', '')

    if announce_only and not is_bot_admin:
        raise PermissionError('Gagal melakukan tag: grup ini diatur hanya admin yang dapat mengirim pesan, dan bot belum menjadi admin.')

    participant_jids = []
    if members:
        participant_jids = [m['id'] for m in members if isinstance(m, dict) and m.get('id')]
    elif raw_participants:
        participant_jids = [p if isinstance(p, str) else p.get('id') for p in raw_participants if p]

    if not participant_jids:
        raise PermissionError('Gagal mengambil daftar anggota grup. Kemungkinan bot memerlukan akses admin untuk melihat anggota grup ini.')

    from .mentions import (
        lid_for_phone,
        load_contacts,
        lookup_bridge_contact_name,
        lookup_chat_member_name,
        normalize_jid,
        normalize_phone,
        phone_for_lid,
        record_direct_tag_send,
        resolve_outbound_mentions,
        sanitize_outbound_dashes,
    )
    database = read_config('JOHN_DB_PATH', '') or ''
    session_dir = read_config('JOHN_WHATSAPP_SESSION', '') or ''
    contacts = load_contacts(database)
    phone_to_name = {c['phone']: c['name'] for c in contacts}
    alias_to_phone = {
        alias.casefold(): c['phone']
        for c in contacts
        for alias in c['aliases']
    }

    raw_members = [dict(m) for m in members if isinstance(m, dict) and m.get('id')] if members else [
        {'id': jid} for jid in participant_jids
    ]
    enriched = []
    for entry in raw_members:
        jid = entry['id']
        norm = normalize_jid(jid)
        p_phone = str(entry.get('phoneNumber') or '').strip()
        if not p_phone:
            p_phone = phone_for_lid(norm, session_dir=session_dir, database=database) if norm.endswith('@lid') else normalize_phone(norm)
            if p_phone:
                entry['phoneNumber'] = p_phone
        if not str(entry.get('username') or '').strip():
            p_name = (
                (phone_to_name.get(p_phone, '') if p_phone else '')
                or lookup_chat_member_name(caller.chat_id, norm)
                or lookup_bridge_contact_name(norm, session_dir=session_dir, database=database)
                or ''
            )
            if p_name:
                entry['username'] = p_name
        enriched.append(entry)
    members = enriched

    if action == 'list':
        return {
            'chat_id': caller.chat_id,
            'group_name': chat_info.get('name', ''),
            'total_members': len(participant_jids),
            'is_bot_admin': is_bot_admin,
            'announce_only': announce_only,
            'members': members if members else [{'id': p} for p in participant_jids]
        }

    bot_ids = set()
    if bot_id:
        norm_bot = normalize_jid(bot_id).lower()
        bot_ids.add(norm_bot)
        if norm_bot.endswith('@lid'):
            b_phone = phone_for_lid(norm_bot, session_dir=session_dir, database=database)
            if b_phone:
                bot_ids.add(f'{b_phone}@s.whatsapp.net')
        elif norm_bot.endswith('@s.whatsapp.net'):
            b_lid = lid_for_phone(norm_bot.split('@', 1)[0], session_dir=session_dir, database=database)
            if b_lid:
                bot_ids.add(f'{b_lid}@lid')
    for extra_bot in (chat_info.get('botIds') or ()):
        if isinstance(extra_bot, str) and extra_bot:
            bot_ids.add(normalize_jid(extra_bot).lower())

    target_jids = []
    if action == 'all':
        target_jids = [jid for jid in participant_jids if jid and normalize_jid(jid).lower() not in bot_ids]
        if not target_jids:
            target_jids = list(participant_jids)
        if not target_jids:
            raise ValueError('Tidak ada anggota grup yang dapat di-tag.')

    elif action == 'members':
        targets = args.get('targets') or []
        if not targets:
            raise ValueError('Tentukan target anggota yang ingin di-tag (nama, nomor telepon, atau ID).')

        matched = []
        for t in targets:
            t_str = str(t).strip().lstrip('@').lower()
            t_digits = re.sub(r'\D', '', t_str)
            has_id_digits = len(t_digits) >= 6
            found = False
            for m in members:
                m_id = str(m.get('id', '')).lower()
                m_phone = str(m.get('phoneNumber', ''))
                m_user = str(m.get('username', '')).lower()
                if (t_str and (t_str == m_id or t_str in m_user)) or (has_id_digits and (t_digits in m_phone or t_digits in m_id)):
                    if m['id'] not in matched:
                        matched.append(m['id'])
                    found = True
            if not found and t_str in alias_to_phone:
                c_phone = alias_to_phone[t_str]
                c_lid = lid_for_phone(c_phone, session_dir=session_dir, database=database)
                for candidate in ([f"{c_lid}@lid"] if c_lid else []) + [f"{c_phone}@s.whatsapp.net"]:
                    for jid in participant_jids:
                        if normalize_jid(jid).lower() == candidate.lower():
                            if jid not in matched:
                                matched.append(jid)
                            found = True
                            break
                    if found:
                        break
            if not found and has_id_digits:
                norm_t_phone = normalize_phone(t_digits)
                t_lid = lid_for_phone(norm_t_phone, session_dir=session_dir, database=database)
                for candidate in ([f"{t_lid}@lid"] if t_lid else []) + [f"{norm_t_phone}@s.whatsapp.net"]:
                    for jid in participant_jids:
                        if normalize_jid(jid).lower() == candidate.lower():
                            if jid not in matched:
                                matched.append(jid)
                            found = True
                            break
                    if found:
                        break
            if not found:
                for jid in participant_jids:
                    jid_lower = jid.lower()
                    if (t_str and t_str in jid_lower) or (has_id_digits and t_digits in jid_lower):
                        if jid not in matched:
                            matched.append(jid)
                        found = True
            if not found and has_id_digits:
                norm_t_phone = normalize_phone(t_digits)
                formatted_jid = f"{norm_t_phone}@s.whatsapp.net"
                if formatted_jid not in matched:
                    matched.append(formatted_jid)
        if not matched:
            raise ValueError(f"Tidak dapat menemukan anggota yang sesuai dengan target: {targets}")
        target_jids = matched

    user_msg = (args.get('message') or '').strip()
    if action == 'all':
        # Native WhatsApp @all mention
        if re.search(r'@(?:all|semua)\b', user_msg, re.IGNORECASE):
            full_message = user_msg
        elif user_msg:
            full_message = f"@all {user_msg}"
        else:
            full_message = "@all Halo semuanya! 👋"
        mention_all = True
    else:
        mention_all = False
        if user_msg:
            resolved_msg, _ = resolve_outbound_mentions(
                user_msg,
                chat_id=caller.chat_id,
                database=database,
                session_dir=session_dir,
                participants=participant_jids,
                authoritative_participants=True,
            )
            missing_tokens = ' '.join(
                f"@{jid.split('@')[0]}" for jid in target_jids
                if f"@{jid.split('@')[0]}" not in resolved_msg
            )
            full_message = f"{resolved_msg}\n\n{missing_tokens}" if missing_tokens else resolved_msg
        else:
            tag_tokens = ' '.join(f"@{jid.split('@')[0]}" for jid in target_jids)
            full_message = tag_tokens if tag_tokens else "Halo! 👋"

    full_message = sanitize_outbound_dashes(full_message)
    send_payload = {
        'chatId': caller.chat_id,
        'message': full_message,
        'mentions': target_jids,
        'mentionAll': mention_all
    }
    send_req = urllib.request.Request(
        f"{bridge_url}/send",
        data=json.dumps(send_payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'}
    )
    try:
        with urllib.request.urlopen(send_req, timeout=30) as send_resp:
            resp_data = json.loads(send_resp.read().decode('utf-8'))
            if not resp_data.get('success'):
                raise RuntimeError(resp_data.get('error', 'Gagal mengirim pesan tag.'))
    except urllib.error.HTTPError as err:
        body = err.read().decode('utf-8', errors='ignore') if err.fp else ''
        if err.code in (401, 403) or 'admin' in body.lower() or 'forbidden' in body.lower():
            raise PermissionError('Gagal mengirim tag: bot memerlukan akses admin untuk mengirim pesan atau me-mention anggota di grup ini.')
        raise RuntimeError(f"Gagal mengirim pesan tag ({err.code}): {body or err.reason}")
    except Exception as err:
        raise RuntimeError(f"Gagal mengirim pesan tag ke grup: {err}")

    record_direct_tag_send(caller.chat_id)
    return {
        'success': True,
        'action': action,
        'group_name': chat_info.get('name', ''),
        'tagged_count': len(target_jids),
        'tagged_members': target_jids,
        'message_sent': user_msg or full_message,
        'already_delivered': True,
        'instruction': 'Pesan tag sudah terkirim langsung ke grup. Jangan ulangi pesan; balas hanya [NO_REPLY].',
    }


def register_tools(ctx):
    for definition in SCHEMAS:
        name = definition['name']

        def handler(args, _name=name):
            return execute(_name, args, dispatch_native=dispatch_business_cron)

        ctx.register_tool(name=name, toolset='john', schema=definition, handler=handler,
                          description=definition['description'])


def dispatch_business_cron(name, args):
    """Internal scheduler capability; never expose arbitrary cron to restricted chats.

    Called only by TaskCron/AgendaCron after a scoped database mutation. Their
    scripts and delivery destinations are generated by trusted business code.
    """
    if name != 'cronjob_manage':
        raise ValueError('Unsupported business scheduler operation.')
    from tools.cronjob_tools import cronjob
    return cronjob(**args)
