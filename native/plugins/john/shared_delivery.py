"""Outbound-only use of the primary WhatsApp bridge by the routed owner.

Never enables an owner connector or changes process environment/config files.
The exact primary route AND current owner aliases must authorize every target.
"""

from copy import copy
from functools import wraps


def primary_whatsapp_config(chat_id):
    from hermes_constants import (get_hermes_home, get_default_hermes_root,
                                 set_hermes_home_override, reset_hermes_home_override)
    from agent.secret_scope import get_secret
    from gateway.config import Platform, load_gateway_config
    from cron.scheduler_preflight import _primary_profile_routes_for_current_home
    from .identity import owner_aliases, read_profile_env

    home = get_hermes_home().resolve()
    primary = get_default_hermes_root().resolve()
    if home != primary / 'profiles/owner':
        return None
    configured_owner_ids = (get_secret('JOHN_OWNER_IDS', '') or '').strip()
    if not configured_owner_ids:
        configured_owner_ids = (read_profile_env(home).get('JOHN_OWNER_IDS', '') or '').strip()
    if not configured_owner_ids:
        return None
    try:
        allowed_owner_aliases = owner_aliases(configured_owner_ids)
    except (PermissionError, ValueError):
        return None
    if chat_id not in allowed_owner_aliases:
        return None
    routes = _primary_profile_routes_for_current_home()
    if not any(route.platform == 'whatsapp' and route.chat_id and
               route.matches('whatsapp', chat_id=chat_id) for route in routes):
        return None
    token = set_hermes_home_override(primary)
    try:
        config = load_gateway_config().platforms.get(Platform.WHATSAPP)
    finally:
        reset_hermes_home_override(token)
    # Only the already provisioned local bridge; never another bot/endpoint.
    if config and config.enabled and config.extra.get('bridge_port') == 3010:
        return config
    return None


def install():
    """Install once per interpreter, including restart-safe cron workers."""
    from cron import scheduler_delivery
    from tools import send_message_tool
    from gateway.config import Platform

    original = scheduler_delivery._resolve_target_transport
    if getattr(original, '_john_shared_delivery', False):
        return

    @wraps(original)
    def resolve(job, platform, platform_name, target, adapters, config):
        own = config.platforms.get(platform)
        if platform == Platform.WHATSAPP and (not own or not own.enabled):
            shared = primary_whatsapp_config(str(target.get('chat_id') or ''))
            if shared is not None:
                config = copy(config)
                config.platforms = {**config.platforms, platform: shared}
        return original(job, platform, platform_name, target, adapters, config)

    resolve._john_shared_delivery = True
    scheduler_delivery._resolve_target_transport = resolve

    original_send = send_message_tool._handle_send

    @wraps(original_send)
    def send(args):
        target = args.get('target', '')
        shared = (primary_whatsapp_config(target.removeprefix('whatsapp:'))
                  if target.startswith('whatsapp:') else None)
        if shared is None:
            return original_send(args)
        # Reuse the native sender, including validation, redaction and receipts.
        # Its config gate runs before transport selection, even for a live bridge.
        from hermes_constants import (get_default_hermes_root, set_hermes_home_override,
                                     reset_hermes_home_override)
        token = set_hermes_home_override(get_default_hermes_root())
        try:
            return original_send(args)
        finally:
            reset_hermes_home_override(token)

    send_message_tool._handle_send = send
