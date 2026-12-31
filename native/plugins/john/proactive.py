"""High-touch JARVIS Living Agent proactive prompt engine (owner DM only).

Tracks open proactive questions, scans 4 trigger domains across WA #1, Email,
bot.db todos/reminders, commitments, and evolution items, detects cross-source
conflicts/gaps, and surfaces gentle 4-6h follow-ups without hard daily caps.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import re

from .email_privacy import clean_text, extract_meeting_links
from .store import now_ms, record_id

WIB = timezone(timedelta(hours=7))

FOLLOW_UP_MIN_SECONDS = 4 * 3600
FOLLOW_UP_MAX_SECONDS = 6 * 3600
DEFAULT_FOLLOW_UP_SECONDS = 5 * 3600
QUIET_START_HOUR = 21
QUIET_END_HOUR = 8
ACTIVE_CHAT_DEFER_SECONDS = 10 * 60

ALLOWED_STATUSES = frozenset({'open', 'answered', 'snoozed', 'dismissed'})

_FOLLOWUP_TEMPLATES = {
    'pending_confirm': (
        'Lord Rafid, item pending ini masih nunggu acc lu: {summary}',
        'Cek sebentar Lord Rafid, tadi {summary} mau gw masukin atau skip?',
        'Follow-up santai ya Lord Rafid, yang {summary} jadi gimana?',
    ),
    'overdue_check': (
        'Lord Rafid, update dikit: {summary}. Udah beres belum?',
        'Cek progress ya Lord Rafid, {summary} masih jalan atau udah kelar?',
        'Jangan sampe kelupaan Lord Rafid, {summary}. Mau di-done atau digeser?',
    ),
    'undated_todo': (
        'Lord Rafid, {summary} belum ada deadline. Mau diset kapan?',
        'Biar rapi nih Lord Rafid, {summary} perlu dikasih tanggal target nggak?',
    ),
    'post_event': (
        'Lord Rafid, {summary} tadi ada tindak lanjut yang perlu dicatat?',
        'Habis {summary}, ada action item baru buat gw simpen nggak Lord Rafid?',
    ),
    'conflict_gap': (
        'Lord Rafid, gw nemu bentrok/info kurang: {summary}',
        'Heads up Lord Rafid, cek dulu yang ini: {summary}',
    ),
    'open_loop': (
        'Lord Rafid, tadi kita masih gantung di {summary}. Mau lanjut?',
        'Follow-up topik tadi ya Lord Rafid: {summary}',
    ),
}


def ensure_proactive_tables(db):
    """Create proactive_prompts table inside bot.db (IF NOT EXISTS)."""
    db.executescript('''
        CREATE TABLE IF NOT EXISTS proactive_prompts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_kind TEXT NOT NULL,
            fingerprint TEXT NOT NULL UNIQUE,
            ref_ids_json TEXT NOT NULL DEFAULT '{}',
            summary TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            asked_at INTEGER NOT NULL,
            follow_up_after INTEGER NOT NULL,
            snooze_until INTEGER,
            ask_count INTEGER NOT NULL DEFAULT 1,
            resolved_at INTEGER,
            created_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_proactive_status_followup
            ON proactive_prompts(status, follow_up_after);
    ''')


def is_proactive_quiet_hours(now_dt):
    return now_dt.hour < QUIET_END_HOUR or now_dt.hour >= QUIET_START_HOUR


def pick_followup_phrase(ask_count, source_kind, summary):
    """Rotate gentle phrasing to avoid robotic repetition (no em/en dashes)."""
    options = _FOLLOWUP_TEMPLATES.get(source_kind) or _FOLLOWUP_TEMPLATES['open_loop']
    idx = max(0, int(ask_count or 0)) % len(options)
    return clean_text(options[idx].format(summary=clean_text(summary, 180)), 280)


def record_prompt(store, *, source_kind, ref_ids=None, summary='', fingerprint='',
                  now_ts=None, followup_seconds=DEFAULT_FOLLOW_UP_SECONDS):
    """Create or bump an open proactive prompt record linked to underlying IDs."""
    ensure_proactive_tables(store.db)
    ts = int(now_ts) if now_ts is not None else now_ms()
    delay_ms = max(FOLLOW_UP_MIN_SECONDS, min(FOLLOW_UP_MAX_SECONDS, int(followup_seconds))) * 1000
    clean_sum = clean_text(summary, 240)
    ref_json = json.dumps(ref_ids or {}, ensure_ascii=False, sort_keys=True)
    fp = str(fingerprint or '').strip() or hashlib.sha256(
        f'{source_kind}:{ref_json}:{clean_sum}'.encode('utf-8')
    ).hexdigest()[:20]

    with store.db:
        existing = store.db.execute(
            'SELECT id, status, ask_count FROM proactive_prompts WHERE fingerprint = ?', (fp,)
        ).fetchone()
        if existing:
            if existing['status'] in {'answered', 'dismissed'}:
                return int(existing['id'])
            new_count = int(existing['ask_count'] or 0) + 1
            store.db.execute(
                '''UPDATE proactive_prompts
                   SET status = 'open', asked_at = ?, follow_up_after = ?, ask_count = ?, summary = ?
                   WHERE id = ?''',
                (ts, ts + delay_ms, new_count, clean_sum, existing['id']),
            )
            return int(existing['id'])

        cur = store.db.execute(
            '''INSERT INTO proactive_prompts
               (source_kind, fingerprint, ref_ids_json, summary, status,
                asked_at, follow_up_after, ask_count, created_at)
               VALUES (?, ?, ?, ?, 'open', ?, ?, 1, ?)''',
            (clean_text(source_kind, 48), fp, ref_json, clean_sum, ts, ts + delay_ms, ts),
        )
        return int(cur.lastrowid)


def bump_followup(store, prompt_id, *, now_ts=None, followup_seconds=DEFAULT_FOLLOW_UP_SECONDS):
    """Advance an existing proactive_prompts row in place after delivering a follow-up."""
    ensure_proactive_tables(store.db)
    ts = int(now_ts) if now_ts is not None else now_ms()
    delay_ms = max(FOLLOW_UP_MIN_SECONDS, min(FOLLOW_UP_MAX_SECONDS, int(followup_seconds))) * 1000
    with store.db:
        cur = store.db.execute(
            '''UPDATE proactive_prompts
               SET status = 'open',
                   asked_at = ?,
                   follow_up_after = ?,
                   ask_count = ask_count + 1
               WHERE id = ? AND status IN ('open', 'snoozed')''',
            (ts, ts + delay_ms, int(prompt_id)),
        )
        if cur.rowcount != 1:
            return None
        row = store.db.execute(
            'SELECT * FROM proactive_prompts WHERE id = ?', (int(prompt_id),)
        ).fetchone()
    return dict(row) if row else None


def list_open_prompts(store, *, include_snoozed=False, limit=20):
    ensure_proactive_tables(store.db)
    safe_limit = max(1, min(50, int(limit or 20)))
    if include_snoozed:
        rows = store.db.execute(
            "SELECT * FROM proactive_prompts WHERE status IN ('open', 'snoozed') ORDER BY asked_at DESC LIMIT ?",
            (safe_limit,),
        ).fetchall()
    else:
        rows = store.db.execute(
            "SELECT * FROM proactive_prompts WHERE status = 'open' ORDER BY asked_at DESC LIMIT ?",
            (safe_limit,),
        ).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        try:
            item['ref_ids'] = json.loads(item.get('ref_ids_json') or '{}')
        except ValueError:
            item['ref_ids'] = {}
        out.append(item)
    return out


def due_for_followup(store, *, now_ts=None, limit=10):
    """Return open prompts (or expired snoozes) whose 4-6h follow-up timer has elapsed."""
    ensure_proactive_tables(store.db)
    ts = int(now_ts) if now_ts is not None else now_ms()
    rows = store.db.execute(
        '''SELECT * FROM proactive_prompts
           WHERE (status = 'open' AND follow_up_after <= ?)
              OR (status = 'snoozed' AND snooze_until IS NOT NULL AND snooze_until <= ?)
           ORDER BY follow_up_after ASC LIMIT ?''',
        (ts, ts, max(1, min(30, int(limit or 10)))),
    ).fetchall()
    return [dict(r) for r in rows]


def answer_prompt(store, prompt_id, *, note=''):
    ensure_proactive_tables(store.db)
    ts = now_ms()
    with store.db:
        cur = store.db.execute(
            "UPDATE proactive_prompts SET status = 'answered', resolved_at = ? WHERE id = ? AND status IN ('open', 'snoozed')",
            (ts, int(prompt_id)),
        )
        if cur.rowcount != 1:
            raise LookupError(f'Prompt proaktif #{prompt_id} tidak ditemukan atau sudah selesai.')
    return {'prompt_id': int(prompt_id), 'status': 'answered', 'note': clean_text(note, 160)}


def snooze_prompt(store, prompt_id, *, minutes=240, now_ts=None):
    ensure_proactive_tables(store.db)
    ts = int(now_ts) if now_ts is not None else now_ms()
    mins = max(15, min(7 * 24 * 60, int(minutes or 240)))
    until = ts + mins * 60 * 1000
    with store.db:
        cur = store.db.execute(
            "UPDATE proactive_prompts SET status = 'snoozed', snooze_until = ?, follow_up_after = ? WHERE id = ? AND status IN ('open', 'snoozed')",
            (until, until, int(prompt_id)),
        )
        if cur.rowcount != 1:
            raise LookupError(f'Prompt proaktif #{prompt_id} tidak ditemukan atau sudah selesai.')
    return {'prompt_id': int(prompt_id), 'status': 'snoozed', 'snooze_until': until, 'minutes': mins}


def dismiss_prompt(store, prompt_id):
    ensure_proactive_tables(store.db)
    ts = now_ms()
    with store.db:
        cur = store.db.execute(
            "UPDATE proactive_prompts SET status = 'dismissed', resolved_at = ? WHERE id = ? AND status IN ('open', 'snoozed')",
            (ts, int(prompt_id)),
        )
        if cur.rowcount != 1:
            raise LookupError(f'Prompt proaktif #{prompt_id} tidak ditemukan atau sudah selesai.')
    return {'prompt_id': int(prompt_id), 'status': 'dismissed'}


def _table_exists(db, name):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?", (name,)
    ).fetchone() is not None


def scan_pending_confirmations(store):
    """Domain 1: unresolved WA #1 and Email pending confirmations."""
    signals = []
    if _table_exists(store.db, 'personal_wa_pending'):
        rows = store.db.execute(
            "SELECT id, source_chat_name, source_snippet FROM personal_wa_pending WHERE status = 'pending' ORDER BY id ASC LIMIT 5"
        ).fetchall()
        for r in rows:
            signals.append({
                'kind': 'proactive_pending',
                'source_kind': 'pending_confirm',
                'fingerprint': f"proactive:wa_pending:{r['id']}",
                'ref_ids': {'personal_wa_pending_id': int(r['id'])},
                'summary': clean_text(f"{r['source_chat_name'].strip() or 'WhatsApp'}: {r['source_snippet']}", 180),
            })
    if _table_exists(store.db, 'email_pending'):
        rows = store.db.execute(
            "SELECT id, account_label, source_snippet FROM email_pending WHERE status = 'pending' ORDER BY id ASC LIMIT 5"
        ).fetchall()
        for r in rows:
            signals.append({
                'kind': 'proactive_pending',
                'source_kind': 'pending_confirm',
                'fingerprint': f"proactive:email_pending:{r['id']}",
                'ref_ids': {'email_pending_id': int(r['id'])},
                'summary': clean_text(f"Email #{r['id']} ({r['account_label']}): {r['source_snippet']}", 180),
            })
    return signals


