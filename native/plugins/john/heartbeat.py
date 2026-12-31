"""Owner-only smart heartbeat: zero-cost sensors -> bounded Flash Low triage -> WA nudge.

Runs as a no_agent=True native cron job (default every 3h, 08:00-21:00 WIB).
Zero LLM tokens are spent when no fresh (non-cooldown) signals exist.
"""

from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request

from .identity import owner_aliases, read_profile_env
from .knowledge import default_knowledge_root, _read_safe
from .locks import exclusive_lock
from .store import Store, now_ms

WIB = timezone(timedelta(hours=7))

JOB_NAME = 'john.heartbeat'
SCRIPT_NAME = 'john-heartbeat.py'
DEFAULT_SCHEDULE = '0 8,11,14,17,20 * * *'
URGENT_JOB_NAME = 'john.heartbeat.urgent'
URGENT_SCRIPT_NAME = 'john-heartbeat-urgent.py'
URGENT_SCHEDULE = '*/5 7-20 * * *'

QUIET_END_HOUR = 8     # Active starting 08:00 WIB
QUIET_START_HOUR = 21  # Quiet starting 21:00 WIB

DEFAULT_LLM_URL = 'http://localhost:20128/v1/chat/completions'
DEFAULT_LLM_MODEL = 'cx/gpt-6-luna'
LLM_TIMEOUT_SECONDS = 45
MAX_BUBBLE_CHARS = 700
WORKFLOW_STALE_SECONDS = 1800
HYGIENE_BULLET_THRESHOLD = 30
COOLDOWN_RETENTION_SECONDS = 7 * 86400
SUPPRESSION_SECONDS = 2 * 3600
CLAIM_RETENTION_MS = 2 * 86400 * 1000

COOLDOWN_SECONDS = {
    'todo_overdue': 12 * 3600,
    'todo_urgent': 12 * 3600,
    'event_prep': 24 * 3600,
    'logbook_dirty': 6 * 3600,
    'workflow_stalled': 6 * 3600,
    'memory_hygiene': 24 * 3600,
    'infra_health': 6 * 3600,
    'deploy_failed': 12 * 3600,
    'commitment_due': 24 * 3600,
    'evolution_ready': 24 * 3600,
    'weekly_review': 7 * 86400,
    'personal_wa_health': 6 * 3600,
    'personal_wa_pending': 6 * 3600,
    'personal_wa_audit': 6 * 3600,
    'personal_wa_alert': 6 * 3600,
    'email_health': 6 * 3600,
    'email_pending': 6 * 3600,
    'email_audit': 6 * 3600,
    'email_alert': 6 * 3600,
    'proactive_pending': 4 * 3600,
    'proactive_checkin': 4 * 3600,
    'proactive_conflict': 4 * 3600,
    'proactive_open_loop': 5 * 3600,
    'proactive_followup': 4 * 3600,
}

_FATIGUE_CAP_SECONDS = {
    'todo_overdue': 72 * 3600,
    'commitment_due': 72 * 3600,
    'memory_hygiene': 48 * 3600,
    'todo_urgent': 48 * 3600,
}

_KEY_CHAT = 'john_heartbeat_chat'
_KEY_SCHEDULE = 'john_heartbeat_schedule'
_KEY_JOB = 'john_heartbeat_job_id'
_KEY_URGENT_JOB = 'john_heartbeat_urgent_job_id'
_KEY_PAUSED = 'john_heartbeat_paused'
_KEY_COOLDOWNS = 'john_heartbeat_cooldowns'
_KEY_SUPPRESSED = 'john_heartbeat_suppressed'
_KEY_RESULT = 'john_heartbeat_result'

_ERR_CRON_FAIL = 'CRON_CALL_FAILED'
_ERR_STORE_FAIL = 'STORE_ERROR'
_CRON_5FIELD_RE = re.compile(r'^\s*([0-9*/,-]+)\s+([0-9*/,-]+)\s+([0-9*/,-]+)\s+([0-9*/,-]+)\s+([0-9*/,-]+)\s*$')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Redirect tidak diizinkan untuk gateway lokal.')


def _validate_loopback_url(url):
    parsed = urllib.parse.urlsplit(str(url or '').strip())
    if parsed.scheme != 'http' or parsed.hostname not in {'127.0.0.1', 'localhost'} or parsed.username:
        raise ValueError('URL model heartbeat wajib menunjuk ke gateway loopback lokal.')
    return parsed.geturl()


def _redact(value, limit=180):
    text = re.sub(r'\s+', ' ', str(value or '')).strip()
    text = re.sub(r'https?://\S+|/(?:home|tmp|etc|var|root|mnt)/\S*', '[redacted]', text, flags=re.I)
    text = re.sub(r'(?i)\b(?:token|password|secret|api[_ -]?key|credential)\s*[:=]\s*\S+', '[redacted]', text)
    return text[:limit]


def _safe_stem(value):
    text = re.sub(r'[^\w\s-]', '', str(value or '').strip().casefold())
    return re.sub(r'\s+', '_', text)


def _format_wib(epoch_ms):
    return datetime.fromtimestamp(epoch_ms / 1000, WIB).strftime('%Y-%m-%d %H:%M WIB')


def is_quiet_hours(now_dt):
    return now_dt.hour < QUIET_END_HOUR or now_dt.hour >= QUIET_START_HOUR


def _validate_schedule(schedule):
    value = str(schedule or '').strip()
    if not _CRON_5FIELD_RE.match(value):
        raise ValueError('Format jadwal cron heartbeat harus 5 kolom, misalnya "0 8,11,14,17,20 * * *".')
    return ' '.join(value.split())


def _scan_todos(store, aliases, now_ts):
    if not aliases:
        return []
    placeholders = ','.join('?' for _ in aliases)
    horizon = now_ts + 24 * 3600 * 1000
    rows = store._rows(
        f'SELECT id, task, deadline, category FROM todos '
        f'WHERE chat_id IN ({placeholders}) AND done=0 AND deleted_at IS NULL '
        f'AND deadline IS NOT NULL AND deadline <= ? '
        f'ORDER BY deadline ASC, id ASC LIMIT 15',
        (*aliases, horizon),
    )
    signals = []
    for row in rows:
        deadline = int(row['deadline'])
        overdue = deadline < now_ts
        kind = 'todo_overdue' if overdue else 'todo_urgent'
        hours_delta = round((deadline - now_ts) / 3600000, 1)
        signals.append({
            'kind': kind,
            'fingerprint': f"todo:{row['id']}:{'overdue' if overdue else 'urgent'}",
            'id': row['id'],
            'title': _redact(row.get('task'), 140),
            'deadline_wib': _format_wib(deadline),
            'hours_until_deadline': hours_delta,
        })
    return signals


def _project_event_in_window(event_at, recurrence, start_ms, end_ms):
    """Return occurrence timestamp in (start_ms, end_ms] for one-shot or recurring event, else None."""
    orig_ms = int(event_at)
    if not recurrence:
        return orig_ms if start_ms < orig_ms <= end_ms else None
    orig_dt = datetime.fromtimestamp(orig_ms / 1000, WIB)
    start_day = datetime.fromtimestamp(start_ms / 1000, WIB).date()
    end_day = datetime.fromtimestamp(end_ms / 1000, WIB).date()
    days = (start_day,) if start_day == end_day else (start_day, end_day)
    for day in days:
        if day < orig_dt.date():
            continue
        if recurrence == 'daily':
            matches = True
        elif recurrence == 'weekly':
            matches = day.weekday() == orig_dt.weekday()
        elif recurrence == 'monthly':
            matches = day.day == orig_dt.day
        elif recurrence == 'yearly':
            matches = (day.month, day.day) == (orig_dt.month, orig_dt.day)
        else:
            matches = False
        if not matches:
            continue
        cand = datetime(day.year, day.month, day.day,
                        orig_dt.hour, orig_dt.minute, orig_dt.second, tzinfo=WIB)
        occ_ms = int(cand.timestamp() * 1000)
        if start_ms < occ_ms <= end_ms:
            return occ_ms
    return None


