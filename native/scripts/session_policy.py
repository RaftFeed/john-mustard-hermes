"""Narrow pinned-host compatibility shim for automatic WhatsApp idle rollover."""
from datetime import datetime, timezone


def idle_reset_reason(entry, *, now=None):
    platform = getattr(getattr(entry, 'platform', None), 'value', getattr(entry, 'platform', None))
    if platform != 'whatsapp' or entry.active_turn_token or entry.resume_pending:
        return None
    updated = entry.updated_at
    if updated.tzinfo is None:
        # Native entries may be naive in the host's local timezone.
        updated = updated.astimezone()
    now = datetime.now(timezone.utc) if now is None else now
    return 'john_idle_1h' if (now - updated).total_seconds() >= 3600 else None


def install_idle_policy():
    from gateway.session_lifecycle import SessionLifecycleMixin
    original = SessionLifecycleMixin._route_reset_reason
    if getattr(original, '_john_hour_policy', False):
        return

    def route_reset_reason(self, entry):
        return original(self, entry) or idle_reset_reason(entry)

    route_reset_reason._john_hour_policy = True
    SessionLifecycleMixin._route_reset_reason = route_reset_reason
