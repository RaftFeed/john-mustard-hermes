"""Single definition of what an automated John worker may change.

The pre-push gate (`native/scripts/self_update_gate.py`) and the pre-flight
check in `john_workflow plan` both read this file, so a plan is rejected for
exactly the reasons the push would be rejected, but before any worker starts.
"""

import re

MAX_FILES = 40  # The gate counts status and path separately: more than 80 entries.

ALLOWED = (r'(?:native/plugins/john(?:_hour)?/[a-z][a-z0-9_]*\.py|native/tests/test_\w+\.py|'
           r'tests/[\w.-]+\.test\.js|dashboard/[\w.-]+\.(?:js|css|html)|'
           r'docs/[\w/-]+\.md|PROJECT_CONTEXT\.md|FEATURES\.md)')

# Gate and workflow engine, owner identity and approval, ingress, locks and release
# tooling stay closed: a worker that could edit them could weaken its own limits.
BLOCKED_PREFIXES = ('native/plugins/john/workflow', 'native/plugins/john/frozen.',
                    'native/plugins/john/identity.', 'native/plugins/john/wa_hooks.',
                    'native/plugins/john/local_machine.', 'native/plugins/john/inbound.',
                    'native/plugins/john/pending_action.', 'native/plugins/john/locks.',
                    'docs/AI_RULES.')

# Core business logic (tool handlers, tool schemas, SQLite access). A plan may name
# these and a worker may change them, but the verified candidate never takes the
# automatic publish path: the owner must still send `setujui <id> <sha>`.
REVIEW_FILES = frozenset({'native/plugins/john/tools.py', 'native/plugins/john/schemas.py',
                          'native/plugins/john/store.py'})

NEW_TEST = re.compile(r'native/tests/test_\w+\.py|tests/[\w.-]+\.test\.js')


def review_reason(path, root=None):
    """Return why `path` needs separate owner review, or None if a worker may change it."""
    from .frozen import is_frozen
    if (not isinstance(path, str) or not path or path != path.strip() or path.startswith('/')
            or '\\' in path or '..' in path.split('/')):
        return 'path tidak valid (harus relatif ke root repo, pakai /)'
    if is_frozen(path):
        return 'file frozen milik owner'
    if path.startswith(BLOCKED_PREFIXES):
        return 'kode inti/keamanan, wajib review terpisah'
    if not re.fullmatch(ALLOWED, path):
        return 'di luar allowlist worker (scripts, host, skills, CI, config, dll)'
    if root is not None and NEW_TEST.fullmatch(path) and (root / path).exists():
        return 'tes yang sudah ada tidak boleh diubah; buat file tes baru'
    return None


def review_paths(paths):
    """Planned or changed files that always need the owner's approval of the exact candidate."""
    return sorted({p for p in paths if p in REVIEW_FILES})


def check_scope(paths, root=None):
    """Validate a planned file list. Returns a list of {'path', 'reason'} problems."""
    if not paths:
        return [{'path': '', 'reason': 'scope kosong'}]
    problems = [{'path': p if isinstance(p, str) else '?', 'reason': r}
                for p in paths if (r := review_reason(p, root))]
    if len(set(paths)) > MAX_FILES:
        problems.append({'path': '', 'reason': f'lebih dari {MAX_FILES} file'})
    return problems