def _scan_events(store, aliases, now_ts):
    if not aliases:
        return []
    placeholders = ','.join('?' for _ in aliases)
    # 3h..6h prep window; events <3h are covered by mandatory H-1 cron.
    start = now_ts + 3 * 3600 * 1000
    end = now_ts + 6 * 3600 * 1000
    rows = store._rows(
        f"SELECT id, message, event_at, recurrence FROM reminders "
        f"WHERE chat_id IN ({placeholders}) AND deleted_at IS NULL AND status='pending' "
        f"AND task_type IN ('acara', 'event') AND event_at IS NOT NULL "
        f"AND ((event_at > ? AND event_at <= ?) OR (recurrence IS NOT NULL AND recurrence != '')) "
        f"ORDER BY event_at ASC, id ASC",
        (*aliases, start, end),
    )
    projected = []
    for row in rows:
        occ = _project_event_in_window(row['event_at'], row.get('recurrence'), start, end)
        if occ is not None:
            projected.append((occ, row))
    projected.sort(key=lambda item: (item[0], item[1]['id']))
    signals = []
    for event_at, row in projected[:10]:
        signals.append({
            'kind': 'event_prep',
            'fingerprint': f"event:{row['id']}:prep:{event_at}",
            'id': row['id'],
            'title': _redact(row.get('message'), 140),
            'event_at_wib': _format_wib(event_at),
            'hours_until_start': round((event_at - now_ts) / 3600000, 1),
        })
    return signals


def _scan_ops(store, aliases, workflow_db, now_sec):
    signals = []
    dirty = store.get_setting('logbook_dirty', '') == '1'
    sync_err = (store.get_setting('logbook_sync_error', '') or '').strip()
    if dirty or sync_err:
        err_hash = hashlib.sha256(sync_err.encode('utf-8')).hexdigest()[:8] if sync_err else 'dirty'
        signals.append({
            'kind': 'logbook_dirty',
            'fingerprint': f'logbook:{err_hash}',
            'sync_pending': dirty,
            'sync_error': _redact(sync_err, 160) if sync_err else '',
        })

    if workflow_db and Path(workflow_db).is_file() and aliases:
        try:
            uri = Path(workflow_db).resolve().as_uri() + '?mode=ro'
            with closing(sqlite3.connect(uri, uri=True, timeout=5)) as conn:
                conn.row_factory = sqlite3.Row
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if 'john_workflow' in tables:
                    placeholders = ','.join('?' for _ in aliases)
                    from .workflow_notice import publish_error_code
                    sql = ('SELECT task_id,state,stage,stagnant,updated,evidence FROM john_workflow '
                           f"WHERE origin IN ({placeholders}) AND state NOT IN ('completed','cancelled') "
                           'ORDER BY sequence')
                    for row in conn.execute(sql, aliases):
                        state, stage = row['state'], row['stage']
                        if state not in {'blocked', 'interrupted', 'awaiting_plan', 'awaiting_approval',
                                         'queued', 'starting', 'running', 'judging', 'publishing', 'deploying'}:
                            continue
                        try:
                            proof = json.loads(row['evidence'] or '{}')
                        except ValueError:
                            proof = {}
                        if not isinstance(proof, dict):
                            proof = {}
                        stale_at = float(row['updated'] or 0) + WORKFLOW_STALE_SECONDS
                        reason = state
                        if stage in {'network_retry_pending', 'retest_pending', 'audit_retry_pending'}:
                            due = proof.get('network_retry_at') if stage == 'network_retry_pending' else None
                            if now_sec <= (due if isinstance(due, (int, float)) else stale_at):
                                continue
                            reason = stage
                        elif state not in {'blocked', 'interrupted', 'awaiting_plan', 'awaiting_approval'}:
                            if now_sec <= stale_at and not (state == 'running' and row['stagnant']):
                                continue
                        elif stage == 'publish_failed':
                            reason = publish_error_code(proof.get('publish_error_code', proof.get('publish_error'))) or stage
                        elif stage in {'verification_tests_failed', 'rebase_conflict', 'audit_rejected',
                                       'approval_invalid', 'deploy_failed', 'judge_exhausted'}:
                            reason = stage
                        ident = str(row['task_id'])
                        signals.append({
                            'kind': 'workflow_stalled',
                            'fingerprint': f'workflow:{ident}:{state}',
                            'task_id': ident if re.fullmatch(r't_?[a-f0-9]{1,32}', ident) else 'job',
                            'state': state,
                            'reason': reason,
                        })
        except (OSError, sqlite3.Error, ValueError):
            pass
    return signals


def _scan_memory_hygiene(store, aliases, knowledge_root, now_dt):
    if not knowledge_root:
        return []
    root = Path(knowledge_root)
    if not root.is_dir():
        return []

    unsynced_contacts = 0
    unsynced_notes = 0
    bloated_files = []

    try:
        people_dir = root / 'people'
        existing_people = {p.stem for p in people_dir.glob('*.md')} if people_dir.is_dir() else set()
        tables = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'contacts' in tables:
            for row in store.db.execute('SELECT name FROM contacts'):
                stem = _safe_stem(row['name'])
                if stem and stem not in existing_people:
                    unsynced_contacts += 1
        if 'notes' in tables and aliases:
            facts_dir = root / 'facts'
            existing_facts = {p.stem for p in facts_dir.glob('*.md')} if facts_dir.is_dir() else set()
            placeholders = ','.join('?' for _ in aliases)
            for row in store.db.execute(
                f"SELECT DISTINCT key FROM notes WHERE chat_id IN ({placeholders}) "
                f"AND key != 'preferensi_komunikasi_john' AND TRIM(COALESCE(content, '')) != ''",
                aliases,
            ):
                stem = _safe_stem(row['key'])
                if stem and stem not in existing_facts:
                    unsynced_notes += 1
    except (OSError, sqlite3.Error):
        pass

    for folder in ('learned', 'preferences'):
        directory = root / folder
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob('*.md')):
            try:
                bullets = sum(1 for line in path.read_text(encoding='utf-8').splitlines() if line.startswith('- ['))
            except OSError:
                continue
            if bullets > HYGIENE_BULLET_THRESHOLD:
                bloated_files.append({'file': f'{folder}/{path.name}', 'bullets': bullets})

    if unsynced_contacts == 0 and unsynced_notes == 0 and not bloated_files:
        return []

    digest = hashlib.sha256(json.dumps(
        [unsynced_contacts, unsynced_notes, bloated_files], sort_keys=True,
    ).encode('utf-8')).hexdigest()[:12]
    return [{
        'kind': 'memory_hygiene',
        'fingerprint': f'memory:hygiene:{digest}',
        'unsynced_contacts': unsynced_contacts,
        'unsynced_notes': unsynced_notes,
        'bloated_files': bloated_files[:5],
    }]


def _extract_configured_models(config_path):
    """Read model.default, auxiliary.vision.model, auxiliary.approval.model from config.yaml."""
    if not config_path or not Path(config_path).is_file():
        return {}
    raw_text = Path(config_path).read_text(encoding='utf-8')
    try:
        import yaml
        data = yaml.safe_load(raw_text) or {}
        aux = data.get('auxiliary') or {}
        found = {}
        if (data.get('model') or {}).get('default'):
            found['model.default'] = str(data['model']['default']).strip()
        for key in ('vision', 'video', 'approval'):
            m = ((aux.get(key) or {}).get('model'))
            if m:
                found[f'auxiliary.{key}.model'] = str(m).strip()
        return found
    except Exception:
        pass
    found = {}
    section = ''
    subsection = ''
    for ln in raw_text.splitlines():
        if not ln.strip() or ln.lstrip().startswith('#'):
            continue
        indent = len(ln) - len(ln.lstrip())
        stripped = ln.strip()
        if indent == 0 and stripped.endswith(':'):
            section = stripped[:-1]
            subsection = ''
        elif indent == 2 and section == 'auxiliary' and stripped.endswith(':'):
            subsection = stripped[:-1]
        elif ':' in stripped:
            k, v = [p.strip() for p in stripped.split(':', 1)]
            val = v.strip('"').strip("'")
            if section == 'model' and k == 'default' and val:
                found['model.default'] = val
            elif section == 'auxiliary' and subsection in {'vision', 'video', 'approval'} and k == 'model' and val:
                found[f'auxiliary.{subsection}.model'] = val
    return found


def _default_loopback_get(url, *, headers=None, timeout=3):
    target = _validate_loopback_url(url)
    req = urllib.request.Request(target, headers=headers or {}, method='GET')
    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read(1024 * 1024).decode('utf-8'))


