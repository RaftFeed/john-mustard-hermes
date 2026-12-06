"""ContextEngine plugin: native compression plus daily WIB WA window with midnight grace."""
from collections import defaultdict
from contextvars import ContextVar
import time
from agent.context_compressor import ContextCompressor
from .policy import daily_cutoff, key, select_hour


def _prune_and_reindex(observed, cutoff):
    by_ident = defaultdict(list)
    for (ident, occ), stamp in observed.items():
        if stamp >= cutoff:
            by_ident[ident].append((occ, stamp))
    rebuilt = {}
    for ident, items in by_ident.items():
        items.sort(key=lambda pair: pair[0])
        for new_occ, (_, stamp) in enumerate(items):
            rebuilt[(ident, new_occ)] = stamp
    return rebuilt


class JohnHourContext(ContextCompressor):
    def __init__(self):
        # The native host supplies the actual model/credentials with update_model.
        super().__init__(model='custom', quiet_mode=True)
        self._state_var = ContextVar(f'john_hour_state_{id(self)}', default=None)

    def _state(self):
        state = self._state_var.get()
        if state is None:
            state = {'whatsapp': False, 'observed': {}}
            self._state_var.set(state)
        return state

    @property
    def name(self):
        return 'john_hour'

    def on_session_start(self, session_id, **kwargs):
        super().on_session_start(session_id, **kwargs)
        self._state_var.set({'whatsapp': kwargs.get('platform') == 'whatsapp', 'observed': {}})

    def select_context(self, request_messages, *, conversation_messages=None, incoming_message=None, budget_tokens=0):
        state = self._state()
        if not state['whatsapp']:
            return None
        return select_hour(request_messages, conversation_messages, observed=state['observed'])

    def on_turn_complete(self, messages, usage=None, **kwargs):
        state = self._state()
        if not state['whatsapp']:
            return
        users = [message for message in messages if message.get('role') == 'user']
        now = time.time()
        cutoff = daily_cutoff(now)
        observed = _prune_and_reindex(state['observed'], cutoff)
        occurrences = defaultdict(int)
        for index, message in enumerate(users):
            ident = key(message)
            occurrence = occurrences[ident]
            occurrences[ident] += 1
            if index == len(users) - 1:
                observed[(ident, occurrence)] = now
        state['observed'] = observed

    def compress(self, messages, *args, **kwargs):
        state = self._state()
        if state['whatsapp']:
            messages = select_hour(messages, messages, observed=state['observed'])
        return super().compress(messages, *args, **kwargs)


def register(ctx):
    ctx.register_context_engine(JohnHourContext())
