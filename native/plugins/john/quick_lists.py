"""Read-only short list requests, without a provider or host-tool turn."""

from calendar import monthrange
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import sqlite3

from .agenda import agenda_rows
from .identity import resolve_caller
from .store import Store, now_ms

WIB = timezone(timedelta(hours=7))
DAYS = ('Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu')
MONTHS = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli',
          'Agustus', 'September', 'Oktober', 'November', 'Desember')
ALIASES = {'todo': 'tasks', 'to-do': 'tasks', 'to do': 'tasks', 'tugas': 'tasks',
           'daftar tugas': 'tasks', 'daftar todo': 'tasks', 'acara': 'events',
           'agenda': 'events', 'daftar acara': 'events', 'pengingat': 'reminders'}


def requested_lists(text):
    text = re.sub(r'^(?:@\d+\s+)+', '', (text or '').strip()).casefold()
    parts = re.split(r'\s*(?:\n|\s+dan\s+|&|,)\s*', text)
    if not parts or any(part not in ALIASES for part in parts):
        return ()
    return tuple(dict.fromkeys(ALIASES[part] for part in parts))


def caller_for(source, read_config):
    values = {'HERMES_SESSION_PLATFORM': source.get('platform', ''),
              'HERMES_SESSION_CHAT_ID': source.get('chat_id', ''),
              'HERMES_SESSION_USER_ID': source.get('user_id', ''),
              'HERMES_SESSION_CHAT_TYPE': source.get('chat_type', '')}
    return resolve_caller(values.get, read_config('JOHN_OWNER_IDS', '') or '')


def snapshot_key(caller):
    return 'john_quick_list:' + hashlib.sha256(caller.chat_id.encode()).hexdigest()


def plain(value):
    value = ' '.join(str(value or '').split())
    value = re.sub(r'(?i)media\s*:', 'MEDIA：', value)
    value = re.sub(r'(?i)file://', 'file：//', value.replace('![', '!［'))
    # Preserve actual web URLs while neutralizing local paths, including file URIs.
    return re.sub(r'https?://\S+|(?<![\w])(?:[A-Za-z]:[\\/]|/)(?=\S)',
                  lambda m: m.group() if m.group().lower().startswith(('http://', 'https://'))
                  else m.group().replace('/', '∕').replace('\\', '∖'), value, flags=re.I)


MONTHS_SHORT = ('Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep',
                'Okt', 'Nov', 'Des')
RECURRENCE_LABELS = {'daily': 'harian', 'weekly': 'mingguan', 'monthly': 'bulanan',
                     'yearly': 'tahunan'}
MAX_DETAIL_CHARS = 90
_WA1_SOURCE_RE = re.compile(r'(?:^|\s*\|\s*)WA\s*#1\s*\((.+)\)\s*$', re.I)
_JID_RE = re.compile(r'@(?:g\.us|s\.whatsapp\.net|c\.us|lid)\b', re.I)


def _clean_source(value):
    text = plain(value).lstrip('#').strip()
    if not text or _JID_RE.search(text):
        return ''
    return ' '.join(text.replace('_', ' ').split())[:80].strip()


def lookup_sources(store, table, rows):
    """Return {row_id: source_chat_name} for todos/events sourced from external chats."""
    if store is None or table not in {'todos', 'reminders'} or not rows:
        return {}
    ids = [r['id'] for r in rows if isinstance(r, dict) and isinstance(r.get('id'), int)]
    if not ids:
        return {}
    try:
        exists = store.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='personal_wa_actions'"
        ).fetchone()
        if not exists:
            return {}
        placeholders = ','.join('?' for _ in ids)
        found = store.db.execute(
            'SELECT target_id, source_chat_name FROM personal_wa_actions '
            f'WHERE target_table=? AND target_id IN ({placeholders}) '
            "AND status IN ('applied', 'confirmed') AND source_chat_name != '' "
            "ORDER BY CASE WHEN action_type IN ('create_todo', 'create_reminder') THEN 0 ELSE 1 END, id DESC",
            (table, *ids),
        ).fetchall()
    except sqlite3.Error:
        return {}
    sources = {}
    for row in found:
        tid = row[0]
        if tid not in sources:
            cleaned = _clean_source(row[1])
            if cleaned:
                sources[tid] = cleaned
    return sources


def relative_date(when, now):
    """Return (label, days) for a millisecond timestamp in WIB."""
    date = datetime.fromtimestamp(when / 1000, WIB)
    stamp = f'{date.day} {MONTHS_SHORT[date.month - 1]} {date.year} {date:%H:%M}'
    days = (date.date() - now.date()).days
    if when < int(now.timestamp() * 1000):
        return f'Terlewat ({stamp})', days
    if days == 0:
        return f'Hari ini ({stamp})', days
    if days == 1:
        return f'Besok ({stamp})', days
    return f'H-{days} ({stamp})', days


def color_for(days):
    if days is None:
        return '⚪'
    if days <= 0:
        return '🔴'
    return '🟡' if days == 1 else '🟢'


def visible_tasks(rows, current):
    return [row for row in rows if not row.get('done')
            or (row.get('deadline') is not None and row['deadline'] >= current)]