def _scan_infra_health(home, *, api_key='', http_get=None, disk_usage_fn=None):
    if not home:
        return []
    home_path = Path(home)
    cfg_path = home_path / 'config.yaml'
    if not cfg_path.is_file() and http_get is None and disk_usage_fn is None:
        return []

    issues = []
    getter = http_get or _default_loopback_get
    configured = _extract_configured_models(cfg_path) if cfg_path.is_file() else {}
    if configured or http_get is not None:
        headers = {'Authorization': f'Bearer {api_key}'} if api_key else {}
        try:
            status, payload = getter('http://127.0.0.1:20128/v1/models', headers=headers, timeout=3)
            if status != 200 or not isinstance(payload, dict):
                issues.append('9Router loopback error')
            else:
                available = {str(item.get('id') or '') for item in (payload.get('data') or []) if isinstance(item, dict)}
                if available and configured:
                    missing = [f'{k}={v}' for k, v in configured.items() if v not in available]
                    if missing:
                        issues.append('model tidak tersedia: ' + ', '.join(missing[:3]))
        except Exception:
            issues.append('9Router loopback tidak dapat dijangkau')

    du_fn = disk_usage_fn or shutil.disk_usage
    try:
        target_disk = home_path if home_path.exists() else home_path.parent
        usage = du_fn(target_disk)
        pct = (usage.used / usage.total * 100.0) if usage.total else 0.0
        if pct >= 85.0:
            issues.append(f'disk terpakai {pct:.0f}%')
    except Exception:
        pass

    if cfg_path.is_file() or http_get is not None:
        try:
            status, bridge = getter('http://127.0.0.1:3010/health', headers={}, timeout=3)
            if status >= 500:
                issues.append(f'WhatsApp bridge HTTP {status}')
            elif isinstance(bridge, dict):
                bridge_status = str(bridge.get('status', '') or '').strip().lower()
                if (
                    bridge.get('connected') is False
                    or bridge.get('ready') is False
                    or bridge_status not in {'', 'connected', 'ok', 'ready'}
                ):
                    issues.append('WhatsApp bridge tidak terhubung')
        except urllib.error.HTTPError as err:
            if err.code >= 500:
                issues.append(f'WhatsApp bridge HTTP {err.code}')
        except Exception:
            issues.append('WhatsApp bridge tidak dapat dijangkau')

    if not issues:
        return []
    digest = hashlib.sha256('|'.join(sorted(issues)).encode('utf-8')).hexdigest()[:10]
    return [{
        'kind': 'infra_health',
        'fingerprint': f'infra:{digest}',
        'issues': issues[:5],
    }]


def _scan_deploy_health(install_root):
    if not install_root:
        return []
    root = Path(install_root)
    release_file = root / 'active-release.json'
    if not release_file.is_file():
        return []
    try:
        active_sha = str(json.loads(release_file.read_text(encoding='utf-8')).get('sha') or '').strip()
        release_mtime = release_file.stat().st_mtime
    except (OSError, ValueError):
        return []

    logs = sorted(root.glob('tests-*.log'), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    if not logs:
        return []
    newest = logs[0]
    try:
        st = newest.stat()
        if st.st_mtime <= release_mtime:
            return []
        log_sha = newest.stem.removeprefix('tests-')
        if not log_sha or log_sha == active_sha:
            return []
        tail = newest.read_text(encoding='utf-8', errors='ignore')[-4000:]
    except OSError:
        return []
    if 'FAILED' not in tail and 'ERROR:' not in tail:
        return []
    fail_lines = [ln.strip() for ln in tail.splitlines() if ln.strip().startswith(('FAIL:', 'ERROR:'))]
    summary = _redact(fail_lines[0], 160) if fail_lines else 'Release test gate gagal.'
    return [{
        'kind': 'deploy_failed',
        'fingerprint': f'deploy:failed:{log_sha[:12]}',
        'failed_sha': log_sha[:7],
        'active_sha': active_sha[:7],
        'summary': summary,
    }]


def _scan_commitments(knowledge_root, now_sec):
    if not knowledge_root:
        return []
    try:
        from .evolution import due_commitments
        due = due_commitments(knowledge_root, now_sec=now_sec)
    except Exception:
        return []
    return [{
        'kind': 'commitment_due',
        'fingerprint': f"commitment:{item['id']}",
        'id': item['id'],
        'text': _redact(item.get('text'), 140),
        'created_wib': item.get('created_wib', ''),
        'stale': bool(item.get('stale')),
    } for item in due]


def _scan_evolution_ready(knowledge_root, now_dt):
    if not knowledge_root:
        return []
    try:
        from .evolution import list_proposals, list_skill_drafts
        proposals = list_proposals(knowledge_root, status='pending')
        drafts = list_skill_drafts(knowledge_root, status='draft')
    except Exception:
        return []
    if not proposals and not drafts:
        return []
    return [{
        'kind': 'evolution_ready',
        'fingerprint': f"evolution:{len(proposals)}:{len(drafts)}:{now_dt.strftime('%Y-%m-%d')}",
        'pending_proposals': [{'id': p['id'], 'target_file': p['target_file']} for p in proposals[:3]],
        'skill_drafts': [{'slug': d['slug'], 'description': d['description']} for d in drafts[:3]],
    }]


def _scan_weekly_review(knowledge_root, now_dt):
    if not knowledge_root or now_dt.weekday() != 0:
        return []
    year, week, _ = (now_dt - timedelta(days=1)).isocalendar()
    label = f'{year}-W{week:02d}'
    path = Path(knowledge_root) / 'episodes' / f'weekly-{label}.md'
    content = _read_safe(path, max_chars=1800)
    summary = '\n'.join(line for line in content.splitlines() if not line.startswith('#')).strip()
    if not summary:
        return []
    return [{'kind': 'weekly_review', 'fingerprint': f'weekly_review:{label}',
             'week': label, 'summary': summary[:800]}]


def collect_signals(store, owner_aliases_set, *, now=None, workflow_db=None, knowledge_root=None,
                    home=None, install_root=None, http_get=None, disk_usage_fn=None, api_key='',
                    personal_wa_dir=None, personal_wa_url=None, personal_wa_token=None,
                    internal_failures=None):
    """Run all deterministic read-only sensors (0 LLM tokens)."""
    now_ts = now_ms() if now is None else int(now)
    now_sec = now_ts / 1000.0
    now_dt = datetime.fromtimestamp(now_sec, WIB)
    aliases = tuple(sorted({str(a) for a in (owner_aliases_set or ()) if a}))
    signals = []
    signals.extend(_scan_todos(store, aliases, now_ts))
    signals.extend(_scan_events(store, aliases, now_ts))
    signals.extend(_scan_ops(store, aliases, workflow_db, now_sec))
    signals.extend(_scan_memory_hygiene(store, aliases, knowledge_root, now_dt))
    infra = _scan_infra_health(home, api_key=api_key, http_get=http_get, disk_usage_fn=disk_usage_fn)
    signals.extend(infra)
    if internal_failures is not None:
        # Only these deterministic probes contribute. Never use a triage model,
        # message body, error text or a merged notification as a coding request.
        if any(issue.startswith('WhatsApp bridge ') for item in infra for issue in item['issues']):
            internal_failures.add('bridge')
        if store.get_setting('logbook_dirty') == '1' and store.get_setting('logbook_sync_error'):
            internal_failures.add('sheets')
    signals.extend(_scan_deploy_health(install_root))
    signals.extend(_scan_commitments(knowledge_root, now_sec))
    signals.extend(_scan_evolution_ready(knowledge_root, now_dt))
    signals.extend(_scan_weekly_review(knowledge_root, now_dt))
    try:
        from .personal_wa import scan_personal_wa_health
        signals.extend(scan_personal_wa_health(
            install_root=install_root,
            knowledge_root=knowledge_root,
            http_get=http_get,
            personal_wa_dir=personal_wa_dir,
            personal_wa_url=personal_wa_url,
            personal_wa_token=personal_wa_token,
        ))
    except Exception:
        pass
    try:
        from .personal_wa_triage import (
            scan_personal_wa_alerts,
            scan_personal_wa_audit,
            scan_personal_wa_pending,
        )
        signals.extend(scan_personal_wa_alerts(store, now_ts=now_ts))
        signals.extend(scan_personal_wa_pending(store))
        signals.extend(scan_personal_wa_audit(store, now_ts=now_ts))
    except Exception:
        pass
    try:
        from .email_triage import (
            scan_email_alerts,
            scan_email_audit,
            scan_email_health,
            scan_email_pending,
        )
        signals.extend(scan_email_health(install_root=install_root, knowledge_root=knowledge_root))
        signals.extend(scan_email_alerts(store, now_ts=now_ts))
        signals.extend(scan_email_pending(store))
        signals.extend(scan_email_audit(store, now_ts=now_ts))
    except Exception:
        pass
    try:
        from .email_store import EmailStore, resolve_email_config
        from .proactive import collect_proactive_signals
        existing_overdue_todo_ids = {
            int(s['id']) for s in signals if s.get('kind') == 'todo_overdue' and s.get('id') is not None
        }
        existing_commitment_ids = {
            str(s['id']) for s in signals if s.get('kind') == 'commitment_due' and s.get('id') is not None
        }
        has_wa_pending = any(s.get('kind') == 'personal_wa_pending' for s in signals)
        has_email_pending = any(s.get('kind') == 'email_pending' for s in signals)
        ecfg = resolve_email_config(install_root=install_root, knowledge_root=knowledge_root)
        estore = EmailStore(ecfg['db_path']) if ecfg['db_path'].is_file() else None
        try:
            for item in collect_proactive_signals(
                store, aliases, email_store=estore, knowledge_root=knowledge_root, now_ts=now_ts
            ):
                kind = item.get('kind')
                ref_ids = item.get('ref_ids') or {}
                if (
                    kind == 'proactive_checkin'
                    and item.get('source_kind') == 'overdue_check'
                    and ref_ids.get('todo_id') in existing_overdue_todo_ids
                ):
                    continue
                if (
                    kind == 'proactive_open_loop'
                    and ref_ids.get('commitment_id') is not None
                    and str(ref_ids.get('commitment_id')) in existing_commitment_ids
                ):
                    continue
                if kind == 'proactive_pending' and (
                    (has_wa_pending and 'personal_wa_pending_id' in ref_ids)
                    or (has_email_pending and 'email_pending_id' in ref_ids)
                ):
                    continue
                signals.append(item)
        finally:
            if estore is not None:
                estore.close()
    except Exception:
        pass
    return signals


def _owner_active_recently(home, now_sec, window_seconds=600):
    """Inspect the owner profile's recent WhatsApp activity without creating a DB."""
    if not home:
        return False
    path = Path(home) / 'state.db'
    if not path.is_file():
        return False
    try:
        from .reflection import _to_epoch_seconds
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as conn:
            conn.execute('PRAGMA busy_timeout=5000')
            rows = conn.execute(
                "SELECT m.timestamp FROM messages m JOIN sessions s ON s.id=m.session_id "
                "WHERE s.source='whatsapp' ORDER BY m.id DESC LIMIT 5"
            )
            timestamps = [ts for row in rows if (ts := _to_epoch_seconds(row[0])) is not None]
        return bool(timestamps and 0 <= now_sec - max(timestamps) <= window_seconds)
    except (sqlite3.Error, OSError, ValueError):
        return False


def _cooldown_timestamp(entry):
    return entry.get('ts') if isinstance(entry, dict) else entry


def _cooldown_count(entry):
    count = entry.get('count', 1) if isinstance(entry, dict) else 1
    return max(1, count) if type(count) is int else 1


def filter_fresh_signals(signals, cooldowns, *, now_sec=None):
    """Keep only signals outside their per-fingerprint cooldown; prune stale cooldowns."""
    current = time.time() if now_sec is None else float(now_sec)
    pruned = {}
    for fp, entry in (cooldowns or {}).items():
        ts = _cooldown_timestamp(entry)
        if isinstance(ts, (int, float)) and not isinstance(ts, bool) and current - ts < COOLDOWN_RETENTION_SECONDS:
            pruned[fp] = entry
    fresh = []
    for item in signals:
        fp = item.get('fingerprint', '')
        kind = item.get('kind', '')
        ttl = COOLDOWN_SECONDS.get(kind, 12 * 3600)
        last_sent = pruned.get(fp)
        if last_sent is not None and kind in _FATIGUE_CAP_SECONDS:
            multiplier = 2 ** min(2, max(0, _cooldown_count(last_sent) - 1))
            ttl = min(_FATIGUE_CAP_SECONDS[kind], ttl * multiplier)
        if last_sent is None or (current - _cooldown_timestamp(last_sent)) >= ttl:
            fresh.append(item)
    return fresh, pruned


def _load_heartbeat_prompt(home=None):
    candidates = []
    if home:
        candidates.append(Path(home) / 'HEARTBEAT.md')
    candidates.append(Path(__file__).resolve().parents[2] / 'host' / 'HEARTBEAT.md')
    for path in candidates:
        try:
            if path.is_file():
                return path.read_text(encoding='utf-8').strip()
        except OSError:
            continue
    return (
        'Kamu John Mustard (DM owner). Evaluasi snapshot JSON berikut. '
        'Jika tidak mendesak, balas persis HEARTBEAT_OK. '
        'Jika penting, tulis 1 pesan WhatsApp singkat (<=600 karakter, tanpa em dash).'
    )


def _call_loopback_llm(prompt_text, user_payload, *, api_url=DEFAULT_LLM_URL, api_key='', model=DEFAULT_LLM_MODEL):
    target = _validate_loopback_url(api_url)
    body = {
        'model': model,
        'messages': [
            {'role': 'system', 'content': prompt_text},
            {'role': 'user', 'content': user_payload},
        ],
        'max_tokens': 600,
        'temperature': 0.3,
        'reasoning_effort': 'low',
    }
    headers = {'Content-Type': 'application/json'}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    req = urllib.request.Request(target, data=json.dumps(body).encode('utf-8'), headers=headers, method='POST')
    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=LLM_TIMEOUT_SECONDS) as resp:
        data = json.loads(resp.read(1024 * 1024).decode('utf-8'))
    choices = data.get('choices') or []
    if not choices:
        raise ValueError('EMPTY_HEARTBEAT_RESPONSE')
    content = str(((choices[0].get('message') or {}).get('content')) or '').strip()
    if not content:
        raise ValueError('EMPTY_HEARTBEAT_RESPONSE')
    return content


