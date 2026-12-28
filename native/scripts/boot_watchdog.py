"""Recover John after repeated start failures. Installed as a root-owned copy.

A failed new release is rolled back once to ``last-healthy-release.json``. If
the healthy release fails too, the cause is outside the code. The watchdog then
only retries that release slowly, so an outage cannot leave John stopped.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))
import release_guard  # noqa: E402

UNIT = 'john-native.service'
RETRY_SECONDS = 900
HEALTH_SECONDS = 100


def _systemctl(*args: str) -> int:
    return subprocess.run(['systemctl', '--user', *args], check=False).returncode


def _deploy_running(root: Path):
    """Return the held lock, or None while the deployer is doing its own rollback."""
    import fcntl
    lock = (root / '.deploy.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return lock
    except BlockingIOError:
        lock.close()
        return None


def _read_owner_chat(root: Path) -> str:
    for env_path in (root / 'home/profiles/owner/.env', root / 'home/.env'):
        if not env_path.is_file():
            continue
        for line in env_path.read_text(encoding='utf-8', errors='replace').splitlines():
            stripped = line.strip()
            if stripped.startswith('JOHN_OWNER_IDS='):
                raw = stripped.split('=', 1)[1].strip().strip('"').strip("'")
                owners = [token.strip() for token in raw.split(',') if token.strip()]
                if owners:
                    # Bare digits may be a LID, so prefer an identity that names its domain.
                    return next((owner for owner in owners if '@' in owner), owners[0] + '@s.whatsapp.net')
    return ''


def _notify_owner(root: Path, text: str, port: int = 3010) -> bool:
    chat_id = _read_owner_chat(root)
    if not chat_id:
        return False
    try:
        payload = json.dumps({'chatId': chat_id, 'message': text}).encode('utf-8')
        req = urllib.request.Request(
            f'http://127.0.0.1:{port}/send',
            data=payload,
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return 200 <= getattr(resp, 'status', 500) < 300
    except OSError:
        return False


def _connected(port: int = 3010) -> bool:
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=3) as resp:
            return json.load(resp).get('status') == 'connected'
    except (OSError, ValueError):
        return False


def _wait_healthy(unit: str) -> bool:
    """The bridge belongs to John, so no message can be sent before this passes."""
    deadline = time.monotonic() + HEALTH_SECONDS
    streak = 0
    while time.monotonic() < deadline:
        streak = streak + 1 if _systemctl('is-active', '--quiet', unit) == 0 and _connected() else 0
        if streak == 3:
            return True
        time.sleep(2)
    return False


def _write_json(path: Path, data: dict[str, object]) -> None:
    pending = path.with_name('.' + path.name + '.new')
    pending.write_text(json.dumps(data), encoding='utf-8')
    pending.replace(path)


def _healthy_release(root: Path) -> Path:
    releases = root / 'releases'
    saved = json.loads((root / 'last-healthy-release.json').read_text(encoding='utf-8'))
    fallback = (releases / saved['sha']).resolve(strict=True)
    if not fallback.is_relative_to(releases) or fallback == releases:
        raise ValueError('Fallback release is outside releases directory.')
    release_guard.validate_release(fallback)
    return fallback


def _rollback_to_healthy(root: Path, *, reason: str, unit_file: Path | None = None) -> dict[str, object]:
    current = root / 'code'
    fallback = _healthy_release(root)
    rejected = current.resolve().name if current.exists() else 'missing'

    if current.resolve() != fallback:
        for label, profile in (('default', root / 'home'), ('owner', root / 'home/profiles/owner')):
            release_guard.restore_soul(fallback, profile, owner=label == 'owner')
            for name in ('john', 'john_hour'):
                plugin = profile / 'plugins' / name
                if (fallback / 'native/plugins' / name).is_dir() and (plugin.is_symlink() or not plugin.exists()):
                    pending = plugin.with_name(name + '.watchdog')
                    pending.unlink(missing_ok=True)
                    pending.symlink_to(current / 'native/plugins' / name, target_is_directory=True)
                    pending.replace(plugin)
        pending_link = root / '.code-watchdog'
        pending_link.unlink(missing_ok=True)
        pending_link.symlink_to(fallback, target_is_directory=True)
        pending_link.replace(current)
        # The rejected release may have installed a broken service definition.
        unit_source = fallback / 'native/host/john-native.service'
        if unit_file is not None and unit_source.is_file():
            pending_unit = unit_file.with_name(unit_file.name + '.watchdog')
            pending_unit.write_bytes(unit_source.read_bytes())
            pending_unit.replace(unit_file)
        _write_json(root / 'active-release.json', {'sha': fallback.name, 'recovery': True, 'time': int(time.time())})

    record: dict[str, object] = {
        'status': 'recovered',
        'rejected': rejected,
        'release': fallback.name,
        'reason': reason,
        'time': int(time.time()),
    }
    _write_json(root / 'last-watchdog-recovery.json', record)
    return record


def run_watchdog(root: Path, *, restart: bool = True, notify: bool = True, unit: str = UNIT,
                 retry_seconds: float = RETRY_SECONDS, unit_file: Path | None = None) -> dict[str, object]:
    root = Path(root).resolve(strict=True)
    lock = _deploy_running(root)
    if lock is None:
        return {'status': 'deploy_running'}
    with lock:
        if (root / 'code').resolve() != _healthy_release(root):
            result = _rollback_to_healthy(root, reason='systemd OnFailure recovery triggered', unit_file=unit_file)
            if restart:
                _systemctl('daemon-reload')
                _systemctl('reset-failed', unit)
                _systemctl('restart', unit)
        else:
            result = {'status': 'healthy_release_failed', 'release': (root / 'code').resolve().name,
                      'time': int(time.time())}
            _write_json(root / 'last-watchdog-recovery.json', result)
    if result['status'] == 'healthy_release_failed':
        if restart:
            time.sleep(retry_seconds)
            # A deploy or the operator may have started it during the wait.
            if _systemctl('is-failed', '--quiet', unit) == 0:
                _systemctl('reset-failed', unit)
                _systemctl('--no-block', 'start', unit)
        return result
    if notify and (not restart or _wait_healthy(unit)):
        result['notified'] = _notify_owner(root, (
            f"Lord Rafid, versi {str(result['rejected'])[:7]} gagal jalan terus. "
            f"Gw udah balik sendiri ke versi {str(result['release'])[:7]}."))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Roll back John runtime to last healthy release after boot failure.')
    parser.add_argument('--root', required=True, help='Path to john-native root directory')
    parser.add_argument('--unit', default=UNIT)
    parser.add_argument('--retry-seconds', type=float, default=RETRY_SECONDS)
    parser.add_argument('--no-restart', action='store_true')
    parser.add_argument('--no-notify', action='store_true')
    args = parser.parse_args(argv)
    unit_file = Path.home() / '.config/systemd/user' / args.unit
    result = run_watchdog(Path(args.root), restart=not args.no_restart, notify=not args.no_notify, unit=args.unit,
                          retry_seconds=args.retry_seconds, unit_file=unit_file if unit_file.is_file() else None)
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
