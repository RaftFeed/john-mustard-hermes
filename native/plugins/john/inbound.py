"""Prepare WhatsApp events before native gateway dispatch."""

from pathlib import Path
import json
import re
import sqlite3

from .identity import resolve_caller
from .logbook import Logbook
from .store import Store, now_ms
from .tools import configured_vault


PHOTO_CAPTURE_RE = re.compile(
    r'\b(?:logbook|struk|nota|kwitansi|bon|keuangan|pembayaran|transfer|invoice|expense|pengeluaran|pemasukan)\b',
    re.IGNORECASE
)


def capture_photo(event, *, read_config):
    source = event.source
    if not source or source.chat_type != 'dm' or getattr(source.platform, 'value', '') != 'whatsapp':
        return None
    if getattr(event.message_type, 'value', '') != 'photo' or not event.media_urls:
        return None
    values = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_ID': source.chat_id,
              'HERMES_SESSION_CHAT_TYPE': source.chat_type, 'HERMES_SESSION_USER_ID': source.user_id}
    try:
        caller = resolve_caller(values.get, read_config('JOHN_OWNER_IDS', '') or '')
    except (ValueError, PermissionError):
        return None
    requested = bool(PHOTO_CAPTURE_RE.search(event.text or ''))
    try:
        store = Store(read_config('JOHN_DB_PATH', ''))
        try:
            if not caller.owner:
                sender_digits = re.sub(r'\D', '', caller.chat_id.split('@')[0])
                if not store.is_whitelisted_phone(sender_digits):
                    return None
            if not requested and (not caller.owner or store.get_setting('logbook_enabled') != '1'):
                return None
            logbook = Logbook(store, configured_vault(store, read_config))
            drafts = []
            for index, path in enumerate(event.media_urls):
                message_id = str(event.message_id or '')
                if index:
                    message_id += f':{index}'
                from .message_evidence import message_evidence
                drafts.append(logbook.draft(caller, path, message_id, message=message_evidence(event)))
        finally:
            store.close()
        details = ', '.join(f"Draft ID {row['id']}" for row in drafts)
        return {'action': 'rewrite', 'text': (event.text or '') +
                f'\n[John logbook: {details}; bukti asli dan draft sudah tersimpan. '
                'Gunakan john_logbook update pada ID tersebut. Jangan membuat entri lain. '
                'Jam Sheets dan berita memakai waktu pesan dan chat asli yang disimpan otomatis. '
                'Jangan meminta jam mulai/selesai atau lokasi untuk Sheets. '
                'Deskripsi, tanggal transaksi, tipe, nominal dan kategori harus faktual.]'}
    except Exception:
        if requested and (caller.owner or (store and store.is_whitelisted_phone(re.sub(r'\D', '', caller.chat_id.split('@')[0])))):
            return {'action': 'rewrite', 'text': (event.text or '') +
                    '\n[John logbook: draft belum tersimpan; jangan mengklaim penyimpanan atau sinkronisasi berhasil.]'}
        return None


RESET_TRIGGER_RE = re.compile(
    r'^\s*(?:(?:tolong|coba|bisa|plis|please)\s+)?'
    r'(?:reset|restart|lupakan|hapus)\s+'
    r'(?:chat|sesi|percakapan|semua|riwayat|memory|history|konteks)\b'
    r'|^\s*(?:reset|restart)\s*$',
    re.IGNORECASE
)


def is_owner_sender(event, *, read_config):
    source = event.source
    if not source or getattr(source.platform, 'value', '') != 'whatsapp':
        return False
    from .identity import owner_aliases
    from .persona import transport_aliases
    owner_ids = read_config('JOHN_OWNER_IDS', '') or ''
    if not owner_ids:
        return False
    session = read_config('JOHN_WHATSAPP_SESSION', '') or ''
    aliases = transport_aliases(source.user_id, session)
    return bool(aliases & owner_aliases(owner_ids))


def check_plain_text_reset(event, *, read_config):
    if not event.text or getattr(event.message_type, 'value', '') != 'text':
        return None
    if not RESET_TRIGGER_RE.search(event.text):
        return None
    if not is_owner_sender(event, read_config=read_config):
        return None
    return {'action': 'rewrite', 'text': '/reset'}


def route_sticker_to_vision(event):
    if (not event.source or getattr(event.source.platform, 'value', '') != 'whatsapp' or
            getattr(event.message_type, 'value', '') != 'sticker'):
        return
    from plugins.platforms.whatsapp.adapter import _is_allowed_bridge_path

    urls, types = [], []
    for index, url in enumerate(event.media_urls):
        mime = event.media_types[index]
        # The pinned adapter labels direct stickers unknown. Quoted media
        # already has a MIME and has passed the adapter's cache guard.
        if mime == 'unknown':
            path = Path(url)
            try:
                if (not path.is_absolute() or path.suffix.lower() != '.webp' or
                        not _is_allowed_bridge_path(url) or not path.is_file()):
                    continue
            except OSError:
                continue
            mime = 'image/webp'
        urls.append(url)
        types.append(mime)
    event.media_urls, event.media_types = urls, types


COMMAND_PREFIX_RE = re.compile(r'^\s*[#/]')
INSTRUCTION_ONLY_RE = re.compile(
    r'^\s*(?:tambah(?:in|kan)?|catat|simpan|bikin)'
    r'(?:\s+(?:ke\s+)?(?:todo|to-do|tugas|catatan|notes?))?\s*[.!]?\s*$',
    re.IGNORECASE)