def _sanitize_bubble(text):
    cleaned = str(text or '').strip()
    cleaned = cleaned.replace('\u2014', '-').replace('\u2013', '-')
    if len(cleaned) > MAX_BUBBLE_CHARS:
        cleaned = cleaned[:MAX_BUBBLE_CHARS - 3].rstrip() + '...'
    return cleaned


def triage_signals(fresh_signals, *, prompt_text, llm_call=None, api_url=DEFAULT_LLM_URL,
                   api_key='', model=DEFAULT_LLM_MODEL, now_dt=None):
    """Run one bounded LLM triage call over fresh signals. Returns decision dict."""
    if not fresh_signals:
        return {'decision': 'quiet', 'message': ''}
    stamp = (now_dt or datetime.now(WIB)).strftime('%Y-%m-%d %H:%M WIB')
    payload = json.dumps({'time_wib': stamp, 'signals': fresh_signals}, ensure_ascii=False)
    caller_fn = llm_call or (lambda sys_p, usr_p: _call_loopback_llm(
        sys_p, usr_p, api_url=api_url, api_key=api_key, model=model
    ))
    raw = str(caller_fn(prompt_text, payload) or '').strip()
    if not raw or raw.upper() == 'HEARTBEAT_OK' or raw.upper().startswith('HEARTBEAT_OK'):
        return {'decision': 'quiet', 'message': ''}
    return {'decision': 'notify', 'message': _sanitize_bubble(raw)}


def _resolve_db_path(database):
    try:
        from agent.secret_scope import get_secret
        configured = (get_secret('JOHN_DB_PATH', '') or '').strip()
        if configured and Path(configured).is_file():
            return configured
    except Exception:
        pass
    return database


def _resolve_secret(key, default='', *, home=None):
    try:
        from agent.secret_scope import get_secret
        val = (get_secret(key, '') or '').strip()
        if val:
            return val
    except Exception:
        pass
    env_val = (os.environ.get(key, '') or '').strip()
    if env_val:
        return env_val
    profile_home = home
    if profile_home is None:
        hermes_env = (os.environ.get('HERMES_HOME', '') or '').strip()
        if hermes_env:
            profile_home = Path(hermes_env)
        else:
            try:
                from hermes_constants import get_hermes_home
                profile_home = Path(get_hermes_home())
            except Exception:
                profile_home = None
    if profile_home is not None:
        file_val = (read_profile_env(profile_home).get(key, '') or '').strip()
        if file_val:
            return file_val
    return default


