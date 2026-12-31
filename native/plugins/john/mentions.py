"""WhatsApp mention resolution for inbound context, outbound replies, and group tagging."""

from contextlib import closing
from functools import wraps
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import threading
import time

from .identity import read_profile_env as _read_profile_env
from .shared_delivery import before_delivery_marker

logger = logging.getLogger(__name__)

_BARE_SILENCE_MARKERS = frozenset({'[no_reply]', 'no_reply', 'no reply', '[silent]', 'silent'})
UNEXPECTED_SILENCE_FALLBACK = 'Eh bentar, tadi sempat ke-skip. Coba panggil lagi ya.'

_LOCK = threading.RLock()
_CHAT_PARTICIPANTS = {}  # chat_id -> {'jids': tuple[str, ...], 'authoritative': bool, 'at': float}
_SEEN_PARTICIPANTS = {}  # chat_id -> list[str]
_SEEN_MEMBER_NAMES = {}  # chat_id -> dict[jid, display_name]
_BRIDGE_CONTACT_CACHE = {}  # session_dir -> {'mtime': float, 'names': dict[str, str]}
_RECENT_DIRECT_TAG_SENDS = {}  # chat_id -> float timestamp
_CACHE_TTL_SECONDS = 60.0
_DIRECT_TAG_SUPPRESS_TTL = 90.0
_MAX_CACHED_CHATS = 200
_MAX_SEEN_PER_CHAT = 128

_DOMAIN_WORDS = frozenset({'com', 'net', 'org', 'id', 'us', 'lid', 'c.us', 'g.us', 'all', 'everyone', 'semua'})
_STASH_RE = re.compile(r'```[\s\S]*?```|`[^`\n]+`|https?://\S+|mailto:\S+', re.IGNORECASE)
_NUMERIC_MENTION_RE = re.compile(
    r'(?<![A-Za-z0-9._%+/-])@(\d{8,20})(?=$|[\s,.;:!?)\]}"\'~*_])'
)
_JID_MENTION_RE = re.compile(r'^\d+(?::\d+)?@(lid|s\.whatsapp\.net|c\.us)$')


def sanitize_outbound_dashes(text):
    """Replace em/en dashes with ASCII hyphens outside code blocks and URLs."""
    if not isinstance(text, str) or ('\u2014' not in text and '\u2013' not in text):
        return text
    stashed = []

    def _stash(match):
        stashed.append(match.group(0))
        return f'\x00DASHSTASH{len(stashed) - 1}\x00'

    working = _STASH_RE.sub(_stash, text)
    working = working.replace('\u2014', '-').replace('\u2013', '-')
    for idx, original_chunk in enumerate(stashed):
        working = working.replace(f'\x00DASHSTASH{idx}\x00', original_chunk)
    return working


def normalize_jid(value):
    return re.sub(r':\d+(?=@)', '', str(value or '').strip())


def normalize_phone(value):
    digits = re.sub(r'\D', '', str(value or '').split('@', 1)[0])
    if not digits:
        return ''
    return '62' + digits[1:] if digits.startswith('0') else digits


def _adapter_read_config(adapter=None):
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