def scan_todo_and_event_checkins(store, aliases, *, now_ts=None):
    """Domain 2: overdue todos, undated todos, and recent post-event follow-ups."""
    if not aliases:
        return []
    ts = int(now_ts) if now_ts is not None else now_ms()
    placeholders = ','.join('?' for _ in aliases)
    signals = []

    if _table_exists(store.db, 'todos'):
        # Overdue
        overdue = store.db.execute(
            f'''SELECT id, task, deadline FROM todos
                WHERE chat_id IN ({placeholders}) AND done = 0 AND deleted_at IS NULL
                AND deadline IS NOT NULL AND deadline < ?
                ORDER BY deadline ASC LIMIT 5''',
            (*aliases, ts),
        ).fetchall()
        for r in overdue:
            signals.append({
                'kind': 'proactive_checkin',
                'source_kind': 'overdue_check',
                'fingerprint': f"proactive:overdue:{r['id']}",
                'ref_ids': {'todo_id': int(r['id'])},
                'summary': clean_text(f"tugas '{r['task']}' (lewat deadline)", 180),
            })

        # Undated older than 24h
        day_ago = ts - 86400 * 1000
        undated = store.db.execute(
            f'''SELECT id, task FROM todos
                WHERE chat_id IN ({placeholders}) AND done = 0 AND deleted_at IS NULL
                AND deadline IS NULL AND created_at <= ?
                ORDER BY created_at ASC LIMIT 3''',
            (*aliases, day_ago),
        ).fetchall()
        for r in undated:
            signals.append({
                'kind': 'proactive_checkin',
                'source_kind': 'undated_todo',
                'fingerprint': f"proactive:undated:{r['id']}",
                'ref_ids': {'todo_id': int(r['id'])},
                'summary': clean_text(f"todo '{r['task']}'", 180),
            })

    if _table_exists(store.db, 'reminders'):
        # Post-event check-in: events started 1-4 hours ago
        win_start = ts - 4 * 3600 * 1000
        win_end = ts - 1 * 3600 * 1000
        events = store.db.execute(
            f'''SELECT id, message, event_at FROM reminders
                WHERE chat_id IN ({placeholders}) AND deleted_at IS NULL
                AND task_type IN ('acara', 'event')
                AND event_at IS NOT NULL AND event_at BETWEEN ? AND ?
                ORDER BY event_at DESC LIMIT 3''',
            (*aliases, win_start, win_end),
        ).fetchall()
        for r in events:
            signals.append({
                'kind': 'proactive_checkin',
                'source_kind': 'post_event',
                'fingerprint': f"proactive:post_event:{r['id']}:{r['event_at']}",
                'ref_ids': {'event_id': int(r['id'])},
                'summary': clean_text(f"acara '{r['message']}'", 180),
            })
    return signals


