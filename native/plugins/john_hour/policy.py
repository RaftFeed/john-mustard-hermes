"""Request-only rolling context selection. Never edits archived messages."""
from collections import defaultdict, deque
from datetime import datetime
import json
import time

WINDOW_SECONDS = 3600


def timestamp(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e12 else value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
        except ValueError:
            return None
    return None


def key(message):
    return (message.get('role'), json.dumps(message.get('content'), ensure_ascii=False, sort_keys=True))


def select_hour(request, history, *, now=None, observed=None):
    """Keep complete user/tool turns, retaining the executing turn even if long.

    Systems (persona/tools/permanent memory) stay. Timestamp-less *old* turns
    fail closed rather than accidentally bringing an unknown-age summary back.
    Native sanitizers still own provider payload validation after this hook.
    """
    now = time.time() if now is None else now
    observed = observed or {}
    stamps = defaultdict(deque)
    summaries = set()
    for message in history or []:
        if message.get('_compressed_summary'):
            summaries.add(key(message))
        if message.get('role') == 'user':
            stamp_value = timestamp(message.get('timestamp'))
            stamps[key(message)].append(stamp_value)
            api_content = message.get('api_content')
            if isinstance(api_content, str) and api_content and api_content != message.get('content'):
                stamps[key({'role': 'user', 'content': api_content})].append(stamp_value)
    systems, turns = [], []
    for message in request:
        if message.get('role') == 'system':
            systems.append(message)
        elif message.get('role') == 'user':
            turns.append([message])
        elif turns:
            turns[-1].append(message)
    retained = []
    occurrences = defaultdict(int)
    for index, turn in enumerate(turns):
        first = turn[0]
        ident = key(first)
        occurrence = occurrences[ident]
        occurrences[ident] += 1
        values = stamps.get(ident)
        stamp = timestamp(first.get('timestamp'))
        if values:
            recorded = values.popleft()
            stamp = recorded if stamp is None else stamp
        if stamp is None:
            stamp = observed.get((ident, occurrence))
        summary = first.get('_compressed_summary') or ident in summaries
        current = index == len(turns) - 1 and not summary
        if not summary and (current or stamp is not None and now - WINDOW_SECONDS <= stamp <= now + 5):
            retained.extend(turn)
    return systems + retained
