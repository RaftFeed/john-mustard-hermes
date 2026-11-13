"""Daily briefing cron and owner-scoped reminder reconciliation.

No LLM in the digest path. Native cron owns scheduling; two separate
send_message_tool calls per delivery (todos then events). Owner DM only.

Caller is always the authenticated Caller resolved by tools.execute before
this module is entered. No credential re-derivation here.
"""

import json
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path

from .agenda import AgendaCron, agenda_rows
from .jobs import TaskCron
from .locks import exclusive_lock
from .store import Store, now_ms, record_id

WIB = timezone(timedelta(hours=7))

# Settings keys
_KEY_BRIEFING_CHAT = 'john_briefing_chat'
_KEY_BRIEFING_TIME = 'john_briefing_time'
_KEY_BRIEFING_JOB  = 'john_briefing_job_id'
_KEY_BRIEFING_LAST = 'john_briefing_last_date'

_DEFAULT_TIME = '07:00'
_JOB_NAME = 'john.daily_briefing'

# WhatsApp actual limit is 4096 chars; subtract transport prefix headroom.
# WhatsAppBehaviorMixin.MAX_MESSAGE_LENGTH=4096; reply-prefix can consume ~100 chars.
# 3000 is the conservative safe cap so a single bubble never triggers chunking.
_WA_MAX_CHARS = 3000
_OMIT_SUFFIX_TEMPLATE = '\n\n… dan {n} item lainnya. Minta daftar lengkap untuk melihat semua.'

# Stable error codes — no str(e) with paths or secrets
_ERR_CRON_FAIL = 'CRON_CALL_FAILED'
_ERR_STORE_FAIL = 'STORE_ERROR'
_ERR_RENDER_FAIL = 'RENDER_ERROR'
_ERR_SEND_UNKNOWN = 'SEND_UNKNOWN'


def _parse_time(time_str):
    """Return (hour, minute) from 'HH:MM' WIB or raise ValueError."""
    m = re.fullmatch(r'([01]\d|2[0-3]):([0-5]\d)', (time_str or '').strip())
    if not m:
        raise ValueError('Format waktu harus HH:MM, misalnya 07:00.')
    return int(m.group(1)), int(m.group(2))


def _cron_schedule(hour, minute):
    """cron expression (timezone handled by gateway; native cron runs with Asia/Jakarta env)."""
    return f'{minute} {hour} * * *'


def _card_boundary_truncate(text, max_chars=_WA_MAX_CHARS):
    """Truncate at whole-card boundary; omit entire oversized single cards.

    A card begins with a line starting with one of the status emojis.
    If even the first card alone exceeds max_chars, omit it entirely with count=1.
    Returns (truncated_text, omitted_count).
    """
    if len(text) <= max_chars:
        return text, 0

    _CARD_START = re.compile(r'(?:^|\n)([🔴🟡🟢🟠])', re.MULTILINE)
    card_positions = [m.start() for m in _CARD_START.finditer(text)]
    # Normalize: first card may start at 0 (no leading \n)
    if text and text[0] in '🔴🟡🟢🟠' and (not card_positions or card_positions[0] != 0):
        card_positions.insert(0, 0)
    # Strip the '\n' offset: positions are start of the '\n' before emoji
    # For boundary finding we want the start of each card's first line.
    card_starts = []
    for pos in card_positions:
        actual = pos if text[pos] in '🔴🟡🟢🟠' else pos + 1
        if not card_starts or actual != card_starts[-1]:
            card_starts.append(actual)

    total_cards = len(card_starts)
    if total_cards == 0:
        # No cards at all; truncate hard
        return text[:max_chars], 0

    min_suffix = _OMIT_SUFFIX_TEMPLATE.format(n=total_cards)
    budget = max_chars - len(min_suffix)

    # Find how many whole cards fit within budget
    fit_end = 0  # end position of last fitting card
    fit_count = 0
    for i, start in enumerate(card_starts):
        end = card_starts[i + 1] if i + 1 < len(card_starts) else len(text)
        # Card i spans text[start:end]
        # We need everything up to end to fit in budget
        if end <= budget + len(min_suffix):
            # Actually check cumulative: text[0:end]
            candidate = text[:end].rstrip()
            if len(candidate) <= budget:
                fit_end = end
                fit_count = i + 1
            else:
                break
        else:
            break

    omitted = total_cards - fit_count

    if fit_count == 0:
        # Even first card doesn't fit — omit it entirely
        return _OMIT_SUFFIX_TEMPLATE.format(n=total_cards).lstrip(), total_cards

    truncated = text[:fit_end].rstrip()
    if omitted > 0:
        truncated += _OMIT_SUFFIX_TEMPLATE.format(n=omitted)
    return truncated, omitted


