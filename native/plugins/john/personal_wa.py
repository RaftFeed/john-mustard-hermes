"""Owner-DM-only control plane for the read-only personal WA (#1) sidecar."""

from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request

from .knowledge import default_knowledge_root

DEFAULT_URL = 'http://127.0.0.1:3015'

_GROUP_JID_RE = re.compile(r'^\d+(?:-\d+)?@g\.us$')
_USER_JID_RE = re.compile(r'^\d{5,20}@(?:s\.whatsapp\.net|lid)$')
_BARE_DIGITS_RE = re.compile(r'^\+?\d{5,20}$')
_DEVICE_SUFFIX_RE = re.compile(r':\d+(?=@)')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Redirect tidak diizinkan untuk gateway lokal.')


def validate_loopback_url(url):
    parsed = urllib.parse.urlsplit(str(url or '').strip())
    if parsed.scheme != 'http' or parsed.hostname not in {'127.0.0.1', 'localhost'} or parsed.username:
        raise ValueError('URL sidecar Personal WA wajib loopback http://127.0.0.1 atau http://localhost.')
    return parsed.geturl().rstrip('/')


def normalize_jid(value):
    raw = str(value or '').strip()
    if not raw:
        raise ValueError('chat_id WhatsApp wajib diisi.')
    cleaned = _DEVICE_SUFFIX_RE.sub('', raw)
    if cleaned.endswith('@c.us'):
        cleaned = cleaned[:-5] + '@s.whatsapp.net'
    elif _BARE_DIGITS_RE.fullmatch(cleaned):
        cleaned = cleaned.lstrip('+') + '@s.whatsapp.net'
    if not (_GROUP_JID_RE.fullmatch(cleaned) or _USER_JID_RE.fullmatch(cleaned)):
        raise ValueError(f'Format chat_id WhatsApp tidak valid: {raw}')
    return cleaned


def _clean_text(value, limit=120):
    text = re.sub(r'[\x00-\x1f\x7f]+', ' ', str(value or ''))
    text = text.replace('\u2014', '-').replace('\u2013', '-')
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:limit]


def _default_loopback_get(url, *, headers=None, timeout=3):
    target = validate_loopback_url(url)
    req = urllib.request.Request(target, headers=headers or {}, method='GET')
    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read(1024 * 1024).decode('utf-8'))


def _read_setting(read_config, key, default=''):
    if callable(read_config):
        val = read_config(key, '')
        return str(val).strip() if val else default
    try:
        from agent.secret_scope import get_secret
        val = (get_secret(key, '') or '').strip()
        if val:
            return val
    except Exception:
        pass
    val = (os.environ.get(key, '') or '').strip()
    return val if val else default


def resolve_personal_wa_config(read_config=None, *, install_root=None, knowledge_root=None,
                               personal_wa_dir=None, personal_wa_url=None, personal_wa_token=None):
    raw_dir = str(personal_wa_dir or '').strip() or _read_setting(read_config, 'JOHN_PERSONAL_WA_DIR', '')
    if raw_dir:
        data_dir = Path(raw_dir).expanduser()
    elif install_root:
        data_dir = Path(install_root) / 'personal-wa'
    elif knowledge_root:
        data_dir = Path(knowledge_root).expanduser().parent / 'personal-wa'
    else:
        kroot = _read_setting(read_config, 'JOHN_KNOWLEDGE_ROOT', '')
        base = Path(kroot).expanduser().parent if kroot else default_knowledge_root(__file__).parent
        data_dir = base / 'personal-wa'

    raw_db = _read_setting(read_config, 'JOHN_PERSONAL_WA_DB', '')
    db_path = Path(raw_db).expanduser() if raw_db else (data_dir / 'personal_wa.db')
    session_dir = data_dir / 'session'

    explicit_url = str(personal_wa_url or '').strip() or _read_setting(read_config, 'JOHN_PERSONAL_WA_URL', '')
    url = validate_loopback_url(explicit_url or DEFAULT_URL)

    token = str(personal_wa_token or '').strip() or _read_setting(read_config, 'JOHN_PERSONAL_WA_TOKEN', '')
    if not token:
        token_file = data_dir / 'api.token'
        try:
            if token_file.is_file():
                token = token_file.read_text(encoding='utf-8').strip()
        except OSError:
            token = ''

    return {
        'data_dir': data_dir,
        'db_path': db_path,
        'session_dir': session_dir,
        'url': url,
        'explicit_url': explicit_url,
        'token': token,
    }


