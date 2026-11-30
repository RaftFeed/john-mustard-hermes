"""FROZEN_FILES enforcement for self-update paths.

Personality (Layer 1), secretary rules (Layer 2) and the deterministic renderer
are frozen: no self-update path may write to them. Extensible layers
(``knowledge/``, ``plugins/_playground/``, ``skills/``) are not frozen.
"""

import posixpath

FROZEN_PATTERNS = frozenset({
    'native/host/PERSONALITY.md',
    'native/host/SECRETARY_RULES.md',
    'native/host/SOUL.md',
    'native/plugins/john/agenda.py',
    'native/plugins/john/jobs.py',
    'native/plugins/john/quick_lists.py',
})

# Backwards-compatible public alias used by self-update wiring.
FROZEN_FILES = FROZEN_PATTERNS

_MARKERS = ('native/host/', 'native/plugins/')

_FROZEN_FOLDED = frozenset(item.casefold() for item in FROZEN_PATTERNS)


def _normalize(path):
    """Normalize a path to a forward-slash repository-relative form."""
    value = posixpath.normpath(str(path).replace('\\', '/'))
    folded = value.casefold()
    for marker in _MARKERS:
        index = folded.find(marker)
        if index >= 0:
            return value[index:]
    return value


def is_frozen(path):
    """Return True when *path* resolves to a frozen file."""
    if path is None:
        return False
    return _normalize(path).casefold() in _FROZEN_FOLDED


def check_write_allowed(path):
    """Raise ``PermissionError`` when *path* is frozen."""
    if is_frozen(path):
        raise PermissionError(
            'File is frozen and cannot be modified by self-update: %s' % path
        )
