"""Boundary validation and repo keying for external VPS repositories (Route B)."""

import hashlib
import os
from pathlib import Path
import re
import subprocess


_HARD_DENY_POSIX = ('/', '/etc', '/usr', '/var', '/root', '/bin', '/sbin')
_DEFAULT_ROOT_NAMES = ('projects', 'repos', 'workspace', 'work', 'apps')
_JOHN_REPO_MARKER = 'raftfeed/john-mustard-hermes'

_FORBIDDEN_TEST_CMD_PATTERNS = (
    re.compile(r'\brm\s+-[a-z]*r[a-z]*f[a-z]*\s+/(?:\s|$)', re.I),
    re.compile(r'\brm\s+-[a-z]*f[a-z]*r[a-z]*\s+/(?:\s|$)', re.I),
    re.compile(r'\brm\b.*--no-preserve-root', re.I),
    re.compile(r'(?:^|[;&|`(]\s*)sudo\s+', re.I),
    re.compile(r'\bgit\s+push\b', re.I),
    re.compile(r'\bsystemctl\b', re.I),
    re.compile(r'\bcurl\b[^|]*\|\s*(?:ba|da|z|k)?sh\b', re.I),
    re.compile(r'\bwget\b[^|]*\|\s*(?:ba|da|z|k)?sh\b', re.I),
)


def _is_posix_system_path(path_str):
    norm = str(path_str or '').replace('\\', '/').rstrip('/') or '/'
    if norm == '/':
        return True
    for prefix in _HARD_DENY_POSIX[1:]:
        if norm == prefix or norm.startswith(prefix + '/'):
            return True
    return False


def _parse_origin_from_config(config_file):
    if not config_file or not config_file.is_file():
        return ''
    try:
        in_origin = False
        for line in config_file.read_text(encoding='utf-8', errors='replace').splitlines():
            stripped = line.strip()
            if stripped.startswith('['):
                in_origin = stripped.lower() == '[remote "origin"]'
            elif in_origin and stripped.lower().startswith('url'):
                _, _, value = stripped.partition('=')
                if value.strip():
                    return value.strip()
    except OSError:
        pass
    return ''