def _maybe_run_personal_wa_triage(store, orig_aliases, *, now_ts, home=None,
                                    knowledge_root=None, llm_call=None,
                                    dispatch_native=None, caller_chat_id=None, fast_path_only=False):
    try:
        from contextlib import closing
        from .identity import Caller
        from .personal_wa import PersonalWaStore, resolve_personal_wa_config
        from .personal_wa_triage import (
            DEFAULT_LLM_MODEL as TRIAGE_MODEL,
            DEFAULT_LLM_URL as TRIAGE_URL,
            run_triage_cycle,
        )

        if dispatch_native is None:
            try:
                from .tools import dispatch_business_cron
                dispatch_native = dispatch_business_cron
            except Exception:
                dispatch_native = None

        if knowledge_root is None:
            kroot_env = _resolve_secret('JOHN_KNOWLEDGE_ROOT', '', home=home)
            knowledge_root = Path(kroot_env) if kroot_env else default_knowledge_root(__file__)

        install_root = None
        if home is not None and Path(home).name == 'owner' and Path(home).parent.name == 'profiles':
            install_root = Path(home).parents[2]
        cfg = resolve_personal_wa_config(install_root=install_root, knowledge_root=knowledge_root)
        if not (cfg['session_dir'] / 'creds.json').is_file() or not cfg['db_path'].is_file():
            return None

        saved_chat = (store.get_setting(_KEY_CHAT, '') or '').strip()
        target_chat = (caller_chat_id or saved_chat or '').strip()
        aliases = tuple(sorted(set(orig_aliases or ()) | ({target_chat} if target_chat else set())))
        if not target_chat or not aliases:
            return None
        caller = Caller(target_chat, aliases, True)

        api_url = _resolve_secret('JOHN_PERSONAL_WA_TRIAGE_URL', '', home=home) or _resolve_secret('JOHN_HEARTBEAT_API_URL', TRIAGE_URL, home=home)
        api_key = _resolve_secret('OPENAI_API_KEY', '', home=home)
        model = _resolve_secret('JOHN_PERSONAL_WA_TRIAGE_MODEL', '', home=home) or TRIAGE_MODEL

        with closing(PersonalWaStore(cfg['db_path'])) as pwa_store:
            return run_triage_cycle(
                pwa_store,
                store,
                caller,
                knowledge_root=knowledge_root,
                home=home,
                dispatch_native=dispatch_native,
                llm_call=llm_call,
                api_url=api_url,
                api_key=api_key,
                model=model,
                fast_path_only=fast_path_only,
                now=now_ts,
            )
    except Exception as exc:
        return {'error': type(exc).__name__}


def _prune_heartbeat_claims(store, now_ts):
    # Alert claims outlive delivery uncertainty until their unread alert expires.
    rows = store.db.execute(
        "SELECT key,value,updated_at FROM bot_settings WHERE key GLOB 'john_heartbeat_claim:*'"
    ).fetchall()
    stale = []
    for row in rows:
        try:
            claim = json.loads(row['value'])
            stamp = claim.get('at_ms', row['updated_at'])
            if now_ts - float(stamp) > CLAIM_RETENTION_MS:
                stale.append((row['key'],))
        except (ValueError, TypeError, AttributeError):
            continue
    if stale:
        with store.db:
            store.db.executemany('DELETE FROM bot_settings WHERE key=?', stale)


def _maybe_run_email_triage(store, owner_chat_id, *, now_ts, home=None,
                            install_root=None, knowledge_root=None, llm_call=None,
                            adapter_factory=None):
    """Sync and triage enabled read-only email accounts with per-account error isolation."""
    try:
        from .email_adapters import build_adapter, load_account_secret
        from .email_store import EmailStore, resolve_email_config
        from .email_triage import ingest_and_triage_account

        cfg = resolve_email_config(install_root=install_root, knowledge_root=knowledge_root)
        if not cfg['db_path'].is_file():
            return {'accounts': 0, 'fetched': 0}

        api_url = _resolve_secret('JOHN_HEARTBEAT_API_URL', DEFAULT_LLM_URL, home=home)
        api_key = _resolve_secret('OPENAI_API_KEY', '', home=home)
        model = _resolve_secret('JOHN_EMAIL_TRIAGE_MODEL', '', home=home) or DEFAULT_LLM_MODEL
        now_dt = datetime.fromtimestamp(now_ts / 1000.0, WIB)

        email_store = EmailStore(cfg['db_path'])
        synced = 0
        fetched_total = 0
        errors = {}
        try:
            for acc in email_store.list_accounts(enabled_only=True):
                label = acc['label']
                secret = load_account_secret(cfg['secrets_dir'], label)
                if not secret:
                    continue
                try:
                    adapter = adapter_factory(label, secret) if callable(adapter_factory) else build_adapter(secret)
                    res = ingest_and_triage_account(
                        email_store,
                        store,
                        owner_chat_id,
                        acc,
                        adapter,
                        now_dt=now_dt,
                        llm_call=llm_call,
                        api_url=api_url,
                        api_key=api_key,
                        model=model,
                    )
                    synced += 1
                    fetched_total += int(res.get('fetched') or 0)
                except Exception as exc:
                    err_name = type(exc).__name__
                    errors[label] = err_name
                    try:
                        email_store.update_account_sync(acc['id'], last_error=err_name)
                    except Exception:
                        pass
        finally:
            email_store.close()
        out = {'accounts': synced, 'fetched': fetched_total}
        if errors:
            out['errors'] = errors
        return out
    except Exception as exc:
        return {'error': type(exc).__name__}


def _select_alert(store, signals, *, home=None):
    """Choose one complete alert (WA #1 or email); durable individual claims prevent replay across slots."""
    if _resolve_secret('JOHN_HEARTBEAT_INFO_ALERTS', 'false', home=home).lower() != 'true':
        return None, None, False

    blocked = False
    for signal in signals:
        kind = signal.get('kind')
        if kind == 'personal_wa_alert':
            for item in signal.get('items') or ():
                key = f"john_heartbeat_claim:alert:{int(item['id'])}"
                try:
                    claim = json.loads(store.get_setting(key, '{}') or '{}')
                except ValueError:
                    claim = {'claiming': True}
                if claim.get('claiming'):
                    blocked = True
                    continue
                if claim.get('sent'):
                    continue
                selected = {**signal, 'alert_ids': [int(item['id'])], 'items': [item], 'count': 1}
                return selected, key, blocked
        elif kind == 'email_alert':
            aid = int(signal.get('alert_id') or 0)
            if aid <= 0:
                continue
            key = f'john_heartbeat_claim:email_alert:{aid}'
            try:
                claim = json.loads(store.get_setting(key, '{}') or '{}')
            except ValueError:
                claim = {'claiming': True}
            if claim.get('claiming'):
                blocked = True
                continue
            if claim.get('sent'):
                continue
            return signal, key, blocked
    return None, None, blocked


def _render_alert(signal):
    from .quick_lists import plain
    if signal.get('kind') == 'email_alert':
        sender = plain(signal.get('sender_name') or signal.get('sender_email') or 'pengirim')
        account = plain(signal.get('account') or 'email')
        return _sanitize_bubble(
            f"Lord Rafid, info email dari {account} ({sender}):\n"
            f"*{plain(signal.get('title') or 'Info penting')}*\n{plain(signal.get('detail'))}"
        )
    item = signal['items'][0]
    return _sanitize_bubble(
        f"Lord Rafid, info dari {plain(item.get('chat') or 'grup')}"
        f" ({plain(item.get('sender') or 'pengirim')}):\n"
        f"*{plain(item.get('title') or 'Info penting')}*\n{plain(item.get('detail'))}"
    )


@contextmanager
def _heartbeat_lock(path, *, timeout=120):
    """Serialize overlapping regular and urgent cron ticks. Never retry the tick itself."""
    deadline = time.monotonic() + timeout
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(exclusive_lock(path))
                break
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                time.sleep(min(0.25, remaining))
        yield


