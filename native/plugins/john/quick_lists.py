"""Read-only short list requests, without a provider or host-tool turn."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import sqlite3
from urllib.parse import urlsplit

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


def card(row, kind, index, now):
    when = row.get('deadline') if kind == 'tasks' else row.get('occurrence_at') or row.get('event_at') or row.get('remind_at')
    title = str(row.get('task') if kind == 'tasks' else row.get('message') or '')
    message_detail = ''
    if kind == 'events' and '\n' in title:
        title, message_detail = title.split('\n', 1)
    links = []
    if kind == 'events':
        def extract(match):
            url = match.group(1).rstrip('.,;!?')
            try:
                host = urlsplit(url).hostname or ''
            except ValueError:
                host = ''  # Display only: malformed host must not fail the list.
            label = 'Link Meet' if host == 'meet.google.com' else 'Link Zoom' if host == 'zoom.us' or host.endswith('.zoom.us') else 'Link'
            links.append(label + ': ' + plain(url))
            return ''
        # Consume optional Markdown label/URL wrappers, never change stored text.
        title = re.sub(r'(?:\[[^\]\n]*\]\(|\(\s*(?:(?:Meet|Zoom|Link)\s*:\s*)?)?<?(https?://[^\s<>\)]+)>?\)?', extract, title, flags=re.I)
    details = plain(row.get('description') or message_detail)
    paren = re.search(r'\s*\(([^()]+)\)\s*$', title)
    if paren:
        clean = title[:paren.start()].strip(' -–|')
        if clean:
            title = clean
            if not details:
                details = plain(paren.group(1).strip())
    title = plain(title).strip(' -–|') or 'Tanpa judul'
    if when:
        date = datetime.fromtimestamp(when / 1000, WIB)
        days = (date.date() - now.date()).days
        emoji = '🔴' if days <= 0 else '🟡' if days == 1 else '🟢'
        relative = ''
        recurrence = row.get('recurrence')
        if recurrence:
            relative = 'Berulang ' + {'daily': 'harian', 'weekly': 'mingguan',
                                      'monthly': 'bulanan', 'yearly': 'tahunan'}.get(recurrence, plain(recurrence))
        label = f'{DAYS[date.weekday()]}, {date.day} {MONTHS[date.month - 1]} {date.year} • {date:%H.%M} WIB'
        if relative:
            label += ' • ' + relative
    else:
        emoji, label = '🟠', 'Tanpa deadline'
    overdue = kind == 'tasks' and when and not row.get('done') and when < int(now.timestamp() * 1000)
    badge = '[TERLEWAT] ' if overdue else ''
    heading_emoji = '⚠️' if overdue else emoji
    lines = [f'{heading_emoji} _{index}. {badge}{title}_']
    if not details and kind == 'events':
        details = 'no description'
    if len(details) > 90:
        details = details[:89] + '…'
    if kind == 'events':
        # Event description is mandatory; it is a separate branch even when
        # meeting links also exist. Put links after it so the tree stays valid.
        branches = [label, details or 'no description', *links]
    else:
        branches = [label, *([details] if details else []), *links]
    lines.extend(('└── ' if i == len(branches) - 1 else '├── ') + value
                 for i, value in enumerate(branches))
    return '\n'.join(lines)


def section(rows, kind, now):
    header = {'tasks': '🌄 _[To-Do List]_', 'events': '🗓️ _[Daftar Acara & Agenda]_',
              'reminders': '⏰ _[Pengingat]_'}[kind]
    return header + '\n\n' + ('\n\n'.join(card(r, kind, i, now)
        for i, r in enumerate(rows, 1)) or 'Belum ada item aktif.')


def list_display(rows, tool, category=None, *, current=None):
    now = datetime.fromtimestamp((now_ms() if current is None else current) / 1000, WIB)
    if tool == 'john_tasks':
        return section(rows, 'tasks', now)
    kinds = [category] if category else ['event', 'reminder']
    return '\n\n'.join(section([r for r in rows if bool(r.get('event_at')) == (kind == 'event')],
        'events' if kind == 'event' else 'reminders', now) for kind in kinds)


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
                    rows = store.tasks(caller, include_done=False)
                else:
                    rows = agenda_rows(store, caller, category='event' if kind == 'events' else 'reminder',
                                       include_completed=False)
                    rows = [r for r in rows if r.get('recurrence') or (r.get('event_at') or r['remind_at']) >= current]
                sections.append(section(rows, kind, now))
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
