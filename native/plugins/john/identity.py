"""Resolve database scope from gateway context, never from tool arguments."""

from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sys


@dataclass(frozen=True)
class Caller:
    chat_id: str
    aliases: tuple[str, ...]
    owner: bool = False

    def require_owner(self):
        if not self.owner:
            raise PermissionError('Fitur ini hanya tersedia untuk owner, lewat DM atau Desktop yang sudah login.')


def owner_aliases(configured: str) -> frozenset[str]:
    aliases = set()
    for raw in configured.split(','):
        value = raw.strip()
        match = re.fullmatch(r'(\d+)(?:@(s\.whatsapp\.net|c\.us|lid))?', value)
        if not match:
            if value:
                raise ValueError('JOHN_OWNER_IDS harus berisi identitas WhatsApp lengkap yang valid.')
            continue
        digits, suffix = match.groups()
        aliases.add(value)
        if suffix == 'lid':
            # Explicitly configured LID only; do not infer it from a phone number.
            aliases.add(digits)
        else:
            aliases.update((digits, f'{digits}@c.us', f'{digits}@s.whatsapp.net'))
    if not aliases:
        raise PermissionError('Identitas owner belum dikonfigurasi.')
    return frozenset(aliases)


def transport_aliases(identifier, mapping_dir=None):
    """One phone/LID pair, checked in both bridge-owned mapping directions."""
    cleaned = re.sub(r':\d+(?=@)', '', str(identifier or '').strip())
    match = re.fullmatch(r'([0-9]+)(?:@(s\.whatsapp\.net|c\.us|lid))?', cleaned)
    if not match:
        return frozenset((identifier,))
    digits, suffix = match.groups()
    base = (
        frozenset((digits, f'{digits}@s.whatsapp.net', f'{digits}@c.us', cleaned, identifier))
        if suffix in {'s.whatsapp.net', 'c.us'}
        else frozenset((cleaned, identifier))
    )
    if mapping_dir is None:
        try:
            from hermes_constants import get_hermes_dir
            mapping_dir = get_hermes_dir('platforms/whatsapp/session', 'whatsapp/session')
        except ImportError:
            return base
    root = Path(mapping_dir)

    def mapped(number, reverse=False):
        try:
            value = json.loads((root / f'lid-mapping-{number}{"_reverse" if reverse else ""}.json')
                               .read_text(encoding='utf-8-sig'))
            if not isinstance(value, str):
                return None
            result = re.fullmatch(r'([0-9]+)(?:@(s\.whatsapp\.net|c\.us|lid))?', value)
            return result.group(1) if result else None
        except (OSError, ValueError):
            return None

    # Bare transport IDs can be a phone or a LID. Only a unique verified pair
    # is accepted; never transitively merge unrelated people's scopes.
    pairs = set()
    if suffix != 'lid':
        lid = mapped(digits)
        if lid and mapped(lid, True) == digits:
            pairs.add((digits, lid))
    if suffix not in {'s.whatsapp.net', 'c.us'}:
        phone = mapped(digits, True)
        if phone and mapped(phone) == digits:
            pairs.add((phone, digits))
    if len(pairs) != 1:
        return base
    phone, lid = pairs.pop()
    return frozenset((phone, phone+'@s.whatsapp.net', phone+'@c.us', lid+'@lid', cleaned, identifier))


DESKTOP_MESSAGE = ('Sesi Desktop ini belum dikenali sebagai Lord Rafid. Pakai profil owner. '
                   'Kalau tetap ditolak, tutup aplikasinya (termasuk kalau ada dua jendela), lalu login lagi.')


def desktop_session(read_session, argv=None):
    """A session served to Hermes Desktop, trusted or not.

    The client picks the source label, so any chat inside the `serve` process counts too.
    """
    if read_session('HERMES_SESSION_PLATFORM', '') or read_session('HERMES_CRON_SESSION', '') == '1':
        return False
    argv = sys.argv if argv is None else argv
    return read_session('HERMES_SESSION_SOURCE', '') == 'desktop' or argv[1:2] == ['serve']


def desktop_owner(read_session, principal: str, configured_owner_ids: str) -> Caller | None:
    """The owner, when the server itself stamped the owner's login on this Desktop session.

    The chat id is the owner's WhatsApp DM, so reminders keep arriving there. Conversations
    of another profile, which includes every group, never match.
    """
    actual = read_session('HERMES_BROWSER_CONTROL_PRINCIPAL', '')
    if (not principal or not actual or read_session('HERMES_SESSION_SOURCE', '') != 'desktop' or
            read_session('HERMES_SESSION_PROFILE', '') != 'owner' or
            read_session('HERMES_CRON_SESSION', '') == '1' or
            any(read_session('HERMES_SESSION_' + field, '') for field in ('PLATFORM', 'CHAT_ID', 'USER_ID')) or
            not hmac.compare_digest(actual.encode(), principal.encode())):
        return None
    aliases = owner_aliases(configured_owner_ids)
    owners = [item.strip() for item in configured_owner_ids.split(',') if item.strip()]
    # Bare digits may be a LID, so prefer an identity that names its domain.
    chat_id = next((item for item in owners if '@' in item), owners[0] + '@s.whatsapp.net')
    return Caller(chat_id, tuple(sorted(aliases)), True)


def request_id(read_session, content: str) -> str:
    """The transport message id. Desktop has none, so the same request in one chat is one id."""
    message = read_session('HERMES_SESSION_MESSAGE_ID', '')
    if message or not desktop_session(read_session):
        return message
    session = read_session('HERMES_SESSION_ID', '')
    return 'desktop:' + hashlib.sha256(f'{session}\0{content}'.encode()).hexdigest()[:32] if session else ''


