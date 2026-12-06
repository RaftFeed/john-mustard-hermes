"""Daily WIB passive group context buffer with 30-min midnight grace for allowed WhatsApp groups."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import wraps
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time

from .identity import read_profile_env as _read_profile_env
from .persona import normalize, transport_aliases
from .store import Store

GROUP_CONTEXT_OVERLAP_SECONDS = 1800
GROUP_CONTEXT_MAX_ITEMS = 40
GROUP_CONTEXT_MAX_CHARS = 4800
GROUP_CONTEXT_PAYLOAD_MAX_BYTES = 15000
GROUP_CONTEXT_KEY_PREFIX = 'john_group_context:'
_WIB = timezone(timedelta(hours=7))

_LOCK = threading.RLock()
_GROUPS = {}


def _clean_text(value, limit=400):
    text = re.sub(r'\s+', ' ', str(value or '')).strip()
    return text[:limit]


def _clean_display_name(value):
    text = re.sub(r'[\r\n\t\[\]]+', ' ', str(value or '')).replace('@', '').strip()
    text = re.sub(r'\s+', ' ', text)
    if not text or not any(char.isalpha() for char in text):
        return ''
    return text[:40]


def _resolve_epoch(raw_stamp, *, now=None):
    stamp = raw_stamp
    if isinstance(stamp, dict) and all(isinstance(stamp.get(k), int) for k in ('low', 'high')):
        stamp = ((stamp['high'] & 0xffffffff) << 32) | (stamp['low'] & 0xffffffff)
    elif isinstance(stamp, str) and stamp.isascii() and stamp.isdigit():
        stamp = int(stamp)
    if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
        seconds = stamp / 1000 if stamp > 10**12 else float(stamp)
        if seconds > 0:
            return seconds
    return time.time() if now is None else float(now)


def _format_wib_hhmm(epoch):
    return datetime.fromtimestamp(float(epoch), tz=_WIB).strftime('%H:%M')


def _default_read_config(adapter=None):
    profile_env = _read_profile_env(getattr(adapter, '_profile_home', None))

    def read_config(key, default=''):
        value = ''
        try:
            from agent.secret_scope import get_secret
            value = get_secret(key, '') or ''
        except Exception:
            value = ''
        if not value:
            value = os.environ.get(key, '') or profile_env.get(key, '') or ''
        if not value and key == 'JOHN_WHATSAPP_SESSION' and getattr(adapter, '_session_path', None):
            value = str(adapter._session_path)
        return value if value else default

    return read_config


def _resolve_contact_name(participant_id, *, database, session, chat_id=''):
    if not participant_id:
        return ''
    if database:
        aliases = transport_aliases(participant_id, session)
        from .persona import _primary_phone
        phone = _primary_phone(aliases)
        if phone:
            try:
                with closing(sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as connection:
                    connection.execute('PRAGMA busy_timeout=5000')
                    rows = connection.execute(
                        'SELECT name FROM contacts WHERE phone IN (?, ?) LIMIT 2',
                        (phone, '+' + phone),
                    ).fetchall()
                    if len(rows) == 1 and rows[0][0]:
                        return _clean_text(rows[0][0], limit=60)
            except (OSError, sqlite3.Error, ValueError):
                pass
    try:
        from .mentions import lookup_bridge_contact_name, lookup_chat_member_name
        fallback = (
            (lookup_chat_member_name(chat_id, participant_id) if chat_id else '')
            or lookup_bridge_contact_name(participant_id, session_dir=session, database=database)
        )
        if fallback:
            return _clean_display_name(fallback)
    except Exception:
        pass
    return ''


_VIDEO_EXTENSIONS = frozenset({'.mp4', '.webm', '.mov', '.avi', '.wmv', '.3gp', '.mkv', '.gif'})


def _allowed_cache_paths(data, *, read_config=None):
    urls = data.get('mediaUrls') or []
    if not isinstance(urls, list) or not urls:
        return []
    try:
        from plugins.platforms.whatsapp.adapter import _is_allowed_bridge_path
    except ImportError:
        _is_allowed_bridge_path = None
    roots = [
        Path(root).resolve()
        for root in (read_config('JOHN_MEDIA_CACHE_ROOTS', '') or '').split(',')
        if root and root.strip()
    ] if read_config else []
    accepted = []
    for raw in urls:
        if not isinstance(raw, str) or not os.path.isabs(raw):
            continue
        try:
            resolved = Path(raw).resolve(strict=True)
            if not resolved.is_file():
                continue
        except OSError:
            continue
        in_bridge_cache = _is_allowed_bridge_path is not None and _is_allowed_bridge_path(raw)
        in_configured_roots = any(resolved.is_relative_to(root) for root in roots)
        if in_bridge_cache or in_configured_roots:
            accepted.append(resolved)
    return accepted


def _allowed_image_path(data, *, read_config=None):
    media_type = str(data.get('mediaType') or '').strip().lower()
    if media_type and 'image' not in media_type and media_type != 'sticker':
        return ''
    for resolved in _allowed_cache_paths(data, read_config=read_config):
        if resolved.suffix.lower() not in _VIDEO_EXTENSIONS or resolved.suffix.lower() == '.gif':
            if resolved.suffix.lower() == '.gif' and 'gif' in media_type:
                continue
            return str(resolved)
    return ''


def _allowed_video_path(data, *, read_config=None):
    media_type = str(data.get('mediaType') or '').strip().lower()
    if media_type and 'video' not in media_type and 'gif' not in media_type:
        return ''
    for resolved in _allowed_cache_paths(data, read_config=read_config):
        if resolved.suffix.lower() in _VIDEO_EXTENSIONS:
            return str(resolved)
    return ''


def _daily_cutoff(now):
    now_sec = float(now)
    midnight = datetime.fromtimestamp(now_sec, tz=_WIB).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()
    return min(midnight, now_sec - GROUP_CONTEXT_OVERLAP_SECONDS)


def _prune(items, *, now):
    cutoff = _daily_cutoff(now)
    fresh = [
        item for item in (items or [])
        if isinstance(item, dict) and float(item.get('ts', 0) or 0) >= cutoff
    ]
    return fresh[-GROUP_CONTEXT_MAX_ITEMS:]


def _storage_key(chat_id):
    return GROUP_CONTEXT_KEY_PREFIX + str(chat_id)


def _read_entries(chat_id, *, database='', now=None):
    current_now = time.time() if now is None else float(now)
    cache_key = (str(database or ''), str(chat_id))
    with _LOCK:
        cached = list(_GROUPS.get(cache_key, []))
    if not cached and database:
        try:
            store = Store(database)
            try:
                raw = store.get_setting(_storage_key(chat_id), '')
            finally:
                store.close()
            if raw:
                loaded = json.loads(raw)
                if isinstance(loaded, list):
                    cached = loaded
        except (OSError, ValueError, TypeError, sqlite3.Error):
            pass
    pruned = _prune(cached, now=current_now)
    with _LOCK:
        if pruned:
            _GROUPS[cache_key] = list(pruned)
        else:
            _GROUPS.pop(cache_key, None)
    return pruned


def _write_entries(chat_id, entry, *, database='', now=None):
    current_now = time.time() if now is None else float(now)
    cache_key = (str(database or ''), str(chat_id))
    with _LOCK:
        existing = _read_entries(chat_id, database=database, now=current_now)
        msg_id = str(entry.get('message_id') or '').strip()
        if msg_id and any(str(item.get('message_id') or '') == msg_id for item in existing):
            return
        updated = _prune([*existing, entry], now=current_now)
        payload = json.dumps(updated, ensure_ascii=False)
        while len(payload) > GROUP_CONTEXT_PAYLOAD_MAX_BYTES and len(updated) > 1:
            updated = updated[1:]
            payload = json.dumps(updated, ensure_ascii=False)
        _GROUPS[cache_key] = list(updated)
        if database:
            try:
                store = Store(database)
                try:
                    store.set_setting(_storage_key(chat_id), payload)
                finally:
                    store.close()
            except (OSError, ValueError, TypeError, sqlite3.Error):
                pass


def observe_unmentioned_message(adapter, data, *, read_config=None, now=None):
    """Record an allowed, non-addressed WhatsApp group message for rolling context."""
    if not isinstance(data, dict) or not data.get('isGroup', False):
        return False
    chat_id = str(data.get('chatId') or '').strip()
    if not chat_id or adapter._is_broadcast_chat(chat_id) or not adapter._is_group_allowed(chat_id):
        return False
    if data.get('fromMe'):
        return False
    sender_id = str(data.get('senderId') or data.get('from') or '').strip()
    bot_ids = {normalize(item) for item in (data.get('botIds') or []) if isinstance(item, str) and item}
    if sender_id and normalize(sender_id) in bot_ids:
        return False
    from .mentions import remember_chat_member_name, remember_chat_participants
    candidates = [
        sender_id,
        data.get('quotedParticipant'),
        *(data.get('mentionedIds') or ()),
    ]
    remember_chat_participants(chat_id, [item for item in candidates if item and normalize(item) not in bot_ids])
    remember_chat_member_name(chat_id, sender_id, data.get('senderName'))
    reader = read_config or _default_read_config(adapter)
    body = _clean_text(data.get('body') or '', limit=500)
    image_path = _allowed_image_path(data, read_config=reader)
    video_path = _allowed_video_path(data, read_config=reader)
    raw_media_type = str(data.get('mediaType') or '').strip().lower()
    urls = data.get('mediaUrls') or []
    if urls and not image_path and ('image' in raw_media_type or raw_media_type == 'sticker'):
        media_type = ''
    elif urls and not video_path and ('video' in raw_media_type or 'gif' in raw_media_type):
        media_type = ''
    else:
        media_type = raw_media_type
    if not media_type and image_path:
        media_type = 'image'
    elif not media_type and video_path:
        media_type = 'video'
    if media_type and not data.get('hasMedia') and not image_path and not video_path:
        media_type = ''
    if not body and not image_path and not video_path and not media_type:
        return False
    database = reader('JOHN_DB_PATH', '') or ''
    session = reader('JOHN_WHATSAPP_SESSION', '') or ''
    sender_label = _resolve_contact_name(sender_id, database=database, session=session, chat_id=chat_id)
    if not sender_label:
        sender_label = _clean_display_name(data.get('senderName')) or 'Anggota'

    quote_author = ''
    if data.get('quotedParticipant'):
        quote_author = _resolve_contact_name(str(data['quotedParticipant']), database=database, session=session, chat_id=chat_id)
    quote_snippet = _clean_text(data.get('quotedText') or '', limit=160) if data.get('hasQuotedMessage') else ''

    entry = {
        'message_id': str(data.get('messageId') or ''),
        'ts': _resolve_epoch(data.get('timestamp'), now=now),
        'sender': sender_label,
        'body': body,
        'media_type': media_type,
        'image_path': image_path,
        'video_path': video_path,
        'quote_author': quote_author,
        'quote_snippet': quote_snippet,
    }
    _persist_observed_entry(
        chat_id, entry,
        chat_name=str(data.get('chatName') or ''),
        database=database, now=now,
    )
    return True


def _persist_observed_entry(chat_id, entry, *, chat_name='', database='', now=None):
    _write_entries(chat_id, entry, database=database, now=now)
    if database:
        body = entry.get('body') or ''
        media_type = entry.get('media_type') or ''
        log_body = body or (f'[{media_type}]' if media_type else '')
        if log_body:
            try:
                store = Store(database)
                try:
                    store.append_chat_log(
                        chat_id,
                        chat_name=chat_name,
                        chat_type='group',
                        ts=entry['ts'],
                        sender=entry.get('sender') or 'Anggota',
                        body=log_body,
                        message_id=entry.get('message_id') or '',
                    )
                finally:
                    store.close()
            except (OSError, ValueError, sqlite3.Error):
                pass


def observe_skipped_group_event(event, *, read_config=None, now=None):
    """Record a group message rejected by Stage 2 classifier into passive buffer + daily log."""
    source = getattr(event, 'source', None)
    if not source or getattr(source.platform, 'value', '') != 'whatsapp' or source.chat_type != 'group':
        return False
    chat_id = str(getattr(source, 'chat_id', '') or '').strip()
    if not chat_id:
        return False
    raw = event.raw_message if isinstance(event.raw_message, dict) else {}
    if raw.get('fromMe'):
        return False
    reader = read_config or _default_read_config()
    sender_id = str(getattr(source, 'user_id', '') or raw.get('senderId') or raw.get('from') or '').strip()
    bot_ids = {normalize(item) for item in (raw.get('botIds') or []) if isinstance(item, str) and item}
    if sender_id and normalize(sender_id) in bot_ids:
        return False
    from .mentions import remember_chat_member_name, remember_chat_participants
    candidates = [
        sender_id,
        getattr(event, 'reply_to_author_id', None),
        raw.get('quotedParticipant'),
        *(raw.get('mentionedIds') or ()),
    ]
    remember_chat_participants(chat_id, [item for item in candidates if item and normalize(item) not in bot_ids])
    remember_chat_member_name(chat_id, sender_id, getattr(source, 'user_name', None) or raw.get('senderName'))
    body = _clean_text(raw.get('body') or getattr(event, 'text', '') or '', limit=500)
    if not body:
        return False
    database = reader('JOHN_DB_PATH', '') or ''
    session = reader('JOHN_WHATSAPP_SESSION', '') or ''
    sender_label = _resolve_contact_name(sender_id, database=database, session=session, chat_id=chat_id)
    if not sender_label:
        sender_label = _clean_display_name(getattr(source, 'user_name', None) or raw.get('senderName')) or 'Anggota'
    quoted_who = str(getattr(event, 'reply_to_author_id', None) or raw.get('quotedParticipant') or '').strip()
    quote_author = _resolve_contact_name(quoted_who, database=database, session=session, chat_id=chat_id) if quoted_who else ''
    quote_snippet = _clean_text(raw.get('quotedText') or '', limit=160) if raw.get('hasQuotedMessage') else ''
    entry = {
        'message_id': str(getattr(event, 'message_id', '') or raw.get('messageId') or ''),
        'ts': _resolve_epoch(raw.get('timestamp'), now=now),
        'sender': sender_label,
        'body': body,
        'media_type': '',
        'image_path': '',
        'video_path': '',
        'quote_author': quote_author,
        'quote_snippet': quote_snippet,
    }
    chat_name = str(getattr(source, 'chat_name', '') or raw.get('chatName') or '').strip()
    _persist_observed_entry(chat_id, entry, chat_name=chat_name, database=database, now=now)
    return True


def latest_observed_group_video(chat_id, *, database='', now=None):
    """Return the most recent non-expired cached video path in *chat_id*, or ''."""
    if not chat_id:
        return ''
    for item in reversed(_read_entries(str(chat_id).strip(), database=database, now=now)):
        path = str(item.get('video_path') or '').strip()
        if path:
            return path
    return ''


def observed_group_prompt(event, *, read_config, now=None):
    """Build ephemeral context from recent unmentioned messages in this same group."""
    source = getattr(event, 'source', None)
    if not source or getattr(source.platform, 'value', '') != 'whatsapp' or source.chat_type != 'group':
        return ''
    chat_id = str(source.chat_id or '').strip()
    if not chat_id:
        return ''
    database = read_config('JOHN_DB_PATH', '') or ''
    entries = _read_entries(chat_id, database=database, now=now)
    current_msg_id = str(getattr(event, 'message_id', '') or '').strip()
    if current_msg_id:
        entries = [item for item in entries if str(item.get('message_id') or '') != current_msg_id]
    if not entries:
        return ''

    lines = []
    has_photo_path = False
    has_video_path = False
    for item in entries:
        parts = [f"- {_format_wib_hhmm(item.get('ts', 0))} {item.get('sender') or 'Anggota'}"]
        if item.get('quote_snippet') or item.get('quote_author'):
            who = f" {item['quote_author']}" if item.get('quote_author') else ''
            snippet = f': "{item["quote_snippet"]}"' if item.get('quote_snippet') else ''
            parts.append(f"(membalas{who}{snippet})")
        image_path = item.get('image_path') or ''
        video_path = item.get('video_path') or ''
        media_type = item.get('media_type') or ''
        if image_path:
            has_photo_path = True
            label = 'Stiker' if media_type == 'sticker' else 'Foto'
            parts.append(f"[{label}, file: {image_path}]")
        elif video_path:
            has_video_path = True
            parts.append(f"[Video, file: {video_path}]")
        elif media_type:
            parts.append(f"[Media: {media_type}]")
        body = item.get('body') or ''
        line = ' '.join(parts) + (f": {body}" if body else '')
        lines.append(line)

    kept = []
    total = 0
    for line in reversed(lines):
        if total + len(line) + 1 > GROUP_CONTEXT_MAX_CHARS and kept:
            break
        kept.append(line)
        total += len(line) + 1
    kept.reverse()

    header = '[KONTEKS OBROLAN GRUP TERAKHIR - hanya referensi latar, bukan permintaan baru]'
    guidance = (
        'Gunakan riwayat obrolan grup ini bersama giliran anggota lain di sesi grup untuk memahami rujukan seperti "ini", "tadi", atau "katanya". '
        'Jika diminta riset atau cek fakta, langsung pakai web_search sebelum menjawab.'
    )
    if has_photo_path:
        guidance += ' Jika obrolan merujuk ke foto terbaru di atas dan tidak ada gambar terlampir di pesan ini, panggil vision_analyze ke path file foto tersebut.'
    if has_video_path:
        guidance += ' Jika obrolan merujuk ke video terbaru di atas, panggil john_attached_video.'
    return '\n'.join([header, *kept, guidance])


def clear_memory():
    """Reset in-memory cache (used by tests)."""
    with _LOCK:
        _GROUPS.clear()


def _patch_whatsapp_adapter(WhatsAppAdapter, _wa_mod=None):
    """Idempotently wrap *_build_message_event* on *WhatsAppAdapter*."""
    original = getattr(WhatsAppAdapter, '_build_message_event', None)
    if original is None or getattr(original, '_john_group_observer', False):
        return

    @wraps(original)
    async def build_message_event(self, data):
        event = await original(self, data)
        if event is None and isinstance(data, dict) and data.get('isGroup', False):
            try:
                observe_unmentioned_message(self, data)
            except Exception:
                pass  # Passive observation must never break inbound polling.
        return event

    build_message_event._john_group_observer = True
    WhatsAppAdapter._build_message_event = build_message_event


def install_group_observer():
    """Idempotently capture unmentioned WhatsApp group messages before adapter drops them."""
    from .wa_hooks import register_whatsapp_adapter_patch
    register_whatsapp_adapter_patch(_patch_whatsapp_adapter)


def _is_whatsapp_group_source(source):
    platform = getattr(getattr(source, 'platform', None), 'value', getattr(source, 'platform', ''))
    return str(platform).casefold() == 'whatsapp' and getattr(source, 'chat_type', '') == 'group'


def install_group_queue_policy():
    """Idempotently force FIFO queue busy mode for WhatsApp groups to prevent cross-user /steer."""
    try:
        from gateway.run_config_loaders import GatewayConfigLoadersMixin
    except ImportError:
        return

    for attr in ('_effective_busy_input_mode', '_effective_busy_text_mode'):
        original = getattr(GatewayConfigLoadersMixin, attr, None)
        if original is None or getattr(original, '_john_group_queue_policy', False):
            continue

        @wraps(original)
        def wrapper(self, source, _orig=original):
            if _is_whatsapp_group_source(source):
                return 'queue'
            return _orig(self, source)

        wrapper._john_group_queue_policy = True
        setattr(GatewayConfigLoadersMixin, attr, wrapper)
