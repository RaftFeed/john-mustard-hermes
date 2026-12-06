"""Patch the live WhatsAppAdapter regardless of Hermes plugin module namespace or load order."""

import inspect
import sys
import threading

_LOCK = threading.RLock()
_PATCHERS = []


def _is_whatsapp_adapter_class(cls):
    return inspect.isclass(cls) and (
        hasattr(cls, '_build_message_event') or hasattr(cls, '_post_bridge_message')
    )


def _apply_to_target(cls, mod, patcher):
    if not _is_whatsapp_adapter_class(cls):
        return False
    target_mod = mod if mod is not None else sys.modules.get(getattr(cls, '__module__', ''))
    patcher(cls, target_mod)
    return True


def _apply_all_to_entry(entry, patchers):
    if entry is None:
        return
    cls = getattr(entry, 'adapter_factory', None)
    mod = sys.modules.get(getattr(cls, '__module__', '')) if cls is not None else None
    for patcher in patchers:
        _apply_to_target(cls, mod, patcher)
    patched_standalone = getattr(mod, '_standalone_send', None) if mod is not None else None
    current_standalone = getattr(entry, 'standalone_sender_fn', None)
    if (
        callable(patched_standalone)
        and getattr(patched_standalone, '_john_outbound_mentions', False)
        and current_standalone is not patched_standalone
    ):
        try:
            entry.standalone_sender_fn = patched_standalone
        except (AttributeError, TypeError):
            pass


def _scan_sys_modules(patchers):
    for mod in list(sys.modules.values()):
        if mod is None:
            continue
        try:
            mod_dict = vars(mod)
        except TypeError:
            continue
        cls = mod_dict.get('WhatsAppAdapter')
        if not _is_whatsapp_adapter_class(cls):
            continue
        for patcher in patchers:
            _apply_to_target(cls, mod, patcher)


def _hook_platform_registry():
    try:
        from gateway.platform_registry import platform_registry
    except ImportError:
        return

    with _LOCK:
        patchers = list(_PATCHERS)

    entries_to_patch = []
    snap = getattr(platform_registry, 'snapshot_registration', None)
    if callable(snap):
        scopes = [None]
        scope_fn = getattr(platform_registry, 'current_scope_key', None)
        if callable(scope_fn):
            try:
                cur_scope = scope_fn()
                if cur_scope is not None:
                    scopes.append(cur_scope)
            except Exception:
                pass
        for scope in scopes:
            try:
                entry, _ = snap('whatsapp', scope=scope)
                if entry is not None and entry not in entries_to_patch:
                    entries_to_patch.append(entry)
            except Exception:
                pass
    else:
        try:
            entry = (getattr(platform_registry, '_entries', None) or {}).get('whatsapp')
            if entry is not None:
                entries_to_patch.append(entry)
        except Exception:
            pass
    for entry in entries_to_patch:
        _apply_all_to_entry(entry, patchers)

    orig_register = getattr(platform_registry, 'register', None)
    if callable(orig_register) and not getattr(orig_register, '_john_wa_hooks', False):
        def hooked_register(reg_entry, *args, **kwargs):
            result = orig_register(reg_entry, *args, **kwargs)
            if getattr(reg_entry, 'name', '') == 'whatsapp':
                with _LOCK:
                    current = list(_PATCHERS)
                _apply_all_to_entry(reg_entry, current)
            return result

        hooked_register._john_wa_hooks = True
        try:
            platform_registry.register = hooked_register
        except (AttributeError, TypeError):
            pass

    orig_create = getattr(platform_registry, 'create_adapter', None)
    if callable(orig_create) and not getattr(orig_create, '_john_wa_hooks', False):
        def hooked_create(name, config, *args, **kwargs):
            adapter = orig_create(name, config, *args, **kwargs)
            if name == 'whatsapp' and adapter is not None:
                cls = type(adapter)
                mod = sys.modules.get(getattr(cls, '__module__', ''))
                with _LOCK:
                    current = list(_PATCHERS)
                for patcher in current:
                    _apply_to_target(cls, mod, patcher)
                try:
                    entry = (getattr(platform_registry, '_entries', None) or {}).get('whatsapp')
                    if entry is not None:
                        _apply_all_to_entry(entry, current)
                except Exception:
                    pass
            return adapter

        hooked_create._john_wa_hooks = True
        try:
            platform_registry.create_adapter = hooked_create
        except (AttributeError, TypeError):
            pass


def register_whatsapp_adapter_patch(patcher):
    """Register *patcher(cls, mod)* and apply it to any live or future WhatsAppAdapter."""
    with _LOCK:
        if patcher not in _PATCHERS:
            _PATCHERS.append(patcher)
        patchers = [patcher]
    _scan_sys_modules(patchers)
    _hook_platform_registry()


def clear_hooks():
    """Reset registered adapter patchers (used by tests)."""
    with _LOCK:
        _PATCHERS.clear()