def run_heartbeat(database, original_owner_aliases_tuple, *, now=None, force=False,
                  home=None, knowledge_root=None, workflow_db=None, llm_call=None, send_fn=None,
                  urgent_only=False):
    """Execute one heartbeat tick with lock, quiet-hours guard, cooldowns, and claim-before-send."""
    database = _resolve_db_path(database)
    now_ts = now_ms() if now is None else int(now)
    now_sec = now_ts / 1000.0
    now_dt = datetime.fromtimestamp(now_sec, WIB)

    try:
        store = Store(database)
    except Exception:
        return {'status': 'failed', 'error': _ERR_STORE_FAIL}

    try:
        lock_path = Path(database).with_suffix('.heartbeat.lock')
        with _heartbeat_lock(lock_path):
            def _record(payload):
                store.set_setting(_KEY_RESULT, json.dumps({
                    'at_wib': now_dt.strftime('%Y-%m-%d %H:%M WIB'),
                    **payload,
                }, ensure_ascii=False))
                return payload

            if store.get_setting(_KEY_PAUSED, '0') == '1':
                return _record({'status': 'paused'})

            _prune_heartbeat_claims(store, now_ts)

            if home is None:
                try:
                    from hermes_constants import get_hermes_home
                    home = Path(get_hermes_home())
                except Exception:
                    home = None

            owner_ids_str = _resolve_secret('JOHN_OWNER_IDS', '', home=home) or store.get_setting('owner_ids_cache', '')
            curr_aliases = owner_aliases(owner_ids_str) if owner_ids_str else set(original_owner_aliases_tuple or ())
            orig_aliases = set(original_owner_aliases_tuple or ())
            saved_chat = (store.get_setting(_KEY_CHAT, '') or '').strip()

            urgent_bypass = (store.get_setting('urgent_bypass_quiet_hours', 'false') or '').strip().casefold() in {'1', 'true', 'yes'}
            quiet = (
                (False if urgent_bypass else (now_dt.hour < 7 or now_dt.hour >= QUIET_START_HOUR))
                if urgent_only else is_quiet_hours(now_dt)
            )
            if not force and quiet:
                if urgent_only:
                    return _record({'status': 'quiet_hours'})
                triage_err = None
                if saved_chat and (not curr_aliases or saved_chat in curr_aliases) and (not orig_aliases or saved_chat in orig_aliases):
                    t_res = _maybe_run_personal_wa_triage(
                        store, curr_aliases or orig_aliases, now_ts=now_ts,
                        home=home, knowledge_root=knowledge_root, llm_call=llm_call,
                    )
                    if isinstance(t_res, dict) and t_res.get('error'):
                        triage_err = t_res['error']
                out_quiet = {'status': 'quiet_hours'}
                if triage_err:
                    out_quiet['personal_wa_triage_error'] = triage_err
                return _record(out_quiet)

            if not saved_chat or saved_chat.endswith('@g.us') or (curr_aliases and saved_chat not in curr_aliases) or (orig_aliases and saved_chat not in orig_aliases):
                return _record({'status': 'failed', 'error': 'OWNER_NOT_AUTHORIZED'})

            if workflow_db is None and home is not None:
                workflow_db = Path(home) / 'runtime' / 'john-workflow.db'
            if knowledge_root is None:
                kroot_env = _resolve_secret('JOHN_KNOWLEDGE_ROOT', '', home=home)
                knowledge_root = Path(kroot_env) if kroot_env else default_knowledge_root(__file__)

            install_root = None
            if home is not None and Path(home).name == 'owner' and Path(home).parent.name == 'profiles':
                install_root = Path(home).parents[2]
            api_key = _resolve_secret('OPENAI_API_KEY', '', home=home)

            triage_res = _maybe_run_personal_wa_triage(
                store, curr_aliases or orig_aliases, now_ts=now_ts,
                home=home, knowledge_root=knowledge_root, llm_call=llm_call,
                fast_path_only=urgent_only,
            )
            triage_err = triage_res.get('error') if isinstance(triage_res, dict) else None
            _maybe_run_email_triage(
                store, saved_chat, now_ts=now_ts,
                home=home, install_root=install_root, knowledge_root=knowledge_root,
                llm_call=llm_call,
            )

            if urgent_only:
                from .personal_wa_triage import scan_personal_wa_alerts
                signals = scan_personal_wa_alerts(store, now_ts=now_ts)
                try:
                    from .email_triage import scan_email_alerts
                    signals.extend(scan_email_alerts(store, now_ts=now_ts))
                except Exception:
                    pass
            else:
                failures = set()
                signals = collect_signals(
                    store, curr_aliases or orig_aliases, now=now_ts,
                    workflow_db=workflow_db, knowledge_root=knowledge_root,
                    home=home, install_root=install_root, api_key=api_key,
                    internal_failures=failures,
                )
                if install_root and not force:
                    try:
                        from .heartbeat_repair import observe
                        observe(store, Path(home), saved_chat, orig_aliases,
                                _resolve_secret('JOHN_OWNER_IDS', '', home=home), failures, int(now_sec))
                    except Exception:
                        # A paused supervisor or unavailable Kanban must not silence alerts.
                        store.set_setting('heartbeat_repair_status', 'unavailable')
            try:
                cooldowns = json.loads(store.get_setting(_KEY_COOLDOWNS, '{}') or '{}')
            except ValueError:
                cooldowns = {}
            fresh, pruned = filter_fresh_signals(signals, cooldowns, now_sec=now_sec)
            if len(pruned) != len(cooldowns):
                store.set_setting(_KEY_COOLDOWNS, json.dumps(pruned))

            try:
                suppressed = json.loads(store.get_setting(_KEY_SUPPRESSED, '{}') or '{}')
            except ValueError:
                suppressed = {}
            suppressed = {fp: ts for fp, ts in suppressed.items()
                          if isinstance(ts, (int, float)) and now_sec - ts < SUPPRESSION_SECONDS}
            store.set_setting(_KEY_SUPPRESSED, json.dumps(suppressed))
            fresh = [s for s in fresh if s.get('kind') not in {'personal_wa_alert', 'email_alert'}
                     and s.get('fingerprint') not in suppressed]
            alert, alert_key, alert_blocked = _select_alert(store, signals, home=home)
            weekly = next((s for s in fresh if s.get('kind') == 'weekly_review'), None)
            weekly_blocked = False
            if weekly:
                try:
                    weekly_claim = json.loads(store.get_setting(f"john_heartbeat_claim:weekly:{weekly['week']}", '{}') or '{}')
                    if not isinstance(weekly_claim, dict):
                        weekly_claim = {'claiming': True}
                except ValueError:
                    weekly_claim = {'claiming': True}
                weekly_blocked = bool(weekly_claim.get('claiming'))
                if weekly_blocked or weekly_claim.get('sent'):
                    fresh = [s for s in fresh if s.get('kind') != 'weekly_review']
                    weekly = None
            if alert:
                # One bounded bubble carries one complete alert, and acknowledges only that ID.
                fresh = [alert]
                weekly = None
            elif weekly:
                fresh = [weekly]
            elif (alert_blocked or weekly_blocked) and not fresh:
                return _record({'status': 'blocked', 'error': 'SEND_OUTCOME_UNKNOWN'})

            if not fresh:
                quiet_payload = {'status': 'quiet', 'total_signals': len(signals), 'fresh_signals': 0}
                if triage_err:
                    quiet_payload['personal_wa_triage_error'] = triage_err
                return _record(quiet_payload)

            if not force and not alert and not weekly and _owner_active_recently(home, now_sec):
                return _record({'status': 'deferred_active_chat', 'fresh_signals': len(fresh)})

            slot_key = (alert_key or (f"john_heartbeat_claim:weekly:{weekly['week']}" if weekly else None)
                        or f"john_heartbeat_claim:{now_dt.strftime('%Y-%m-%d-%H')}-{now_dt.minute // 30}")
            try:
                claim = json.loads(store.get_setting(slot_key, '{}') or '{}')
            except ValueError:
                claim = {}
            if claim.get('sent'):
                return _record({'status': 'already_sent'})
            if claim.get('claiming'):
                return _record({'status': 'blocked', 'error': 'SEND_OUTCOME_UNKNOWN'})

            prompt_text = _load_heartbeat_prompt(home)
            api_url = _resolve_secret('JOHN_HEARTBEAT_API_URL', DEFAULT_LLM_URL, home=home)
            api_key = _resolve_secret('OPENAI_API_KEY', '', home=home)
            model = _resolve_secret('JOHN_HEARTBEAT_MODEL', DEFAULT_LLM_MODEL, home=home)
            try:
                if alert:
                    verdict = {'decision': 'notify', 'message': _render_alert(alert)}
                elif weekly:
                    from .quick_lists import plain
                    message = f"Lord Rafid, review minggu {weekly['week']}:\n{plain(weekly['summary'])}"
                    verdict = {'decision': 'notify', 'message': _sanitize_bubble(message)}
                elif jobs := [item for item in fresh if item['kind'] == 'workflow_stalled']:
                    # Cool down only jobs actually included in this bubble.
                    fresh = jobs[:8]
                    lines = [f"- {job['task_id']} ({job['reason']})" for job in fresh]
                    verdict = {'decision': 'notify', 'message': 'Lord Rafid, pekerjaan yang belum selesai:\n'
                               + '\n'.join(lines)}
                else:
                    verdict = triage_signals(
                        fresh, prompt_text=prompt_text, llm_call=llm_call,
                        api_url=api_url, api_key=api_key, model=model, now_dt=now_dt,
                    )
            except Exception as exc:
                return _record({
                    'status': 'failed',
                    'error': 'TRIAGE_FAILED',
                    'error_type': type(exc).__name__,
                    'fresh_signals': len(fresh),
                })

            if verdict.get('decision') != 'notify' or not verdict.get('message'):
                for item in fresh:
                    if item.get('fingerprint'):
                        suppressed[item['fingerprint']] = now_sec
                store.set_setting(_KEY_SUPPRESSED, json.dumps(suppressed))
                return _record({'status': 'suppressed', 'fresh_signals': len(fresh)})

            claim['claiming'] = True
            claim['at_ms'] = now_ts
            store.set_setting(slot_key, json.dumps(claim))

            def _default_send(target, message):
                from tools.send_message_tool import send_message_tool
                raw = send_message_tool({'target': target, 'message': message})
                res = json.loads(raw) if isinstance(raw, str) else raw
                if isinstance(res, dict) and res.get('skipped'):
                    return False
                return bool(isinstance(res, dict) and res.get('success'))

            sender = send_fn or _default_send
            ok = False
            try:
                ok = bool(sender('whatsapp:' + saved_chat, verdict['message']))
            except Exception:
                ok = False

            if not ok:
                return _record({'status': 'failed', 'error': 'SEND_NOT_CONFIRMED', 'fresh_signals': len(fresh)})

            claim['sent'] = True
            claim.pop('claiming', None)
            store.set_setting(slot_key, json.dumps(claim))
            for item in fresh:
                fp = item.get('fingerprint')
                if fp:
                    if alert or weekly:
                        pruned[fp] = now_sec
                    else:
                        count = _cooldown_count(pruned[fp]) + 1 if fp in pruned else 1
                        pruned[fp] = {'ts': now_sec, 'count': count}
            store.set_setting(_KEY_COOLDOWNS, json.dumps(pruned))
            sent_alert_ids = [
                aid
                for item in fresh
                if item.get('kind') == 'personal_wa_alert'
                for aid in (item.get('alert_ids') or ())
            ]
            if sent_alert_ids:
                try:
                    from .personal_wa_triage import mark_personal_wa_alerts_sent
                    mark_personal_wa_alerts_sent(store, sent_alert_ids)
                except Exception:
                    pass
            sent_email_alert_ids = [
                int(item['alert_id'])
                for item in fresh
                if item.get('kind') == 'email_alert' and item.get('alert_id')
            ]
            if sent_email_alert_ids:
                try:
                    from .email_triage import mark_email_alerts_sent
                    mark_email_alerts_sent(store, sent_email_alert_ids)
                except Exception:
                    pass
            proactive_items = [
                item for item in fresh
                if str(item.get('kind') or '').startswith('proactive_')
                or (item.get('kind') == 'todo_overdue' and item.get('id') is not None)
            ]
            if proactive_items:
                try:
                    from .proactive import bump_followup, record_prompt
                    for item in proactive_items:
                        if item.get('kind') == 'proactive_followup' and item.get('prompt_id'):
                            bump_followup(store, int(item['prompt_id']), now_ts=now_ts)
                        elif item.get('kind') == 'todo_overdue':
                            record_prompt(
                                store,
                                source_kind='overdue_check',
                                ref_ids={'todo_id': int(item['id'])},
                                summary=f"tugas '{item.get('title') or ''}' (lewat deadline)",
                                fingerprint=f"proactive:overdue:{item['id']}",
                                now_ts=now_ts,
                            )
                        else:
                            record_prompt(
                                store,
                                source_kind=item.get('source_kind') or 'open_loop',
                                ref_ids=item.get('ref_ids') or {},
                                summary=item.get('summary') or '',
                                fingerprint=item.get('fingerprint') or '',
                                now_ts=now_ts,
                            )
                except Exception:
                    pass
            return _record({
                'status': 'sent',
                'fresh_signals': len(fresh),
                'signal_kinds': sorted({i['kind'] for i in fresh}),
            })
    finally:
        store.close()


