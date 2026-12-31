"""The owner's open to-dos and upcoming events, read-only, for their desktop app.

Hermes imports this file on its own and mounts `router` at `/api/plugins/john/`.
"""

import os
from pathlib import Path
import sys

from fastapi import APIRouter, HTTPException, Request

plugins = str(Path(__file__).resolve().parents[2])
if plugins not in sys.path:
    sys.path.append(plugins)
from john.agenda import agenda_rows
from john.identity import desktop_owner
from john.quick_lists import RECURRENCE_LABELS, _WA1_SOURCE_RE, _clean_source, lookup_sources, upcoming_events
from john.store import Store, now_ms

router = APIRouter()


def signed_in_owner(request, read_config):
    """The owner's scope, by the same login check that a Desktop chat goes through."""
    from hermes_cli.profiles import get_active_profile_name
    from tui_gateway.methods_browser_control import _is_authenticated_identity, _principal_digest
    session = getattr(request.state, 'session', None)
    if session is None:
        raise HTTPException(401, 'Unauthorized')
    login = {'user_id': session.user_id, 'provider': session.provider, 'issuer': session.issuer}
    values = {'HERMES_BROWSER_CONTROL_PRINCIPAL':
              _principal_digest(login) if _is_authenticated_identity(login) else '',
              'HERMES_SESSION_SOURCE': 'desktop', 'HERMES_SESSION_PROFILE': get_active_profile_name()}
    caller = desktop_owner(values.get, os.environ.get('JOHN_DESKTOP_PRINCIPAL', ''),
                           read_config('JOHN_OWNER_IDS', '') or '')
    if caller is None:
        raise HTTPException(403, 'Forbidden')
    return caller


def about(row, details, sources):
    """What one item opens to. Older items name their source chat at the end of the description."""
    named = _WA1_SOURCE_RE.search(details)
    if named:
        details = details[:named.start()]
    repeats = row.get('recurrence')
    return {'details': details.strip(), 'repeats': repeats if repeats in RECURRENCE_LABELS else None,
            'source': sources.get(row['id']) or (_clean_source(named.group(1)) if named else '')}


@router.get('/agenda')
def agenda(request: Request):
    from agent.secret_scope import get_secret
    caller = signed_in_owner(request, get_secret)
    store = Store(get_secret('JOHN_DB_PATH', ''))
    try:
        tasks = store.tasks(caller, include_done=False)
        events = upcoming_events(agenda_rows(store, caller, category='event', include_completed=False), now_ms())
        task_sources = lookup_sources(store, 'todos', tasks)
        event_sources = lookup_sources(store, 'reminders', events)
    finally:
        store.close()
    answer = {'tasks': [{'id': row['id'], 'title': row['task'], 'due': row['deadline'],
                         **about(row, row.get('description') or '', task_sources)} for row in tasks], 'events': []}
    for row in events:
        # An event's first line is its title, as in the WhatsApp list; the rest is its description.
        title, _, details = row['message'].strip().partition('\n')
        answer['events'].append({'id': row['id'], 'title': title, 'at': row.get('occurrence_at') or row['event_at'],
                                 **about(row, details, event_sources)})
    return answer