def detect_cross_source_conflicts(store, aliases, *, email_store=None, now_ts=None):
    """Domain 3: detect schedule collisions and events missing meeting link/location."""
    if not aliases:
        return []
    ts = int(now_ts) if now_ts is not None else now_ms()
    horizon = ts + 7 * 86400 * 1000
    placeholders = ','.join('?' for _ in aliases)
    signals = []
    if not _table_exists(store.db, 'reminders'):
        return signals

    events = [
        dict(r)
        for r in store.db.execute(
            f'''SELECT id, message, event_at FROM reminders
                WHERE chat_id IN ({placeholders}) AND deleted_at IS NULL AND status = 'pending'
                AND task_type IN ('acara', 'event')
                AND event_at IS NOT NULL AND event_at BETWEEN ? AND ?
                ORDER BY event_at ASC LIMIT 20''',
            (*aliases, ts, horizon),
        ).fetchall()
    ]

    # 1. Schedule collision: two events starting within 30 minutes of each other
    for idx in range(len(events)):
        a = events[idx]
        for b in events[idx + 1:]:
            delta = abs(int(b['event_at']) - int(a['event_at']))
            if delta <= 30 * 60 * 1000:
                when = datetime.fromtimestamp(int(a['event_at']) / 1000, WIB).strftime('%d-%m %H:%M WIB')
                pair_key = f"{min(a['id'], b['id'])}:{max(a['id'], b['id'])}"
                signals.append({
                    'kind': 'proactive_conflict',
                    'source_kind': 'conflict_gap',
                    'fingerprint': f'proactive:clash:{pair_key}',
                    'ref_ids': {'event_ids': [int(a['id']), int(b['id'])]},
                    'summary': clean_text(
                        f"Jadwal bentrok sekitar {when}: '{a['message']}' vs '{b['message']}'", 200
                    ),
                })

    # 2. Meeting-prep gap: upcoming event lacks URL/room, check email_store for matching link
    if email_store is not None:
        for ev in events:
            msg = str(ev.get('message') or '')
            if re.search(r'https?://|ruang|room|gedung|rk\s*\d|lt\.?\s*\d', msg, re.I):
                continue
            words = [w for w in re.findall(r'[A-Za-z0-9]{4,}', msg) if w.casefold() not in {'rapat', 'meeting', 'acara', 'kelas'}]
            if not words:
                continue
            try:
                hits = email_store.search_local(words[0], limit=3)
            except Exception:
                hits = []
            for h in hits:
                links = extract_meeting_links(h.get('body_text', ''))
                if links:
                    signals.append({
                        'kind': 'proactive_conflict',
                        'source_kind': 'conflict_gap',
                        'fingerprint': f"proactive:gap_link:{ev['id']}:{h['message_id']}",
                        'ref_ids': {'event_id': int(ev['id']), 'email_message_id': h['message_id']},
                        'summary': clean_text(
                            f"Acara '{msg}' belum ada link, ketemu kandidat link dari email '{h['subject']}': {links[0]['url']}",
                            220,
                        ),
                    })
                    break
    return signals