def _heartbeat_main(database, original_owner_aliases_tuple, *, urgent_only=False):
    """CLI entrypoint launched by native cron in a fresh process."""
    try:
        from john.shared_delivery import install
        install()
        result = run_heartbeat(database, original_owner_aliases_tuple, urgent_only=urgent_only)
        if not urgent_only:
            try:
                _ensure_urgent_job(database, original_owner_aliases_tuple)
            except Exception:
                result['urgent_error'] = _ERR_CRON_FAIL
                with closing(Store(_resolve_db_path(database))) as store:
                    with _heartbeat_lock(Path(_resolve_db_path(database)).with_suffix('.heartbeat.lock')):
                        try:
                            last = json.loads(store.get_setting(_KEY_RESULT, '{}') or '{}')
                        except ValueError:
                            last = {}
                        store.set_setting(_KEY_RESULT, json.dumps({**last, 'urgent_error': _ERR_CRON_FAIL}))
    except Exception:
        raise RuntimeError('HEARTBEAT_RUN_FAILED') from None
    if not isinstance(result, dict) or result.get('status') not in {
        'sent', 'already_sent', 'quiet', 'quiet_hours', 'suppressed', 'paused', 'deferred_active_chat',
    }:
        code = result.get('error', 'HEARTBEAT_RUN_FAILED') if isinstance(result, dict) else 'HEARTBEAT_RUN_FAILED'
        raise RuntimeError(code) from None
    return result


def _install_heartbeat_script(home, database, aliases, *, urgent_only=False):
    plugins_dir = Path(home) / 'plugins'
    scripts_dir = Path(home) / 'scripts'
    scripts_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    script_name = URGENT_SCRIPT_NAME if urgent_only else SCRIPT_NAME
    path = scripts_dir / script_name
    payload = (
        'import sys\n'
        f'sys.path.insert(0, {str(plugins_dir)!r})\n'
        'from john.heartbeat import _heartbeat_main\n'
        f'_heartbeat_main({str(database)!r}, {tuple(sorted(aliases))!r}, urgent_only={urgent_only!r})\n'
    )
    tmp = path.with_suffix('.new')
    tmp.write_text(payload, encoding='utf-8')
    tmp.chmod(0o600)
    tmp.replace(path)
    return script_name


def _upsert_heartbeat_job(schedule, old_job_id, script_name, dispatch_native, *, job_name=JOB_NAME):
    if dispatch_native is None:
        return ''
    existing_id = old_job_id or ''
    try:
        raw = dispatch_native('cronjob_manage', {'action': 'list', 'include_disabled': True})
        jobs = (json.loads(raw) if isinstance(raw, str) else raw).get('jobs', [])
        matches = [j for j in jobs if j.get('name') == job_name]
        if matches:
            existing_id = matches[0].get('id') or matches[0].get('job_id') or existing_id
            for dup in matches[1:]:
                dup_id = dup.get('id') or dup.get('job_id')
                if dup_id:
                    dispatch_native('cronjob_manage', {'action': 'remove', 'job_id': dup_id})
    except Exception:
        pass

    if existing_id:
        try:
            raw = dispatch_native('cronjob_manage', {
                'action': 'update', 'job_id': existing_id, 'schedule': schedule,
                'script': script_name, 'deliver': 'local', 'no_agent': True,
            })
            res = json.loads(raw) if isinstance(raw, str) else raw
            if isinstance(res, dict) and res.get('success'):
                resumed = dispatch_native('cronjob_manage', {'action': 'resume', 'job_id': existing_id})
                resumed = json.loads(resumed) if isinstance(resumed, str) else resumed
                return existing_id if isinstance(resumed, dict) and resumed.get('success') else ''
        except Exception:
            pass

    try:
        raw = dispatch_native('cronjob_manage', {
            'action': 'create', 'name': job_name, 'schedule': schedule,
            'script': script_name, 'no_agent': True, 'deliver': 'local',
        })
        res = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(res, dict) and res.get('success'):
            job_obj = res.get('job') or {}
            return job_obj.get('id') or job_obj.get('job_id') or res.get('job_id') or ''
    except Exception:
        pass
    return ''


def _ensure_urgent_job(database, aliases, *, dispatch_native=None):
    """Upgrade an existing authorized heartbeat without resuming a manually disabled job."""
    from hermes_constants import get_hermes_home
    home = Path(get_hermes_home())
    if dispatch_native is None:
        from .tools import dispatch_business_cron
        dispatch_native = dispatch_business_cron
    database = _resolve_db_path(database)
    with closing(Store(database)) as store, _heartbeat_lock(Path(database).with_suffix('.heartbeat.lock')):
        saved_chat = store.get_setting(_KEY_CHAT, '')
        configured = _resolve_secret('JOHN_OWNER_IDS', '', home=home) or store.get_setting('owner_ids_cache', '')
        current = owner_aliases(configured) if configured else set(aliases or ())
        if (store.get_setting(_KEY_PAUSED, '0') == '1' or not saved_chat
                or saved_chat.endswith('@g.us') or saved_chat not in current or saved_chat not in aliases):
            return ''
        raw = dispatch_native('cronjob_manage', {'action': 'list', 'include_disabled': True})
        result = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(result, dict) or not isinstance(result.get('jobs'), list):
            raise RuntimeError(_ERR_CRON_FAIL)
        matches = [j for j in result['jobs'] if j.get('name') == URGENT_JOB_NAME]
        if matches:
            job_id = matches[0].get('id') or matches[0].get('job_id') or ''
            if job_id:
                store.set_setting(_KEY_URGENT_JOB, job_id)
            return job_id
        script = _install_heartbeat_script(home, database, aliases, urgent_only=True)
        job_id = _upsert_heartbeat_job(URGENT_SCHEDULE, '', script, dispatch_native, job_name=URGENT_JOB_NAME)
        if not job_id:
            raise RuntimeError(_ERR_CRON_FAIL)
        store.set_setting(_KEY_URGENT_JOB, job_id)
        return job_id


