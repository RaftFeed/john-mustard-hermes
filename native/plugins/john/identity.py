"""Resolve database scope from gateway context, never from tool arguments."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Caller:
    chat_id: str
    aliases: tuple[str, ...]
    owner: bool = False

    def require_owner(self):
        if not self.owner:
            raise PermissionError('Fitur ini hanya tersedia di DM owner.')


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


def resolve_caller(read_session, configured_owner_ids: str) -> Caller:
    platform = read_session('HERMES_SESSION_PLATFORM', '')
    chat_id = read_session('HERMES_SESSION_CHAT_ID', '')
    chat_type = read_session('HERMES_SESSION_CHAT_TYPE', '')
    user_id = read_session('HERMES_SESSION_USER_ID', '')
    if platform != 'whatsapp' or not chat_id or not user_id:
        raise PermissionError('Fitur John memerlukan identitas sesi WhatsApp yang terautentikasi.')
    if chat_type == 'group' and re.fullmatch(r'\d+(?:-\d+)?@g\.us', chat_id):
        return Caller(chat_id, (chat_id,))
    if chat_type != 'dm' or not re.fullmatch(r'\d+(?:@(s\.whatsapp\.net|c\.us|lid))?', chat_id):
        raise PermissionError('Jenis sesi John tidak didukung.')
    aliases = owner_aliases(configured_owner_ids)
    if chat_id in aliases and user_id in aliases:
        return Caller(chat_id, tuple(sorted(aliases)), True)
    if chat_id in aliases or user_id in aliases:
        raise PermissionError('Identitas pengirim tidak cocok dengan DM ini.')
    # Non-owner DMs remain scoped to the exact authenticated chat. Cross-JID
    # aliasing for other users requires verified transport mappings, not guessing.
    chat_num = chat_id.split('@')[0]
    user_num = user_id.split('@')[0]
    if chat_num != user_num:
        # Check verified LID <-> Phone mapping for trusted secondary user (Karimah)
        if not (
            (chat_num == '51934979461357' and user_num == '6289514718700') or
            (chat_num == '6289514718700' and user_num == '51934979461357')
        ):
            raise PermissionError('Identitas pengirim tidak cocok dengan DM ini.')
    return Caller(chat_id, (chat_id,))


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
