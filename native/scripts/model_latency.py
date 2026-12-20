"""Shared model cooldown for stalled VPS 9Router calls, outside the pinned source."""
from functools import wraps
from contextlib import contextmanager
import hashlib
import logging
import os
from pathlib import Path
import sqlite3
import time

logger = logging.getLogger('john.model_latency')
SILENCE_SECONDS = 120


def account_managed(agent):
    return (str(getattr(agent, 'base_url', '') or '').rstrip('/') in
            {'http://127.0.0.1:20128/v1', 'http://localhost:20128/v1', 'https://ai.raftfeed.dev/v1'}
            and getattr(agent, 'model', '') in
            {'ag/gemini-3.8-flash-low', 'ag/gemini-3.8-flash-high', 'ag/gemini-4-hydrogen-medium', 'ag/gemini-helium-medium'})


def managed(agent):
    return (str(getattr(agent, 'base_url', '') or '').rstrip('/') in
            {'http://127.0.0.1:20128/v1', 'http://localhost:20128/v1', 'https://ai.raftfeed.dev/v1'}
            and bool(getattr(agent, 'model', '')) and not account_managed(agent))


class Cooldowns:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = Path(path), clock
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # No prompts, credentials, chat IDs or account identities in this database.
        fd = os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS cooldowns '
                       '(key TEXT PRIMARY KEY, until REAL, last_incident REAL, strikes INTEGER)')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def key(agent):
        base = str(agent.base_url).rstrip('/')
        if base in {'https://ai.raftfeed.dev/v1', 'http://localhost:20128/v1'}:
            base = 'http://127.0.0.1:20128/v1'
        return hashlib.sha256((base+'\n'+str(agent.model)).encode()).hexdigest()

    def remaining(self, agent):
        if not managed(agent):
            return 0
        with self.connect() as db:
            row = db.execute('SELECT until FROM cooldowns WHERE key=?', (self.key(agent),)).fetchone()
        return max(0, row[0]-self.clock()) if row else 0

    def flag(self, agent):
        if not managed(agent):
            return 0
        now = self.clock()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT until,last_incident,strikes FROM cooldowns WHERE key=?',
                             (self.key(agent),)).fetchone()
            if row and row[0] > now:
                return row[0]-now  # concurrent stale attempts do not extend the ban
            strikes = row[2]+1 if row and now-row[1] < 48*3600 else 1
            duration = 3*3600 if strikes == 1 else 24*3600
            db.execute('INSERT OR REPLACE INTO cooldowns VALUES (?,?,?,?)',
                       (self.key(agent), now+duration, now, strikes))
        logger.warning('Model stalled: %s; cooldown=%ss', agent.model, duration)
        return duration


def install_latency_policy(state_path, silence_seconds=SILENCE_SECONDS):
    """Use native abort/fallback; never restart a tool or replay a conversation."""
    from agent import chat_completion_helpers as helpers
    from agent import conversation_loop
    from run_agent import AIAgent

    state = Cooldowns(state_path)
    patches = []

    def patch(obj, name, wrapper):
        original = getattr(obj, name)
        setattr(obj, name, wraps(original)(wrapper(original)))
        patches.append((obj, name, original))

    def guard(agent):
        remaining = state.remaining(agent)
        if remaining:
            raise TimeoutError(f'John model latency cooldown active ({int(remaining)}s remaining).')

    def flag_stall(agent):
        try:
            state.flag(agent)
        except (OSError, sqlite3.Error):
            # A state-storage failure must never prevent native socket cancellation.
            logger.exception('Could not persist model latency incident')

    def call(original):
        def wrapped(agent, **kwargs):
            guard(agent)
            return original(agent, **kwargs)
        return wrapped

    def stream_budget(original):
        def wrapped(stream):
            original(stream)
            if managed(stream.agent):
                stream._stream_stale_timeout = min(stream._stream_stale_timeout, silence_seconds)
        return wrapped

    def nonstream_budget(original):
        def wrapped(agent, payload):
            value = original(agent, payload)
            return min(value, silence_seconds) if managed(agent) else value
        return wrapped

    def stream_stalled(original):
        def wrapped(stream, elapsed):
            if elapsed >= silence_seconds:
                flag_stall(stream.agent)
            return original(stream, elapsed)
        return wrapped

    def nonstream_stalled(original):
        def wrapped(agent, api_kwargs, elapsed, stale_timeout, **kwargs):
            if elapsed >= silence_seconds:
                flag_stall(agent)
            return original(agent, api_kwargs, elapsed, stale_timeout, **kwargs)
        return wrapped

    def stream_error(original):
        def wrapped(stream, error, attempt, max_retries):
            if state.remaining(stream.agent):
                stream.result['error'] = error
                return False  # no hidden same-model reconnect after a stale kill
            return original(stream, error, attempt, max_retries)
        return wrapped

    def skip_fallback(original):
        def wrapped(agent, fb, fb_key, provider, model, unavailable):
            from types import SimpleNamespace
            candidate = SimpleNamespace(base_url=fb.get('base_url') or agent.base_url, model=model)
            # Do not add expiring cooldowns to native's permanent per-session unavailable set.
            return bool(state.remaining(candidate)) or original(agent, fb, fb_key, provider, model, unavailable)
        return wrapped

    patch(conversation_loop, 'perform_api_call', call)
    patch(helpers._StreamingCall, '_resolve_stale_timeout', stream_budget)
    patch(AIAgent, '_compute_non_stream_stale_timeout', nonstream_budget)
    patch(helpers._StreamingCall, '_kill_stale_stream', stream_stalled)
    patch(helpers, '_report_stale_nonstream_kill', nonstream_stalled)
    patch(helpers._StreamingCall, '_handle_stream_error', stream_error)
    patch(helpers, '_should_skip_fallback_candidate', skip_fallback)

    def uninstall():
        for obj, name, original in reversed(patches):
            setattr(obj, name, original)
    return state, uninstall
