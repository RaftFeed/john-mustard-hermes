"""Recover an incomplete manual release switch before starting the gateway."""

import argparse
import json
from pathlib import Path


RUNTIME_FILES = ('desktop_runtime.py', 'host_runtime.py', 'session_policy.py',
                 'model_latency.py', 'release_guard.py')


def validate_release(release):
    for name in RUNTIME_FILES:
        path = Path(release) / 'native/scripts' / name
        if not path.is_file():
            raise ValueError('Incomplete native release: missing ' + name)
        compile(path.read_text(encoding='utf-8'), str(path), 'exec')


def restore_soul(release, profile, *, owner):
    """The owner profile has its own prompt; older releases only have SOUL.md."""
    source = Path(release) / 'native/host/OWNER_SOUL.md'
    if not owner or not source.is_file() or Path('/etc/john-native/frozen/native/host/SOUL.md').exists():
        source = Path(release) / 'native/host/SOUL.md'
    (Path(profile) / 'SOUL.md').write_bytes(source.read_bytes())


def guard(root):
    root = Path(root).resolve(strict=True)
    current = root / 'code'
    releases = root / 'releases'
    candidate = current.resolve()
    try:
        if not candidate.is_relative_to(releases) or not current.is_symlink():
            raise ValueError('Native code must reference an installed release.')
        validate_release(candidate)
        return {'status': 'valid', 'release': candidate.name}
    except (ValueError, OSError, SyntaxError) as error:
        failure = str(error)
    # Kept separately: old ad-hoc deploys overwrote active-release.json.
    saved = json.loads((root / 'last-healthy-release.json').read_text())
    fallback = (releases / saved['sha']).resolve(strict=True)
    if not fallback.is_relative_to(releases) or fallback == candidate:
        raise ValueError('No safe healthy release available for recovery.')
    validate_release(fallback)
    for profile in (root / 'home', root / 'home/profiles/owner'):
        if not (fallback / 'native/host/SOUL.md').is_file():
            raise ValueError('Healthy release has no secretary policy.')
        for name in ('john', 'john_hour'):
            plugin = profile / 'plugins' / name
            if not plugin.is_symlink() or not (fallback / 'native/plugins' / name).is_dir():
                raise ValueError('Recovery requires managed plugin symlinks.')
    backup = root / 'backups' / ('rejected-release-' + candidate.name)
    backup.mkdir(mode=0o700, parents=True, exist_ok=True)
    for label, profile in (('default', root / 'home'), ('owner', root / 'home/profiles/owner')):
        soul = profile / 'SOUL.md'
        if soul.exists():
            (backup / (label + '-SOUL.md')).write_bytes(soul.read_bytes())
        restore_soul(fallback, profile, owner=label == 'owner')
        for name in ('john', 'john_hour'):
            plugin = profile / 'plugins' / name
            pending = plugin.with_name(name + '.recovery')
            pending.unlink(missing_ok=True)
            pending.symlink_to(current / 'native/plugins' / name, target_is_directory=True)
            pending.replace(plugin)
    pending = root / '.code-recovery'
    pending.unlink(missing_ok=True)
    pending.symlink_to(fallback, target_is_directory=True)
    pending.replace(current)
    result = {'status': 'recovered', 'rejected': candidate.name,
              'release': fallback.name, 'reason': failure}
    (root / 'last-release-recovery.json').write_text(json.dumps(result))
    (root / 'active-release.json').write_text(json.dumps({'sha': fallback.name, 'recovery': True}))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    print(json.dumps(guard(parser.parse_args().root)))
