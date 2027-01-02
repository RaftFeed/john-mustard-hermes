"""Shared secret/PII scanner and redactor (Python stdlib only).

Used by:
- ``native/scripts/self_update_gate.py`` (pre-push secret gate)
- ``native/scripts/laptop.py`` (redacts what the owner's laptop returns)

Modeled on the local ``brain`` skill ``secret_scan.py`` patterns.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

TEXT_SKIP_DIRS = frozenset({'.git', '__pycache__', 'node_modules', '.venv', 'venv'})
BINARY_EXTS = frozenset({
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.pdf',
    '.db', '.sqlite', '.sqlite3', '.zip', '.tar', '.gz', '.exe', '.dll',
    '.mp4', '.mp3', '.wav', '.ogg', '.webm',
})
MAX_BYTES = 1_000_000

CONFIG_FILE_RE = re.compile(
    r'^(\.env.*|Dockerfile.*|.*\.(sh|bash|zsh|ini|cfg|conf|toml|properties|ya?ml))$',
    re.IGNORECASE,
)
RISKY_FILE_RE = re.compile(
    r'^(\.env(\.(?!example$|sample$|template$).+)?|id_rsa|id_ed25519|id_ecdsa'
    r'|credentials(\.json)?|.*\.(pem|p12|pfx|key|keystore|tfstate))$',
    re.IGNORECASE,
)
# Start names only at the edge of a word run. Starting inside one made long lines quadratic.
CONFIG_SECRET_RE = re.compile(
    r'(?<![\w.-])([\w.-]*(?:api[_-]?key|apikey|secret|token|passw(?:or)?d)[\w.-]*\s*[:=]\s*)'
    r'(?!\$|\{\{|\[REDACTED:)(?![^\s]*(?:your|xxx|example|changeme|placeholder|<))[^\s"\'#]{12,}',
    re.IGNORECASE,
)

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('github_token', re.compile(r'\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b')),
    ('openai_anthropic_key', re.compile(r'\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b')),
    ('elevenlabs_key', re.compile(r'\bsk_[A-Za-z0-9]{20,}\b')),
    ('modal_token', re.compile(r'\b(?:ak|as)-[A-Za-z0-9]{16,}\b')),
    ('google_api_key', re.compile(r'\bAIza[0-9A-Za-z_-]{20,}\b')),
    ('aws_key', re.compile(r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b')),
    ('slack_token', re.compile(r'\bxox[abprs]-[A-Za-z0-9-]{10,}\b')),
    ('stripe_live_key', re.compile(r'\b[rs]k_live_[A-Za-z0-9]{20,}\b')),
    ('npm_token', re.compile(r'\bnpm_[A-Za-z0-9]{36}\b')),
    ('hf_token', re.compile(r'\bhf_[A-Za-z0-9]{20,}\b')),
    ('supabase_token', re.compile(r'\bsbp_[A-Za-z0-9]{20,}\b')),
    ('gitlab_token', re.compile(r'\bglpat-[A-Za-z0-9_-]{20,}\b')),
    ('pypi_token', re.compile(r'\bpypi-[A-Za-z0-9_-]{20,}\b')),
    ('bearer_token', re.compile(r'\bBearer\s+[A-Za-z0-9._+/=-]{20,}')),
    ('private_key', re.compile(r'-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----')),
    ('credential_url', re.compile(r'[a-zA-Z][a-zA-Z0-9+.-]{0,30}://[^/\s:@]+:[^/\s@]+@[^\s]+')),
    ('jwt_token', re.compile(r'\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b')),
    (
        'generic_secret',
        re.compile(
            r'(?:[^\w.-]|(?<![\w.-]))[\w.-]*(?:api[_-]?key|apikey|secret|token|passw(?:or)?d|client[_-]?secret)'
            r'["\']?\s*[:=]\s*["\'][^"\'\s]{12,}["\']',
            re.IGNORECASE,
        ),
    ),
)

_SAFE_PLACEHOLDER_RE = re.compile(
    r'(?:your[_-]?|example|changeme|placeholder|dummy|fixture|REDACTED|<[^>]+>)',
    re.IGNORECASE,
)


def is_risky_filename(name: str) -> bool:
    """Return True when *name* (basename or relative path) looks like a secret/key file."""
    basename = Path(str(name or '')).name
    return bool(basename and RISKY_FILE_RE.match(basename))


def redact_text(text: str) -> str:
    """Replace sensitive tokens, credential URLs, and unquoted key/secret assignments."""
    if not text:
        return text
    out = str(text)
    for kind, pattern in SECRET_PATTERNS:
        out = pattern.sub(f'[REDACTED:{kind}]', out)
    out = CONFIG_SECRET_RE.sub(r'\1[REDACTED:config_secret]', out)
    return out


def public_endpoint(literal):
    """Recognize a whole quoted endpoint, never a URL prefix or substring."""
    match = re.search(r"""(['"])(https://[^'"\s]+)\1$""", literal)
    if not match:
        return False
    value = match[2]
    # Only short readable DNS labels and endpoint segments. No userinfo,
    # ports, escapes, signed queries, fragments or opaque path tokens.
    if len(value) > 256 or any(c in value for c in '?#'):
        return False
    try:
        url = urlsplit(value)
    except ValueError:
        return False
    return bool(re.fullmatch(r'(?:[a-z](?:[a-z0-9-]{0,14}[a-z0-9])?\.)+[a-z]{2,10}', url.netloc)
                and re.fullmatch(r'(?:/[a-z][a-z_-]{0,10}|/v[0-9]{1,2})*/?', url.path)
                and not re.search(r'/(?:token|key|secret|password|webhook)/[^/]', url.path))


def scan_text(text: str, *, is_config: bool = False, file: str = '') -> list[dict[str, object]]:
    """Scan UTF-8 text lines for secret patterns without returning raw matched values."""
    findings: list[dict[str, object]] = []
    if not text or '\0' in text:
        return findings
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        for kind, pattern in SECRET_PATTERNS:
            for match in pattern.finditer(line):
                if kind == 'generic_secret':
                    literal = match[0]
                    if public_endpoint(literal) or ('://' not in literal and _SAFE_PLACEHOLDER_RE.search(literal)):
                        continue
                findings.append({'kind': kind, 'file': file, 'line': lineno})
                break
        if is_config and CONFIG_SECRET_RE.search(line):
            findings.append({'kind': 'config_secret', 'file': file, 'line': lineno})
    return findings


def scan_path(target: Path) -> list[dict[str, object]]:
    """Scan a file or directory for secrets and risky files."""
    target = Path(target)
    findings: list[dict[str, object]] = []
    is_dir = target.is_dir()
    files = [target] if target.is_file() else sorted(target.rglob('*'))

    for path in files:
        if path.is_symlink():
            continue
        rel_parts = path.relative_to(target).parts if is_dir else (path.name,)
        if any(part in TEXT_SKIP_DIRS for part in rel_parts):
            continue
        if path.is_dir():
            continue
        label = '/'.join(rel_parts)
        if is_risky_filename(path.name):
            kind = 'env_file' if path.name.startswith('.env') else 'risky_file'
            findings.append({'kind': kind, 'file': label, 'line': 0})
            if path.name.startswith('.env'):
                continue
        if path.suffix.lower() in BINARY_EXTS:
            continue
        try:
            if path.stat().st_size > MAX_BYTES:
                findings.append({'kind': 'large_file_skipped', 'file': label, 'line': 0, 'warn': True})
                continue
            content = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        findings.extend(scan_text(content, is_config=bool(CONFIG_FILE_RE.match(path.name)), file=label))
    return findings


def _scan_git_diff(repo_dir: Path, diff_args: list[str], name_args: list[str]) -> list[dict[str, object]]:
    findings: list[dict[str, object]] = []
    names_raw = subprocess.check_output(
        ['git', '-C', str(repo_dir), 'diff', '--no-renames', '--name-status', '-z', *name_args],
        timeout=30,
    ).decode('utf-8', errors='replace')
    tokens = [t for t in names_raw.split('\0') if t]
    for status, rel in zip(tokens[::2], tokens[1::2]):
        if status == 'D':
            continue
        if is_risky_filename(rel):
            kind = 'env_file' if Path(rel).name.startswith('.env') else 'risky_file'
            findings.append({'kind': kind, 'file': rel, 'line': 0})

    patch = subprocess.check_output(
        ['git', '-C', str(repo_dir), 'diff', '--no-color', '-U0', *diff_args],
        timeout=30,
    ).decode('utf-8', errors='replace')
    current_file = ''
    current_is_config = False
    current_line = 0
    for line in patch.splitlines():
        if line.startswith('+++ b/'):
            current_file = line[6:]
            current_is_config = bool(CONFIG_FILE_RE.match(Path(current_file).name))
            current_line = 0
            continue
        if line.startswith('@@ '):
            match = re.search(r'\+(\d+)', line)
            current_line = int(match.group(1)) if match else 0
            continue
        if line.startswith('+') and not line.startswith('+++'):
            added = line[1:]
            for item in scan_text(added, is_config=current_is_config, file=current_file):
                findings.append({**item, 'line': current_line})
            current_line += 1
    return findings


def scan_git_range(repo_dir: Path, base_ref: str, head_ref: str = 'HEAD') -> list[dict[str, object]]:
    """Scan added/modified files and added diff lines in ``base_ref..head_ref``."""
    repo_dir = Path(repo_dir)
    spec = f'{base_ref}..{head_ref}'
    return _scan_git_diff(repo_dir, [spec], [spec])


def scan_git_staged(repo_dir: Path) -> list[dict[str, object]]:
    """Scan staged files and added lines in the Git index."""
    repo_dir = Path(repo_dir)
    return _scan_git_diff(repo_dir, ['--cached'], ['--cached'])


def blocking_findings(findings: list[dict[str, object]]) -> list[dict[str, object]]:
    """Filter out informational warnings (e.g. skipped large files)."""
    return [f for f in findings if not f.get('warn')]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Scan files or Git diffs for leaked secrets.')
    parser.add_argument('target', nargs='?', help='File or directory to scan')
    parser.add_argument('--staged', help='Scan staged diff of the given Git repository')
    parser.add_argument('--range', nargs=2, metavar=('BASE', 'HEAD'), help='Scan Git range inside target repo')
    args = parser.parse_args(argv)

    if args.staged:
        findings = scan_git_staged(Path(args.staged))
    elif args.range:
        repo = Path(args.target or '.')
        findings = scan_git_range(repo, args.range[0], args.range[1])
    elif args.target:
        findings = scan_path(Path(args.target))
    else:
        parser.error('Provide a target path or --staged <repo>.')
        return 2

    blocking = blocking_findings(findings)
    print(json.dumps({'ok': not blocking, 'findings': findings}, ensure_ascii=False))
    return 1 if blocking else 0


if __name__ == '__main__':
    sys.exit(main())
