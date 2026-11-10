"""Bounded exact-message provenance, captured before model or media rewrites."""
from datetime import datetime, timezone
import threading
import time

_messages = {}
_lock = threading.Lock()
_TTL = 1800


def message_evidence(event):
    raw = event.raw_message if isinstance(event.raw_message, dict) else {}
    stamp = raw.get('timestamp')
    if isinstance(stamp, str) and stamp.isascii() and stamp.isdigit():
        stamp = int(stamp)
    if isinstance(stamp, dict) and all(isinstance(stamp.get(key), int) for key in ('low', 'high')):
        stamp = ((stamp['high'] & 0xffffffff) << 32) | (stamp['low'] & 0xffffffff)
    try:
        if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
            moment = datetime.fromtimestamp(stamp / 1000 if stamp > 10**12 else stamp, timezone.utc)
        else:
            moment = event.timestamp
        at = moment.astimezone(timezone.utc).isoformat() if isinstance(moment, datetime) and moment.tzinfo else ''
    except (ValueError, OverflowError, OSError):
        at = ''
    content = raw.get('body') if isinstance(raw.get('body'), str) else event.text or ''
    return {'message_id': str(event.message_id or ''), 'at': at, 'text': content[:16000]}


def capture_message(event):
    source = event.source
    if (not source or source.chat_type != 'dm' or event.internal or
            getattr(source.platform, 'value', '') != 'whatsapp' or not event.message_id):
        return
    key = (source.chat_id, source.user_id, str(event.message_id))
    with _lock:
        now = time.monotonic()
        for old in list(_messages):
            if now - _messages[old][0] > _TTL:
                _messages.pop(old)
        while len(_messages) >= 256:
            _messages.pop(next(iter(_messages)))
        _messages.setdefault(key, (now, message_evidence(event)))


def current_message(read_session):
    key = tuple(read_session('HERMES_SESSION_' + field, '') for field in ['CHAT_ID', 'USER_ID', 'MESSAGE_ID'])
    with _lock:
        record = _messages.get(key)
        if record and time.monotonic() - record[0] <= _TTL:
            return dict(record[1])
    return None