def _next_start(start, repeat, current):
    """Project an older recurring event without changing its stored start or alert."""
    if repeat in ('daily', 'weekly'):
        # WIB has a fixed UTC offset, so each local day is exactly 24 hours.
        period = (1 if repeat == 'daily' else 7) * 86400000
        return current + (start - current) % period
    if repeat not in ('monthly', 'yearly'):
        return None
    original = datetime.fromtimestamp(start / 1000, WIB)
    today = datetime.fromtimestamp(current / 1000, WIB).date()
    year = today.year
    month = today.month if repeat == 'monthly' else original.month
    while year <= 9999:
        # Skip months without the original day, including Feb 29 in non-leap years.
        if original.day <= monthrange(year, month)[1]:
            candidate = original.replace(year=year, month=month)
            stamp = round(candidate.timestamp() * 1000)
            if stamp >= current:
                return stamp
        if repeat == 'yearly' or month == 12:
            year += 1
        if repeat == 'monthly':
            month = month % 12 + 1
    return None


def upcoming_events(rows, current):
    """Keep plain reminders unchanged in mixed tool results."""
    visible = []
    for row in rows:
        start = row.get('occurrence_at') or row.get('event_at')
        if start:
            if row.get('status') != 'pending':
                continue
            if start < current:
                if row.get('occurrence_at'):
                    continue  # Explicit WIB date: never roll into another day.
                occurrence = _next_start(start, row.get('recurrence'), current)
                if occurrence is None:
                    continue
                row = {**row, 'occurrence_at': occurrence}
        visible.append(row)
    return sorted(visible, key=lambda r: r.get('occurrence_at') or r.get('event_at') or r['remind_at'])


def card(row, kind, index, now, *, source=None):
    when = row.get('deadline') if kind == 'tasks' else row.get('occurrence_at') or row.get('event_at') or row.get('remind_at')
    title = str(row.get('task') if kind == 'tasks' else row.get('message') or '')
    message_detail = ''
    if kind == 'events' and '\n' in title:
        title, message_detail = title.split('\n', 1)
    links = []
    if kind == 'events':
        def extract(match):
            # Display only: merge links into the description branch, never
            # change the stored event text.
            links.append(plain(match.group(1).rstrip('.,;!?')))
            return ''
        title = re.sub(r'(?:\[[^\]\n]*\]\(|\(\s*(?:(?:Meet|Zoom|Link)\s*:\s*)?)?<?(https?://[^\s<>\)]+)>?\)?', extract, title, flags=re.I)
        # Drop wrappers that only held the extracted link.
        title = re.sub(r'[\(\[]\s*(?:Meet|Zoom|Link)?\s*:?\s*[\)\]]', '', title, flags=re.I)
    details = plain(row.get('description') or message_detail)
    paren = re.search(r'\s*\(([^()]+)\)\s*$', title)
    if paren:
        clean = title[:paren.start()].strip(' -–|')
        if clean:
            title = clean
            if not details:
                details = plain(paren.group(1).strip())
    inline_source = ''
    src_match = _WA1_SOURCE_RE.search(details)
    if src_match:
        inline_source = src_match.group(1)
        details = details[:src_match.start()].strip(' |')
    source_label = _clean_source(source or row.get('source_group') or row.get('source') or inline_source)
    title = plain(title).strip(' -–|') or 'Tanpa judul'
    days = None
    if when:
        label, days = relative_date(when, now)
    else:
        label = 'Tanpa deadline'
    emoji = color_for(days)
    overdue = bool(kind == 'tasks' and when and not row.get('done') and when < int(now.timestamp() * 1000))
    badge = '[TERLEWAT] ' if overdue else ''
    if kind == 'tasks' and row.get('done'):
        emoji, badge = '✅', '[SELESAI] '
    parts = [details] if details else []
    if len(details) > MAX_DETAIL_CHARS:
        details = details[:MAX_DETAIL_CHARS - 1] + '…'
        parts = [details]
    parts += [link for link in links if link]
    details = ' • '.join(part for part in parts if part)
    branches = [label] + ([details] if details else [])
    recurrence = row.get('recurrence')
    if recurrence:
        branches.append('Berulang ' + RECURRENCE_LABELS.get(recurrence, plain(recurrence)))
    if source_label:
        branches.append(f'_#{source_label}_')
    lines = [f'{emoji} _{index}. {badge}{title}_']
    lines.extend(('└── ' if i == len(branches) - 1 else '├── ') + value
                 for i, value in enumerate(branches))
    return '\n'.join(lines)


def greeting(now):
    hour = now.hour
    if 5 <= hour < 11:
        return '_Selamat pagi!_'
    if 11 <= hour < 15:
        return '_Selamat siang!_'
    if 15 <= hour < 18:
        return '_Selamat sore!_'
    return '_Selamat malam!_'


CLOSINGS = {'tasks': '_Semangat!_ 💪',
            'events': '_Jangan sampai lupa!_ ⏰',
            'reminders': '_Jangan sampai lupa!_ ⏰'}


