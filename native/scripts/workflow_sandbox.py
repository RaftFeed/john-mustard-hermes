"""Linux isolation for workflow workers (Codex, Agy, OpenCode) and offline test runs."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import quote


SANDBOX_SKILLS_AGENTS = '/tmp/home/.agents/skills'
SANDBOX_SKILLS_CODEX = '/tmp/home/.codex/skills/john-worker'
SANDBOX_CODEX_HOME = '/var/tmp/john-codex-home'
SANDBOX_AGY_STATE = '/var/tmp/john-agy-state'
# Agy selects a different token store without D-Bus. Start a private session
# inside bwrap so its unified login works without exposing the host bus.
AGY_SESSION = ('/usr/bin/dbus-run-session', '--')

# The sandbox runs from the installed release. Never import policy from the
# worker's writable checkout.
FROZEN_PATHS = (
    'native/host/PERSONALITY.md',
)


def sandbox():
    argv = ['/usr/bin/bwrap', '--die-with-parent', '--new-session', '--unshare-all',
            '--clearenv', '--ro-bind', '/usr', '/usr', '--dev', '/dev', '--proc', '/proc',
            '--tmpfs', '/tmp', '--dir', '/tmp/home', '--setenv', 'HOME', '/tmp/home',
            '--setenv', 'LANG', 'C.UTF-8', '--setenv', 'GIT_TERMINAL_PROMPT', '0']
    for name in ('/bin', '/sbin', '/lib', '/lib64', '/etc/ld.so.cache', '/etc/alternatives',
                 '/etc/ssl/certs', '/etc/passwd', '/etc/group', '/etc/localtime'):
        argv.extend(['--ro-bind-try', name, name])
    return argv


def _worker_skills_dir():
    return Path(__file__).resolve().parents[1] / 'worker_skills'


def resolve_node_dir(exe_path, install_root=None):
    """Derive Node prefix dynamically from executable path, PATH, or install root."""
    candidates = []
    try:
        resolved = Path(exe_path).resolve()
        candidates.extend(resolved.parents)
    except OSError:
        pass
    which_node = shutil.which('node')
    if which_node:
        try:
            candidates.append(Path(which_node).resolve().parents[1])
        except (OSError, IndexError):
            pass
    if install_root is not None:
        install_node = Path(install_root) / 'bin/node'
        if install_node.exists():
            try:
                candidates.append(install_node.resolve().parents[1])
            except (OSError, IndexError):
                pass
    seen = set()
    for directory in candidates:
        if directory == directory.parent or str(directory) in ('/', '/usr'):
            continue
        key = str(directory)
        if key in seen:
            continue
        seen.add(key)
        if (directory / 'bin/node').is_file() or (directory / 'node.exe').is_file():
            return directory
    return None


def _mount_source(root, relative):
    path = root
    for part in ('', *Path(relative).parts):
        path = path / part
        if path.is_symlink():
            raise RuntimeError(f'Refusing symlink in sandbox mount: {path}')
    return path


def _repo_mount(job_mode):
    if job_mode not in ('implement', 'plan-only'):
        raise ValueError('Invalid worker mode.')
    return '--ro-bind' if job_mode == 'plan-only' else '--bind'


def _append_john_checkout(args, work, job_mode='implement'):
    git = _mount_source(work, '.git')
    args.extend([_repo_mount(job_mode), str(work), str(work), '--ro-bind', str(git), str(git)])
    for relative in FROZEN_PATHS:
        path = _mount_source(work, relative)
        if path.is_file():
            args.extend(['--ro-bind', str(path), str(path)])
    args.extend(['--chdir', str(work)])


# Release-owned coding references only. Never bind the live profile or its private skills.
CODING_REFERENCES = (
    'claude-code', 'codebase-inspection', 'codex', 'design-md', 'github', 'hermes-agent',
    'hermes-agent-skill-authoring', 'john-coding-router', 'john-delegate-opencode',
    'john-self-update', 'jupyter-live-kernel', 'node-inspect-debugger', 'opencode',
    'python-debugpy', 'requesting-code-review', 'simplify-code', 'skill-factory',
    'spike', 'systematic-debugging', 'test-driven-development', 'p5js', 'manim-video',
)


def _append_skills_mounts(args, *, include_codex=False):
    skills_dir = _worker_skills_dir()
    for required in ('john-delegate-coding/SKILL.md', 'using-skill.md'):
        if not _mount_source(skills_dir, required).is_file():
            raise RuntimeError(f'Missing required coding guidance: {required}')
    args.extend(['--ro-bind', str(skills_dir), SANDBOX_SKILLS_AGENTS])
    # Separate from both Hermes profiles and the worker's writable checkout.
    library = Path.home() / '.local/share/john-native/private/worker-skills'
    if library.exists():
        if not _mount_source(library, 'INDEX.md').is_file() or (library / 'brain').exists():
            raise RuntimeError('Invalid private worker skill library.')
        args.extend(['--ro-bind', str(library), '/tmp/home/.john-worker-skills'])
    for name in CODING_REFERENCES:
        source = _mount_source(skills_dir.parents[1] / 'skills', name)
        if not _mount_source(source, 'SKILL.md').is_file():
            raise RuntimeError(f'Missing shared coding reference: {name}')
        args.extend(['--ro-bind', str(source), '/tmp/home/.john-coding-skills/' + name])
    if include_codex:
        args.extend(['--ro-bind', str(skills_dir), SANDBOX_SKILLS_CODEX])
        args.extend(['--ro-bind', str(skills_dir), f'{SANDBOX_CODEX_HOME}/skills/john-worker'])


def build_worker_args(work, argv, *, home_dir=None, install_root=None, job_mode='implement'):
    """Build deterministic bwrap command for Codex, Agy, or OpenCode workers."""
    work = Path(work)
    task = work.parent
    host_home = Path(home_dir) if home_dir is not None else Path.home()
    exe_name = Path(argv[0]).name
    python, extra_ro_dirs, hermes_source = _resolve_judge_python_env(install_root)
    if exe_name == 'codex':
        auth = host_home / '.codex/auth.json'
        if not auth.is_file():
            raise RuntimeError('Codex official auth.json unavailable.')
        resolved_exe = str(Path(argv[0]).resolve())
        node_dir = resolve_node_dir(argv[0], install_root=install_root)
        codex_home = task / 'codex-home'
        codex_home.mkdir(parents=True, mode=0o700, exist_ok=True)
        args = sandbox() + ['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
            '--ro-bind', '/etc/hosts', '/etc/hosts',
            '--setenv', 'PATH', _build_judge_path(python, node_dir),
            '--setenv', 'PYTHONDONTWRITEBYTECODE', '1',
            '--setenv', 'CODEX_HOME', SANDBOX_CODEX_HOME,
            '--bind', str(codex_home), SANDBOX_CODEX_HOME,
            '--ro-bind', str(auth), f'{SANDBOX_CODEX_HOME}/auth.json']
        if hermes_source is not None:
            args.extend(['--setenv', 'HERMES_SOURCE', str(hermes_source)])
        if node_dir is not None:
            args.extend(['--ro-bind', str(node_dir), str(node_dir)])
        for directory in extra_ro_dirs:
            if node_dir is None or directory != node_dir:
                args.extend(['--ro-bind', str(directory), str(directory)])
        if node_dir is None or not Path(resolved_exe).is_relative_to(node_dir):
            args.extend(['--ro-bind', resolved_exe, resolved_exe])
        _append_skills_mounts(args, include_codex=True)
        _append_john_checkout(args, work, job_mode)
        for name in ('task.md', 'steering.json'):
            args.extend(['--ro-bind', str(task / name), str(task / name)])
        return args, [resolved_exe, *argv[1:]], task / 'task.md'
    if exe_name == 'agy':
        gemini_dir = host_home / '.gemini'
        if not gemini_dir.is_dir():
            raise RuntimeError('Antigravity official ~/.gemini directory unavailable.')
        resolved_exe = str(Path(argv[0]).resolve())
        node_dir = resolve_node_dir(argv[0], install_root=install_root)
        agy_state = task / 'agy-state'
        (agy_state / 'cache').mkdir(parents=True, mode=0o700, exist_ok=True)
        (agy_state / 'state').mkdir(parents=True, mode=0o700, exist_ok=True)
        agy_gemini = task / 'agy-gemini'
        (agy_gemini / 'antigravity-cli').mkdir(parents=True, mode=0o700, exist_ok=True)
        args = sandbox() + ['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
            '--ro-bind', '/etc/hosts', '/etc/hosts',
            '--setenv', 'PATH', _build_judge_path(python, node_dir),
            '--setenv', 'PYTHONDONTWRITEBYTECODE', '1',
            '--setenv', 'XDG_CACHE_HOME', f'{SANDBOX_AGY_STATE}/cache',
            '--setenv', 'XDG_STATE_HOME', f'{SANDBOX_AGY_STATE}/state',
            '--bind', str(agy_state), SANDBOX_AGY_STATE,
            '--bind', str(agy_gemini), '/tmp/home/.gemini']
        if hermes_source is not None:
            args.extend(['--setenv', 'HERMES_SOURCE', str(hermes_source)])
        for rel in ('antigravity-cli/antigravity-oauth-token-unified', 'antigravity-unified-session',
                    'antigravity-cli/installation_id', 'oauth_creds.json', 'settings.json'):
            src = gemini_dir / rel
            if src.is_file():
                args.extend(['--ro-bind', str(src), f'/tmp/home/.gemini/{rel}'])
        if node_dir is not None:
            args.extend(['--ro-bind', str(node_dir), str(node_dir)])
        for directory in extra_ro_dirs:
            if node_dir is None or directory != node_dir:
                args.extend(['--ro-bind', str(directory), str(directory)])
        if node_dir is None or not Path(resolved_exe).is_relative_to(node_dir):
            args.extend(['--ro-bind', resolved_exe, resolved_exe])
        _append_skills_mounts(args, include_codex=False)
        _append_john_checkout(args, work, job_mode)
        for name in ('task.md', 'steering.json'):
            args.extend(['--ro-bind', str(task / name), str(task / name)])
        return [*args, *AGY_SESSION], [resolved_exe, *argv[1:]], None
    return None, None, None


def _resolve_judge_python_env(install_root):
    """Resolve read-only pinned Python interpreter, sibling workspace, and HERMES_SOURCE."""
    if install_root is None:
        return None, [], None
    root = Path(install_root)
    python = None
    pointer = root / 'launchers/receive-deploy-python'
    if pointer.is_file():
        try:
            candidate = Path(pointer.read_text(encoding='utf-8').strip())
            if candidate.is_file():
                python = candidate
        except OSError:
            python = None
    if python is None:
        fallback = root / 'python'
        if fallback.is_file():
            python = fallback
    ro_dirs = []
    seen = set()

    def _add_dir(directory):
        try:
            if directory == directory.parent or str(directory) in ('/', '/usr'):
                return
            key = str(directory)
            if key not in seen and directory.is_dir():
                seen.add(key)
                ro_dirs.append(directory)
        except (OSError, IndexError):
            pass

    if python is not None:
        if len(python.parents) > 1:
            _add_dir(python.parents[1])
        try:
            resolved_python = python.resolve()
            if len(resolved_python.parents) > 1:
                _add_dir(resolved_python.parents[1])
        except OSError:
            pass
        try:
            workspace = python.parents[2] / 'workspace'
            if python.parents[1].name == 'venv' and (workspace / 'agent/__init__.py').is_file():
                _add_dir(workspace)
        except (OSError, IndexError):
            pass
    source = root / 'hermes-source'
    hermes_source = source if source.is_dir() else None
    if hermes_source is not None:
        _add_dir(hermes_source)
    return python, ro_dirs, hermes_source


def _build_judge_path(python, node_dir):
    entries = []
    for candidate in (
        str(python.parent) if python is not None else '',
        f'{node_dir}/bin' if node_dir is not None else '',
        '/usr/local/bin',
        '/usr/bin',
        '/bin',
    ):
        if candidate and candidate not in entries:
            entries.append(candidate)
    return ':'.join(entries)


def build_judge_args(work, argv, *, home_dir=None, install_root=None, round_num=1):
    """Build read-only bwrap command for a Fresh Zero-Memory Judge worker."""
    round_num = int(round_num)
    if round_num < 1:
        raise ValueError('round_num must be >= 1')
    work = Path(work)
    task = work.parent
    host_home = Path(home_dir) if home_dir is not None else Path.home()
    exe_name = Path(argv[0]).name
    judge_task = task / 'judge-task.md'
    python, extra_ro_dirs, hermes_source = _resolve_judge_python_env(install_root)
    if exe_name == 'codex':
        auth = host_home / '.codex/auth.json'
        if not auth.is_file():
            raise RuntimeError('Codex official auth.json unavailable.')
        resolved_exe = str(Path(argv[0]).resolve())
        node_dir = resolve_node_dir(argv[0], install_root=install_root)
        codex_home = task / f'codex-home-judge-{round_num}'
        codex_home.mkdir(parents=True, mode=0o700, exist_ok=True)
        args = sandbox() + ['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
            '--ro-bind', '/etc/hosts', '/etc/hosts',
            '--setenv', 'PATH', _build_judge_path(python, node_dir),
            '--setenv', 'PYTHONDONTWRITEBYTECODE', '1',
            '--setenv', 'CODEX_HOME', SANDBOX_CODEX_HOME,
            '--bind', str(codex_home), SANDBOX_CODEX_HOME,
            '--ro-bind', str(auth), f'{SANDBOX_CODEX_HOME}/auth.json']
        if hermes_source is not None:
            args.extend(['--setenv', 'HERMES_SOURCE', str(hermes_source)])
        if node_dir is not None:
            args.extend(['--ro-bind', str(node_dir), str(node_dir)])
        for directory in extra_ro_dirs:
            if node_dir is None or directory != node_dir:
                args.extend(['--ro-bind', str(directory), str(directory)])
        if node_dir is None or not Path(resolved_exe).is_relative_to(node_dir):
            args.extend(['--ro-bind', resolved_exe, resolved_exe])
        _append_skills_mounts(args, include_codex=True)
        args.extend(['--ro-bind', str(work), str(work), '--chdir', str(work),
                     '--ro-bind', str(judge_task), str(judge_task)])
        return args, [resolved_exe, *argv[1:]], judge_task
    if exe_name == 'agy':
        gemini_dir = host_home / '.gemini'
        if not gemini_dir.is_dir():
            raise RuntimeError('Antigravity official ~/.gemini directory unavailable.')
        resolved_exe = str(Path(argv[0]).resolve())
        node_dir = resolve_node_dir(argv[0], install_root=install_root)
        agy_state = task / f'agy-state-judge-{round_num}'
        (agy_state / 'cache').mkdir(parents=True, mode=0o700, exist_ok=True)
        (agy_state / 'state').mkdir(parents=True, mode=0o700, exist_ok=True)
        agy_gemini = task / f'agy-gemini-judge-{round_num}'
        (agy_gemini / 'antigravity-cli').mkdir(parents=True, mode=0o700, exist_ok=True)
        args = sandbox() + ['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
            '--ro-bind', '/etc/hosts', '/etc/hosts',
            '--setenv', 'PATH', _build_judge_path(python, node_dir),
            '--setenv', 'PYTHONDONTWRITEBYTECODE', '1',
            '--setenv', 'XDG_CACHE_HOME', f'{SANDBOX_AGY_STATE}/cache',
            '--setenv', 'XDG_STATE_HOME', f'{SANDBOX_AGY_STATE}/state',
            '--bind', str(agy_state), SANDBOX_AGY_STATE,
            '--bind', str(agy_gemini), '/tmp/home/.gemini']
        if hermes_source is not None:
            args.extend(['--setenv', 'HERMES_SOURCE', str(hermes_source)])
        for rel in ('antigravity-cli/antigravity-oauth-token-unified', 'antigravity-unified-session',
                    'antigravity-cli/installation_id', 'oauth_creds.json', 'settings.json'):
            src = gemini_dir / rel
            if src.is_file():
                args.extend(['--ro-bind', str(src), f'/tmp/home/.gemini/{rel}'])
        if node_dir is not None:
            args.extend(['--ro-bind', str(node_dir), str(node_dir)])
        for directory in extra_ro_dirs:
            if node_dir is None or directory != node_dir:
                args.extend(['--ro-bind', str(directory), str(directory)])
        if node_dir is None or not Path(resolved_exe).is_relative_to(node_dir):
            args.extend(['--ro-bind', resolved_exe, resolved_exe])
        _append_skills_mounts(args, include_codex=False)
        args.extend(['--ro-bind', str(work), str(work), '--chdir', str(work),
                     '--ro-bind', str(judge_task), str(judge_task)])
        return [*args, *AGY_SESSION], [resolved_exe, *argv[1:]], None
    raise RuntimeError('Unsupported judge engine: ' + exe_name)


def _discover_install_root():
    script_path = Path(__file__).resolve()
    return next(
        (p for p in script_path.parents
         if (p / 'bin/node').exists()
         or (p / 'hermes-source').is_dir()
         or (p / 'launchers/receive-deploy-python').is_file()),
        None,
    )


def build_vps_worker_args(repo, task_root, argv, *, home_dir=None, install_root=None, job_mode='implement'):
    """Build bwrap command for an external VPS repository implementer worker."""
    repo = Path(repo).resolve()
    task = Path(task_root).resolve()
    host_home = Path(home_dir) if home_dir is not None else Path.home()
    exe_name = Path(argv[0]).name
    python, extra_ro_dirs, hermes_source = _resolve_judge_python_env(install_root)
    if exe_name == 'codex':
        auth = host_home / '.codex/auth.json'
        if not auth.is_file():
            raise RuntimeError('Codex official auth.json unavailable.')
        resolved_exe = str(Path(argv[0]).resolve())
        node_dir = resolve_node_dir(argv[0], install_root=install_root)
        codex_home = task / 'codex-home'
        codex_home.mkdir(parents=True, mode=0o700, exist_ok=True)
        args = sandbox() + ['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
            '--ro-bind', '/etc/hosts', '/etc/hosts',
            '--setenv', 'PATH', _build_judge_path(python, node_dir),
            '--setenv', 'PYTHONDONTWRITEBYTECODE', '1',
            '--setenv', 'CODEX_HOME', SANDBOX_CODEX_HOME,
            '--bind', str(codex_home), SANDBOX_CODEX_HOME,
            '--ro-bind', str(auth), f'{SANDBOX_CODEX_HOME}/auth.json']
        if hermes_source is not None:
            args.extend(['--setenv', 'HERMES_SOURCE', str(hermes_source)])
        if node_dir is not None:
            args.extend(['--ro-bind', str(node_dir), str(node_dir)])
        for directory in extra_ro_dirs:
            if node_dir is None or directory != node_dir:
                args.extend(['--ro-bind', str(directory), str(directory)])
        if node_dir is None or not Path(resolved_exe).is_relative_to(node_dir):
            args.extend(['--ro-bind', resolved_exe, resolved_exe])
        _append_skills_mounts(args, include_codex=True)
        args.extend([_repo_mount(job_mode), str(repo), str(repo)])
        if (repo / '.git').exists():
            args.extend(['--ro-bind', str(repo / '.git'), str(repo / '.git')])
        args.extend(['--chdir', str(repo)])
        for name in ('task.md', 'steering.json'):
            args.extend(['--ro-bind', str(task / name), str(task / name)])
        return args, [resolved_exe, *argv[1:]], task / 'task.md'
    if exe_name == 'agy':
        gemini_dir = host_home / '.gemini'
        if not gemini_dir.is_dir():
            raise RuntimeError('Antigravity official ~/.gemini directory unavailable.')
        resolved_exe = str(Path(argv[0]).resolve())
        node_dir = resolve_node_dir(argv[0], install_root=install_root)
        agy_state = task / 'agy-state'
        (agy_state / 'cache').mkdir(parents=True, mode=0o700, exist_ok=True)
        (agy_state / 'state').mkdir(parents=True, mode=0o700, exist_ok=True)
        agy_gemini = task / 'agy-gemini'
        (agy_gemini / 'antigravity-cli').mkdir(parents=True, mode=0o700, exist_ok=True)
        args = sandbox() + ['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
            '--ro-bind', '/etc/hosts', '/etc/hosts',
            '--setenv', 'PATH', _build_judge_path(python, node_dir),
            '--setenv', 'PYTHONDONTWRITEBYTECODE', '1',
            '--setenv', 'XDG_CACHE_HOME', f'{SANDBOX_AGY_STATE}/cache',
            '--setenv', 'XDG_STATE_HOME', f'{SANDBOX_AGY_STATE}/state',
            '--bind', str(agy_state), SANDBOX_AGY_STATE,
            '--bind', str(agy_gemini), '/tmp/home/.gemini']
        if hermes_source is not None:
            args.extend(['--setenv', 'HERMES_SOURCE', str(hermes_source)])
        for rel in ('antigravity-cli/antigravity-oauth-token-unified', 'antigravity-unified-session',
                    'antigravity-cli/installation_id', 'oauth_creds.json', 'settings.json'):
            src = gemini_dir / rel
            if src.is_file():
                args.extend(['--ro-bind', str(src), f'/tmp/home/.gemini/{rel}'])
        if node_dir is not None:
            args.extend(['--ro-bind', str(node_dir), str(node_dir)])
        for directory in extra_ro_dirs:
            if node_dir is None or directory != node_dir:
                args.extend(['--ro-bind', str(directory), str(directory)])
        if node_dir is None or not Path(resolved_exe).is_relative_to(node_dir):
            args.extend(['--ro-bind', resolved_exe, resolved_exe])
        _append_skills_mounts(args, include_codex=False)
        args.extend([_repo_mount(job_mode), str(repo), str(repo)])
        if (repo / '.git').exists():
            args.extend(['--ro-bind', str(repo / '.git'), str(repo / '.git')])
        args.extend(['--chdir', str(repo)])
        for name in ('task.md', 'steering.json'):
            args.extend(['--ro-bind', str(task / name), str(task / name)])
        return [*args, *AGY_SESSION], [resolved_exe, *argv[1:]], None
    raise RuntimeError('Unsupported VPS worker engine: ' + exe_name)


def build_vps_judge_args(repo, task_root, argv, *, home_dir=None, install_root=None, round_num=1):
    """Build read-only bwrap command for a Fresh Zero-Memory Judge on a VPS repo."""
    round_num = int(round_num)
    if round_num < 1:
        raise ValueError('round_num must be >= 1')
    repo = Path(repo).resolve()
    task = Path(task_root).resolve()
    host_home = Path(home_dir) if home_dir is not None else Path.home()
    exe_name = Path(argv[0]).name
    judge_task = task / 'judge-task.md'
    python, extra_ro_dirs, hermes_source = _resolve_judge_python_env(install_root)
    if exe_name == 'codex':
        auth = host_home / '.codex/auth.json'
        if not auth.is_file():
            raise RuntimeError('Codex official auth.json unavailable.')
        resolved_exe = str(Path(argv[0]).resolve())
        node_dir = resolve_node_dir(argv[0], install_root=install_root)
        codex_home = task / f'codex-home-judge-{round_num}'
        codex_home.mkdir(parents=True, mode=0o700, exist_ok=True)
        args = sandbox() + ['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
            '--ro-bind', '/etc/hosts', '/etc/hosts',
            '--setenv', 'PATH', _build_judge_path(python, node_dir),
            '--setenv', 'PYTHONDONTWRITEBYTECODE', '1',
            '--setenv', 'CODEX_HOME', SANDBOX_CODEX_HOME,
            '--bind', str(codex_home), SANDBOX_CODEX_HOME,
            '--ro-bind', str(auth), f'{SANDBOX_CODEX_HOME}/auth.json']
        if hermes_source is not None:
            args.extend(['--setenv', 'HERMES_SOURCE', str(hermes_source)])
        if node_dir is not None:
            args.extend(['--ro-bind', str(node_dir), str(node_dir)])
        for directory in extra_ro_dirs:
            if node_dir is None or directory != node_dir:
                args.extend(['--ro-bind', str(directory), str(directory)])
        if node_dir is None or not Path(resolved_exe).is_relative_to(node_dir):
            args.extend(['--ro-bind', resolved_exe, resolved_exe])
        _append_skills_mounts(args, include_codex=True)
        args.extend(['--ro-bind', str(repo), str(repo), '--chdir', str(repo),
                     '--ro-bind', str(judge_task), str(judge_task)])
        return args, [resolved_exe, *argv[1:]], judge_task
    if exe_name == 'agy':
        gemini_dir = host_home / '.gemini'
        if not gemini_dir.is_dir():
            raise RuntimeError('Antigravity official ~/.gemini directory unavailable.')
        resolved_exe = str(Path(argv[0]).resolve())
        node_dir = resolve_node_dir(argv[0], install_root=install_root)
        agy_state = task / f'agy-state-judge-{round_num}'
        (agy_state / 'cache').mkdir(parents=True, mode=0o700, exist_ok=True)
        (agy_state / 'state').mkdir(parents=True, mode=0o700, exist_ok=True)
        agy_gemini = task / f'agy-gemini-judge-{round_num}'
        (agy_gemini / 'antigravity-cli').mkdir(parents=True, mode=0o700, exist_ok=True)
        args = sandbox() + ['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
            '--ro-bind', '/etc/hosts', '/etc/hosts',
            '--setenv', 'PATH', _build_judge_path(python, node_dir),
            '--setenv', 'PYTHONDONTWRITEBYTECODE', '1',
            '--setenv', 'XDG_CACHE_HOME', f'{SANDBOX_AGY_STATE}/cache',
            '--setenv', 'XDG_STATE_HOME', f'{SANDBOX_AGY_STATE}/state',
            '--bind', str(agy_state), SANDBOX_AGY_STATE,
            '--bind', str(agy_gemini), '/tmp/home/.gemini']
        if hermes_source is not None:
            args.extend(['--setenv', 'HERMES_SOURCE', str(hermes_source)])
        for rel in ('antigravity-cli/antigravity-oauth-token-unified', 'antigravity-unified-session',
                    'antigravity-cli/installation_id', 'oauth_creds.json', 'settings.json'):
            src = gemini_dir / rel
            if src.is_file():
                args.extend(['--ro-bind', str(src), f'/tmp/home/.gemini/{rel}'])
        if node_dir is not None:
            args.extend(['--ro-bind', str(node_dir), str(node_dir)])
        for directory in extra_ro_dirs:
            if node_dir is None or directory != node_dir:
                args.extend(['--ro-bind', str(directory), str(directory)])
        if node_dir is None or not Path(resolved_exe).is_relative_to(node_dir):
            args.extend(['--ro-bind', resolved_exe, resolved_exe])
        _append_skills_mounts(args, include_codex=False)
        args.extend(['--ro-bind', str(repo), str(repo), '--chdir', str(repo),
                     '--ro-bind', str(judge_task), str(judge_task)])
        return [*args, *AGY_SESSION], [resolved_exe, *argv[1:]], None
    raise RuntimeError('Unsupported VPS judge engine: ' + exe_name)


def build_vps_test_args(repo, home, test_cmd, *, install_root=None):
    """Build offline bwrap command to run a bounded test_cmd inside a VPS repo."""
    repo = Path(repo).resolve()
    home = Path(home).resolve()
    python, extra_ro_dirs, hermes_source = _resolve_judge_python_env(install_root)
    node_dir = resolve_node_dir(shutil.which('node') or 'node', install_root=install_root)
    args = sandbox()
    if node_dir is not None:
        args.extend(['--ro-bind', str(node_dir), str(node_dir)])
    for directory in extra_ro_dirs:
        if node_dir is None or directory != node_dir:
            args.extend(['--ro-bind', str(directory), str(directory)])
    args.extend(['--bind', str(home), str(home), '--bind', str(repo), str(repo)])
    if (repo / '.git').exists():
        args.extend(['--ro-bind', str(repo / '.git'), str(repo / '.git')])
    args.extend([
        '--chdir', str(repo),
        '--setenv', 'PATH', _build_judge_path(python, node_dir),
        '--setenv', 'TMPDIR', str(home),
        '--setenv', 'PYTHONDONTWRITEBYTECODE', '1',
    ])
    if hermes_source is not None:
        args.extend(['--setenv', 'HERMES_SOURCE', str(hermes_source)])
    return [*args, '/bin/sh', '-c', str(test_cmd)]


# Chromium lays pages out at 500 px or wider, so a frame gives the real phone width.
# It must share the page's origin: a cross-origin frame is captured before its scripts run.
_UI_SERVER = '''
import functools, http.server
class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if not self.path.startswith('/__phone?'):
            return super().do_GET()
        body = ('<!doctype html><body style="margin:0;background:#808080"><iframe src="/%s" width="390" '
                'height="844" style="border:0;background:#fff"></iframe>' % self.path[9:]).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.end_headers()
        self.wfile.write(body)
http.server.ThreadingHTTPServer(('127.0.0.1', 8000), functools.partial(Handler, directory='/site')).serve_forever()
'''


def build_ui_shot_args(site, out, pages, install_root):
    """Serve one read-only folder offline and screenshot each page at two sizes."""
    browsers = sorted((Path(install_root) / 'home/tools').glob('chromium-*/chrome-linux/chrome'))
    if not browsers:
        raise RuntimeError('Chromium unavailable.')
    chrome = browsers[-1]
    # Paths travel as arguments, never as shell source.
    script = (
        'chrome=$1 server=$2; shift 2\n'
        'python3 -c "$server" >/dev/null 2>&1 &\n'
        'for _ in 1 2 3 4 5 6 7 8 9 10; do\n'
        '  python3 -c "import socket; socket.create_connection((\'127.0.0.1\', 8000), 1)" 2>/dev/null && break\n'
        '  sleep 0.3\n'
        'done\n'
        'shot() {\n'
        '  timeout 12 "$chrome" --headless=new --no-sandbox --disable-gpu --hide-scrollbars \\\n'
        '    --window-size=$2 --virtual-time-budget=4000 --screenshot=/out/$1.png "$3" >/dev/null 2>&1\n'
        '}\n'
        'n=0\n'
        'for page in "$@"; do\n'
        # The capture loses 87 px of height to the window frame.
        '  shot $n-1-desktop 1280,987 "http://127.0.0.1:8000/$page" || exit 1\n'
        '  shot $n-2-phone 500,931 "http://127.0.0.1:8000/__phone?$page" || exit 1\n'
        '  n=$((n + 1))\n'
        'done\n'
    )
    return [*sandbox(), '--ro-bind-try', '/etc/fonts', '/etc/fonts',
            '--ro-bind', str(chrome.parent), str(chrome.parent),
            '--ro-bind', str(site), '/site', '--bind', str(out), '/out',
            '--setenv', 'PATH', '/usr/bin:/bin',
            '/bin/sh', '-c', script, 'ui-shot', str(chrome), _UI_SERVER, *(quote(page) for page in pages)]


def vps_worker(repo, task_root, argv, job_mode='implement'):
    if Path(argv[0]).name == 'opencode':
        return _opencode_worker(repo, task_root, argv, external=True, job_mode=job_mode)
    install_root = _discover_install_root()
    args, exec_argv, stdin_path = build_vps_worker_args(
        repo, task_root, argv, install_root=install_root, job_mode=job_mode,
    )
    if stdin_path is not None:
        with stdin_path.open('rb') as prompt_file:
            subprocess.run([*args, *exec_argv], stdin=prompt_file, check=True)
    else:
        subprocess.run([*args, *exec_argv], check=True)


def vps_judge_worker(repo, task_root, round_num, argv):
    install_root = _discover_install_root()
    args, exec_argv, stdin_path = build_vps_judge_args(
        repo, task_root, argv, install_root=install_root, round_num=round_num,
    )
    if stdin_path is not None:
        with stdin_path.open('rb') as prompt_file:
            subprocess.run([*args, *exec_argv], stdin=prompt_file, check=True)
    else:
        subprocess.run([*args, *exec_argv], check=True)


def judge_worker(work, round_num, argv):
    install_root = _discover_install_root()
    args, exec_argv, stdin_path = build_judge_args(
        work, argv, install_root=install_root, round_num=round_num,
    )
    if stdin_path is not None:
        with stdin_path.open('rb') as prompt_file:
            subprocess.run([*args, *exec_argv], stdin=prompt_file, check=True)
    else:
        subprocess.run([*args, *exec_argv], check=True)


def worker(work, argv, job_mode='implement'):
    task = work.parent
    exe_name = Path(argv[0]).name
    if exe_name in {'codex', 'agy'}:
        script_path = Path(__file__).resolve()
        install_root = next(
            (p for p in script_path.parents
             if (p / 'bin/node').exists()
             or (p / 'hermes-source').is_dir()
             or (p / 'launchers/receive-deploy-python').is_file()),
            None,
        )
        args, exec_argv, stdin_path = build_worker_args(work, argv, install_root=install_root, job_mode=job_mode)
        if stdin_path is not None:
            with stdin_path.open('rb') as prompt_file:
                subprocess.run([*args, *exec_argv], stdin=prompt_file, check=True)
        else:
            subprocess.run([*args, *exec_argv], check=True)
        return
    if exe_name != 'opencode':
        raise RuntimeError('Unsupported coding worker.')
    _opencode_worker(work, task, argv, external=False, job_mode=job_mode)


def _opencode_worker(work, task, argv, *, external, job_mode='implement'):
    # Only provider configuration goes into the private namespace. No host
    # plugins, sessions, SSH agent, systemd socket, workflow DB or Git writes.
    provider = json.loads((Path.home() / '.config/opencode/opencode.jsonc').read_text())['provider']['9router']
    config = {'provider': {'9router': provider}, 'enabled_providers': ['9router'],
              'permission': {'*': 'deny', 'read': 'allow', 'glob': 'allow',
                             'grep': 'allow', 'edit': 'deny' if job_mode == 'plan-only' else 'allow', 'todowrite': 'allow',
                             'external_directory': {'/tmp/home/.john-worker-skills/**': 'allow',
                                                    '/tmp/home/.agents/skills/**': 'allow',
                                                    '/tmp/home/.john-coding-skills/**': 'allow'}}}
    with tempfile.TemporaryFile() as stream:
        stream.write(json.dumps(config).encode())
        stream.seek(0)
        args = sandbox() + ['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
            '--ro-bind', '/etc/hosts', '/etc/hosts', '--setenv', 'PATH', '/usr/bin:/bin',
            '--setenv', 'OPENCODE_DISABLE_PROJECT_CONFIG', '1',
            '--setenv', 'OPENCODE_DISABLE_DEFAULT_PLUGINS', '1',
            # A fresh HOME otherwise triggers an npm plugin install on every job.
            # Bun can ignore offline mode, so also disable registry downloads.
            '--setenv', 'npm_config_offline', 'true',
            '--setenv', 'npm_config_registry', 'http://127.0.0.1:1',
            '--setenv', 'OPENCODE_CONFIG', '/tmp/john-opencode.json',
            '--ro-bind-data', str(stream.fileno()), '/tmp/john-opencode.json',
            '--ro-bind', argv[0], argv[0]]
        _append_skills_mounts(args, include_codex=False)
        if external:
            git = _mount_source(work, '.git')
            args.extend([_repo_mount(job_mode), str(work), str(work), '--ro-bind', str(git), str(git),
                         '--chdir', str(work)])
        else:
            _append_john_checkout(args, work, job_mode)
        for name in ('task.md', 'steering.json'):
            args.extend(['--ro-bind', str(task / name), str(task / name)])
        subprocess.run([*args, *argv], stdin=subprocess.DEVNULL, pass_fds=(stream.fileno(),), check=True)


def test_args(root, work, home, command):
    # Only expose the pinned dependencies, candidate copy and empty temporary
    # home. The npm and Python jobs have no network or model configuration.
    python = Path((root / 'launchers/receive-deploy-python').read_text().strip())
    if not python.is_absolute() or not python.is_file():
        raise RuntimeError('Missing pinned deployment interpreter.')
    node = (root / 'bin/node').resolve(strict=True).parents[1]
    source = root / 'hermes-source'
    args = sandbox()
    for directory in (node, python.parents[1], python.resolve().parents[1], source):
        args.extend(['--ro-bind', str(directory), str(directory)])
    args.extend(['--bind', str(home), str(home), '--chdir', str(work),
                 '--setenv', 'PATH', f'{node}/bin:{python.parent}:/usr/bin:/bin',
                 '--setenv', 'HERMES_SOURCE', str(source), '--setenv', 'HERMES_HOME', str(home),
                 '--setenv', 'TMPDIR', str(home), '--setenv', 'PYTHONDONTWRITEBYTECODE', '1'])
    if command[0] == 'node':
        return [*args, str(node / 'bin/node'), *command[1:]]
    if command[0] == 'npm':
        return [*args, str(node / 'bin/node'), str(node / 'lib/node_modules/npm/bin/npm-cli.js'), *command[1:]]
    # Fresh cron interpreters resolve the managed venv's sibling workspace
    # through its .pth file. Expose only that code snapshot, never HOME.
    workspace = python.parents[2] / 'workspace'
    if python.parents[1].name == 'venv' and (workspace / 'agent/__init__.py').is_file():
        args.extend(['--ro-bind', str(workspace), str(workspace)])
    # Mocked launch fixtures check that these paths exist. Never mount live keys.
    fixture = home / 'empty-fixture'
    fixture.touch()
    for name in ('.local/bin/opencode', '.local/bin/codex', '.local/bin/agy',
                 '.codex/auth.json', '.ssh/john-native-github'):
        args.extend(['--ro-bind', str(fixture), '/tmp/home/' + name])
    return [*args, str(python), *command[1:]]


def export(work, revision, copy):
    with tempfile.TemporaryFile() as archive:
        subprocess.run(['git', '-C', str(work), 'archive', revision], check=True,
                       stdout=archive, timeout=30)
        archive.seek(0)
        with tarfile.open(fileobj=archive) as files:
            files.extractall(copy, filter='data')


def _write_verify_failure(task_root, header, output, *, append=False, limit=2500):
    failure_log = Path(task_root) / 'verify-failure.log'
    tail = str(output or '')[-limit:].strip()
    chunk = f'{header}\n{tail}\n' if tail else f'{header}\n'
    try:
        mode = 'a' if append else 'w'
        with failure_log.open(mode, encoding='utf-8') as stream:
            stream.write(chunk)
        failure_log.chmod(0o600)
    except OSError:
        pass


def regression(work, root, timeout, runtime, run, base, path):
    """The new test must distinguish the old behavior from the proposed fix."""
    source = root / 'hermes-source'
    native = path.endswith('.py')
    cmd = runtime.test_command(source, Path(path).name) if native else ['node', '--test', path]
    for revision in (base, 'HEAD'):
        with tempfile.TemporaryDirectory(prefix='john-regression-') as directory:
            home = Path(directory)
            copy = home / 'repo'
            export(work, revision, copy)
            if revision == base:
                shutil.copyfile(work / path, copy / path)
            args = test_args(root, copy, home, cmd)
            receipt, output = run(args, env=runtime.test_environment(home, source), timeout=timeout)
            if revision == base:
                if native:
                    if re.search(r'\b(?:SyntaxError|IndentationError):', output):
                        msg = 'New test has SyntaxError or IndentationError on the baseline.'
                        _write_verify_failure(work.parent, f'[regression baseline] {path}: {msg}', output)
                        raise RuntimeError(msg)
                    if receipt['exit'] == 0 or not re.search(r'^(?:FAIL|ERROR): ', output, re.M):
                        msg = 'New test did not reproduce a failure on the baseline.'
                        _write_verify_failure(work.parent, f'[regression baseline] {path}: {msg}', output)
                        raise RuntimeError(msg)
                else:
                    if receipt['exit'] != 1 or not re.search(r'^not ok \d+ ', output, re.M):
                        msg = 'New test did not reproduce a failure on the baseline.'
                        _write_verify_failure(work.parent, f'[regression baseline] {path}: {msg}', output)
                        raise RuntimeError(msg)
            else:
                passed = r'^test.* \.\.\. ok$' if native else r'^# pass [1-9]\d*$'
                if receipt['exit'] or not re.search(passed, output, re.M):
                    msg = 'New regression test did not pass on the candidate.'
                    _write_verify_failure(work.parent, f'[regression candidate] {path}: {msg}', output)
                    raise RuntimeError(msg)


def checks(work, root, timeout, runtime, run):
    results = []
    failure_log = work.parent / 'verify-failure.log'
    failure_log.unlink(missing_ok=True)
    source = root / 'hermes-source'
    base = (work.parent / 'baseline.sha').read_text().strip()
    if not re.fullmatch('[a-f0-9]{40}', base):
        raise RuntimeError('Missing test baseline.')
    autonomous = (work.parent / 'autonomous').is_file()
    selector = '--diff-filter=A' if autonomous else '--diff-filter=AM'
    changed_tests = subprocess.check_output(['git', '-C', str(work), 'diff', selector,
        '--name-only', '-z', base, 'HEAD', '--', 'native/tests/', 'tests/'], timeout=30).decode().split('\0')
    for path in filter(None, changed_tests):
        if autonomous and not re.fullmatch(r'native/tests/test_\w+\.py|tests/[\w.-]+\.test\.js', path):
            continue  # Fixtures and edited tests are covered by the two full suites.
        regression(work, root, timeout, runtime, run, base, path)
    for cmd in (['npm', 'test'], runtime.test_command(source)):
        with tempfile.TemporaryDirectory(prefix='john-verify-tests-') as directory:
            home = Path(directory)
            copy = home / 'repo'
            export(work, 'HEAD', copy)
            args = test_args(root, copy, home, cmd)
            receipt, output = run(args, env=runtime.test_environment(home, source), timeout=timeout)
            summary = r'^[#ℹ] pass ([1-9]\d*)$' if cmd[0] == 'npm' else r'^Ran ([1-9]\d*) tests? in '
            count = re.search(summary, output, re.M)
            if not count:
                receipt['exit'] = 1
            else:
                receipt['count'] = int(count[1])
            label = 'npm test' if cmd[0] == 'npm' else 'Hermes unittest'
            if receipt['exit']:
                _write_verify_failure(work.parent, f'[{label}] exit {receipt["exit"]}', output, append=True)
            # Store the command label only, never local paths or raw output.
            receipt['argv'] = [label]
            results.append(receipt)
    return results


if __name__ == '__main__':
    mode = 'implement'
    if sys.argv[1:2] == ['--plan-only']:
        mode = 'plan-only'
        del sys.argv[1]
    if len(sys.argv) >= 6 and sys.argv[1] == '--vps-judge':
        repo = Path(sys.argv[2]).resolve(strict=True)
        task_root = Path(sys.argv[3]).resolve(strict=True)
        attempt = int(sys.argv[4])
        round_num = int(sys.argv[5])
        vps_judge_worker(repo, task_root, round_num, sys.argv[6:])
        (task_root / f'judge-ok-{attempt}-r{round_num}').touch(exist_ok=False)
    elif len(sys.argv) >= 5 and sys.argv[1] == '--vps-worker':
        repo = Path(sys.argv[2]).resolve(strict=True)
        task_root = Path(sys.argv[3]).resolve(strict=True)
        attempt = int(sys.argv[4])
        vps_worker(repo, task_root, sys.argv[5:], job_mode=mode)
        (task_root / f'worker-ok-{attempt}').touch(exist_ok=False)
    elif len(sys.argv) >= 5 and sys.argv[1] == '--judge':
        work = Path(sys.argv[2]).resolve(strict=True)
        attempt = int(sys.argv[3])
        round_num = int(sys.argv[4])
        judge_worker(work, round_num, sys.argv[5:])
        (work.parent / f'judge-ok-{attempt}-r{round_num}').touch(exist_ok=False)
    else:
        work = Path(sys.argv[1]).resolve(strict=True)
        worker(work, sys.argv[3:], job_mode=mode)
        (work.parent / ('worker-ok-' + str(int(sys.argv[2])))).touch(exist_ok=False)