def scan_open_loops(store, *, knowledge_root=None, now_ts=None):
    """Domain 4: real open commitments via evolution.due_commitments and staged evolution proposals/drafts."""
    signals = []
    if knowledge_root:
        now_sec = (int(now_ts) / 1000.0) if now_ts is not None else (now_ms() / 1000.0)
        try:
            from .evolution import due_commitments
            for item in due_commitments(knowledge_root, now_sec=now_sec)[:5]:
                signals.append({
                    'kind': 'proactive_open_loop',
                    'source_kind': 'open_loop',
                    'fingerprint': f"proactive:commitment:{item['id']}",
                    'ref_ids': {'commitment_id': str(item['id'])},
                    'summary': clean_text(f"komitmen '{item.get('text', '')}'", 180),
                })
        except Exception:
            pass
        try:
            from .evolution import evolution_context_summary
            summary = evolution_context_summary(knowledge_root)
            if summary and ('proposal' in summary.casefold() or 'draft' in summary.casefold()):
                digest = hashlib.sha256(summary.encode('utf-8')).hexdigest()[:10]
                signals.append({
                    'kind': 'proactive_open_loop',
                    'source_kind': 'open_loop',
                    'fingerprint': f'proactive:evolution:{digest}',
                    'ref_ids': {'evolution': True},
                    'summary': clean_text(summary, 200),
                })
        except Exception:
            pass
    return signals


