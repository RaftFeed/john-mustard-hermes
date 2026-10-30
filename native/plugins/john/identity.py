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
    if chat_id in aliases or user_id in aliases or chat_id.split('@')[0] != user_id.split('@')[0]:
        raise PermissionError('Identitas pengirim tidak cocok dengan DM ini.')
    # Non-owner DMs remain scoped to the exact authenticated chat. Cross-JID
    # aliasing for other users requires verified transport mappings, not guessing.
    return Caller(chat_id, (chat_id,))