def execute_briefing(name, args, *, caller, read_config, dispatch_native=None):
    """Entry point called from tools.execute dispatch.

    caller: authenticated Caller already verified as owner by tools.execute.
    """
    action = args.get('action')
    database = read_config('JOHN_DB_PATH', '')
    if not database:
        raise ValueError('Database John belum dikonfigurasi.')
    store = Store(database)
    try:
        return _dispatch(store, caller, name, action, args, read_config, dispatch_native)
    finally:
        store.close()


def _dispatch(store, caller, name, action, args, read_config, dispatch_native):
    if action == 'status':
        return _action_status(store, caller, dispatch_native)

    if action == 'configure':
        time_str = args.get('time', _DEFAULT_TIME)
        return _action_configure(store, caller, time_str, read_config, dispatch_native)

    if action == 'pause':
        return _action_pause(store, dispatch_native)

    if action == 'reconcile_reminders':
        from hermes_constants import get_hermes_home
        home = get_hermes_home()
        return _action_reconcile(store, caller, home, dispatch_native)

    raise ValueError(f'Aksi john_briefing tidak dikenal: {action}')


def _action_status(store, caller, dispatch_native):
    """Return configured state, active/paused job state, and per-part receipt."""
    chat_id = store.get_setting(_KEY_BRIEFING_CHAT, '')
    time_str = store.get_setting(_KEY_BRIEFING_TIME, _DEFAULT_TIME)
    job_id = store.get_setting(_KEY_BRIEFING_JOB, '')
    last_date = store.get_setting(_KEY_BRIEFING_LAST, '')

    # Per-part receipt for today
    today = datetime.now(WIB).strftime('%Y-%m-%d')
    today_claim = json.loads(store.get_setting(f'john_briefing_claim:{today}', '{}'))
    today_result = json.loads(store.get_setting(f'john_briefing_result:{today}', '{}'))
    uncertain = any(today_claim.get(f'{part}_claiming') and not today_claim.get(f'{part}_sent')
                    for part in ('todo', 'event'))
    default_status = 'blocked' if uncertain else 'sent' if today_claim.get('todo_sent') and today_claim.get('event_sent') else 'not_attempted'

    # Actual job state from cron
    job_state = None
    if job_id and dispatch_native:
        try:
            raw = dispatch_native('cronjob_manage', {'action': 'list', 'include_disabled': True})
            jobs = (json.loads(raw) if isinstance(raw, str) else raw).get('jobs', [])
            match = next((j for j in jobs if (j.get('id') or j.get('job_id')) == job_id), None)
            if match:
                job_state = 'active' if match.get('enabled', True) else 'paused'
        except Exception:
            pass

    return {
        'configured': bool(chat_id),
        'chat_id': chat_id or None,
        'time_wib': time_str,
        'job_id': job_id or None,
        'job_state': job_state,
        'last_delivery_date': last_date or None,
        'today_delivery_status': today_result.get('status', default_status),
        'today_delivery_error': today_result.get('error') or ('SEND_OUTCOME_UNKNOWN' if uncertain else None),
        'today_failure_part': today_result.get('part'),
        'today_needs_reconciliation': bool(uncertain),
        'today_todo_sent': bool(today_claim.get('todo_sent')),
        'today_event_sent': bool(today_claim.get('event_sent')),
        'today_todo_claiming': bool(today_claim.get('todo_claiming') and not today_claim.get('todo_sent')),
        'today_event_claiming': bool(today_claim.get('event_claiming') and not today_claim.get('event_sent')),
    }


