"""Anti-brick boot watchdog: rolls ``code`` back to ``last-healthy-release.json`` on failure."""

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


def _read_owner_chat(root: Path) -> str:
    for env_path in (root / 'home/profiles/owner/.env', root / 'home/.env'):
        if not env_path.is_file():
            continue
        for line in env_path.read_text(encoding='utf-8', errors='replace').splitlines():
            stripped = line.strip()
            if stripped.startswith('JOHN_OWNER_IDS='):
                raw = stripped.split('=', 1)[1].strip().strip('"').strip("'")
                for token in raw.split(','):
                    cleaned = token.strip()
                    if cleaned:
                        return cleaned if '@' in cleaned else cleaned + '@s.whatsapp.net'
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


def _rollback_to_healthy(root: Path, *, reason: str) -> dict[str, object]:
    current = root / 'code'
    releases = root / 'releases'
    saved = json.loads((root / 'last-healthy-release.json').read_text(encoding='utf-8'))
    fallback = (releases / saved['sha']).resolve(strict=True)
    if not fallback.is_relative_to(releases):
        raise ValueError('Fallback release is outside releases directory.')
    release_guard.validate_release(fallback)
    rejected = current.resolve().name if current.exists() else 'missing'

    if current.resolve() != fallback:
        for label, profile in (('default', root / 'home'), ('owner', root / 'home/profiles/owner')):
            soul = profile / 'SOUL.md'
            src_soul = fallback / 'native/host/OWNER_SOUL.md'
            if label == 'owner' and src_soul.is_file() and not Path('/etc/john-native/frozen/native/host/SOUL.md').exists():
                soul.write_bytes(src_soul.read_bytes())
            elif (fallback / 'native/host/SOUL.md').is_file():
                soul.write_bytes((fallback / 'native/host/SOUL.md').read_bytes())
            for name in ('john', 'john_hour'):
                plugin = profile / 'plugins' / name
                target = fallback / 'native/plugins' / name
                if target.is_dir():
                    pending = plugin.with_name(name + '.watchdog')
                    pending.unlink(missing_ok=True)
                    pending.symlink_to(target, target_is_directory=True)
                    pending.replace(plugin)
        pending_link = root / '.code-watchdog'
        pending_link.unlink(missing_ok=True)
        pending_link.symlink_to(fallback, target_is_directory=True)
        pending_link.replace(current)

    record = {
        'status': 'recovered',
        'rejected': rejected,
        'release': fallback.name,
        'reason': reason,
        'time': int(time.time()),
    }
    tmp = root / '.last-watchdog-recovery.json'
    tmp.write_text(json.dumps(record), encoding='utf-8')
    tmp.replace(root / 'last-watchdog-recovery.json')
    return record


def run_watchdog(root: Path, *, restart: bool = True, notify: bool = True) -> dict[str, object]:
    root = Path(root).resolve(strict=True)
    result = release_guard.guard(root)
    if result.get('status') == 'valid':
        result = _rollback_to_healthy(root, reason='systemd OnFailure recovery triggered')
    if restart:
        subprocess.run(['systemctl', '--user', 'reset-failed', 'john-native.service'], check=False)
        subprocess.run(['systemctl', '--user', 'restart', 'john-native.service'], check=False)
    if notify:
        msg = (
            f"Lord Rafid, boot release {result.get('rejected', '?')[:12]} gagal. "
            f"Watchdog balikin ke {result.get('release', '?')[:12]}."
        )
        result['notified'] = _notify_owner(root, msg)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Roll back John runtime to last healthy release after boot failure.')
    parser.add_argument('--root', required=True, help='Path to john-native root directory')
    parser.add_argument('--no-restart', action='store_true')
    parser.add_argument('--no-notify', action='store_true')
    args = parser.parse_args(argv)
    result = run_watchdog(Path(args.root), restart=not args.no_restart, notify=not args.no_notify)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
