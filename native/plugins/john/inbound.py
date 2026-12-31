"""Prepare WhatsApp events before native gateway dispatch."""

from pathlib import Path
import json
import logging
import re
import sqlite3

from .identity import resolve_caller
from .logbook import Logbook
from .store import Store, now_ms
from .tools import configured_vault

logger = logging.getLogger(__name__)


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
        caller = resolve_caller(
            values.get,
            read_config('JOHN_OWNER_IDS', '') or '',
            mapping_dir=read_config('JOHN_WHATSAPP_SESSION', '') or None,
        )
    except (ValueError, PermissionError):
        return None
    requested = bool(PHOTO_CAPTURE_RE.search(event.text or ''))
    store = None
    is_allowed = caller.owner
    try:
        store = Store(read_config('JOHN_DB_PATH', ''))
        try:
            if not is_allowed:
                is_allowed = any(
                    store.is_whitelisted_phone(re.sub(r'\D', '', a.split('@')[0]))
                    for a in caller.aliases
                )
            if not is_allowed:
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
    except Exception as exc:
        logger.warning('capture_photo failed (%s)', type(exc).__name__)
        if requested and (is_allowed or store is None):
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
    from .persona import normalize
    owner_ids = (read_config('JOHN_OWNER_IDS', '') or '').strip()
    if not owner_ids:
        return False
    try:
        owners = owner_aliases(owner_ids)
        if getattr(source, 'chat_type', '') == 'dm':
            values = {
                'HERMES_SESSION_PLATFORM': 'whatsapp',
                'HERMES_SESSION_CHAT_ID': source.chat_id,
                'HERMES_SESSION_CHAT_TYPE': source.chat_type,
                'HERMES_SESSION_USER_ID': source.user_id,
            }
            session = read_config('JOHN_WHATSAPP_SESSION', '') or ''
            return resolve_caller(values.get, owner_ids, mapping_dir=session or None).owner
        norm_sender = normalize(source.user_id)
        bare_sender = norm_sender.split('@', 1)[0]
        return bool(norm_sender in owners or (bare_sender and bare_sender in owners))
    except (ValueError, PermissionError):
        return False


def check_plain_text_reset(event, *, read_config):
    if not event.text or getattr(event.message_type, 'value', '') != 'text':
        return None
    if not RESET_TRIGGER_RE.search(event.text):
        return None
    if not is_owner_sender(event, read_config=read_config):
        return None
    return {'action': 'rewrite', 'text': '/reset'}


def _is_allowed_sticker_path(url, *, read_config=None):
    path = Path(str(url))
    try:
        if not path.is_absolute() or not path.is_file():
            return False
    except OSError:
        return False
    try:
        from plugins.platforms.whatsapp.adapter import _is_allowed_bridge_path
        if _is_allowed_bridge_path(str(url)):
            return True
    except ImportError:
        pass
    if read_config is not None:
        roots = [
            Path(r).resolve()
            for r in (read_config('JOHN_MEDIA_CACHE_ROOTS', '') or '').split(',')
            if r and r.strip()
        ]
        try:
            resolved = path.resolve(strict=True)
            if any(resolved.is_relative_to(root) for root in roots):
                return True
        except OSError:
            return False
    return False


def _animated_webp_to_storyboard(webp_path):
    """If *webp_path* is an animated WebP (>1 frame), render a 2x2 JPEG storyboard in the same cache dir."""
    try:
        from PIL import Image
    except ImportError:
        return None
    webp_path = Path(webp_path)
    try:
        with Image.open(webp_path) as img:
            n_frames = int(getattr(img, 'n_frames', 1) or 1)
            if not getattr(img, 'is_animated', False) or n_frames <= 1:
                return None
            count = min(4, n_frames)
            indices = sorted({int(round(i * (n_frames - 1) / (count - 1))) for i in range(count)})
            frames = []
            for idx in indices:
                img.seek(idx)
                rgba = img.convert('RGBA')
                bg = Image.new('RGBA', rgba.size, (245, 245, 245, 255))
                bg.alpha_composite(rgba)
                frame = bg.convert('RGB')
                frame.thumbnail((380, 380), Image.Resampling.LANCZOS)
                frames.append(frame)
    except Exception:
        return None
    if not frames:
        return None
    cols = 2 if len(frames) > 1 else 1
    rows = (len(frames) + cols - 1) // cols
    cell_w = max(f.width for f in frames)
    cell_h = max(f.height for f in frames)
    pad = 4
    canvas = Image.new('RGB', (min(768, cols * cell_w + (cols + 1) * pad), rows * cell_h + (rows + 1) * pad), (245, 245, 245))
    for i, frame in enumerate(frames):
        r, c = divmod(i, cols)
        x = pad + c * (cell_w + pad)
        y = pad + r * (cell_h + pad)
        canvas.paste(frame, (x, y))
    out_path = webp_path.with_name(webp_path.stem + '_frames.jpg')
    try:
        canvas.save(out_path, format='JPEG', quality=85)
    except Exception:
        return None
    return out_path


