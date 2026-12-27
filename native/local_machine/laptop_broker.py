"""Single-shot JSON-stdin SSH ForceCommand broker modeled on ``brain.py``.

Intended for OpenSSH ``authorized_keys`` on Windows/WSL over Tailscale:
    command="python C:/path/to/laptop_broker.py --allow-root C:/Users/rafid/Downloads/_Repos",no-port-forwarding,no-X11-forwarding,no-agent-forwarding,no-pty ssh-ed25519 AAAA...

Enforces:
- Directory whitelist (no traversal / symlink escape).
- Kill switch (``<state_dir>/remote.disabled``).
- ``secret_guard`` risky file block & egress secret redaction.
- Append-only metadata audit log (``audit.jsonl``) and pre-write ``versions/`` snapshots.
- Mutations (``write_file``, ``run_command``) disabled unless ``--allow-mutations`` AND ``"confirm": true``.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from bridge_daemon import LocalBridgeError, LocalMachineDaemon, READ_ONLY_OPS  # noqa: E402


def handle_payload(daemon: LocalMachineDaemon, payload: dict, *, allow_mutations: bool = False) -> dict:
    if not isinstance(payload, dict):
        return {'ok': False, 'error': 'Payload harus berupa objek JSON.'}
    op = payload.get('op') or payload.get('action')
    if op == 'health' or op == 'status':
        return {'ok': True, 'result': daemon.health()}
    try:
        daemon._require_enabled()
        normalized = {**payload, 'op': op}
        spec = daemon._validate_request(normalized)
        if op not in READ_ONLY_OPS:
            if not allow_mutations:
                daemon._audit(op, path=spec.get('path', ''), status='denied_read_only')
                return {'ok': False, 'error': 'Broker berjalan dalam mode read-only (tambahkan --allow-mutations untuk mutasi).'}
            if payload.get('confirm') is not True:
                daemon._audit(op, path=spec.get('path', ''), status='needs_confirm')
                return {'ok': False, 'error': 'Operasi mutasi membutuhkan "confirm": true eksplisit.'}
        result = daemon._execute_validated(spec)
        return {'ok': True, 'op': op, 'result': result}
    except LocalBridgeError as exc:
        return {'ok': False, 'status': exc.status, 'error': exc.message}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-root', action='append', default=[])
    parser.add_argument('--state-dir', default=str(Path.home() / '.agents/cache/john-laptop'))
    parser.add_argument('--brain-python', default='')
    parser.add_argument('--brain-script', default='')
    parser.add_argument('--allow-mutations', action='store_true')
    args = parser.parse_args(argv)

    raw = sys.stdin.read(256 * 1024)
    try:
        payload = json.loads(raw or '{}')
    except ValueError:
        print(json.dumps({'ok': False, 'error': 'JSON stdin tidak valid.'}))
        return 1

    daemon = LocalMachineDaemon(
        token='placeholder-force-command-broker',
        allowed_roots=args.allow_root,
        state_dir=args.state_dir or None,
        brain_python=args.brain_python or None,
        brain_script=args.brain_script or None,
    )
    response = handle_payload(daemon, payload, allow_mutations=args.allow_mutations)
    print(json.dumps(response, ensure_ascii=False))
    return 0 if response.get('ok') else 1


if __name__ == '__main__':
    sys.exit(main())
