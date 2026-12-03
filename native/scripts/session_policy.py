"""Narrow pinned-host compatibility shim for daily WIB WhatsApp session rollover."""
from datetime import datetime, timedelta, timezone

WIB = timezone(timedelta(hours=7))
MIDNIGHT_OVERLAP_SECONDS = 1800


def idle_reset_reason(entry, *, now=None):
    platform = getattr(getattr(entry, 'platform', None), 'value', getattr(entry, 'platform', None))
    if platform != 'whatsapp' or entry.active_turn_token or entry.resume_pending:
        return None
    updated = entry.updated_at
    if updated.tzinfo is None:
        # Native entries may be naive in the host's local timezone.
        updated = updated.astimezone()
    now = datetime.now(timezone.utc) if now is None else now
    updated_wib = updated.astimezone(WIB)
    now_wib = now.astimezone(WIB)
    if updated_wib.date() < now_wib.date() and (now_wib - updated_wib).total_seconds() >= MIDNIGHT_OVERLAP_SECONDS:
        return 'john_daily_reset'
    return None


def install_idle_policy():
    from gateway.session_lifecycle import SessionLifecycleMixin
    original = SessionLifecycleMixin._route_reset_reason
    if getattr(original, '_john_hour_policy', False):
        return

    def route_reset_reason(self, entry):
        return original(self, entry) or idle_reset_reason(entry)

    route_reset_reason._john_hour_policy = True
    SessionLifecycleMixin._route_reset_reason = route_reset_reason