def route_sticker_to_vision(event, *, read_config=None):
    if not event.source or getattr(event.source.platform, 'value', '') != 'whatsapp':
        return
    media_urls = list(getattr(event, 'media_urls', None) or [])
    if not media_urls:
        return
    media_types = list(getattr(event, 'media_types', None) or [])
    msg_type = getattr(getattr(event, 'message_type', None), 'value', '')

    urls, types = [], []
    for index, url in enumerate(media_urls):
        mime = str(media_types[index] if index < len(media_types) else '').strip()
        path = Path(str(url))
        is_webp = path.suffix.lower() == '.webp' or mime.lower() == 'image/webp'
        is_sticker_item = is_webp or (msg_type == 'sticker' and index == 0)
        if not is_sticker_item:
            urls.append(url)
            types.append(mime)
            continue
        if path.suffix.lower() != '.webp' or not _is_allowed_sticker_path(url, read_config=read_config):
            if not (msg_type == 'sticker' and index == 0) and mime and mime != 'unknown':
                urls.append(url)
                types.append(mime)
            continue
        frames_path = _animated_webp_to_storyboard(path)
        if frames_path is not None:
            urls.append(str(frames_path))
            types.append('image/jpeg')
        else:
            urls.append(url)
            types.append('image/webp' if mime in ('', 'unknown', 'application/octet-stream') else mime)
    event.media_urls, event.media_types = urls, types


COMMAND_PREFIX_RE = re.compile(r'^\s*(?:[#/]|(?:kirim (?:wa|ke)|batal wa)\b)', re.I)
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


def _pending_scope(event):
    source = getattr(event, 'source', None)
    chat_id = str(getattr(source, 'chat_id', '') or '')
    chat_type = str(getattr(source, 'chat_type', '') or '')
    user_id = str(getattr(source, 'user_id', '') or '')
    if chat_type == 'group' and user_id:
        return f'{chat_id}:{user_id}'
    return chat_id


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
    scope = _pending_scope(event)
    pending = read_pending_action(store, scope)
    if not pending:
        return None
    clear_pending_action(store, scope)
    try:
        from .quick_lists import requested_lists
        if requested_lists(getattr(event, 'text', '') or ''):
            return None
    except Exception:
        pass
    if is_continuation_fragment(event.text, previous_ended_with_question=True):
        return f"{pending['instruction']}: {str(event.text).strip()}"
    return None


def remember_instruction(event, store):
    if getattr(event, 'media_urls', None):
        return
    if getattr(event, 'reply_to_text', None):
        return
    raw = getattr(event, 'raw_message', None)
    if isinstance(raw, dict) and raw.get('hasQuotedMessage'):
        return
    if is_instruction_only(event.text):
        write_pending_action(store, _pending_scope(event), str(event.text).strip())