class PersonalWaStore:
    """Isolated store for personal_wa.db (never opens bot.db)."""

    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.db = sqlite3.connect(str(self.db_path), timeout=10)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute('PRAGMA journal_mode=WAL')
            self.db.execute('PRAGMA busy_timeout=5000')
            self.db.executescript('''
                CREATE TABLE IF NOT EXISTS chat_directory (
                    chat_id TEXT PRIMARY KEY,
                    chat_name TEXT NOT NULL DEFAULT '',
                    chat_type TEXT NOT NULL DEFAULT 'dm',
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS whitelist (
                    chat_id TEXT PRIMARY KEY,
                    chat_name TEXT NOT NULL DEFAULT '',
                    role_label TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    added_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id TEXT NOT NULL,
                    message_id TEXT NOT NULL,
                    sender_name TEXT NOT NULL DEFAULT '',
                    sender_jid TEXT NOT NULL DEFAULT '',
                    from_me INTEGER NOT NULL DEFAULT 0,
                    ts REAL NOT NULL,
                    body TEXT NOT NULL DEFAULT '',
                    quoted_body TEXT NOT NULL DEFAULT '',
                    media_kind TEXT NOT NULL DEFAULT '',
                    media_hint TEXT NOT NULL DEFAULT '',
                    processed_at REAL,
                    UNIQUE(chat_id, message_id)
                );
                CREATE TABLE IF NOT EXISTS media_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_row_id INTEGER NOT NULL,
                    chat_id TEXT NOT NULL,
                    media_key_json TEXT NOT NULL,
                    mime_type TEXT NOT NULL DEFAULT '',
                    file_size INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_personal_wa_messages_unprocessed
                    ON messages(processed_at, ts);
                CREATE INDEX IF NOT EXISTS idx_personal_wa_messages_chat_ts
                    ON messages(chat_id, ts);
            ''')
            self.db.commit()
        except Exception:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def list_chats(self, *, query='', whitelisted_only=False, limit=50):
        safe_limit = max(1, min(200, int(limit or 50)))
        dir_rows = {
            row['chat_id']: dict(row)
            for row in self.db.execute(
                'SELECT chat_id, chat_name, chat_type, updated_at FROM chat_directory'
            ).fetchall()
        }
        wl_rows = {
            row['chat_id']: dict(row)
            for row in self.db.execute(
                'SELECT chat_id, chat_name, role_label, enabled, added_at FROM whitelist WHERE enabled = 1'
            ).fetchall()
        }

        merged = []
        for cid in sorted(set(dir_rows) | set(wl_rows)):
            d = dir_rows.get(cid, {})
            w = wl_rows.get(cid)
            is_wl = w is not None
            if whitelisted_only and not is_wl:
                continue
            name = (w.get('chat_name') if w else '') or d.get('chat_name', '')
            ctype = d.get('chat_type') or ('group' if cid.endswith('@g.us') else 'dm')
            merged.append({
                'chat_id': cid,
                'chat_name': name,
                'chat_type': ctype,
                'whitelisted': is_wl,
                'role_label': w.get('role_label', '') if w else '',
                'updated_at': d.get('updated_at') or (w.get('added_at') if w else 0),
            })

        q = str(query or '').strip().casefold()
        if q:
            merged = [
                item for item in merged
                if q in item['chat_name'].casefold()
                or q in item['chat_id'].casefold()
                or q in item['role_label'].casefold()
            ]

        merged.sort(key=lambda item: (not item['whitelisted'], -(item['updated_at'] or 0), item['chat_id']))
        return merged[:safe_limit]

    def resolve_chat_target(self, *, chat_id='', chat_name='', whitelisted_only=False):
        raw_id = str(chat_id or '').strip()
        raw_name = _clean_text(chat_name, 120)
        if raw_id:
            norm_id = normalize_jid(raw_id)
            row_w = self.db.execute(
                'SELECT chat_name FROM whitelist WHERE chat_id=? AND enabled=1', (norm_id,)
            ).fetchone()
            row_d = self.db.execute(
                'SELECT chat_name FROM chat_directory WHERE chat_id=?', (norm_id,)
            ).fetchone()
            resolved_name = raw_name or (row_w['chat_name'] if row_w and row_w['chat_name'] else '') or (
                row_d['chat_name'] if row_d and row_d['chat_name'] else ''
            )
            return norm_id, resolved_name

        if not raw_name:
            raise ValueError('Berikan chat_id atau chat_name untuk memilih chat.')

        candidates = self.list_chats(whitelisted_only=whitelisted_only, query=raw_name, limit=200)
        needle = raw_name.casefold()
        exact = [item for item in candidates if item['chat_name'].casefold() == needle]
        matches = exact if exact else [item for item in candidates if needle in item['chat_name'].casefold()]
        if not matches:
            scope_note = 'daftar whitelist' if whitelisted_only else 'direktori chat WA #1'
            raise ValueError(f'Chat "{raw_name}" tidak ditemukan di {scope_note}.')
        if len(matches) > 1:
            names = ', '.join(f"{m['chat_name'] or m['chat_id']} ({m['chat_id']})" for m in matches[:4])
            raise ValueError(f'Nama chat "{raw_name}" cocok lebih dari satu chat: {names}. Gunakan chat_id spesifik.')
        chosen = matches[0]
        return chosen['chat_id'], chosen['chat_name'] or raw_name

    def whitelist_add(self, *, chat_id='', chat_name='', role_label=''):
        target_id, resolved_name = self.resolve_chat_target(chat_id=chat_id, chat_name=chat_name, whitelisted_only=False)
        clean_name = _clean_text(chat_name or resolved_name, 120)
        clean_role = _clean_text(role_label, 60)
        now = time.time_ns() // 1_000_000
        with self.db:
            self.db.execute(
                '''INSERT INTO whitelist (chat_id, chat_name, role_label, enabled, added_at)
                   VALUES (?, ?, ?, 1, ?)
                   ON CONFLICT(chat_id) DO UPDATE SET
                     chat_name = CASE WHEN excluded.chat_name != '' THEN excluded.chat_name ELSE whitelist.chat_name END,
                     role_label = CASE WHEN excluded.role_label != '' THEN excluded.role_label ELSE whitelist.role_label END,
                     enabled = 1,
                     added_at = excluded.added_at''',
                (target_id, clean_name, clean_role, now),
            )
            row = self.db.execute(
                'SELECT chat_id, chat_name, role_label, enabled, added_at FROM whitelist WHERE chat_id=?',
                (target_id,),
            ).fetchone()
        return {
            'chat_id': row['chat_id'],
            'chat_name': row['chat_name'],
            'role_label': row['role_label'],
            'enabled': bool(row['enabled']),
            'added_at': row['added_at'],
        }

    def whitelist_remove(self, *, chat_id='', chat_name=''):
        target_id, resolved_name = self.resolve_chat_target(chat_id=chat_id, chat_name=chat_name, whitelisted_only=True)
        with self.db:
            cur = self.db.execute(
                'UPDATE whitelist SET enabled = 0 WHERE chat_id = ? AND enabled = 1',
                (target_id,),
            )
            if cur.rowcount != 1:
                raise LookupError(f'Chat {target_id} tidak ada di whitelist aktif.')
        return {
            'chat_id': target_id,
            'chat_name': resolved_name,
            'removed': True,
        }

    def stats(self):
        wl = self.db.execute('SELECT COUNT(*) FROM whitelist WHERE enabled = 1').fetchone()[0]
        dc = self.db.execute('SELECT COUNT(*) FROM chat_directory').fetchone()[0]
        mc = self.db.execute('SELECT COUNT(*) FROM messages').fetchone()[0]
        uc = self.db.execute('SELECT COUNT(*) FROM messages WHERE processed_at IS NULL').fetchone()[0]
        return {
            'whitelist_count': int(wl),
            'directory_count': int(dc),
            'message_count': int(mc),
            'unprocessed_count': int(uc),
        }