def collect_proactive_signals(store, aliases, *, email_store=None, knowledge_root=None, now_ts=None):
    """Aggregate all 4 proactive Living Agent domains plus due 4-6h follow-ups."""
    ts = int(now_ts) if now_ts is not None else now_ms()
    signals = []
    signals.extend(scan_pending_confirmations(store))
    signals.extend(scan_todo_and_event_checkins(store, aliases, now_ts=ts))
    signals.extend(detect_cross_source_conflicts(store, aliases, email_store=email_store, now_ts=ts))
    signals.extend(scan_open_loops(store, knowledge_root=knowledge_root, now_ts=ts))
    ensure_proactive_tables(store.db)
    settled = {row['fingerprint'] for row in store.db.execute(
        "SELECT fingerprint FROM proactive_prompts WHERE status IN ('answered', 'dismissed') "
        "OR (status = 'snoozed' AND snooze_until > ?)", (ts,))}
    signals = [item for item in signals if item.get('fingerprint') not in settled]
    for prompt in due_for_followup(store, now_ts=ts, limit=5):
        signals.append({
            'kind': 'proactive_followup',
            'source_kind': prompt['source_kind'],
            'fingerprint': f"proactive:followup:{prompt['id']}:{prompt['ask_count']}",
            'prompt_id': int(prompt['id']),
            'ask_count': int(prompt['ask_count'] or 1),
            'summary': pick_followup_phrase(prompt['ask_count'], prompt['source_kind'], prompt['summary']),
        })
    return signals


def render_owner_dm_proactive_context(store, *, limit=8):
    """Compact context block injected ONLY in owner DM so natural replies resolve open prompts."""
    prompts = list_open_prompts(store, limit=limit)
    if not prompts:
        return ''
    lines = ['[PROMPT PROAKTIF AKTIF (owner DM only, gunakan john_proactive jika Lord Rafid menjawab)]']
    for p in prompts:
        lines.append(f"- prompt_id={p['id']} kind={p['source_kind']} refs={p['ref_ids_json']} summary={clean_text(p['summary'], 140)}")
    return '\n'.join(lines)


def execute_proactive(name, args, *, caller, read_config=None):
    """Owner-DM-only handler for john_proactive tool."""
    del name
    caller.require_owner()
    if caller.chat_id.endswith('@g.us'):
        raise PermissionError('Fitur proaktif hanya tersedia di DM owner.')

    from .store import Store
    db_path = read_config('JOHN_DB_PATH', '') if callable(read_config) else ''
    if not db_path:
        raise ValueError('Database John belum dikonfigurasi.')

    action = args.get('action')
    store = Store(db_path)
    try:
        if action == 'list_open':
            return {
                'prompts': list_open_prompts(
                    store,
                    include_snoozed=bool(args.get('include_snoozed', False)),
                    limit=int(args.get('limit') or 20),
                )
            }
        if action == 'answer':
            return answer_prompt(store, record_id(args.get('id')), note=str(args.get('note') or ''))
        if action == 'snooze':
            return snooze_prompt(store, record_id(args.get('id')), minutes=int(args.get('minutes') or 240))
        if action == 'dismiss':
            return dismiss_prompt(store, record_id(args.get('id')))
        raise ValueError(f'Aksi john_proactive tidak dikenal: {action}')
    finally:
        store.close()