def _read_mapping_digits(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return ''
    if isinstance(value, int):
        value = str(value)
    if isinstance(value, str):
        digits = value.strip().split(':', 1)[0].split('@', 1)[0]
        if digits.isascii() and digits.isdigit():
            return digits
    return ''


def lid_for_phone(phone, *, session_dir='', database=''):
    clean_phone = normalize_phone(phone)
    if not clean_phone:
        return ''
    if session_dir:
        lid = _read_mapping_digits(Path(session_dir) / f'lid-mapping-{clean_phone}.json')
        if lid:
            return lid
    if database:
        try:
            with closing(sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as conn:
                conn.execute('PRAGMA busy_timeout=5000')
                row = conn.execute(
                    'SELECT lid FROM lid_mappings WHERE phone IN (?, ?) '
                    'ORDER BY verified DESC, updated_at DESC LIMIT 1',
                    (clean_phone, '+' + clean_phone),
                ).fetchone()
                if row and row[0]:
                    digits = re.sub(r'\D', '', str(row[0]))
                    if digits:
                        return digits
        except (OSError, sqlite3.Error, ValueError):
            pass
    return ''


def phone_for_lid(lid, *, session_dir='', database=''):
    bare = normalize_jid(lid).split('@', 1)[0]
    if not (bare.isascii() and bare.isdigit()):
        return ''
    if session_dir:
        phone = _read_mapping_digits(Path(session_dir) / f'lid-mapping-{bare}_reverse.json')
        if phone:
            return normalize_phone(phone)
    if database:
        try:
            with closing(sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as conn:
                conn.execute('PRAGMA busy_timeout=5000')
                row = conn.execute(
                    'SELECT phone FROM lid_mappings WHERE lid=? '
                    'ORDER BY verified DESC, updated_at DESC LIMIT 1',
                    (bare,),
                ).fetchone()
                if row and row[0]:
                    return normalize_phone(str(row[0]))
        except (OSError, sqlite3.Error, ValueError):
            pass
    return ''


def load_contacts(database):
    """Return list of {'name': str, 'phone': str, 'aliases': tuple[str, ...]}."""
    if not database:
        return []
    try:
        uri = Path(database).resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as conn:
            conn.execute('PRAGMA busy_timeout=5000')
            try:
                rows = conn.execute('SELECT name, phone, notes FROM contacts').fetchall()
            except sqlite3.OperationalError:
                rows = [(n, p, '') for n, p in conn.execute('SELECT name, phone FROM contacts').fetchall()]
    except (OSError, sqlite3.Error, ValueError):
        return []

    raw_entries = []
    first_word_counts = {}
    alias_counts = {}
    for name, phone, notes in rows:
        clean_name = ' '.join(str(name or '').split()).strip()
        clean_phone = normalize_phone(phone)
        if not clean_name or not clean_phone:
            continue
        words = clean_name.split()
        first = words[0] if len(words) > 1 and len(first := words[0]) >= 3 else ''
        if first:
            first_word_counts[first.casefold()] = first_word_counts.get(first.casefold(), 0) + 1
        note_aliases = []
        match = re.search(r'(?i)\bAlias\s*:\s*([^\n.]+)', str(notes or ''))
        if match:
            for item in match.group(1).split(','):
                alias = ' '.join(item.split()).strip()
                if len(alias) >= 3 and alias.casefold() not in _DOMAIN_WORDS:
                    note_aliases.append(alias)
                    alias_counts[alias.casefold()] = alias_counts.get(alias.casefold(), 0) + 1
        raw_entries.append((clean_name, clean_phone, first, note_aliases))

    contacts = []
    for clean_name, clean_phone, first, note_aliases in raw_entries:
        aliases = [clean_name]
        if first and first_word_counts.get(first.casefold()) == 1:
            aliases.append(first)
        for alias in note_aliases:
            if alias_counts.get(alias.casefold()) == 1 and alias.casefold() != clean_name.casefold():
                aliases.append(alias)
        contacts.append({'name': clean_name, 'phone': clean_phone, 'aliases': tuple(dict.fromkeys(aliases))})
    return contacts


def remember_chat_participants(chat_id, jids):
    """Cache recently observed JIDs for a chat so outbound mentions work offline/without /chat."""
    chat_key = normalize_jid(chat_id)
    if not chat_key or not jids:
        return
    clean = [normalize_jid(j) for j in jids if isinstance(j, str) and _JID_MENTION_RE.match(normalize_jid(j))]
    if not clean:
        return
    with _LOCK:
        bucket = _SEEN_PARTICIPANTS.get(chat_key, [])
        for jid in clean:
            if jid in bucket:
                bucket.remove(jid)
            bucket.append(jid)
        if len(bucket) > _MAX_SEEN_PER_CHAT:
            bucket = bucket[-_MAX_SEEN_PER_CHAT:]
        _SEEN_PARTICIPANTS.pop(chat_key, None)
        _SEEN_PARTICIPANTS[chat_key] = bucket
        while len(_SEEN_PARTICIPANTS) > _MAX_CACHED_CHATS:
            _SEEN_PARTICIPANTS.pop(next(iter(_SEEN_PARTICIPANTS)))


def remember_chat_member_name(chat_id, jid, display_name):
    """Cache an observed WhatsApp display name for a participant JID in this chat."""
    chat_key = normalize_jid(chat_id)
    member_jid = normalize_jid(jid)
    if not chat_key or not _JID_MENTION_RE.match(member_jid):
        return
    clean = re.sub(r'[\r\n\t\[\]]+', ' ', str(display_name or '')).replace('@', '').strip()
    clean = re.sub(r'\s+', ' ', clean)[:80]
    if len(clean) < 2 or not any(ch.isalpha() for ch in clean):
        return
    with _LOCK:
        bucket = _SEEN_MEMBER_NAMES.pop(chat_key, {})
        bucket.pop(member_jid, None)
        bucket[member_jid] = clean
        while len(bucket) > _MAX_SEEN_PER_CHAT:
            bucket.pop(next(iter(bucket)))
        _SEEN_MEMBER_NAMES[chat_key] = bucket
        while len(_SEEN_MEMBER_NAMES) > _MAX_CACHED_CHATS:
            _SEEN_MEMBER_NAMES.pop(next(iter(_SEEN_MEMBER_NAMES)))


def lookup_chat_member_name(chat_id, jid):
    """Return the cached display name for a participant JID in this chat, or ''."""
    chat_key = normalize_jid(chat_id)
    member_jid = normalize_jid(jid)
    if not chat_key or not member_jid:
        return ''
    with _LOCK:
        bucket = _SEEN_MEMBER_NAMES.get(chat_key) or {}
        if member_jid in bucket:
            return bucket[member_jid]
        bare = member_jid.split('@', 1)[0]
        matches = [name for key_jid, name in bucket.items() if key_jid.split('@', 1)[0] == bare]
        return matches[0] if len(matches) == 1 else ''


def _unique_name_aliases(items, *, exclude_aliases=()):
    """Build unique [(alias, jid), ...] from [(jid, display_name), ...] longest-first."""
    excluded = {str(a).casefold() for a in (exclude_aliases or ()) if a}
    full_counts = {}
    first_counts = {}
    parsed = []
    for jid, name in items:
        clean = ' '.join(str(name or '').split()).strip()
        if not clean:
            continue
        full_cf = clean.casefold()
        full_counts[full_cf] = full_counts.get(full_cf, 0) + 1
        words = clean.split()
        first = words[0] if len(words) > 1 and len(words[0]) >= 3 and words[0].isalpha() and words[0].casefold() not in _DOMAIN_WORDS else ''
        if first:
            first_cf = first.casefold()
            first_counts[first_cf] = first_counts.get(first_cf, 0) + 1
        parsed.append((clean, first, jid))

    pairs = []
    for full_name, first, jid in parsed:
        if full_name.casefold() not in excluded and full_counts.get(full_name.casefold()) == 1:
            pairs.append((full_name, jid))
        if first and first.casefold() not in excluded and first_counts.get(first.casefold()) == 1:
            pairs.append((first, jid))
    pairs.sort(key=lambda item: (-len(item[0]), item[0].casefold()))
    return pairs


def chat_member_name_aliases(chat_id, *, exclude_aliases=()):
    """Return unique [(alias, jid), ...] for cached group member display names."""
    chat_key = normalize_jid(chat_id)
    if not chat_key:
        return []
    with _LOCK:
        items = list((_SEEN_MEMBER_NAMES.get(chat_key) or {}).items())
    return _unique_name_aliases(items, exclude_aliases=exclude_aliases)


def load_bridge_contact_names(session_dir):
    """Load bare_digits -> display_name from bridge.js john-contacts-cache.json (mtime-cached)."""
    if not session_dir:
        return {}
    cache_path = Path(session_dir) / 'john-contacts-cache.json'
    key = str(cache_path)
    try:
        mtime = cache_path.stat().st_mtime
    except OSError:
        return {}
    with _LOCK:
        cached = _BRIDGE_CONTACT_CACHE.get(key)
        if cached and cached['mtime'] == mtime:
            return dict(cached['names'])
    try:
        raw = json.loads(cache_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    names = {}
    for k, v in raw.items():
        bare = str(k or '').strip()
        if not (bare.isascii() and bare.isdigit()):
            continue
        clean = re.sub(r'[\r\n\t\[\]@]+', ' ', str(v or '')).strip()
        clean = re.sub(r'\s+', ' ', clean)[:80]
        if len(clean) >= 2 and any(ch.isalpha() for ch in clean):
            names[bare] = clean
    with _LOCK:
        _BRIDGE_CONTACT_CACHE[key] = {'mtime': mtime, 'names': names}
    return dict(names)


def lookup_bridge_contact_name(jid_or_digits, *, session_dir='', database=''):
    """Look up a WhatsApp contact/pushName from bridge cache by JID, LID, or phone."""
    names = load_bridge_contact_names(session_dir)
    if not names:
        return ''
    bare = normalize_jid(jid_or_digits).split('@', 1)[0]
    if not (bare.isascii() and bare.isdigit()):
        return ''
    if bare in names:
        return names[bare]
    phone = phone_for_lid(bare, session_dir=session_dir, database=database)
    if phone and phone in names:
        return names[phone]
    lid = lid_for_phone(bare, session_dir=session_dir, database=database)
    if lid and lid in names:
        return names[lid]
    return ''


def cache_group_participants(chat_id, participants, *, authoritative=True, now=None):
    chat_key = normalize_jid(chat_id)
    if not chat_key:
        return
    clean = tuple(dict.fromkeys(
        normalize_jid(p) for p in (participants or ())
        if isinstance(p, str) and _JID_MENTION_RE.match(normalize_jid(p))
    ))
    ts = time.monotonic() if now is None else float(now)
    with _LOCK:
        _CHAT_PARTICIPANTS.pop(chat_key, None)
        _CHAT_PARTICIPANTS[chat_key] = {'jids': clean, 'authoritative': bool(authoritative), 'at': ts}
        while len(_CHAT_PARTICIPANTS) > _MAX_CACHED_CHATS:
            _CHAT_PARTICIPANTS.pop(next(iter(_CHAT_PARTICIPANTS)))


def cached_participants(chat_id, *, now=None):
    """Return (participants_set, authoritative) combining cached bridge metadata and seen JIDs."""
    chat_key = normalize_jid(chat_id)
    if not chat_key:
        return set(), False
    ts = time.monotonic() if now is None else float(now)
    with _LOCK:
        seen = list(_SEEN_PARTICIPANTS.get(chat_key, []))
        entry = _CHAT_PARTICIPANTS.get(chat_key)
        if entry and (ts - entry['at']) <= _CACHE_TTL_SECONDS:
            combined = set(entry['jids']) | set(seen)
            return combined, bool(entry['authoritative'] and entry['jids'])
    return set(seen), False


def _pick_target(phone, lid, *, chat_id, participants, authoritative):
    is_group = str(chat_id or '').endswith('@g.us')
    lid_jid = f'{lid}@lid' if lid else ''
    phone_jid = f'{phone}@s.whatsapp.net' if phone else ''

    if is_group:
        if participants:
            if lid_jid and lid_jid in participants:
                return lid_jid, lid
            if phone_jid and phone_jid in participants:
                return phone_jid, phone
            if authoritative:
                return '', ''
        if lid_jid:
            return lid_jid, lid
        if phone_jid:
            return phone_jid, phone
        return '', ''

    if str(chat_id or '').endswith('@lid') and lid_jid:
        return lid_jid, lid
    if phone_jid:
        return phone_jid, phone
    if lid_jid:
        return lid_jid, lid
    return '', ''


def resolve_outbound_mentions(
    text,
    *,
    chat_id,
    database='',
    session_dir='',
    participants=None,
    authoritative_participants=False,
):
    """Convert @Name / @phone / @lid tokens into WhatsApp mention tokens + JID list."""
    if not isinstance(text, str) or '@' not in text or not chat_id:
        return text, []

    seen_participants, seen_auth = cached_participants(chat_id)
    all_participants = set(seen_participants)
    if participants:
        all_participants.update(normalize_jid(p) for p in participants if p)
        authoritative = authoritative_participants or seen_auth
    else:
        authoritative = seen_auth

    stashed = []

    def _stash(match):
        token = f'\x00MENTIONSTASH{len(stashed)}\x00'
        stashed.append(match.group(0))
        return token

    working = _STASH_RE.sub(_stash, text)
    mentions = []
    seen_mentions = set()

    def _add_mention(jid):
        if jid and jid not in seen_mentions:
            seen_mentions.add(jid)
            mentions.append(jid)

    contacts = load_contacts(database)
    alias_pairs = []
    for contact in contacts:
        for alias in contact['aliases']:
            alias_pairs.append((alias, contact['phone']))
    alias_pairs.sort(key=lambda item: (-len(item[0]), item[0].casefold()))

    if alias_pairs:
        alias_map = {alias.casefold(): phone for alias, phone in alias_pairs}
        pattern = re.compile(
            r'(?<![A-Za-z0-9._%+/-])@(' + '|'.join(re.escape(a) for a, _ in alias_pairs) +
            r')(?=$|[\s,.;:!?)\]}"\'~*_])',
            re.IGNORECASE,
        )

        def _replace_named(match):
            phone = alias_map.get(match.group(1).casefold(), '')
            if not phone:
                return match.group(0)
            lid = lid_for_phone(phone, session_dir=session_dir, database=database)
            jid, token = _pick_target(
                phone, lid, chat_id=chat_id,
                participants=all_participants, authoritative=authoritative,
            )
            if not jid or not token:
                return match.group(0)
            _add_mention(jid)
            return f'@{token}'

        working = pattern.sub(_replace_named, working)

    contact_phones = {c['phone'] for c in contacts}
    is_group = str(chat_id).endswith('@g.us')
    group_has_lids = any(p.endswith('@lid') for p in all_participants)

    if is_group or all_participants:
        if authoritative and all_participants:
            excluded = set()
            for alias, phone in alias_pairs:
                lid = lid_for_phone(phone, session_dir=session_dir, database=database)
                if f'{phone}@s.whatsapp.net' in all_participants or (lid and f'{lid}@lid' in all_participants):
                    excluded.add(alias)
        else:
            excluded = {alias for alias, _ in alias_pairs}
        member_aliases = chat_member_name_aliases(chat_id, exclude_aliases=excluded)
        if session_dir and all_participants:
            bridge_items = []
            seen_member_cf = {a.casefold() for a, _ in member_aliases}
            for p_jid in sorted(all_participants):
                b_name = lookup_bridge_contact_name(p_jid, session_dir=session_dir, database=database)
                if b_name and b_name.casefold() not in seen_member_cf:
                    bridge_items.append((p_jid, b_name))
            if bridge_items:
                member_aliases.extend(_unique_name_aliases(
                    bridge_items,
                    exclude_aliases=excluded | seen_member_cf,
                ))
                member_aliases.sort(key=lambda item: (-len(item[0]), item[0].casefold()))
        if member_aliases:
            member_map = {alias.casefold(): jid for alias, jid in member_aliases}
            member_pattern = re.compile(
                r'(?<![A-Za-z0-9._%+/-])@(' + '|'.join(re.escape(a) for a, _ in member_aliases) +
                r')(?=$|[\s,.;:!?)\]}"\'~*_])',
                re.IGNORECASE,
            )

            def _replace_member_name(match):
                target_jid = member_map.get(match.group(1).casefold(), '')
                if not target_jid:
                    return match.group(0)
                if target_jid.endswith('@s.whatsapp.net'):
                    phone = target_jid.split('@', 1)[0]
                    lid = lid_for_phone(phone, session_dir=session_dir, database=database)
                    jid, token = _pick_target(
                        phone, lid, chat_id=chat_id,
                        participants=all_participants, authoritative=authoritative,
                    )
                else:
                    if all_participants and authoritative and target_jid not in all_participants:
                        return match.group(0)
                    jid = target_jid
                    token = target_jid.split('@', 1)[0]
                if not jid or not token:
                    return match.group(0)
                _add_mention(jid)
                return f'@{token}'

            working = member_pattern.sub(_replace_member_name, working)

    def _replace_numeric(match):
        digits = match.group(1)
        lid_jid = f'{digits}@lid'
        if lid_jid in all_participants or (not authoritative and phone_for_lid(digits, session_dir=session_dir, database=database)):
            _add_mention(lid_jid)
            return f'@{digits}'

        phone = '62' + digits[1:] if digits.startswith('0') else digits
        lid = lid_for_phone(phone, session_dir=session_dir, database=database)
        if is_group:
            if lid and (
                f'{lid}@lid' in all_participants
                or (not authoritative and (group_has_lids or not all_participants))
            ):
                _add_mention(f'{lid}@lid')
                return f'@{lid}'
            if f'{phone}@s.whatsapp.net' in all_participants:
                _add_mention(f'{phone}@s.whatsapp.net')
                return f'@{phone}'
            # Unmapped 14-20 digit IDs that don't look like local 62/0 phone numbers are WhatsApp LIDs.
            if not authoritative and (
                (14 <= len(digits) <= 20 and not digits.startswith(('62', '0')) and phone not in contact_phones)
                or (group_has_lids and phone not in contact_phones and not digits.startswith(('62', '0')))
            ):
                _add_mention(lid_jid)
                return f'@{digits}'
            if not authoritative and (phone in contact_phones or 9 <= len(phone) <= 15):
                _add_mention(f'{phone}@s.whatsapp.net')
                return f'@{phone}'
        else:
            if f'{phone}@s.whatsapp.net' in all_participants or phone in contact_phones or 9 <= len(phone) <= 15:
                _add_mention(f'{phone}@s.whatsapp.net')
                return f'@{phone}'
            if lid:
                _add_mention(f'{lid}@lid')
                return f'@{lid}'
        return match.group(0)

    working = _NUMERIC_MENTION_RE.sub(_replace_numeric, working)

    for idx, original_chunk in enumerate(stashed):
        working = working.replace(f'\x00MENTIONSTASH{idx}\x00', original_chunk)

    return working, mentions


def merge_mentions(existing, resolved):
    combined = []
    seen = set()
    for item in [*(existing or ()), *(resolved or ())]:
        jid = normalize_jid(item)
        if jid and jid not in seen:
            seen.add(jid)
            combined.append(jid)
    return combined


def record_direct_tag_send(chat_id, *, now=None):
    """Record a direct /send from john_tag_members so the gateway suppresses duplicate text reply."""
    chat_key = normalize_jid(chat_id)
    if not chat_key:
        return
    ts = time.monotonic() if now is None else float(now)
    with _LOCK:
        _RECENT_DIRECT_TAG_SENDS.pop(chat_key, None)
        _RECENT_DIRECT_TAG_SENDS[chat_key] = ts
        while len(_RECENT_DIRECT_TAG_SENDS) > _MAX_CACHED_CHATS:
            _RECENT_DIRECT_TAG_SENDS.pop(next(iter(_RECENT_DIRECT_TAG_SENDS)))


def consume_direct_tag_suppression(chat_id, *, now=None):
    """Pop and return True when a direct tag send happened recently for this chat."""
    chat_key = normalize_jid(chat_id)
    if not chat_key:
        return False
    ts = time.monotonic() if now is None else float(now)
    with _LOCK:
        recorded = _RECENT_DIRECT_TAG_SENDS.pop(chat_key, None)
    if recorded is None:
        return False
    return (ts - recorded) <= _DIRECT_TAG_SUPPRESS_TTL


def clear_direct_tag_suppression(chat_id):
    """Drop any pending direct-tag suppression token for *chat_id*."""
    chat_key = normalize_jid(chat_id)
    if not chat_key:
        return
    with _LOCK:
        _RECENT_DIRECT_TAG_SENDS.pop(chat_key, None)


def _turn_delivered_direct_tag(agent_messages):
    """True when the trailing turn inside *agent_messages* directly sent a john_tag_members message."""
    if not isinstance(agent_messages, list):
        return False
    last_user_idx = -1
    for idx, msg in enumerate(agent_messages):
        if isinstance(msg, dict) and msg.get('role') == 'user':
            last_user_idx = idx
    tail = agent_messages[last_user_idx + 1:] if last_user_idx >= 0 else agent_messages
    for msg in tail:
        if not isinstance(msg, dict) or msg.get('role') != 'tool':
            continue
        if msg.get('name') and msg.get('name') != 'john_tag_members':
            continue
        raw = msg.get('content')
        if not isinstance(raw, str):
            continue
        try:
            parsed = json.loads(raw)
        except ValueError:
            continue
        if isinstance(parsed, dict) and parsed.get('ok'):
            res = parsed.get('result')
            if isinstance(res, dict) and res.get('already_delivered') is True:
                return True
    return False


_ECHO_FALLBACK = 'Maaf, jawabanku tadi kepotong. Bisa ulangi pertanyaannya?'
_LOOP_STOP = '⚠️ **Response Stopped — Repetition Detected**'  # agent/turn_truncation.py, repetition_copy
_BLOCKED = 'Blocked internal delivery context'
_MIN_BLOCK = 120


def _collapse_blocks(text):
    # Match whole lines so common prefixes of different agenda items survive.
    text = re.sub(r'(?m)^(.{120,}?)(?:\1){2,}', r'\1', text)
    lines = text.split('\n')
    seen = {}
    kept = []
    i = 0
    while i < len(lines):
        line = lines[i]
        start = seen.get(line)
        size = 0
        if start is not None:
            while (start + size < len(kept) and i + size < len(lines)
                   and kept[start + size] == lines[i + size]):
                size += 1
            while size and not lines[i + size - 1]:
                size -= 1
        if not size or len('\n'.join(lines[i:i + size])) < _MIN_BLOCK:
            if line.strip():
                seen[line] = len(kept)
            kept.append(line)
            i += 1
            continue

        # Adjacent pairs alone may be deliberate. Require a third copy.
        end = i + size
        copies = 2
        while end < len(lines):
            following = end
            while following < len(lines) and not lines[following]:
                following += 1
            if lines[following:following + size] != lines[i:i + size]:
                break
            copies += 1
            end = following + size
        if not any(kept[start + size:]) and copies == 2:
            kept.extend(lines[i:end])
        else:
            while kept and not kept[-1]:
                kept.pop()
        i = end
    return '\n'.join(kept)


def sanitize_whatsapp_response(text, *, fallback=_ECHO_FALLBACK):
    if not isinstance(text, str) or not text.strip():
        return text
    text = before_delivery_marker(text)
    while len(text) >= 2 * _MIN_BLOCK:
        clean = _collapse_blocks(text)
        if clean == text:
            break
        text = clean
    return text or fallback


def _blocked_send_result(wa_mod):
    from types import SimpleNamespace
    result = getattr(wa_mod, 'SendResult', SimpleNamespace)
    return result(success=False, error=_BLOCKED)


def _suppressed_send_result(wa_mod, reason=''):
    send_result_cls = getattr(wa_mod, 'SendResult', None)
    if send_result_cls is not None:
        try:
            return send_result_cls(success=True, message_id='suppressed')
        except Exception:
            pass
    from types import SimpleNamespace
    return SimpleNamespace(success=True, message_id='suppressed', suppressed=True, reason=reason, error=None)


def _patch_whatsapp_adapter(WhatsAppAdapter, wa_mod=None):
    """Patch *WhatsAppAdapter* (and optional *wa_mod*) idempotently."""
    original_send = getattr(WhatsAppAdapter, 'send', None)
    if original_send and not getattr(original_send, '_john_outbound_mentions', False):

        @wraps(original_send)
        async def send(self, chat_id, content, *args, **kwargs):
            clean = sanitize_whatsapp_response(content, fallback='')
            if content and not clean:
                return _blocked_send_result(wa_mod)
            return await original_send(self, chat_id, clean, *args, **kwargs)

        send._john_outbound_mentions = True
        WhatsAppAdapter.send = send

    original_post = getattr(WhatsAppAdapter, '_post_bridge_message', None)
    if original_post is not None and not getattr(original_post, '_john_outbound_mentions', False):

        @wraps(original_post)
        async def post_bridge_message(self, path, payload, *, timeout):
            if path in ('send', 'send-media') and isinstance(payload, dict):
                key = 'message' if path == 'send' else 'caption'
                raw = payload.get(key)
                if isinstance(raw, str):
                    clean = before_delivery_marker(raw)
                    if raw and not clean:
                        return _blocked_send_result(wa_mod)
                    if clean != raw:
                        payload = {**payload, key: clean}
            if path == 'send' and isinstance(payload, dict):
                msg_text = str(payload.get('message') or '').strip()
                chat_id = str(payload.get('chatId') or '')
                is_cron = False
                try:
                    from gateway.session_context import get_session_env
                    is_cron = get_session_env('HERMES_CRON_SESSION', '') == '1'
                except Exception:
                    is_cron = False
                if is_bare_silence_marker(msg_text):
                    had_direct_tag = bool(chat_id and not is_cron and consume_direct_tag_suppression(chat_id))
                    if had_direct_tag:
                        logger.info('Suppressed outbound %r for %s after direct john_tag_members send', msg_text, chat_id)
                    else:
                        logger.warning('Suppressed unexpected outbound %r for %s (no active direct tag send)', msg_text, chat_id)
                    return _suppressed_send_result(wa_mod, 'no_reply')
                if not is_cron and chat_id and consume_direct_tag_suppression(chat_id):
                    logger.info('Suppressed duplicate outbound reply for %s after direct john_tag_members send', chat_id)
                    return _suppressed_send_result(wa_mod, 'direct_tag_already_sent')
            if path in ('send', 'send-media') and isinstance(payload, dict):
                text_key = 'message' if path == 'send' else 'caption'
                raw_text = payload.get(text_key)
                if isinstance(raw_text, str):
                    sanitized = sanitize_outbound_dashes(raw_text)
                    if sanitized != raw_text:
                        payload = dict(payload)
                        payload[text_key] = sanitized
                        raw_text = sanitized
                chat_id = str(payload.get('chatId') or '')
                if isinstance(raw_text, str) and '@' in raw_text and chat_id:
                    read_config = _adapter_read_config(self)
                    database = read_config('JOHN_DB_PATH', '') or ''
                    session_dir = read_config('JOHN_WHATSAPP_SESSION', '') or ''
                    participants = None
                    authoritative = False
                    if chat_id.endswith('@g.us'):
                        cached, auth = cached_participants(chat_id)
                        if auth:
                            participants, authoritative = cached, True
                        elif getattr(self, '_running', False) and getattr(self, '_http_session', None):
                            try:
                                info = await self.get_chat_info(chat_id)
                                raw_parts = info.get('participants') or []
                                if raw_parts:
                                    cache_group_participants(chat_id, raw_parts, authoritative=True)
                                    participants = raw_parts
                                    authoritative = True
                            except Exception:
                                pass
                    new_text, resolved = resolve_outbound_mentions(
                        raw_text,
                        chat_id=chat_id,
                        database=database,
                        session_dir=session_dir,
                        participants=participants,
                        authoritative_participants=authoritative,
                    )
                    merged = merge_mentions(payload.get('mentions'), resolved)
                    if new_text != raw_text or merged:
                        payload = dict(payload)
                        payload[text_key] = new_text
                        if merged:
                            payload['mentions'] = merged
            result = await original_post(self, path, payload, timeout=timeout)
            if path == 'send' and isinstance(payload, dict) and chat_id.endswith('@g.us'):
                from .outbound_wa import remember_draft
                remember_draft(chat_id, payload.get('message'), result)
            return result

        post_bridge_message._john_outbound_mentions = True
        WhatsAppAdapter._post_bridge_message = post_bridge_message

    original_standalone = getattr(wa_mod, '_standalone_send', None) if wa_mod is not None else None
    if original_standalone and not getattr(original_standalone, '_john_outbound_mentions', False):

        @wraps(original_standalone)
        async def standalone_send(pconfig, chat_id, message, *, thread_id=None, media_files=None,
                                  force_document=False, caption=None, mentions=None):
            body = sanitize_whatsapp_response(message, fallback='')
            clean_caption = sanitize_whatsapp_response(caption, fallback='')
            if (message and not body) or (caption and not clean_caption):
                return {'error': _BLOCKED}
            message, caption = body, clean_caption
            if isinstance(message, str) and not media_files and is_bare_silence_marker(message):
                logger.warning('Suppressed unexpected standalone %r for %s', message.strip(), chat_id)
                return {'success': True, 'messageId': 'suppressed', 'suppressed': True}
            if isinstance(message, str):
                message = sanitize_outbound_dashes(message)
            if isinstance(caption, str):
                caption = sanitize_outbound_dashes(caption)
            read_config = _adapter_read_config()
            database = read_config('JOHN_DB_PATH', '') or ''
            extra = getattr(pconfig, 'extra', {}) or {}
            session_dir = str(extra.get('session_path') or read_config('JOHN_WHATSAPP_SESSION', '') or '')
            norm_chat = wa_mod.to_whatsapp_jid(chat_id)
            extra_mentions = []
            if isinstance(message, str) and '@' in message and norm_chat:
                message, resolved_msg = resolve_outbound_mentions(
                    message, chat_id=norm_chat, database=database, session_dir=session_dir,
                )
                extra_mentions.extend(resolved_msg)
            if isinstance(caption, str) and '@' in caption and norm_chat:
                caption, resolved_cap = resolve_outbound_mentions(
                    caption, chat_id=norm_chat, database=database, session_dir=session_dir,
                )
                extra_mentions.extend(resolved_cap)
            merged = merge_mentions(mentions, extra_mentions) or None
            return await original_standalone(
                pconfig, chat_id, message,
                thread_id=thread_id, media_files=media_files,
                force_document=force_document, caption=caption, mentions=merged,
            )

        standalone_send._john_outbound_mentions = True
        wa_mod._standalone_send = standalone_send


def is_bare_silence_marker(text):
    """True when *text* is solely a silence sentinel (with optional edge punctuation)."""
    if not isinstance(text, str):
        return False
    canonical = ' '.join(text.strip().split()).casefold()
    if not canonical:
        return False
    if canonical in _BARE_SILENCE_MARKERS:
        return True
    return canonical.strip('.*_`~"\' ') in _BARE_SILENCE_MARKERS


def install_silence_guard():
    """Idempotently reject unexpected silence markers on addressed WhatsApp turns."""
    try:
        from gateway.run_turn_persistence import GatewayTurnPersistenceMixin
    except ImportError:
        return

    original = getattr(GatewayTurnPersistenceMixin, '_hmwa_shape_agent_response', None)
    if original is None or getattr(original, '_john_silence_guard', False):
        return

    @wraps(original)
    async def shape_agent_response(self, agent_result, source, *args, **kwargs):
        response, intentional_silence, agent_messages = await original(self, agent_result, source, *args, **kwargs)
        platform = getattr(getattr(source, 'platform', None), 'value', getattr(source, 'platform', ''))
        if str(platform).casefold() != 'whatsapp':
            return response, intentional_silence, agent_messages
        if isinstance(agent_result, dict) and str(agent_result.get('final_response') or '').startswith(_LOOP_STOP):
            return _ECHO_FALLBACK, False, agent_messages
        chat_id = str(getattr(source, 'chat_id', '') or '')
        is_cron = False
        try:
            from gateway.session_context import get_session_env
            is_cron = get_session_env('HERMES_CRON_SESSION', '') == '1'
        except Exception:
            is_cron = False

        if not isinstance(agent_result, dict) or agent_result.get('failed'):
            if not is_cron and chat_id:
                clear_direct_tag_suppression(chat_id)
            return response, intentional_silence, agent_messages

        delivered_tag = bool(not is_cron and _turn_delivered_direct_tag(agent_messages))
        raw_final = str(agent_result.get('final_response') or '').strip()
        blocked = False
        if not is_bare_silence_marker(raw_final):
            if delivered_tag and chat_id:
                clear_direct_tag_suppression(chat_id)
                logger.info('Suppressed duplicate post-tag text response for %s before chunking', chat_id)
                return '', True, agent_messages
            clean = sanitize_whatsapp_response(response, fallback='')
            if clean or not response:
                return clean, intentional_silence, agent_messages
            blocked = True

        if not is_cron and chat_id and (consume_direct_tag_suppression(chat_id) or delivered_tag):
            clear_direct_tag_suppression(chat_id)
            if blocked:
                return '', True, agent_messages
            logger.info('Suppressed post-tag silence marker %r for %s', raw_final, chat_id)
            return '', True, agent_messages

        persist_kind = kwargs['persist_user_display_kind'] if 'persist_user_display_kind' in kwargs else (
            args[8] if len(args) >= 9 else None
        )
        reply_expected = kwargs['reply_expected'] if 'reply_expected' in kwargs else (
            args[9] if len(args) >= 10 else None
        )
        silence_kind = agent_result.get('queued_terminal_display_kind', persist_kind)
        silence_reply_expected = agent_result.get('queued_terminal_reply_expected', reply_expected)

        allowed = False
        try:
            from gateway.response_filters import silence_allowed
            allowed = bool(silence_allowed(silence_kind, silence_reply_expected))
        except Exception:
            allowed = False

        if blocked:
            if intentional_silence or allowed or is_cron:
                return '', True, agent_messages
            return _ECHO_FALLBACK, False, agent_messages
        if allowed or is_cron:
            return response, intentional_silence, agent_messages

        logger.warning(
            'Rejected unexpected silence marker %r on addressed WhatsApp turn for chat=%s',
            raw_final, chat_id or 'unknown',
        )
        return UNEXPECTED_SILENCE_FALLBACK, False, agent_messages

    shape_agent_response._john_silence_guard = True
    GatewayTurnPersistenceMixin._hmwa_shape_agent_response = shape_agent_response


def install_outbound_mentions():
    """Idempotently resolve @Name/@phone/@lid into native WhatsApp mentions on outbound sends."""
    from .wa_hooks import register_whatsapp_adapter_patch
    register_whatsapp_adapter_patch(_patch_whatsapp_adapter)


def clear_memory():
    """Reset in-memory caches (used by tests)."""
    with _LOCK:
        _CHAT_PARTICIPANTS.clear()
        _SEEN_PARTICIPANTS.clear()
        _SEEN_MEMBER_NAMES.clear()
        _BRIDGE_CONTACT_CACHE.clear()
        _RECENT_DIRECT_TAG_SENDS.clear()