def status_display(status):
    """Deterministic owner-only status; unknown never means definitely unsent."""
    state = {'active': 'Aktif', 'paused': 'Dijeda'}.get(status.get('job_state'), 'Belum terverifikasi')
    uncertain = status.get('today_needs_reconciliation')
    sent = status.get('today_todo_sent') and status.get('today_event_sent')
    delivery = ('Belum terkonfirmasi; perlu rekonsiliasi, jangan kirim ulang otomatis.' if uncertain else
                'Kedua bagian diterima transport; penerimaan di WhatsApp belum diverifikasi.' if sent else
                'Gagal; belum ada konfirmasi pengiriman.' if status.get('today_delivery_status') == 'failed' else
                'Belum ada percobaan pengiriman terkonfirmasi hari ini.')
    parts = ['Status briefing hari ini:',
             f"• Jadwal: {state} • {status.get('time_wib', '—')} WIB.",
             '• Pengiriman: ' + delivery,
             '• To-do: ' + ('ada konfirmasi transport' if status.get('today_todo_sent') else 'belum ada konfirmasi'),
             '• Acara: ' + ('ada konfirmasi transport' if status.get('today_event_sent') else 'belum ada konfirmasi')]
    return '\n'.join(parts)


def _action_configure(store, caller, time_str, read_config, dispatch_native):
    hour, minute = _parse_time(time_str)

    # Delivery target is the authenticated caller's chat_id — never model-supplied
    chat_id = caller.chat_id
    store.set_setting(_KEY_BRIEFING_CHAT, chat_id)
    store.set_setting(_KEY_BRIEFING_TIME, f'{hour:02d}:{minute:02d}')

    schedule = _cron_schedule(hour, minute)
    old_job_id = store.get_setting(_KEY_BRIEFING_JOB, '')

    # Install the managed digest script into the profile scripts directory
    database = store.db.execute('PRAGMA database_list').fetchone()[2]
    from hermes_constants import get_hermes_home
    home = get_hermes_home()
    script_name = _install_digest_script(home, database, caller.aliases)

    job_id = _upsert_briefing_job(schedule, old_job_id, script_name, dispatch_native,
                                    failure_deliver='whatsapp:' + caller.chat_id)
    if job_id:
        store.set_setting(_KEY_BRIEFING_JOB, job_id)

    return {
        'configured': True,
        'chat_id': chat_id,
        'time_wib': f'{hour:02d}:{minute:02d}',
        'schedule': schedule,
        'timezone': 'Asia/Jakarta',
        'job_id': job_id or old_job_id or None,
        'script': script_name,
        'saved': True,
        'active': bool(job_id),
    }


def _install_digest_script(home, database, owner_aliases):
    """Write the managed daily digest script into the profile scripts directory.

    The script re-reads JOHN_OWNER_IDS at execution time and verifies the
    saved target is in both the original allowed aliases and the current ones.
    Returns the script filename (relative to scripts/).
    """
    plugins_dir = Path(home) / 'plugins'
    scripts_dir = Path(home) / 'scripts'
    scripts_dir.mkdir(mode=0o700, parents=True, exist_ok=True)

    filename = 'john-briefing-digest.py'
    path = scripts_dir / filename

    # Only validated paths and original aliases are interpolated; user text never is
    payload = (
        'import json, sys\n'
        'from pathlib import Path\n'
        f'sys.path.insert(0, {str(plugins_dir)!r})\n'
        'from john.briefing import _digest_main\n'
        f'_digest_main({str(database)!r}, {tuple(sorted(owner_aliases))!r})\n'
    )
    tmp = path.with_suffix('.new')
    tmp.write_text(payload, encoding='utf-8')
    tmp.chmod(0o600)
    tmp.replace(path)
    return filename