def _read_git_origin(repo_dir):
    try:
        res = subprocess.run(
            ['git', '-C', str(repo_dir), 'config', '--get', 'remote.origin.url'],
            capture_output=True, text=True, timeout=5,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    for candidate in (repo_dir, *repo_dir.parents):
        git_entry = candidate / '.git'
        if not git_entry.exists():
            continue
        if git_entry.is_dir():
            origin = _parse_origin_from_config(git_entry / 'config')
            if origin:
                return origin
        elif git_entry.is_file():
            try:
                first_line = git_entry.read_text(encoding='utf-8', errors='replace').splitlines()[0].strip()
            except (OSError, IndexError):
                continue
            if first_line.lower().startswith('gitdir:'):
                raw_gitdir = first_line.split(':', 1)[1].strip()
                if raw_gitdir:
                    gitdir = Path(raw_gitdir)
                    if not gitdir.is_absolute():
                        gitdir = (candidate / gitdir).resolve()
                    origin = _parse_origin_from_config(gitdir / 'config')
                    if origin:
                        return origin
                    commondir_file = gitdir / 'commondir'
                    if commondir_file.is_file():
                        try:
                            raw_common = commondir_file.read_text(encoding='utf-8', errors='replace').strip()
                            if raw_common:
                                common = Path(raw_common)
                                if not common.is_absolute():
                                    common = (gitdir / common).resolve()
                                origin = _parse_origin_from_config(common / 'config')
                                if origin:
                                    return origin
                        except OSError:
                            pass
    return ''


def _discover_install_roots(home=None, install_root=None):
    roots = []
    if install_root is not None and str(install_root).strip():
        try:
            roots.append(Path(install_root).expanduser().resolve())
        except OSError:
            pass
    for parent in Path(__file__).resolve().parents:
        try:
            if (parent / 'launchers/receive-deploy-python').is_file() or (parent / 'hermes-source').is_dir():
                roots.append(parent)
        except OSError:
            continue
    home_candidates = (home,) if home is not None else (os.environ.get('HERMES_HOME', ''),)
    for extra_home in home_candidates:
        if extra_home is None or not str(extra_home).strip():
            continue
        try:
            hp = Path(extra_home).expanduser().resolve()
        except OSError:
            continue
        if hp.name == 'owner' and hp.parent.name == 'profiles' and len(hp.parents) >= 3:
            roots.append(hp.parents[2])
        elif hp.name == 'home' and hp.parent != hp:
            try:
                if (hp.parent / 'launchers/receive-deploy-python').is_file() or (hp.parent / 'hermes-source').is_dir():
                    roots.append(hp.parent)
            except OSError:
                pass
    deduped = []
    seen = set()
    for root in roots:
        if root == root.parent or _is_posix_system_path(root.as_posix()):
            continue
        key = str(root)
        if key not in seen:
            seen.add(key)
            deduped.append(root)
    return deduped


def _default_allowed_roots(host_home):
    env_roots = os.environ.get('JOHN_VPS_REPOS_ROOTS', '').strip()
    if env_roots:
        return [part.strip() for part in env_roots.split(os.pathsep) if part.strip()]
    return [host_home / name for name in _DEFAULT_ROOT_NAMES]


def validate_vps_repo(repo_path, *, home=None, allowed_roots=None, install_root=None) -> Path:
    """Strictly validate an external VPS repository path against deny-list and allowed roots."""
    if not isinstance(repo_path, str) or not repo_path.strip():
        raise ValueError('Path repositori VPS wajib diisi.')
    raw_str = repo_path.strip()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_str):
        raise ValueError('Path repositori VPS mengandung karakter tidak valid.')
    if _is_posix_system_path(raw_str):
        raise ValueError('Direktori sistem dilarang untuk vps_repo.')

    raw_path = Path(raw_str).expanduser()
    try:
        resolved = raw_path.resolve(strict=True)
    except OSError as err:
        raise ValueError('Direktori repositori VPS tidak ditemukan.') from err
    if not resolved.is_dir():
        raise ValueError('Path repositori VPS harus berupa direktori.')
    if resolved == resolved.parent or _is_posix_system_path(resolved.as_posix()):
        raise ValueError('Direktori root/sistem dilarang untuk vps_repo.')

    host_home = Path.home().resolve()
    sensitive_dirs = [
        (host_home / '.ssh').resolve(),
        (host_home / '.codex').resolve(),
        (host_home / '.gemini').resolve(),
        Path(__file__).resolve().parents[3],
    ]
    home_candidates = (home,) if home is not None else (os.environ.get('HERMES_HOME', ''),)
    for extra in home_candidates:
        if extra is not None and str(extra).strip():
            try:
                sensitive_dirs.append(Path(extra).expanduser().resolve())
            except OSError:
                pass
    sensitive_dirs.extend(_discover_install_roots(home=home, install_root=install_root))

    for denied in sensitive_dirs:
        if resolved == denied or resolved.is_relative_to(denied) or denied.is_relative_to(resolved):
            raise ValueError('Direktori sensitif, HERMES_HOME, atau instalasi John dilarang untuk vps_repo.')

    origin = _read_git_origin(resolved)
    if origin and _JOHN_REPO_MARKER in origin.lower():
        raise ValueError("Repositori John Mustard harus memakai repo_mode='john_self', bukan 'vps_repo'.")

    raw_roots = list(allowed_roots) if allowed_roots is not None else _default_allowed_roots(host_home)
    resolved_roots = []
    for entry in raw_roots:
        if entry is None or not str(entry).strip():
            continue
        try:
            root_path = Path(entry).expanduser().resolve()
        except OSError:
            continue
        if root_path == root_path.parent or _is_posix_system_path(root_path.as_posix()):
            continue
        resolved_roots.append(root_path)

    if not resolved_roots or not any(resolved == root or resolved.is_relative_to(root) for root in resolved_roots):
        raise ValueError('Path repositori berada di luar direktori workspace VPS yang diizinkan.')

    return resolved


def repo_key_for(repo_mode, repo_path='') -> str:
    """Compute canonical per-repository serialization key."""
    if repo_mode == 'john_self':
        return 'john_self'
    if repo_mode == 'vps_repo':
        if not isinstance(repo_path, str) or not repo_path.strip():
            raise ValueError('repo_path wajib diisi untuk vps_repo.')
        resolved = str(Path(repo_path).expanduser().resolve())
        return 'vps:' + hashlib.sha256(resolved.encode('utf-8')).hexdigest()[:16]
    raise ValueError('repo_mode tidak valid.')


def validate_test_cmd(test_cmd) -> str:
    """Validate optional single-line offline test command for vps_repo jobs."""
    if test_cmd is None or test_cmd == '':
        return ''
    if not isinstance(test_cmd, str):
        raise ValueError('test_cmd harus berupa teks.')
    cmd = test_cmd.strip()
    if not cmd:
        return ''
    if len(cmd) > 300:
        raise ValueError('test_cmd terlalu panjang (maksimal 300 karakter).')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cmd):
        raise ValueError('test_cmd harus satu baris tanpa karakter kontrol.')
    for pattern in _FORBIDDEN_TEST_CMD_PATTERNS:
        if pattern.search(cmd):
            raise ValueError('test_cmd mengandung perintah destruktif atau tidak diizinkan.')
    return cmd