def resolve_caller(read_session, configured_owner_ids: str, *, mapping_dir=None) -> Caller:
    caller = desktop_owner(read_session, os.environ.get('JOHN_DESKTOP_PRINCIPAL', ''), configured_owner_ids)
    if caller:
        return caller
    if desktop_session(read_session):
        raise PermissionError(DESKTOP_MESSAGE)
    platform = read_session('HERMES_SESSION_PLATFORM', '')
    chat_id = read_session('HERMES_SESSION_CHAT_ID', '')
    chat_type = read_session('HERMES_SESSION_CHAT_TYPE', '')
    user_id = read_session('HERMES_SESSION_USER_ID', '')
    if platform != 'whatsapp' or not chat_id or not user_id:
        raise PermissionError('Fitur John memerlukan identitas sesi WhatsApp yang terautentikasi.')
    if chat_type == 'group' and re.fullmatch(r'\d+(?:-\d+)?@g\.us', chat_id):
        return Caller(chat_id, (chat_id,))
    if chat_type != 'dm' or not re.fullmatch(r'\d+(?::\d+)?(?:@(s\.whatsapp\.net|c\.us|lid))?', chat_id):
        raise PermissionError('Jenis sesi John tidak didukung.')
    aliases = owner_aliases(configured_owner_ids)
    if chat_id in aliases and user_id in aliases:
        return Caller(chat_id, tuple(sorted(aliases)), True)
    if chat_id in aliases or user_id in aliases:
        raise PermissionError('Identitas pengirim tidak cocok dengan DM ini.')
    chat_aliases = transport_aliases(chat_id, mapping_dir)
    user_aliases = transport_aliases(user_id, mapping_dir)
    verified = chat_aliases & user_aliases
    if not verified and chat_id.split('@')[0] != user_id.split('@')[0]:
        raise PermissionError('Identitas pengirim tidak cocok dengan DM ini.')
    scope = chat_aliases | user_aliases if verified else frozenset((chat_id,))
    if scope & aliases:
        raise PermissionError('Mapping pengguna bertentangan dengan identitas owner.')
    return Caller(chat_id, tuple(sorted(scope)))


def read_profile_env(profile_home):
    """Parse simple KEY=VALUE entries from a profile's .env file."""
    if not profile_home:
        return {}
    env_path = Path(profile_home) / '.env'
    if not env_path.is_file():
        return {}
    values = {}
    try:
        for line in env_path.read_text(encoding='utf-8').splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#') or '=' not in stripped:
                continue
            key, raw = stripped.split('=', 1)
            key, raw = key.strip(), raw.strip()
            if raw.startswith('"') and raw.endswith('"'):
                try:
                    values[key] = str(json.loads(raw))
                    continue
                except ValueError:
                    pass
            elif raw.startswith("'") and raw.endswith("'") and len(raw) >= 2:
                raw = raw[1:-1]
            values[key] = raw
    except OSError:
        return {}
    return values


def resolve_owner_cron_reader(name, args, read_session, read_config):
    """Native cron delivery metadata permits two reads, never a fabricated sender."""
    if name not in {'john_tasks', 'john_agenda'} or args.get('action') != 'list':
        raise PermissionError('Cron hanya dapat membaca tugas dan agenda owner.')
    if (read_session('HERMES_SESSION_PLATFORM', '') or read_session('HERMES_SESSION_USER_ID', '') or
            read_session('HERMES_CRON_SESSION', '') != '1' or
            str(read_config('JOHN_ALLOW_OWNER_CRON_READS', '')).lower() != 'true' or
            read_session('HERMES_CRON_AUTO_DELIVER_PLATFORM', '') != 'whatsapp'):
        raise PermissionError('Konteks cron owner belum terverifikasi.')
    aliases = owner_aliases(read_config('JOHN_OWNER_IDS', '') or '')
    target = read_session('HERMES_CRON_AUTO_DELIVER_CHAT_ID', '')
    if target not in aliases:
        raise PermissionError('Target cron bukan DM owner yang dikonfigurasi.')
    return Caller(target, tuple(sorted(aliases)), False)


def require_wa_sender(read_session, configured, mapping_dir):
    """Authenticate the participant without granting owner scope to a group."""
    from agent.delegation_context import is_delegated_child_context
    if (read_session('HERMES_SESSION_PLATFORM', '') != 'whatsapp'
            or read_session('HERMES_SESSION_SOURCE', '') in ('desktop', 'heartbeat', 'cron', 'subagent')
            or read_session('HERMES_CRON_SESSION', '') == '1' or sys.argv[1:2] == ['serve']
            or is_delegated_child_context()):
        raise PermissionError
    chat = read_session('HERMES_SESSION_CHAT_ID', '')
    sender = read_session('HERMES_SESSION_USER_ID', '')
    kind = read_session('HERMES_SESSION_CHAT_TYPE', '')
    if kind == 'group':
        if (re.fullmatch(r'[0-9]+(?:-[0-9]+)?@g\.us', chat)
                and re.fullmatch(r'[0-9]+@(?:lid|s\.whatsapp\.net|c\.us)', sender)):
            aliases = transport_aliases(sender, mapping_dir)
            # Provisioning stores bare LID digits alongside the typed ID.
            ids = {v.strip() for v in configured.split(',')}
            owners = owner_aliases(','.join(v for v in ids if v + '@lid' not in ids))
            phones = {v for v in aliases if v.endswith('@s.whatsapp.net')}
            if (phones & owners) or (not phones and sender in owners):
                return chat, sender
        raise PermissionError
    # A mapping alone must never grant the routed owner's DM privileges.
    resolve_caller(read_session, configured, mapping_dir=mapping_dir).require_owner()
    return chat, sender