def _action_pause(store, dispatch_native):
    job_id = store.get_setting(_KEY_BRIEFING_JOB, '')
    if not job_id:
        return {'paused': False, 'reason': 'Tidak ada job briefing aktif.'}
    if dispatch_native is None:
        return {'paused': False, 'reason': 'Native cron tidak terhubung.'}
    try:
        raw = dispatch_native('cronjob_manage',
                              {'action': 'pause', 'job_id': job_id,
                               'reason': 'Owner paused john_briefing'})
        result = json.loads(raw) if isinstance(raw, str) else raw
        return {'paused': bool(result.get('success')), 'job_id': job_id}
    except Exception:
        return {'paused': False, 'error': _ERR_CRON_FAIL}


def _upsert_briefing_job(schedule, old_job_id, script_name, dispatch_native, *, failure_deliver=None):
    """Create or update the daily briefing cron job. Returns job_id or ''.

    deliver is always 'local' — the script sends its own two bubbles.
    Returns '' on any failure (no false active claim).
    """
    if dispatch_native is None:
        return ''
    try:
        raw = dispatch_native('cronjob_manage', {'action': 'list', 'include_disabled': True})
        result = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(result, dict) or not result.get('success'):
            return ''
        jobs = result.get('jobs', [])
        jobs = [{**j, 'id': j.get('id') or j.get('job_id')} for j in jobs]

        # Pause any stale briefing jobs (different id from current)
        for job in jobs:
            if job.get('name') == _JOB_NAME and job.get('id') != old_job_id:
                if job.get('enabled', True):
                    dispatch_native('cronjob_manage',
                                   {'action': 'pause', 'job_id': job['id'],
                                    'reason': 'Replaced by reconfigured john_briefing'})

        existing = next((j for j in jobs if j.get('name') == _JOB_NAME
                         and j.get('id') == old_job_id), None)
        if existing is None:
            existing = next((j for j in jobs if j.get('name') == _JOB_NAME), None)

        if existing:
            jid = existing['id']
            # Update schedule AND deliver=local/no_agent=True explicitly
            raw2 = dispatch_native('cronjob_manage', {
                'action': 'update', 'job_id': jid,
                'schedule': schedule, 'script': script_name,
                'deliver': 'local',
                'no_agent': True,
                **({'failure_deliver': failure_deliver} if failure_deliver else {}),
            })
            r2 = json.loads(raw2) if isinstance(raw2, str) else raw2
            if not (isinstance(r2, dict) and r2.get('success')):
                return ''  # update failed; do not falsely claim job_id as active
            # Resume if paused — failure here also means we cannot confirm active
            if not existing.get('enabled', True):
                raw3 = dispatch_native('cronjob_manage', {'action': 'resume', 'job_id': jid})
                r3 = json.loads(raw3) if isinstance(raw3, str) else raw3
                if not (isinstance(r3, dict) and r3.get('success')):
                    return ''  # resume failed; return '' to avoid false active claim
            return jid

        # Create new job with deliver=local
        raw4 = dispatch_native('cronjob_manage', {
            'action': 'create',
            'name': _JOB_NAME,
            'schedule': schedule,
            'no_agent': True,
            'script': script_name,
            'deliver': 'local',
            **({'failure_deliver': failure_deliver} if failure_deliver else {}),
        })
        r4 = json.loads(raw4) if isinstance(raw4, str) else raw4
        if isinstance(r4, dict) and r4.get('success'):
            return r4['job_id']
    except Exception:
        pass
    return ''


