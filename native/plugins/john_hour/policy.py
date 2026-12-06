"""Request-only daily WIB context selection with 30-min midnight grace. Never edits archived messages."""
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import json
import time

WIB = timezone(timedelta(hours=7))
MIDNIGHT_OVERLAP_SECONDS = 1800
MAX_DAILY_TURNS = 40
_BARE_SILENCE_MARKERS = frozenset({'[no_reply]', 'no_reply', 'no reply', '[silent]', 'silent'})


def _is_bare_silence_content(content):
    if not isinstance(content, str):
        return False
    canonical = ' '.join(content.strip().split()).casefold()
    if not canonical:
        return False
    if canonical in _BARE_SILENCE_MARKERS:
        return True
    return canonical.strip('.*_`~"\' ') in _BARE_SILENCE_MARKERS


def _turn_called_tag_members(turn):
    saw_tool_result = False
    for msg in turn:
        if not isinstance(msg, dict):
            continue
        if msg.get('role') == 'tool' and (
            msg.get('name') == 'john_tag_members' or msg.get('tool_name') == 'john_tag_members'
        ):
            saw_tool_result = True
            raw = msg.get('content')
            if isinstance(raw, str):
                try:
                    parsed = json.loads(raw)
                except ValueError:
                    parsed = None
                if isinstance(parsed, dict):
                    if parsed.get('ok') is False:
                        continue
                    res = parsed.get('result')
                    if (
                        isinstance(res, dict)
                        and 'members' in res
                        and 'tagged_members' not in res
                        and not res.get('already_delivered')
                    ):
                        continue
            return True
    if saw_tool_result:
        return False
    for msg in turn:
        if not isinstance(msg, dict) or msg.get('role') != 'assistant':
            continue
        for tc in msg.get('tool_calls') or ():
            if not isinstance(tc, dict):
                continue
            fn = tc.get('function')
            is_tag = (isinstance(fn, dict) and fn.get('name') == 'john_tag_members') or tc.get('name') == 'john_tag_members'
            if not is_tag:
                continue
            raw_args = fn.get('arguments') if isinstance(fn, dict) else tc.get('arguments')
            if isinstance(raw_args, str):
                try:
                    parsed_args = json.loads(raw_args)
                    if isinstance(parsed_args, dict) and parsed_args.get('action') == 'list':
                        continue
                except ValueError:
                    pass
            return True
    return False


def start_of_today_wib(now):
    dt = datetime.fromtimestamp(float(now), tz=WIB)
    return dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def daily_cutoff(now):
    now_sec = float(now)
    return min(start_of_today_wib(now_sec), now_sec - MIDNIGHT_OVERLAP_SECONDS)


def timestamp(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e12 else value
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            num = float(raw)
            return num / 1000 if num > 1e12 else num
        except ValueError:
            pass
        try:
            dt = datetime.fromisoformat(raw.replace('Z', '+00:00'))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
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
            if isinstance(api_content, (str, list)) and api_content and api_content != message.get('content'):
                stamps[key({'role': 'user', 'content': api_content})].append(stamp_value)
    systems, turns = [], []
    for message in request:
        if message.get('role') == 'system':
            systems.append(message)
        elif message.get('role') == 'user':
            turns.append([message])
        elif turns:
            turns[-1].append(message)
    cutoff = daily_cutoff(now)
    retained_turns = []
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
        if not summary and (current or stamp is not None and cutoff <= stamp <= now + 5):
            if (
                not current
                and len(turn) >= 2
                and turn[-1].get('role') == 'assistant'
                and _is_bare_silence_content(turn[-1].get('content'))
            ):
                if _turn_called_tag_members(turn):
                    retained_turns.append([*turn[:-1], {**turn[-1], 'content': '[Tag terkirim langsung ke grup]'}])
                continue
            retained_turns.append(turn)
    if len(retained_turns) > MAX_DAILY_TURNS:
        retained_turns = retained_turns[-MAX_DAILY_TURNS:]
    retained = [msg for turn in retained_turns for msg in turn]
    return systems + retained