def fetch_sidecar_health(url, token='', *, http_get=None):
    target_base = validate_loopback_url(url)
    getter = http_get or _default_loopback_get
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    try:
        status_code, payload = getter(f'{target_base}/health', headers=headers, timeout=3)
    except urllib.error.HTTPError as err:
        return {
            'reachable': True,
            'http_status': int(err.code),
            'connected': False,
            'status': 'unauthorized' if err.code in (401, 403) else f'http_{err.code}',
            'read_only': True,
            'qr_pending': False,
            'whitelist_count': 0,
            'directory_count': 0,
            'error': f'HTTP {err.code}',
        }
    except Exception as err:
        return {
            'reachable': False,
            'http_status': None,
            'connected': False,
            'status': 'unreachable',
            'read_only': True,
            'qr_pending': False,
            'whitelist_count': 0,
            'directory_count': 0,
            'error': _clean_text(str(err), 160),
        }

    if status_code >= 400 or not isinstance(payload, dict):
        return {
            'reachable': True,
            'http_status': int(status_code),
            'connected': False,
            'status': 'error',
            'read_only': True,
            'qr_pending': False,
            'whitelist_count': 0,
            'directory_count': 0,
            'error': f'HTTP {status_code}',
        }

    return {
        'reachable': True,
        'http_status': int(status_code),
        'connected': bool(payload.get('connected')),
        'status': str(payload.get('status') or ('connected' if payload.get('connected') else 'disconnected')),
        'read_only': bool(payload.get('read_only', True)),
        'qr_pending': bool(payload.get('qr_pending')),
        'whitelist_count': int(payload.get('whitelist_count') or 0),
        'directory_count': int(payload.get('directory_count') or 0),
        'error': _clean_text(payload.get('last_error', ''), 160),
    }