def execute_heartbeat(name, args, *, caller, read_config, dispatch_native=None):
    """Owner-DM-only tool handler for john_heartbeat."""
    caller.require_owner()
    if caller.chat_id.endswith('@g.us'):
        raise PermissionError('john_heartbeat hanya tersedia di DM owner.')

    database = read_config('JOHN_DB_PATH', '')
    if not database:
        raise ValueError('Database John belum dikonfigurasi.')

    action = args.get('action')
    store = Store(database)
    try:
        if action == 'status':
            schedule = store.get_setting(_KEY_SCHEDULE, DEFAULT_SCHEDULE)
            paused = store.get_setting(_KEY_PAUSED, '0') == '1'
            job_id = store.get_setting(_KEY_JOB, '')
            try:
                last_result = json.loads(store.get_setting(_KEY_RESULT, '{}') or '{}')
            except ValueError:
                last_result = {}
            try:
                cooldowns = json.loads(store.get_setting(_KEY_COOLDOWNS, '{}') or '{}')
            except ValueError:
                cooldowns = {}
            job_enabled = None
            urgent_job_id = store.get_setting(_KEY_URGENT_JOB, '')
            urgent_enabled = None
            if dispatch_native is not None:
                try:
                    raw = dispatch_native('cronjob_manage', {'action': 'list', 'include_disabled': True})
                    jobs = (json.loads(raw) if isinstance(raw, str) else raw).get('jobs', [])
                    match = next((j for j in jobs if j.get('name') == JOB_NAME), None)
                    if match:
                        job_id = match.get('id') or match.get('job_id') or job_id
                        job_enabled = bool(match.get('enabled', True))
                    urgent_match = next((j for j in jobs if j.get('name') == URGENT_JOB_NAME), None)
                    if urgent_match:
                        urgent_job_id = urgent_match.get('id') or urgent_match.get('job_id') or urgent_job_id
                        urgent_enabled = bool(urgent_match.get('enabled', True))
                except Exception:
                    pass
            return {
                'schedule': schedule,
                'quiet_hours_wib': f'{QUIET_START_HOUR:02d}:00-{QUIET_END_HOUR:02d}:00',
                'paused': paused,
                'job_id': job_id or None,
                'job_enabled': job_enabled,
                'urgent_schedule': URGENT_SCHEDULE,
                'urgent_job_id': urgent_job_id or None,
                'urgent_job_enabled': urgent_enabled,
                'active_cooldowns': len(cooldowns),
                'last_run': last_result or None,
            }

        if action == 'check_now':
            try:
                from hermes_constants import get_hermes_home
                home = Path(get_hermes_home())
            except Exception:
                home = None
            kroot_env = read_config('JOHN_KNOWLEDGE_ROOT', '') or ''
            kroot = Path(kroot_env) if kroot_env else default_knowledge_root(__file__)
            wf_db = (home / 'runtime' / 'john-workflow.db') if home else None
            install_root = (home.parents[2] if home and home.name == 'owner' and home.parent.name == 'profiles' else None)
            sync_pwa = bool(args.get('sync_personal_wa', False))
            triage_res = None
            if sync_pwa:
                triage_res = _maybe_run_personal_wa_triage(
                    store, caller.aliases, now_ts=now_ms(),
                    home=home, knowledge_root=kroot,
                    dispatch_native=dispatch_native, caller_chat_id=caller.chat_id,
                )
            signals = collect_signals(
                store, caller.aliases, workflow_db=wf_db, knowledge_root=kroot,
                home=home, install_root=install_root, api_key=read_config('OPENAI_API_KEY', '') or '',
            )
            try:
                cooldowns = json.loads(store.get_setting(_KEY_COOLDOWNS, '{}') or '{}')
            except ValueError:
                cooldowns = {}
            fresh, _ = filter_fresh_signals(signals, cooldowns)
            out = {
                'dry_run': not sync_pwa,
                'quiet_hours_now': is_quiet_hours(datetime.now(WIB)),
                'total_signals': len(signals),
                'fresh_signals': len(fresh),
                'signals': signals,
            }
            if sync_pwa:
                out['personal_wa_triage'] = triage_res
            return out

        if action == 'configure':
            schedule = _validate_schedule(args.get('schedule') or DEFAULT_SCHEDULE)
            if dispatch_native is None:
                raise RuntimeError('Native cron tidak terhubung dalam konteks ini.')
            from hermes_constants import get_hermes_home
            home = Path(get_hermes_home())
            lock_path = Path(database).with_suffix('.heartbeat.lock')
            with exclusive_lock(lock_path):
                script_name = _install_heartbeat_script(home, database, caller.aliases)
                old_job_id = store.get_setting(_KEY_JOB, '')
                job_id = _upsert_heartbeat_job(schedule, old_job_id, script_name, dispatch_native)
                urgent_script = _install_heartbeat_script(home, database, caller.aliases, urgent_only=True)
                urgent_id = _upsert_heartbeat_job(URGENT_SCHEDULE, store.get_setting(_KEY_URGENT_JOB, ''),
                    urgent_script, dispatch_native, job_name=URGENT_JOB_NAME)
                store.set_setting(_KEY_SCHEDULE, schedule)
                store.set_setting(_KEY_CHAT, caller.chat_id)
                store.set_setting(_KEY_PAUSED, '0')
                if job_id:
                    store.set_setting(_KEY_JOB, job_id)
                if urgent_id:
                    store.set_setting(_KEY_URGENT_JOB, urgent_id)
                return {
                    'saved': True,
                    'active': bool(job_id),
                    'schedule': schedule,
                    'quiet_hours_wib': f'{QUIET_START_HOUR:02d}:00-{QUIET_END_HOUR:02d}:00',
                    'job_id': job_id or None,
                    'urgent_active': bool(urgent_id),
                    'urgent_job_id': urgent_id or None,
                    **({'urgent_error': _ERR_CRON_FAIL} if not urgent_id else {}),
                }

        if action == 'pause':
            store.set_setting(_KEY_PAUSED, '1')
            job_id = store.get_setting(_KEY_JOB, '')
            paused_cron = False
            urgent_paused = False
            if dispatch_native is not None:
                try:
                    raw = dispatch_native('cronjob_manage', {'action': 'list', 'include_disabled': True})
                    jobs = (json.loads(raw) if isinstance(raw, str) else raw).get('jobs', [])
                    match = next((j for j in jobs if j.get('name') == JOB_NAME), None)
                    target_id = (match.get('id') or match.get('job_id')) if match else job_id
                    if target_id:
                        res = dispatch_native('cronjob_manage', {
                            'action': 'pause', 'job_id': target_id, 'reason': 'Owner paused john_heartbeat',
                        })
                        parsed = json.loads(res) if isinstance(res, str) else res
                        paused_cron = bool(isinstance(parsed, dict) and parsed.get('success'))
                    urgent_match = next((j for j in jobs if j.get('name') == URGENT_JOB_NAME), None)
                    urgent_id = ((urgent_match.get('id') or urgent_match.get('job_id')) if urgent_match
                                 else store.get_setting(_KEY_URGENT_JOB, ''))
                    if urgent_id:
                        res = dispatch_native('cronjob_manage', {
                            'action': 'pause', 'job_id': urgent_id, 'reason': 'Owner paused john_heartbeat',
                        })
                        parsed = json.loads(res) if isinstance(res, str) else res
                        urgent_paused = bool(isinstance(parsed, dict) and parsed.get('success'))
                except Exception:
                    pass
            return {'paused': True, 'cron_paused': paused_cron, 'urgent_cron_paused': urgent_paused}

        raise ValueError(f'Aksi john_heartbeat tidak dikenal: {action}')
    finally:
        store.close()
