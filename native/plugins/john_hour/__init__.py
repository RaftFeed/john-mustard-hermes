"""ContextEngine plugin: native compression plus daily WIB WA window with midnight grace."""
import time
from collections import defaultdict
from agent.context_compressor import ContextCompressor
from .policy import daily_cutoff, key, select_hour


class JohnHourContext(ContextCompressor):
    def __init__(self):
        # The native host supplies the actual model/credentials with update_model.
        super().__init__(model='custom', quiet_mode=True)
        self._john_whatsapp = False
        self._john_observed = {}

    @property
    def name(self):
        return 'john_hour'

    def on_session_start(self, session_id, **kwargs):
        super().on_session_start(session_id, **kwargs)
        self._john_whatsapp = kwargs.get('platform') == 'whatsapp'
        self._john_observed = {}

    def select_context(self, request_messages, *, conversation_messages=None, incoming_message=None, budget_tokens=0):
        if not self._john_whatsapp:
            return None
        return select_hour(request_messages, conversation_messages, observed=self._john_observed)

    def on_turn_complete(self, messages, usage=None, **kwargs):
        if not self._john_whatsapp:
            return
        users = [message for message in messages if message.get('role') == 'user']
        now = time.time()
        cutoff = daily_cutoff(now)
        self._john_observed = {ident: stamp for ident, stamp in self._john_observed.items() if stamp >= cutoff}
        occurrences = defaultdict(int)
        for index, message in enumerate(users):
            ident = key(message)
            occurrence = occurrences[ident]
            occurrences[ident] += 1
            if index == len(users) - 1:
                self._john_observed[(ident, occurrence)] = now

    def compress(self, messages, *args, **kwargs):
        if self._john_whatsapp:
            messages = select_hour(messages, messages, observed=self._john_observed)
        return super().compress(messages, *args, **kwargs)


def register(ctx):
    ctx.register_context_engine(JohnHourContext())