def _fetch_live_chats(url, token='', *, http_get=None):
    target_base = validate_loopback_url(url)
    getter = http_get or _default_loopback_get
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    try:
        status_code, payload = getter(f'{target_base}/chats', headers=headers, timeout=3)
        if status_code == 200 and isinstance(payload, dict) and isinstance(payload.get('chats'), list):
            return payload['chats']
    except Exception:
        return []
    return []


def execute_personal_wa(name, args, *, caller, read_config=None, http_get=None,
                        dispatch_native=None, llm_call=None, vision_call=None):
    del name
    caller.require_owner()
    if caller.chat_id.endswith('@g.us'):
        raise PermissionError('Fitur ini hanya tersedia di DM owner.')

    action = args['action']
    cfg = resolve_personal_wa_config(read_config)
    paired = (cfg['session_dir'] / 'creds.json').is_file()

    def _open_bot_store():
        from .store import Store
        database = _read_setting(read_config, 'JOHN_DB_PATH', '')
        if not database:
            raise ValueError('Database John belum dikonfigurasi.')
        return Store(database)

    def _knowledge_root():
        kroot = _read_setting(read_config, 'JOHN_KNOWLEDGE_ROOT', '')
        return Path(kroot).expanduser() if kroot else default_knowledge_root(__file__)

    def _home_dir():
        try:
            from hermes_constants import get_hermes_home
            return Path(get_hermes_home())
        except Exception:
            return None

    with closing(PersonalWaStore(cfg['db_path'])) as store:
        if action == 'status':
            health = fetch_sidecar_health(cfg['url'], cfg['token'], http_get=http_get)
            whitelist = store.list_chats(whitelisted_only=True, limit=100)
            result = {
                'paired': paired,
                'read_only': True,
                'sidecar': health,
                'db_stats': store.stats(),
                'whitelist': whitelist,
            }
            if not paired:
                result['note'] = (
                    'WA #1 belum di-pair. Jalankan helper SSH: '
                    'python native/scripts/pair_personal_wa.py --install-unit'
                )
            return result

        if action == 'list_chats':
            chats = store.list_chats(
                query=args.get('query', ''),
                whitelisted_only=bool(args.get('whitelisted_only', False)),
                limit=int(args.get('limit') or 50),
            )
            if not chats and not args.get('whitelisted_only'):
                live = _fetch_live_chats(cfg['url'], cfg['token'], http_get=http_get)
                q = str(args.get('query', '') or '').strip().casefold()
                for entry in live:
                    if not isinstance(entry, dict) or not entry.get('chat_id'):
                        continue
                    cid = str(entry['chat_id'])
                    cname = str(entry.get('chat_name') or '')
                    if q and q not in cname.casefold() and q not in cid.casefold():
                        continue
                    chats.append({
                        'chat_id': cid,
                        'chat_name': cname,
                        'chat_type': entry.get('chat_type') or ('group' if cid.endswith('@g.us') else 'dm'),
                        'whitelisted': False,
                        'role_label': '',
                        'updated_at': entry.get('updated_at') or 0,
                    })
                chats = chats[:int(args.get('limit') or 50)]
            return {'chats': chats, 'total': len(chats), 'paired': paired}

        if action == 'whitelist_add':
            added = store.whitelist_add(
                chat_id=args.get('chat_id', ''),
                chat_name=args.get('chat_name', ''),
                role_label=args.get('role_label', ''),
            )
            return {
                **added,
                'note': 'Chat masuk whitelist. Sidecar read-only WA #1 memuat ulang whitelist maksimal dalam 10 detik.',
            }

        if action == 'whitelist_remove':
            removed = store.whitelist_remove(
                chat_id=args.get('chat_id', ''),
                chat_name=args.get('chat_name', ''),
            )
            try:
                from .personal_wa_media import purge_chat_media
                pwa_base = store.db_path.resolve().parent
                purge_chat_media(
                    store,
                    removed['chat_id'],
                    tmp_root=pwa_base / 'tmp',
                    media_root=pwa_base / 'media',
                )
            except Exception:
                pass
            return removed

        if action == 'read_media':
            from .personal_wa_media import (
                DEFAULT_LLM_URL as DEFAULT_VISION_URL,
                DEFAULT_VISION_MODEL,
                read_whitelisted_media,
            )
            pwa_base = store.db_path.resolve().parent
            api_url = (
                _read_setting(read_config, 'JOHN_PERSONAL_WA_TRIAGE_URL', '')
                or _read_setting(read_config, 'JOHN_HEARTBEAT_API_URL', '')
                or DEFAULT_VISION_URL
            )
            api_key = _read_setting(read_config, 'OPENAI_API_KEY', '')
            vision_model = _read_setting(read_config, 'JOHN_PERSONAL_WA_VISION_MODEL', '') or DEFAULT_VISION_MODEL
            return read_whitelisted_media(
                store,
                tmp_root=pwa_base / 'tmp',
                media_root=pwa_base / 'media',
                message_id=args.get('id'),
                chat_id=args.get('chat_id', ''),
                chat_name=args.get('chat_name', ''),
                query=args.get('query', ''),
                vision_call=vision_call,
                api_url=api_url,
                api_key=api_key,
                vision_model=vision_model,
            )

        if action == 'search_raw':
            from .personal_wa_triage import search_raw_messages
            items = search_raw_messages(
                store,
                args.get('query', ''),
                chat_id=args.get('chat_id', ''),
                chat_name=args.get('chat_name', ''),
                limit=int(args.get('limit') or 20),
            )
            return {'items': items, 'total': len(items)}

        if action == 'recent':
            from .personal_wa_triage import recent_raw_messages
            items = recent_raw_messages(
                store,
                chat_id=args.get('chat_id', ''),
                chat_name=args.get('chat_name', ''),
                limit=int(args.get('limit') or 20),
            )
            return {'items': items, 'total': len(items)}

        from .personal_wa_triage import (
            DEFAULT_LLM_MODEL,
            DEFAULT_LLM_URL,
            confirm_pending,
            list_audit,
            list_pending,
            reject_pending,
            run_triage_cycle,
            undo_action,
        )

        with closing(_open_bot_store()) as bot_store:
            if action == 'pending_list':
                items = list_pending(bot_store, limit=int(args.get('limit') or 20))
                return {'items': items, 'total': len(items)}

            if action == 'confirm':
                return confirm_pending(
                    bot_store,
                    caller,
                    args.get('id'),
                    knowledge_root=_knowledge_root(),
                    home=_home_dir(),
                    dispatch_native=dispatch_native,
                )

            if action == 'reject':
                return reject_pending(bot_store, args.get('id'))

            if action == 'audit':
                items = list_audit(
                    bot_store,
                    limit=int(args.get('limit') or 15),
                    chat_id=args.get('chat_id') or None,
                )
                return {'items': items, 'total': len(items)}

            if action == 'undo':
                return undo_action(
                    bot_store,
                    caller,
                    args.get('id'),
                    knowledge_root=_knowledge_root(),
                    home=_home_dir(),
                    dispatch_native=dispatch_native,
                )

            if action == 'sync_now':
                api_url = (
                    _read_setting(read_config, 'JOHN_PERSONAL_WA_TRIAGE_URL', '')
                    or _read_setting(read_config, 'JOHN_HEARTBEAT_API_URL', '')
                    or DEFAULT_LLM_URL
                )
                api_key = _read_setting(read_config, 'OPENAI_API_KEY', '')
                model = _read_setting(read_config, 'JOHN_PERSONAL_WA_TRIAGE_MODEL', '') or DEFAULT_LLM_MODEL
                return run_triage_cycle(
                    store,
                    bot_store,
                    caller,
                    knowledge_root=_knowledge_root(),
                    home=_home_dir(),
                    dispatch_native=dispatch_native,
                    llm_call=llm_call,
                    api_url=api_url,
                    api_key=api_key,
                    model=model,
                    fast_path_only=bool(args.get('fast_path_only', False)),
                    force=True,
                )

    raise ValueError(f'Aksi john_personal_wa tidak dikenal: {action}')