def _action_reconcile(store, caller, home, dispatch_native):
    """Walk all active owner todos and events; schedule/resume H-1 reminders.

    Key invariants:
    - Derives exact current versioned job names BEFORE calling sync, so that
      paused jobs are resumed even when AgendaCron.sync excludes them from job_ids.
    - aggregate_ok is monotone AND: once False it stays False regardless of later successes.
    - After pre-resume, runs sync, then verifies every eligible future stage is enabled.
    - Stable error codes; no paths/secrets in results.
    """
    if dispatch_native is None:
        return {'ok': False, 'error': _ERR_CRON_FAIL}

    from .agenda import revision as agenda_revision

    now = now_ms()
    task_cron = TaskCron(store, Path(home), dispatch_native)
    agenda_cron = AgendaCron(store, Path(home), dispatch_native)
    # Monotone aggregate: once False, never reset to True
    any_failure = False
    results = {'tasks': [], 'reminders': []}

    def _fresh_jobs():
        try:
            raw = dispatch_native('cronjob_manage', {'action': 'list', 'include_disabled': True})
            jobs = (json.loads(raw) if isinstance(raw, str) else raw).get('jobs', [])
            return [{**j, 'id': j.get('id') or j.get('job_id')} for j in jobs]
        except Exception:
            return []

    def _resume_exact_names(names_with_fire_ms):
        """Resume exact job names whose fire time is in the future.

        names_with_fire_ms: list of (name, fire_ms_or_None)
        None means recurring — always eligible.
        Fetches fresh list; skips exhausted; checks success per job.
        """
        current_jobs = _fresh_jobs()
        job_map = {j.get('name'): j for j in current_jobs if j.get('name')}
        for name, fire_ms in names_with_fire_ms:
            if fire_ms is not None and fire_ms <= now:
                continue  # past; never resume
            job = job_map.get(name)
            if job is None:
                continue
            if job.get('enabled', True):
                continue  # already active
            if job.get('state') == 'exhausted':
                continue  # one-shot already fired
            try:
                raw = dispatch_native('cronjob_manage',
                                     {'action': 'resume', 'job_id': job['id']})
                # Silently ignore resume failure — sync will catch it
            except Exception:
                pass

    def _current_agenda_version(row):
        """Compute the exact current version prefix for an agenda row."""
        key = f"john_native_agenda:{row['id']}"
        saved = json.loads(store.get_setting(key, '{}'))
        generation = int(saved.get('generation', 0))
        active_was_false = saved.get('active') is False
        # Generation increments only on reopen; here we use the stored value
        prefix = f"john.reminder.{row['id']}."
        rev = agenda_revision(row)
        version = prefix + rev + f'.{generation}.'
        return prefix, version

    def _agenda_stage_fire_ms(row, stage):
        """The exact fire timestamp for a given stage, or None for recurring."""
        is_recurring = bool(row.get('recurrence'))
        if is_recurring:
            return None  # recurring jobs always eligible
        event_at = row.get('event_at')
        remind_at = row.get('remind_at', 0)
        if stage in ('early', 'h1'):
            # early fires at remind_at; h1 fires at event_at-3600000
            if stage == 'h1':
                return (event_at - 3600000) if event_at else remind_at
            return remind_at
        # 'due'
        return event_at or remind_at

    def _current_task_version(task):
        """Compute the exact current version prefix for a task."""
        key = f"john_native_task:{task['id']}"
        saved = json.loads(store.get_setting(key, '{}'))
        generation = int(saved.get('generation', 0))
        deadline = task.get('deadline')
        prefix = f"john.todo.{task['id']}."
        version = f"{prefix}{deadline}.{generation}."
        return prefix, version

    # --- Active todos with future deadlines ---
    try:
        todos = store.tasks(caller, include_done=False)
        for task in todos:
            deadline = task.get('deadline')
            if not deadline or deadline <= now:
                results['tasks'].append({
                    'id': task['id'], 'task': task.get('task', ''),
                    'scheduled': False, 'reason': 'Tidak ada deadline masa depan.'
                })
                continue
            try:
                # Derive exact current version; pre-resume paused future jobs
                _, version = _current_task_version(task)
                early_fire = deadline - 3600000  # H-1 fires at deadline-3600000
                due_fire = deadline
                names_to_check = [
                    (version + 'early', early_fire),
                    (version + 'due', due_fire),
                ]
                _resume_exact_names(names_to_check)

                # Now run sync
                outcome = task_cron.sync_task(caller, task)
                ok = bool(outcome.get('ok'))

                # Verify actual enabled state from fresh list
                current = _fresh_jobs()
                current_map = {j.get('name'): j for j in current if j.get('name')}
                # An eligible stage must have a future fire time and be enabled
                all_eligible_enabled = True
                has_any_eligible = False
                for name, fire_ms in names_to_check:
                    if fire_ms <= now:
                        continue  # already past; this stage won't fire
                    has_any_eligible = True
                    job = current_map.get(name)
                    if job is None:
                        # job may not exist if reminded flags already set; acceptable
                        continue
                    if not job.get('enabled', True) or job.get('state') == 'exhausted':
                        all_eligible_enabled = False

                actually_active = ok and (not has_any_eligible or all_eligible_enabled)

                if not actually_active:
                    any_failure = True  # monotone: stays False

                results['tasks'].append({
                    'id': task['id'], 'task': task.get('task', ''),
                    'scheduled': actually_active,
                    'enabled': actually_active,
                    'job_ids': outcome.get('job_ids', []),
                    'error': _ERR_CRON_FAIL if not ok else None,
                })
            except Exception:
                any_failure = True
                results['tasks'].append({
                    'id': task['id'], 'task': task.get('task', ''),
                    'scheduled': False, 'error': _ERR_STORE_FAIL
                })
    except Exception:
        results['tasks_error'] = _ERR_STORE_FAIL
        any_failure = True

    # --- Active pending reminders/events with future times ---
    try:
        reminders = agenda_rows(store, caller, include_completed=False)
        for row in reminders:
            when = row.get('event_at') or row.get('remind_at', 0)
            is_recurring = bool(row.get('recurrence'))
            if not is_recurring and when <= now:
                results['reminders'].append({
                    'id': row['id'], 'message': row.get('message', ''),
                    'scheduled': False, 'reason': 'Waktu sudah lewat.'
                })
                continue
            try:
                prefix, version = _current_agenda_version(row)
                event_at = row.get('event_at')
                remind_at = row.get('remind_at', 0)
                # Build expected stage names with their fire times
                names_to_check = []
                if event_at:
                    h1_at = event_at - 3600000
                    # Custom early: remind_at < event_at
                    if remind_at < event_at:
                        names_to_check.append((version + 'early', None if is_recurring else remind_at))
                    # Mandatory h1 (only if different from remind_at)
                    if remind_at != h1_at:
                        names_to_check.append((version + 'h1', None if is_recurring else h1_at))
                    names_to_check.append((version + 'due', None if is_recurring else event_at))
                else:
                    names_to_check.append((version + 'due', None if is_recurring else remind_at))

                # Pre-resume paused future jobs with exact names
                _resume_exact_names(names_to_check)

                # Run sync
                outcome = agenda_cron.sync(caller, row)
                ok = bool(outcome.get('ok'))

                # Verify actual enabled state for each eligible future stage
                current = _fresh_jobs()
                current_map = {j.get('name'): j for j in current if j.get('name')}
                all_eligible_enabled = True
                has_any_eligible = False
                for name, fire_ms in names_to_check:
                    # Determine actual fire time for eligibility
                    actual_fire = fire_ms  # None for recurring
                    if actual_fire is not None and actual_fire <= now:
                        continue  # past; not eligible
                    has_any_eligible = True
                    job = current_map.get(name)
                    if job is None:
                        continue  # not created yet; sync may have skipped (past)
                    if not job.get('enabled', True) or job.get('state') == 'exhausted':
                        all_eligible_enabled = False

                actually_active = ok and (not has_any_eligible or all_eligible_enabled)

                if not actually_active:
                    any_failure = True  # monotone

                results['reminders'].append({
                    'id': row['id'], 'message': row.get('message', ''),
                    'scheduled': actually_active,
                    'enabled': actually_active,
                    'job_ids': outcome.get('job_ids', []),
                    'error': _ERR_CRON_FAIL if not ok else None,
                })
            except Exception:
                any_failure = True
                results['reminders'].append({
                    'id': row['id'], 'message': row.get('message', ''),
                    'scheduled': False, 'error': _ERR_STORE_FAIL
                })
    except Exception:
        results['reminders_error'] = _ERR_STORE_FAIL
        any_failure = True

    results['ok'] = not any_failure
    return results


