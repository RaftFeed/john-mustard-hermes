"""Deterministic tool-loop circuit breaker for chat turns."""

from collections import OrderedDict
import hashlib
import json
import os
import threading
import time


class LoopGuard:
    """Detect and break consecutive identical tool errors or repeat calls within a window."""

    def __init__(self, max_consecutive_errors=3, max_consecutive_repeats=4,
                 window_seconds=60.0, max_sessions=256, clock=time.monotonic):
        self.max_consecutive_errors = int(max_consecutive_errors)
        self.max_consecutive_repeats = int(max_consecutive_repeats)
        self.window_seconds = float(window_seconds)
        self.max_sessions = int(max_sessions)
        self.clock = clock
        self._lock = threading.Lock()
        self._sessions = OrderedDict()

    @staticmethod
    def canonical_key(tool_name, args) -> tuple[str, str]:
        try:
            serialized = json.dumps(args, sort_keys=True, default=str, ensure_ascii=False)
        except (TypeError, ValueError):
            serialized = repr(args)
        digest = hashlib.sha256(serialized.encode('utf-8', errors='replace')).hexdigest()
        return (str(tool_name or ''), digest)

    def check_before(self, session_key, tool_name, args) -> dict | None:
        key = self.canonical_key(tool_name, args)
        now = self.clock()
        with self._lock:
            state = self._sessions.get(session_key)
            if not state or state['key'] != key or (now - state['last_ts']) > self.window_seconds:
                return None
            if state['errors'] >= self.max_consecutive_errors:
                return {
                    'ok': False,
                    'loop_breaker': True,
                    'error': (
                        f"Loop terdeteksi: tool '{tool_name}' gagal {state['errors']}x berturut-turut "
                        'dengan argumen identik. Hentikan pengulangan dan ubah pendekatan atau laporkan kendala.'
                    ),
                }
            if state['repeats'] >= self.max_consecutive_repeats:
                return {
                    'ok': False,
                    'loop_breaker': True,
                    'error': (
                        f"Loop terdeteksi: tool '{tool_name}' dipanggil {state['repeats']}x berturut-turut "
                        'dengan argumen identik. Hentikan pengulangan dan gunakan hasil yang sudah ada.'
                    ),
                }
            return None

    def record_after(self, session_key, tool_name, args, *, is_error: bool):
        key = self.canonical_key(tool_name, args)
        now = self.clock()
        with self._lock:
            state = self._sessions.get(session_key)
            if state and state['key'] == key and (now - state['last_ts']) <= self.window_seconds:
                state['repeats'] += 1
                state['errors'] = (state['errors'] + 1) if is_error else 0
                state['last_ts'] = now
                self._sessions.move_to_end(session_key)
            else:
                self._sessions[session_key] = {
                    'key': key,
                    'repeats': 1,
                    'errors': 1 if is_error else 0,
                    'last_ts': now,
                }
                self._sessions.move_to_end(session_key)
                while len(self._sessions) > self.max_sessions:
                    self._sessions.popitem(last=False)

    @classmethod
    def is_error_result(cls, result) -> bool:
        if isinstance(result, BaseException):
            return True
        if isinstance(result, dict):
            if result.get('ok') is False or result.get('success') is False:
                return True
            if result.get('error'):
                return True
            return False
        if isinstance(result, str):
            text = result.strip()
            if text.startswith('{') and text.endswith('}'):
                try:
                    parsed = json.loads(text)
                except (ValueError, TypeError):
                    return False
                if isinstance(parsed, dict):
                    return cls.is_error_result(parsed)
        return False


_DEFAULT_GUARD = LoopGuard()


def _current_session_key():
    reader = os.environ.get
    try:
        from gateway.session_context import get_session_env
        reader = get_session_env
    except Exception:
        pass
    chat_id = str(reader('HERMES_SESSION_CHAT_ID', '') or '')
    user_id = str(reader('HERMES_SESSION_USER_ID', '') or '')
    return f'{chat_id}:{user_id}'


def install_loop_guard(guard=None):
    """Idempotently wrap tools.registry.registry.dispatch when available in runtime."""
    try:
        from tools.registry import registry
    except Exception:
        return False
    original = getattr(registry, 'dispatch', None)
    if not callable(original):
        return False
    if getattr(original, '_john_loop_guard_installed', False):
        return True
    active_guard = guard if guard is not None else _DEFAULT_GUARD

    def _wrapped_dispatch(*call_args, **call_kwargs):
        name = call_args[0] if len(call_args) >= 1 else call_kwargs.get('name', call_kwargs.get('tool_name', ''))
        args = call_args[1] if len(call_args) >= 2 else call_kwargs.get('arguments', call_kwargs.get('args'))
        session_key = _current_session_key()
        blocked = active_guard.check_before(session_key, name, args)
        if blocked is not None:
            return json.dumps(blocked, ensure_ascii=False)
        try:
            result = original(*call_args, **call_kwargs)
        except Exception:
            active_guard.record_after(session_key, name, args, is_error=True)
            raise
        active_guard.record_after(
            session_key, name, args, is_error=active_guard.is_error_result(result),
        )
        return result

    _wrapped_dispatch._john_loop_guard_installed = True
    _wrapped_dispatch._john_loop_guard_original = original
    _wrapped_dispatch._john_loop_guard = active_guard
    registry.dispatch = _wrapped_dispatch
    return True
