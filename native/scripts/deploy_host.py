"""Apply a tested Git commit to the native host service with code-only rollback."""

import argparse
import fcntl
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request


def checked(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def healthy(root):
    if subprocess.run(['systemctl', '--user', 'is-active', '--quiet', 'john-native']).returncode:
        return False
    try:
        with urllib.request.urlopen('http://127.0.0.1:3010/health', timeout=3) as response:
            data = json.load(response)
            return (data.get('status') == 'connected' and
                    data.get('session') == str(root / 'home/platforms/whatsapp/session'))
    except Exception:
        return False


def validate_runtime_release(release):
    """Reject incomplete releases before changing code, profiles or services."""
    for name in ('desktop_runtime.py', 'host_runtime.py', 'session_policy.py', 'model_latency.py'):
        path = Path(release) / 'native/scripts' / name
        if not path.is_file():
            raise ValueError('Incomplete native release: missing ' + name)
        compile(path.read_text(encoding='utf-8'), str(path), 'exec')


def deploy(repo, sha, root):
    repo, root = Path(repo).resolve(strict=True), Path(root).resolve(strict=True)
    if not re.fullmatch('[0-9a-f]{40}', sha):
        raise ValueError('Commit SHA must be explicit.')
    origin = subprocess.check_output(['git', '-C', str(repo), 'remote', 'get-url', 'origin'], text=True).strip()
    if origin not in {'https://github.com/RaftFeed/john-mustard-hermes.git',
                      'git@github.com:RaftFeed/john-mustard-hermes.git'}:
        raise ValueError('Unexpected source repository.')
    with (root / '.deploy.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return activate_release(repo, sha, root)


def activate_release(repo, sha, root):
    release = root / 'releases' / sha
    if not release.exists():
        archive = subprocess.check_output(['git', '-C', str(repo), 'archive', sha])
        release.mkdir(parents=True, mode=0o700)
        with tarfile.open(fileobj=io.BytesIO(archive)) as source:
            source.extractall(release, filter='data')
    validate_runtime_release(release)
    env = os.environ.copy()
    env.update(HERMES_HOME=str(root / 'home'), HERMES_SOURCE=str(root / 'hermes-source'),
               PATH=str(root / 'bin') + ':' + str(Path.home() / '.local/bin') + ':' + env['PATH'])
    command = ('import sys,runpy;sys.path.insert(0,' + repr(str(root / 'hermes-source')) + ');'
               'import hermes_bootstrap;sys.argv=["unittest","discover","-s","native/tests","-v"];'
               'runpy.run_module("unittest",run_name="__main__")')
    with (root / ('tests-' + sha + '.log')).open('w') as log:
        checked([sys.executable, '-I', '-c', command], cwd=release, env=env,
                stdout=log, stderr=subprocess.STDOUT, timeout=180)
    current = root / 'code'
    previous = current.resolve() if current.exists() else None
    if previous and not previous.is_relative_to(root):
        raise ValueError('Previous release is outside the native installation.')
    was_active = subprocess.run(['systemctl', '--user', 'is-active', '--quiet', 'john-native']).returncode == 0
    unit = Path.home() / '.config/systemd/user/john-native.service'
    old_unit = unit.read_bytes() if unit.exists() else None
    launcher = root / 'launchers/desktop_runtime.py'
    old_launcher = launcher.read_bytes() if launcher.exists() else None
    plugin_backups = []
    soul_backups = []
    try:
        launcher.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary_launcher = launcher.with_suffix('.py.new')
        shutil.copyfile(release / 'native/scripts/desktop_runtime.py', temporary_launcher)
        temporary_launcher.chmod(0o600)
        temporary_launcher.replace(launcher)
        if current.is_dir() and not current.is_symlink():
            previous = root / ('pre-release-' + str(int(time.time())))
            current.rename(previous)
        next_link = root / '.code-next'
        if next_link.is_symlink():
            next_link.unlink()
        next_link.symlink_to(release, target_is_directory=True)
        next_link.replace(current)
        for label, home in [('default', root / 'home'), ('owner', root / 'home/profiles/owner')]:
            soul = home / 'SOUL.md'
            soul_backups.append((soul, soul.read_bytes() if soul.exists() else None))
            soul.write_bytes((release / 'native/host/SOUL.md').read_bytes())
            for name in ['john', 'john_hour']:
                target = current / 'native/plugins' / name
                if not target.is_dir():
                    continue  # rolling back to a release before the optional engine
                plugin = home / 'plugins' / name
                original = ('link', plugin.readlink()) if plugin.is_symlink() else ('directory', None) if plugin.exists() else ('absent', None)
                plugin_backups.append((plugin, original, None))
                if plugin.is_dir() and not plugin.is_symlink():
                    backup = root / ('plugin-before-' + label + '-' + name + '-' + str(int(time.time())))
                    plugin.rename(backup)
                    plugin_backups[-1] = (plugin, original, backup)
                if plugin.is_symlink():
                    plugin.unlink()
                plugin.symlink_to(target, target_is_directory=True)
        shutil.copyfile(release / 'native/host/john-native.service', unit)
        checked(['systemctl', '--user', 'daemon-reload'])
        checked(['systemctl', '--user', 'restart', 'john-native'])
        deadline = time.monotonic() + 100
        while not healthy(root):
            if time.monotonic() >= deadline:
                raise RuntimeError('Native gateway/WhatsApp health did not pass.')
            time.sleep(2)
    except Exception:
        subprocess.run(['systemctl', '--user', 'stop', 'john-native'], check=False)
        if previous:
            rollback = root / '.code-rollback'
            if rollback.is_symlink():
                rollback.unlink()
            rollback.symlink_to(previous, target_is_directory=True)
            rollback.replace(current)
        for plugin, original, backup in reversed(plugin_backups):
            if plugin.is_symlink():
                plugin.unlink()
            if backup and backup.exists():
                backup.rename(plugin)
            elif original[0] == 'link':
                plugin.symlink_to(original[1], target_is_directory=True)
        for soul, content in soul_backups:
            if content is None:
                soul.unlink(missing_ok=True)
            else:
                soul.write_bytes(content)
        if old_launcher is None:
            launcher.unlink(missing_ok=True)
        else:
            launcher.write_bytes(old_launcher)
        if old_unit is not None:
            unit.write_bytes(old_unit)
        else:
            unit.unlink(missing_ok=True)
        checked(['systemctl', '--user', 'daemon-reload'])
        if was_active and previous:
            checked(['systemctl', '--user', 'restart', 'john-native'])
        raise
    state = {'sha': sha, 'previous': str(previous) if previous else None, 'time': int(time.time())}
    pending = root / '.active-release.json'
    pending.write_text(json.dumps(state))
    pending.replace(root / 'active-release.json')
    print(json.dumps({'deployed': sha, 'health': 'connected'}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--sha', required=True)
    parser.add_argument('--root', required=True)
    args = parser.parse_args()
    deploy(args.repo, args.sha, args.root)