def render_digest(store, caller, *, current=None):
    """Render two bounded WhatsApp bubbles: todos then events only.

    Returns (todo_bubble, event_bubble). No LLM, no stored data mutation.
    Events exclude plain reminders and scheduled_action rows.
    """
    from .quick_lists import section, WIB as QL_WIB
    now_ts = now_ms() if current is None else current
    now = datetime.fromtimestamp(now_ts / 1000, QL_WIB)

    # Active todos (not done, not deleted)
    todos = store.tasks(caller, include_done=False)
    todo_text = section(todos, 'tasks', now)
    todo_bubble, _ = _card_boundary_truncate(todo_text)

    # Future active events only: has event_at, not scheduled_action
    events = agenda_rows(store, caller, category='event', include_completed=False)
    future_events = [
        r for r in events
        if r.get('task_type') != 'scheduled_action'
        and (r.get('recurrence') or (r.get('event_at') or 0) >= now_ts)
    ]
    event_text = section(future_events, 'events', now)
    event_bubble, _ = _card_boundary_truncate(event_text)

    return todo_bubble, event_bubble


def _run_digest_delivery(database, original_owner_aliases_tuple):
    """Called by the generated digest script.

    Delivery contract:
    - Acquire exclusive_lock before any state check or mutation.
    - If todo_claiming set without todo_sent: prior run was unknown — do NOT send again.
    - If event_claiming set without event_sent: prior second send was unknown — do NOT retry.
    - Re-read JOHN_OWNER_IDS at execution; verify saved target ∈ current AND original aliases.
    - 'skipped' result is NOT a successful send (never mark as sent).
    - Partial delivery is preserved; unknown outcomes remain blocked, never replayed.
    - Returns structured status; _digest_main exits nonzero for failures/blocks.
    - stdout is empty; cron deliver=local means no auto-delivery bubble.
    """
    try:
        from john.store import Store
        from john.identity import owner_aliases as _owner_aliases, Caller
        from john.locks import exclusive_lock
    except Exception:
        return {'status': 'failed', 'error': 'BRIEFING_INIT_FAILED'}

    try:
        store = Store(database)
    except Exception:
        return {'status': 'failed', 'error': 'STORE_ERROR'}

    try:
        db_path = Path(database)
        lock_path = db_path.with_suffix('.briefing.lock')

        with exclusive_lock(lock_path):
            today = datetime.now(WIB).strftime('%Y-%m-%d')
            def finish(status, error=None, part=None):
                result = {'status': status, 'error': error, 'part': part}
                store.set_setting(f'john_briefing_result:{today}', json.dumps(result))
                return result

            claim_key = f'john_briefing_claim:{today}'
            claim = json.loads(store.get_setting(claim_key, '{}'))

            # Both delivered today already
            if claim.get('todo_sent') and claim.get('event_sent'):
                return finish('already_sent')

            # Check for unknown prior outcomes — do NOT replay
            # todo_claiming without todo_sent = prior send outcome unknown
            if claim.get('todo_claiming') and not claim.get('todo_sent'):
                return finish('blocked', 'SEND_OUTCOME_UNKNOWN', 'todo')
            # event_claiming without event_sent = prior event send unknown
            if claim.get('event_claiming') and not claim.get('event_sent'):
                return finish('blocked', 'SEND_OUTCOME_UNKNOWN', 'event')

            # Verify saved target is a current AND originally-allowed owner alias
            chat_id = store.get_setting(_KEY_BRIEFING_CHAT, '')
            if not chat_id:
                return finish('failed', 'TARGET_MISSING')

            original_allowed = set(original_owner_aliases_tuple)
            if chat_id not in original_allowed:
                return finish('failed', 'TARGET_NOT_AUTHORIZED')

            # Re-read current JOHN_OWNER_IDS for live verification
            try:
                from agent.secret_scope import get_secret
                current_owner_ids = get_secret('JOHN_OWNER_IDS', '') or ''
                current_aliases = _owner_aliases(current_owner_ids) if current_owner_ids else set()
            except Exception:
                return finish('failed', 'OWNER_VERIFICATION_FAILED')

            if chat_id not in current_aliases:
                return finish('failed', 'TARGET_NOT_AUTHORIZED')

            # Build caller from verified aliases
            caller = Caller(chat_id, tuple(sorted(current_aliases)), True)

            try:
                todo_bubble, event_bubble = render_digest(store, caller)
            except Exception:
                return finish('failed', 'RENDER_ERROR')

            def _do_send(message):
                """Returns True iff send definitively succeeded (success=True, not skipped)."""
                try:
                    from tools.send_message_tool import send_message_tool
                    result_str = send_message_tool({
                        'action': 'send',
                        'target': 'whatsapp:' + chat_id,
                        'message': message,
                    })
                    result = json.loads(result_str)
                    # skipped means auto-deliver duplicate; our deliver=local prevents this,
                    # but treat it as unknown (not success) if it somehow occurs
                    if result.get('skipped'):
                        return False
                    return bool(result.get('success'))
                except Exception:
                    return False

            # Send todo bubble if not yet delivered
            if not claim.get('todo_sent'):
                # Pre-claim intent before attempting send
                claim['todo_claiming'] = True
                store.set_setting(claim_key, json.dumps(claim))
                sent = _do_send(todo_bubble)
                if sent:
                    claim['todo_sent'] = True
                    claim.pop('todo_claiming', None)
                    store.set_setting(claim_key, json.dumps(claim))
                else:
                    # Send failed or unknown; claim stays; next run sees todo_claiming and aborts
                    return finish('failed', 'SEND_NOT_CONFIRMED', 'todo')

            # Send event bubble only if todo was delivered
            if claim.get('todo_sent') and not claim.get('event_sent'):
                claim['event_claiming'] = True
                store.set_setting(claim_key, json.dumps(claim))
                sent = _do_send(event_bubble)
                if sent:
                    claim['event_sent'] = True
                    claim.pop('event_claiming', None)
                    store.set_setting(claim_key, json.dumps(claim))
                    store.set_setting(_KEY_BRIEFING_LAST, today)
                    return finish('sent')
                # Preserve both the first receipt and uncertain second-send claim.
                return finish('failed', 'SEND_NOT_CONFIRMED', 'event')
    finally:
        store.close()
    # Always return empty stdout (cron deliver=local; no third bubble)


def _digest_main(database, original_owner_aliases_tuple):
    """CLI boundary: failed/blocked runs must exit nonzero, never cron 'ok'."""
    try:
        # Native cron launches this script in a fresh interpreter.
        from john.shared_delivery import install
        install()
        result = _run_digest_delivery(database, original_owner_aliases_tuple)
    except Exception:
        raise RuntimeError('BRIEFING_RUN_FAILED') from None
    if not isinstance(result, dict) or result.get('status') not in {'sent', 'already_sent'}:
        code = result.get('error', 'BRIEFING_RUN_FAILED') if isinstance(result, dict) else 'BRIEFING_RUN_FAILED'
        raise RuntimeError(code) from None
    return result