def scan_personal_wa_health(*, install_root=None, knowledge_root=None, read_config=None, http_get=None,
                            personal_wa_dir=None, personal_wa_url=None, personal_wa_token=None):
    """Return a deterministic health signal only when personal WA #1 is paired/configured and unhealthy."""
    cfg = resolve_personal_wa_config(
        read_config,
        install_root=install_root,
        knowledge_root=knowledge_root,
        personal_wa_dir=personal_wa_dir,
        personal_wa_url=personal_wa_url,
        personal_wa_token=personal_wa_token,
    )
    paired = (cfg['session_dir'] / 'creds.json').is_file()
    if not paired and not cfg['explicit_url']:
        return []

    health = fetch_sidecar_health(cfg['url'], cfg['token'], http_get=http_get)
    status = str(health.get('status') or 'unknown')
    if health.get('reachable') and health.get('connected') and status not in {'disconnected', 'logged_out', 'error'}:
        return []

    if not health.get('reachable'):
        issue_code = 'unreachable'
        summary = 'Sidecar read-only WA #1 tidak merespons di loopback.'
    elif status == 'logged_out':
        issue_code = 'logged_out'
        summary = 'Sesi linked-device WA #1 keluar (logged out); perlu pair ulang via SSH.'
    else:
        issue_code = re.sub(r'[^a-z0-9_]+', '_', status.lower()).strip('_') or 'disconnected'
        summary = f'Sidecar read-only WA #1 belum terhubung (status: {status}).'

    return [{
        'kind': 'personal_wa_health',
        'fingerprint': f'personal_wa:health:{issue_code}',
        'status': status,
        'issue': summary,
    }]