def pre_gateway_dispatch(event, **kwargs):
    from .shared_delivery import take_pending_delivery
    from agent.secret_scope import get_secret
    from .attachments import record_video
    from .mentions import remember_chat_member_name, remember_chat_participants
    from .persona import addressed_group, speaker_prompt, verified_sender_name
    if not addressed_group(event):
        try:
            from .group_context import observe_skipped_group_event
            observe_skipped_group_event(event, read_config=get_secret)
        except Exception:
            pass
        return {'action': 'skip'}
    source = getattr(event, 'source', None)
    if source and getattr(source.platform, 'value', '') == 'whatsapp' and source.chat_id:
        raw = event.raw_message if isinstance(event.raw_message, dict) else {}
        from .persona import normalize as _norm_jid
        raw_bots = raw.get('botIds') or ()
        bot_set = {_norm_jid(b) for b in raw_bots if isinstance(b, str) and b} if isinstance(raw_bots, list) else set()
        candidates = [
            source.user_id,
            getattr(event, 'reply_to_author_id', None),
            raw.get('quotedParticipant'),
            *(raw.get('mentionedIds') or ()),
        ]
        remember_chat_participants(source.chat_id, [
            item for item in candidates if item and _norm_jid(item) not in bot_set
        ])
        if _norm_jid(source.user_id) not in bot_set:
            remember_chat_member_name(
                source.chat_id,
                source.user_id,
                getattr(source, 'user_name', None) or raw.get('senderName'),
            )
    from .outbound_wa import capture_wa
    capture_wa(event)
    route_sticker_to_vision(event, read_config=get_secret)
    from .message_evidence import capture_message
    capture_message(event)
    db_path = get_secret('JOHN_DB_PATH', '') or ''
    is_wa = bool(source and getattr(source.platform, 'value', '') == 'whatsapp')
    reset_rewrite = check_plain_text_reset(event, read_config=get_secret)
    if reset_rewrite is not None:
        if db_path and is_wa:
            try:
                reset_store = Store(db_path)
                try:
                    clear_pending_action(reset_store, _pending_scope(event))
                    take_pending_delivery(reset_store, event, get_secret, discard=True)
                finally:
                    reset_store.close()
            except Exception:
                pass
        return reset_rewrite
    cached_sender = None

    def _sender_name():
        nonlocal cached_sender
        if cached_sender is None:
            cached_sender = verified_sender_name(event, read_config=get_secret) or ''
        return cached_sender

    pending_rewrite = None
    if db_path and is_wa:
        try:
            store = Store(db_path)
            try:
                try:
                    reference = take_pending_delivery(
                        store, event, get_secret,
                        discard=str(event.text or '').strip().lower() in {'/reset', '/new'})
                    if reference:
                        event.channel_context = '\n\n'.join(filter(None, [
                            getattr(event, 'channel_context', None), reference]))
                except (OSError, ValueError, OverflowError, sqlite3.Error):
                    pass  # An unavailable delivery reference must not block the DM.
                try:
                    from .permission_gate import answers_prompt
                    pending_rewrite = None if answers_prompt(event.text) else resolve_pending_action(event, store)
                    if pending_rewrite:
                        # Compose with speaker/knowledge/photo context instead of returning early.
                        event.text = pending_rewrite
                    else:
                        remember_instruction(event, store)
                except (OSError, ValueError, PermissionError, sqlite3.Error):
                    pass  # A failed buffer read must never block the turn.
                if source.chat_id:
                    try:
                        raw_msg = event.raw_message if isinstance(event.raw_message, dict) else {}
                        log_body = str(raw_msg.get('body') or getattr(event, 'text', '') or '').strip()
                        if log_body:
                            from .group_context import _resolve_epoch
                            sender_label = (
                                _sender_name()
                                or getattr(source, 'user_name', None)
                                or 'Anggota'
                            )
                            chat_name = str(getattr(source, 'chat_name', '') or raw_msg.get('chatName') or '').strip()
                            store.append_chat_log(
                                source.chat_id,
                                chat_name=chat_name,
                                chat_type=source.chat_type or 'dm',
                                ts=_resolve_epoch(raw_msg.get('timestamp')),
                                sender=sender_label,
                                body=log_body,
                                message_id=str(getattr(event, 'message_id', '') or ''),
                            )
                    except (OSError, ValueError, PermissionError, sqlite3.Error):
                        pass  # Daily transcript capture is best-effort and never blocks the turn.
            finally:
                store.close()
        except (OSError, ValueError, PermissionError, sqlite3.Error):
            pass  # A failed database open must never block the turn.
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
    except (OSError, ValueError, PermissionError, sqlite3.Error) as exc:
        # No invented speaker identity or cross-user preference on unavailable data.
        logger.warning('speaker_prompt skipped (%s)', type(exc).__name__)
    fallback_video = None
    if source and getattr(source.platform, 'value', '') == 'whatsapp' and source.chat_type == 'group':
        try:
            from .group_context import latest_observed_group_video
            fallback_video = latest_observed_group_video(
                source.chat_id, database=db_path
            ) or None
        except Exception:
            fallback_video = None
    try:
        from .attachments import _select_video_candidate
        has_direct_video = bool(_select_video_candidate(event))
        if record_video(event, read_config=get_secret, fallback_video_path=fallback_video) and has_direct_video:
            event.channel_prompt = '\n\n'.join(filter(None, [
                event.channel_prompt,
                '[Lampiran video terdeteksi: panggil tool john_attached_video untuk melihat dan mendengar isi video sebelum menjawab.]',
            ]))
    except (OSError, ValueError, PermissionError) as exc:
        logger.warning('record_video skipped (%s)', type(exc).__name__)
    try:
        learning_enabled = (get_secret('JOHN_LEARNING_ENABLED', '') or '') == '1'
        chat_type = getattr(getattr(event, 'source', None), 'chat_type', '')
        if learning_enabled and chat_type == 'dm':
            from .learning import apply_hook
            owner_sender = is_owner_sender(event, read_config=get_secret)
            apply_hook(event,
                       enabled=True,
                       knowledge_root=get_secret('JOHN_KNOWLEDGE_ROOT', '') or None,
                       sender=_sender_name() or None,
                       allow_preferences=True,
                       allow_commitments=owner_sender,
                       allow_corrections=owner_sender,
                       allow_world=owner_sender,
                       defer_stateful=owner_sender)
    except (OSError, ValueError, TypeError, PermissionError) as exc:
        logger.warning('learning apply_hook skipped (%s)', type(exc).__name__)
    photo_result = capture_photo(event, read_config=get_secret)
    if photo_result is not None:
        return photo_result
    if pending_rewrite is not None:
        return {'action': 'rewrite', 'text': pending_rewrite}
    return None