PENDING_PREFIX = 'john_pending_action:'
PENDING_TTL_MS = 60 * 60 * 1000


def is_continuation_fragment(current_text, previous_ended_with_question=False):
    """A short fragment after a clarifying question is an answer, not new intent."""
    if not previous_ended_with_question:
        return False
    text = str(current_text or '').strip()
    if not text or len(text) >= 100:
        return False
    if COMMAND_PREFIX_RE.match(text):
        return False
    return True


def is_instruction_only(text):
    """True when the message is an instruction with no content yet."""
    return bool(INSTRUCTION_ONLY_RE.match(str(text or '').strip()))


def _pending_key(chat_id):
    return PENDING_PREFIX + str(chat_id)


def read_pending_action(store, chat_id, *, now=None):
    try:
        data = json.loads(store.get_setting(_pending_key(chat_id), '') or 'null')
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or not data.get('instruction'):
        return None
    if (now if now is not None else now_ms()) - int(data.get('at', 0)) >= PENDING_TTL_MS:
        clear_pending_action(store, chat_id)
        return None
    return data


def write_pending_action(store, chat_id, instruction):
    store.set_setting(_pending_key(chat_id), json.dumps(
        {'instruction': instruction, 'at': now_ms()}, ensure_ascii=False))


def clear_pending_action(store, chat_id):
    store.set_setting(_pending_key(chat_id), '')


def resolve_pending_action(event, store):
    """Return rewritten text when this message completes a pending action."""
    pending = read_pending_action(store, event.source.chat_id)
    if not pending:
        return None
    clear_pending_action(store, event.source.chat_id)
    if is_continuation_fragment(event.text, previous_ended_with_question=True):
        return f"{pending['instruction']}: {str(event.text).strip()}"
    return None


def remember_instruction(event, store):
    if is_instruction_only(event.text):
        write_pending_action(store, event.source.chat_id, str(event.text).strip())


def pre_gateway_dispatch(event, **kwargs):
    from agent.secret_scope import get_secret
    from .attachments import record_video
    from .mentions import remember_chat_participants
    from .persona import addressed_group, speaker_prompt, verified_sender_name
    if not addressed_group(event):
        return {'action': 'skip'}
    source = getattr(event, 'source', None)
    if source and getattr(source.platform, 'value', '') == 'whatsapp' and source.chat_id:
        raw = event.raw_message if isinstance(event.raw_message, dict) else {}
        remember_chat_participants(source.chat_id, [
            source.user_id,
            getattr(event, 'reply_to_author_id', None),
            raw.get('quotedParticipant'),
            *(raw.get('mentionedIds') or ()),
        ])
    route_sticker_to_vision(event)
    from .message_evidence import capture_message
    capture_message(event)
    reset_rewrite = check_plain_text_reset(event, read_config=get_secret)
    if reset_rewrite is not None:
        return reset_rewrite
    pending_rewrite = None
    try:
        store = Store(get_secret('JOHN_DB_PATH', ''))
        try:
            if event.source and getattr(event.source.platform, 'value', '') == 'whatsapp':
                pending_rewrite = resolve_pending_action(event, store)
                if pending_rewrite:
                    # Compose with speaker/knowledge/photo context instead of returning early.
                    event.text = pending_rewrite
                else:
                    remember_instruction(event, store)
        finally:
            store.close()
    except (OSError, ValueError, PermissionError, sqlite3.Error):
        pass  # A failed buffer read must never block the turn.
    from .quick_lists import quoted_list_context
    reference = quoted_list_context(event, read_config=get_secret)
    if reference:
        event.channel_prompt = '\n\n'.join(filter(None, [event.channel_prompt, reference]))
    try:
        from .group_context import observed_group_prompt
        group_history = observed_group_prompt(event, read_config=get_secret)
        if group_history:
            event.channel_prompt = '\n\n'.join(filter(None, [event.channel_prompt, group_history]))
    except (OSError, ValueError, TypeError, sqlite3.Error):
        pass  # Passive group history is best-effort and never blocks a reply.
    try:
        context = speaker_prompt(event, read_config=get_secret)
        if context:
            event.channel_prompt = '\n\n'.join(filter(None, [event.channel_prompt, context]))
    except (OSError, ValueError, PermissionError, sqlite3.Error):
        # No invented speaker identity or cross-user preference on unavailable data.
        pass
    try:
        record_video(event, read_config=get_secret)
    except (OSError, ValueError, PermissionError):
        pass  # A failed capture must never grant a replacement filesystem path.
    try:
        learning_enabled = (get_secret('JOHN_LEARNING_ENABLED', '') or '') == '1'
        if learning_enabled:
            from .learning import apply_hook
            chat_type = getattr(getattr(event, 'source', None), 'chat_type', '')
            apply_hook(event,
                       enabled=True,
                       knowledge_root=get_secret('JOHN_KNOWLEDGE_ROOT', '') or None,
                       sender=verified_sender_name(event, read_config=get_secret) or None,
                       allow_preferences=(chat_type == 'dm'))
    except (OSError, ValueError, TypeError):
        pass  # Learning is best-effort and never blocks the turn.
    photo_result = capture_photo(event, read_config=get_secret)
    if photo_result is not None:
        return photo_result
    if pending_rewrite is not None:
        return {'action': 'rewrite', 'text': pending_rewrite}
    return None