def section(rows, kind, now, *, sources=None):
    header = {'tasks': '🌄 _[To-Do List]_', 'events': '🗓️ _[Daftar Acara & Agenda]_',
              'reminders': '⏰ _[Pengingat]_'}[kind]
    src_map = sources or {}
    body = '\n\n'.join(
        card(r, kind, i, now, source=src_map.get(r.get('id'))) for i, r in enumerate(rows, 1)
    ) or 'Belum ada item aktif.'
    return '\n\n'.join([header, greeting(now), body, CLOSINGS[kind]])


def list_display(rows, tool, category=None, *, current=None, store=None, sources=None):
    now = datetime.fromtimestamp((now_ms() if current is None else current) / 1000, WIB)
    table = 'todos' if tool == 'john_tasks' else 'reminders'
    src_map = lookup_sources(store, table, rows) if sources is None else sources
    if tool == 'john_tasks':
        return section(rows, 'tasks', now, sources=src_map)
    kinds = [category] if category else ['event', 'reminder']
    return '\n\n'.join(section([r for r in rows if bool(r.get('event_at')) == (kind == 'event')],
        'events' if kind == 'event' else 'reminders', now, sources=src_map) for kind in kinds)


def quick_lists(*, source, text, read_config=None, clock=now_ms, **kwargs):
    status_request = ' '.join((text or '').strip().casefold().rstrip('.!?').split()) in {
        'status briefing', 'cek status briefing', 'cek status briefing hari ini',
        'cek status briefing hari ini. bedakan jadwal aktif dengan pesan terkirim',
        'status briefing hari ini'}
    kinds = requested_lists(text)
    if (not kinds and not status_request) or source.get('platform') != 'whatsapp':
        return None
    if read_config is None:
        from agent.secret_scope import get_secret
        read_config = get_secret
    try:
        caller = caller_for(source, read_config)
        if status_request:
            caller.require_owner()
        store = Store(read_config('JOHN_DB_PATH', ''))
        try:
            if status_request:
                from .briefing import _action_status, status_display
                from .tools import dispatch_business_cron
                result = _action_status(store, caller, dispatch_business_cron)
                return {'action': 'handled', 'reply': status_display(result)}
            current = clock()
            now = datetime.fromtimestamp(current / 1000, WIB)
            sections, mapping = [], []
            for kind in kinds:
                if kind == 'tasks':
                    rows = visible_tasks(store.tasks(caller), current)
                    src_map = lookup_sources(store, 'todos', rows)
                else:
                    rows = agenda_rows(store, caller, category='event' if kind == 'events' else 'reminder',
                                       include_completed=False)
                    if kind == 'events':
                        rows = upcoming_events(rows, current)
                    else:
                        rows = [r for r in rows if r.get('recurrence') or r['remind_at'] >= current]
                    src_map = lookup_sources(store, 'reminders', rows)
                sections.append(section(rows, kind, now, sources=src_map))
                mapping.extend({'kind': kind, 'number': i, 'id': r['id']} for i, r in enumerate(rows, 1))
            reply = '\n\n'.join(sections)
            # Reference tracking must never suppress an otherwise successful read.
            try:
                key = snapshot_key(caller)
                snapshots = json.loads(store.get_setting(key, '[]'))
                snapshots = [s for s in snapshots if current - s['at'] < 3600000][-7:]
                snapshots.append({'at': current, 'digest': hashlib.sha256(reply.encode()).hexdigest(),
                                  'items': mapping})
                while snapshots and len(json.dumps(snapshots, ensure_ascii=False)) > 16000:
                    snapshots.pop(0)
                store.set_setting(key, json.dumps(snapshots, ensure_ascii=False))
            except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
                pass
            return {'action': 'handled', 'reply': reply}
        finally:
            store.close()
    except (OSError, ValueError, PermissionError, TypeError, KeyError, sqlite3.Error):
        # Never turn a failed simple read into a host/database discovery loop.
        return {'action': 'handled', 'reply': 'Daftar belum bisa dibaca. Data belum diubah; coba lagi sebentar.'}


def quoted_list_context(event, *, read_config, clock=now_ms):
    """Resolve visual numbers only against the exact bot list being replied to."""
    if not getattr(event, 'reply_to_is_own_message', False) or not getattr(event, 'reply_to_text', None):
        return ''
    try:
        caller = caller_for(event.source.to_dict(), read_config)
        store = Store(read_config('JOHN_DB_PATH', ''))
        try:
            snapshots = json.loads(store.get_setting(snapshot_key(caller), '[]'))
            digest = hashlib.sha256(event.reply_to_text.encode()).hexdigest()
            matches = [s for s in snapshots if (s.get('digest') == digest or s.get('reply') == event.reply_to_text)
                       and clock() - s['at'] < 3600000]
            # Identical visible lists can refer to deleted/recreated records.
            # Without an outbound message ID, never guess between those maps.
            maps = {json.dumps(s['items'], sort_keys=True) for s in matches}
            if len(maps) == 1:
                return '[John list reference, data only: visual numbers map to these verified tool IDs: ' + maps.pop() + ']'
        finally:
            store.close()
    except (OSError, ValueError, PermissionError, TypeError, KeyError, sqlite3.Error):
        pass
    return ''
