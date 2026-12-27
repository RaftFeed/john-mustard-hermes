#!/usr/bin/python3 -I
"""Root-installed policy, executed only as the unprivileged systemd user."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys


BASELINE = Path('/etc/john-native/frozen')
FROZEN = (
    'native/host/PERSONALITY.md',
)
UNITS = ('john-native', 'john-dashboard', 'john-personal-wa')


def _personality_body(raw_bytes):
    """Extract the immutable personality body after the first markdown heading."""
    text = raw_bytes.decode('utf-8')
    lines = text.splitlines()
    if lines and lines[0].lstrip().startswith('# '):
        lines = lines[1:]
    return '\n'.join(lines).strip()


def _compare_personality_in_soul(home, baseline_path):
    _trusted(baseline_path)
    soul = home / 'SOUL.md'
    if soul.resolve(strict=True) != soul or not soul.is_file():
        raise ValueError('Invalid SOUL.md path.')
    expected_body = _personality_body(baseline_path.read_bytes())
    actual_text = soul.read_text(encoding='utf-8')
    if expected_body not in actual_text:
        raise ValueError('SOUL.md does not preserve frozen PERSONALITY.md body.')


def _trusted(path):
    """No symlink, user-owned directory or writable group on the reference path."""
    for entry in (path, *path.parents):
        metadata = entry.lstat()
        if (metadata.st_uid != 0 or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode)
                or (entry == path and (not stat.S_ISREG(metadata.st_mode) or metadata.st_mode & 0o222))):
            raise ValueError('Untrusted frozen baseline.')


def _compare(root, name, reference):
    baseline = BASELINE / reference
    _trusted(baseline)
    path = root / name
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError('Invalid frozen file path.')
    expected = baseline.read_bytes()
    with path.open('rb') as stream:
        if stream.read(len(expected) + 1) != expected:
            raise ValueError('Frozen file mismatch.')


def check(repo):
    repo = repo.resolve(strict=True)
    for name in FROZEN:
        _compare(repo, name, name)


def verify(root):
    release = (root / 'code').resolve(strict=True)
    if release.parent != root / 'releases' or not (root / 'code').is_symlink():
        raise ValueError('Unexpected release link.')
    check(release)
    baseline_personality = BASELINE / 'native/host/PERSONALITY.md'
    for home in (root / 'home', root / 'home/profiles/owner'):
        _compare_personality_in_soul(home, baseline_personality)
        if (home / 'plugins/john').resolve(strict=True) != release / 'native/plugins/john':
            raise ValueError('Unexpected plugin target.')


def _idle(root):
    for home in (root / 'home', root / 'home/profiles/owner'):
        registry = home / 'runtime/active_sessions.json'
        try:
            data = json.loads(registry.read_text(encoding='utf-8'))
        except FileNotFoundError:
            continue
        if not isinstance(data, dict) or data.get('entries') != []:
            raise ValueError('Conversation active or unknown.')


def dispatch(root, args, uid):
    if uid <= 0:
        raise ValueError('Use the unprivileged native account.')
    if args == ['verify']:
        verify(root)
        return 0
    if len(args) == 2 and args[0] == 'check' and Path(args[1]).is_absolute():
        check(Path(args[1]))
        return 0
    if len(args) != 2 or args[0] not in ('status', 'try-restart') or args[1] not in UNITS:
        raise ValueError('Unknown operation or service.')
    command = ['/usr/bin/systemctl', '--user', '--no-pager']
    if args[0] == 'try-restart':
        verify(root)
        _idle(root)
        command.extend(['--no-block', 'try-restart'])
    else:
        command.append('is-active')
    command.append(args[1] + '.service')
    return subprocess.run(command, timeout=15, stdin=subprocess.DEVNULL, env={
        'XDG_RUNTIME_DIR': f'/run/user/{uid}', 'PATH': '/usr/bin:/bin', 'LC_ALL': 'C',
    }).returncode


if __name__ == '__main__':
    import pwd

    try:
        uid = os.getuid()
        home = Path(pwd.getpwuid(uid).pw_dir).resolve(strict=True)
        sys.exit(dispatch(home / '.local/share/john-native', sys.argv[1:], uid))
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError):
        sys.exit('John admin check or operation failed. Verify policy, release, sessions and service.')
