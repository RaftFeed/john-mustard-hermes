"""Single definition of what an automated John worker may change.

The pre-push gate (`native/scripts/self_update_gate.py`) and the pre-flight
check in `john_workflow plan` both read this file, so a plan is rejected for
exactly the reasons the push would be rejected, but before any worker starts.
"""

import re

MAX_FILES = 40  # The gate counts status and path separately: more than 80 entries.

ALLOWED = (r'(?:native/plugins/john(?:_hour)?/[a-z][a-z0-9_]*\.py|'
           r'native/tests/test_\w+\.py|tests/[\w.-]+\.test\.js|'
           r'dashboard/[\w.-]+\.(?:js|css|html)|'
           r'docs/[\w/-]+\.md|PROJECT_CONTEXT\.md|FEATURES\.md|'
           r'skills/(?:[a-z0-9][a-z0-9_-]*\.md|[a-z0-9][a-z0-9_-]*/(?:[a-zA-Z0-9_.-]+/)*[a-zA-Z0-9_.-]+)|'
           r'native/personal_wa/(?:[a-zA-Z0-9_.-]+/)*[a-zA-Z0-9_.-]+|'
           r'native/model_tiers\.json|'
           r'native/scripts/bridge_resilience\.py|'
           r'native/host/HEARTBEAT\.md|'
           r'native/scripts/pair_[a-z0-9_]+\.py)')

# Gate and workflow engine, owner identity and approval, ingress, locks, router/
# self-update skills and release tooling stay closed: a worker that could edit
# them could weaken its own limits.
BLOCKED_PREFIXES = ('native/plugins/john/workflow', 'native/plugins/john/frozen.',
                    'native/plugins/john/identity.', 'native/plugins/john/wa_hooks.',
                    'native/plugins/john/permission_gate.', 'native/plugins/john/inbound.',
                    'native/plugins/john/pending_action.', 'native/plugins/john/locks.',
                    'docs/AI_RULES.', 'skills/john-self-update/', 'skills/john-self-update.',
                    'skills/john-coding-router/', 'skills/john-coding-router.')

# Tier 2: plans may name these and workers may change them, but the verified
# candidate never takes the automatic publish path after `acc`: the owner must
# always send `setujui <id> <sha12>`.
REVIEW_FILES = frozenset({
    'native/plugins/john/tools.py',
    'native/plugins/john/schemas.py',
    'native/plugins/john/store.py',
    'native/model_tiers.json',
    'native/scripts/bridge_resilience.py',
    'native/host/HEARTBEAT.md',
})

REVIEW_PREFIXES = ('skills/', 'native/personal_wa/', 'native/scripts/pair_')

NEW_TEST = re.compile(r'native/tests/test_\w+\.py|tests/[\w.-]+\.test\.js')


def is_test_path(path):
    return isinstance(path, str) and bool(NEW_TEST.fullmatch(path))


def review_reason(path, root=None):
    """Return why `path` is hard-blocked, or None if a worker may plan/change it."""
    from .frozen import is_frozen
    if (not isinstance(path, str) or not path or path != path.strip() or path.startswith('/')
            or '\\' in path or any(part in {'', '.', '..'} or part.startswith('.') for part in path.split('/'))):
        return 'path tidak valid (harus relatif ke root repo, pakai /)'
    if is_frozen(path):
        return 'file frozen milik owner'
    if path.startswith(BLOCKED_PREFIXES):
        return 'kode inti/keamanan, wajib review terpisah'
    if not re.fullmatch(ALLOWED, path):
        return 'di luar allowlist worker (scripts, host, worker_skills, CI, config, dll)'
    return None


def is_review_path(path, root=None):
    """True when `path` is allowed in Tier 2 and always requires owner `setujui`."""
    if review_reason(path, root=None) is not None:
        return False
    if path in REVIEW_FILES or path.startswith(REVIEW_PREFIXES):
        return True
    if root is not None and is_test_path(path) and (root / path).exists():
        return True
    return False


def review_paths(paths, root=None):
    """Planned or changed files that always need the owner's `setujui` of the exact candidate."""
    return sorted({p for p in paths if is_review_path(p, root)})


def low_risk_diff(paths):
    """Only allow known presentation and documentation paths for immediate retry."""
    sensitive = re.compile(r'auth|credential|key|secret|token|permission|gate|frozen|deploy|workflow|security|policy|identity|password|login', re.I)
    return bool(paths) and all(
        not review_reason(path) and not sensitive.search(path)
        and (path in {'PROJECT_CONTEXT.md', 'FEATURES.md'} or path.startswith('docs/')
             or (path.startswith('dashboard/') and path.endswith(('.css', '.html'))))
        for path in paths)


def autonomous_reason(path):
    """Repository content only. Reject Git metadata and ambiguous aliases."""
    from .frozen import is_frozen
    if (not isinstance(path, str) or not path or path != path.strip()
            or any(ord(c) < 32 or c in '\\:' for c in path)
            or any(part.casefold() in {'', '.', '..', '.git'} or part.endswith((' ', '.'))
                   for part in path.split('/'))):
        return 'path repo tidak valid'
    if is_frozen(path):
        return 'file frozen milik owner'
    return None


def check_scope(paths, root=None, *, autonomous=False):
    """Validate a planned file list. Returns a list of {'path', 'reason'} problems."""
    if not paths:
        return [{'path': '', 'reason': 'scope kosong'}]
    problems = [{'path': p if isinstance(p, str) else '?', 'reason': r}
                for p in paths if (r := (autonomous_reason(p) if autonomous else review_reason(p, root)))]
    if not autonomous and len(set(paths)) > MAX_FILES:
        problems.append({'path': '', 'reason': f'lebih dari {MAX_FILES} file'})
    return problems
