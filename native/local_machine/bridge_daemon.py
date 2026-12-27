"""Loopback / Tailscale local Windows machine bridge daemon for John Mustard.

Hardened with patterns from the local ``brain`` skill:
- Strict bind/host validation (127.0.0.1 / localhost / Tailscale 100.64.0.0/10 only).
- Risky filename blocking (``.env``, SSH keys, ``*.pem``, ``credentials.json``).
- Egress secret redaction on ``read_file``, ``run_command``, and ``brain_*`` outputs.
- Local marker kill switch (``<state_dir>/remote.disabled``).
- Pre-write undo snapshots in ``<state_dir>/versions/``.
- Append-only metadata audit log in ``<state_dir>/audit.jsonl``.
- Optional read-only ``brain_recall`` / ``brain_search`` bridge via JSON stdin.
"""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import socket
import subprocess
import threading
import time
import uuid

MAX_FILE_BYTES = 100 * 1024
MAX_OUTPUT_BYTES = 32 * 1024
MAX_PENDING = 50
MAX_VERSIONS = 20
APPROVAL_TTL_SECONDS = 600
APPROVAL_ID_RE = re.compile(r'^[a-zA-Z0-9_-]{1,80}$')
ALLOWED_OPS = frozenset({'list_dir', 'read_file', 'write_file', 'run_command', 'brain_recall', 'brain_search'})
READ_ONLY_OPS = frozenset({'list_dir', 'read_file', 'brain_recall', 'brain_search'})
BRAIN_OPS = frozenset({'brain_recall', 'brain_search'})
ALLOWED_BIND_NAMES = frozenset({'127.0.0.1', 'localhost'})
TAILSCALE_NET = ipaddress.ip_network('100.64.0.0/10')


def _load_secret_guard():
    guard_path = Path(__file__).resolve().parents[1] / 'scripts/secret_guard.py'
    spec = importlib.util.spec_from_file_location('john_secret_guard', guard_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_SECRET_GUARD = _load_secret_guard()


def is_allowed_bind_host(host):
    """Allow strictly loopback (127.0.0.1 / localhost) or Tailscale CGNAT (100.64.0.0/10)."""
    cleaned = str(host or '').strip().lower()
    if cleaned in ALLOWED_BIND_NAMES:
        return True
    try:
        ip = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    return ip.version == 4 and ip in TAILSCALE_NET


class LocalBridgeError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class LocalMachineDaemon:
    """Thread-safe approval queue, policy engine, secret guard, and whitelisted local executors."""

    def __init__(self, *, token, allowed_roots, state_dir=None, brain_python=None,
                 brain_script=None, allow_brain_auto=True):
        if not isinstance(token, str) or len(token.strip()) < 16:
            raise ValueError('Token bridge minimal 16 karakter.')
        self.token = token.strip()
        self.allowed_roots = [Path(root).resolve(strict=True) for root in (allowed_roots or ())]
        for root in self.allowed_roots:
            if not root.is_dir():
                raise ValueError(f'Allowed root bukan direktori: {root}')
        self.state_dir = Path(state_dir).expanduser().resolve() if state_dir else None
        self.brain_python = str(brain_python).strip() if brain_python else ''
        self.brain_script = str(brain_script).strip() if brain_script else ''
        self.allow_brain_auto = bool(allow_brain_auto)
        self._lock = threading.Lock()
        self._read_only_auto = False
        self._read_only_until = 0.0
        self._pending = {}
        self._recent = []

    def kill_switch_active(self):
        return bool(self.state_dir and (self.state_dir / 'remote.disabled').exists())

    def _require_enabled(self):
        if self.kill_switch_active():
            raise LocalBridgeError(503, 'Akses remote laptop dimatikan oleh kill switch lokal (remote.disabled).')

    def _audit(self, op, *, path='', cwd='', status='ok', nbytes=0):
        if not self.state_dir:
            return
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            entry = {
                'ts': int(time.time()),
                'op': str(op or ''),
                'path': str(path or '')[:260],
                'cwd': str(cwd or '')[:260],
                'status': str(status or ''),
                'bytes': int(nbytes or 0),
            }
            with (self.state_dir / 'audit.jsonl').open('a', encoding='utf-8') as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + '\n')
        except OSError:
            pass

    def _snapshot_before_write(self, target):
        if not self.state_dir or not target.is_file():
            return
        try:
            versions_dir = self.state_dir / 'versions'
            versions_dir.mkdir(parents=True, exist_ok=True)
            backup = versions_dir / f'{target.name}.{time.time_ns()}.bak'
            backup.write_bytes(target.read_bytes())
            existing = sorted(versions_dir.glob('*.bak'), key=lambda p: p.stat().st_mtime_ns, reverse=True)
            for old in existing[MAX_VERSIONS:]:
                old.unlink(missing_ok=True)
        except OSError:
            pass

    def _refresh_policy_locked(self):
        if self._read_only_auto and time.time() > self._read_only_until:
            self._read_only_auto = False
            self._read_only_until = 0.0

    def _prune_expired_locked(self):
        now = time.time()
        expired = [aid for aid, item in self._pending.items() if now > item['expires_at']]
        for aid in expired:
            item = self._pending.pop(aid)
            item['status'] = 'expired'
            item['resolved_at'] = now
            self._record_recent_locked(item)

    def _record_recent_locked(self, item):
        summary = {
            'approval_id': item['approval_id'],
            'op': item['op'],
            'summary': item['summary'],
            'status': item['status'],
            'created_at': item['created_at'],
            'resolved_at': item.get('resolved_at'),
        }
        self._recent.insert(0, summary)
        del self._recent[20:]

    def check_token(self, auth_header):
        if not isinstance(auth_header, str) or not auth_header.startswith('Bearer '):
            return False
        provided = auth_header[7:].strip()
        return bool(provided) and hmac.compare_digest(provided, self.token)

    def _check_path(self, raw_path, *, must_exist=True):
        if not self.allowed_roots:
            raise LocalBridgeError(403, 'Tidak ada direktori whitelist yang dikonfigurasi.')
        if not isinstance(raw_path, str) or not raw_path.strip() or '\x00' in raw_path:
            raise LocalBridgeError(400, 'Path tidak valid.')
        candidate = Path(raw_path)
        if not candidate.is_absolute():
            raise LocalBridgeError(400, 'Path harus absolut.')
        if '..' in candidate.parts:
            raise LocalBridgeError(403, 'Path traversal ditolak.')
        resolved = candidate.resolve(strict=must_exist)
        if not any(resolved == root or resolved.is_relative_to(root) for root in self.allowed_roots):
            raise LocalBridgeError(403, 'Path berada di luar direktori whitelist.')
        return resolved

    def _check_not_risky(self, target):
        if _SECRET_GUARD.is_risky_filename(target.name):
            self._audit('blocked_risky_file', path=str(target), status='blocked')
            raise LocalBridgeError(403, 'Berkas sensitif/kredensial diblokir oleh secret_guard.')

    def health(self):
        with self._lock:
            self._refresh_policy_locked()
            self._prune_expired_locked()
            return {
                'ok': True,
                'host': socket.gethostname(),
                'platform': platform.system(),
                'allowed_roots': [str(r) for r in self.allowed_roots],
                'read_only_auto': self._read_only_auto,
                'read_only_until': self._read_only_until if self._read_only_auto else 0.0,
                'kill_switch_active': self.kill_switch_active(),
                'brain_enabled': bool(self.brain_python and self.brain_script),
                'pending_count': len(self._pending),
            }

    def set_policy(self, body):
        if not isinstance(body, dict) or type(body.get('read_only_auto')) is not bool:
            raise LocalBridgeError(400, 'read_only_auto harus boolean.')
        enabled = body['read_only_auto']
        ttl_minutes = body.get('ttl_minutes', 30)
        if isinstance(ttl_minutes, bool) or not isinstance(ttl_minutes, (int, float)):
            raise LocalBridgeError(400, 'ttl_minutes tidak valid.')
        ttl_clamped = max(1, min(240, int(ttl_minutes)))
        with self._lock:
            self._read_only_auto = enabled
            self._read_only_until = (time.time() + ttl_clamped * 60) if enabled else 0.0
            return {
                'ok': True,
                'read_only_auto': self._read_only_auto,
                'read_only_until': self._read_only_until,
                'ttl_minutes': ttl_clamped if enabled else 0,
            }

    def list_approvals(self):
        with self._lock:
            self._prune_expired_locked()
            pending = [
                {
                    'approval_id': item['approval_id'],
                    'op': item['op'],
                    'summary': item['summary'],
                    'path': item.get('path') or '',
                    'command': item.get('command') or '',
                    'cwd': item.get('cwd') or '',
                    'reason': item.get('reason') or '',
                    'created_at': item['created_at'],
                    'expires_at': item['expires_at'],
                    'status': item['status'],
                }
                for item in self._pending.values()
            ]
            return {'pending': pending, 'recent': list(self._recent)}

    def _validate_request(self, body):
        if not isinstance(body, dict):
            raise LocalBridgeError(400, 'Payload harus berupa objek JSON.')
        op = body.get('op')
        if op not in ALLOWED_OPS:
            raise LocalBridgeError(400, 'Operasi tidak didukung.')
        reason = str(body.get('reason') or '').strip()[:300]

        if op in BRAIN_OPS:
            if not self.brain_python or not self.brain_script:
                raise LocalBridgeError(400, 'Brain CLI belum dikonfigurasi pada daemon.')
            query = str(body.get('query') or '').strip()[:250]
            default_path = str(self.allowed_roots[0]) if self.allowed_roots else ''
            brain_path = str(body.get('path') or default_path).strip()
            if not brain_path:
                raise LocalBridgeError(400, 'path workspace wajib untuk brain.')
            payload = {'path': brain_path, 'query': query}
            if body.get('domain'):
                payload['domain'] = str(body['domain']).strip()[:40]
            if body.get('session'):
                payload['session'] = str(body['session']).strip()[:80]
            if op == 'brain_search' and isinstance(body.get('limit'), int):
                payload['limit'] = max(1, min(20, body['limit']))
            return {
                'op': op,
                'path': brain_path,
                'brain_payload': payload,
                'reason': reason,
                'summary': f'{op}: {query[:60]}',
            }

        if op == 'list_dir':
            target = self._check_path(body.get('path'), must_exist=True)
            if not target.is_dir():
                raise LocalBridgeError(400, 'Target bukan direktori.')
            return {'op': op, 'resolved_path': target, 'path': str(target), 'reason': reason,
                    'summary': f'List direktori {target}'}

        if op == 'read_file':
            target = self._check_path(body.get('path'), must_exist=True)
            self._check_not_risky(target)
            if not target.is_file():
                raise LocalBridgeError(400, 'Target bukan berkas.')
            if target.stat().st_size > MAX_FILE_BYTES:
                raise LocalBridgeError(400, 'Ukuran berkas melebihi batas 100 KB.')
            return {'op': op, 'resolved_path': target, 'path': str(target), 'reason': reason,
                    'summary': f'Baca berkas {target}'}

        if op == 'write_file':
            target = self._check_path(body.get('path'), must_exist=False)
            self._check_not_risky(target)
            content = body.get('content')
            if not isinstance(content, str):
                raise LocalBridgeError(400, 'content harus string.')
            if len(content.encode('utf-8')) > MAX_FILE_BYTES:
                raise LocalBridgeError(400, 'Ukuran konten melebihi batas 100 KB.')
            return {'op': op, 'resolved_path': target, 'path': str(target), 'content': content,
                    'reason': reason, 'summary': f'Tulis berkas {target} ({len(content)} chars)'}

        # run_command
        command = body.get('command')
        if not isinstance(command, str) or not command.strip() or len(command) > 2000:
            raise LocalBridgeError(400, 'command tidak valid.')
        cwd_raw = body.get('cwd') or (str(self.allowed_roots[0]) if self.allowed_roots else '')
        cwd = self._check_path(cwd_raw, must_exist=True)
        if not cwd.is_dir():
            raise LocalBridgeError(400, 'cwd bukan direktori.')
        timeout_sec = body.get('timeout_sec', 15)
        if isinstance(timeout_sec, bool) or not isinstance(timeout_sec, (int, float)):
            timeout_sec = 15
        timeout_clamped = max(1, min(30, int(timeout_sec)))
        return {
            'op': op,
            'command': command.strip(),
            'cwd': str(cwd),
            'timeout_sec': timeout_clamped,
            'reason': reason,
            'summary': f'Jalankan perintah di {cwd}: {command.strip()[:80]}',
        }

    def _execute_validated(self, spec):
        op = spec['op']
        if op in BRAIN_OPS:
            action = 'recall' if op == 'brain_recall' else 'search'
            proc = subprocess.run(
                [self.brain_python, self.brain_script, action, '-'],
                input=json.dumps(spec['brain_payload'], ensure_ascii=False),
                capture_output=True,
                text=True,
                timeout=15,
                encoding='utf-8',
                errors='replace',
            )
            raw_out = _SECRET_GUARD.redact_text((proc.stdout or '')[:MAX_OUTPUT_BYTES])
            raw_err = _SECRET_GUARD.redact_text((proc.stderr or '')[:2000])
            parsed = None
            try:
                parsed = json.loads(raw_out) if raw_out.strip() else None
            except ValueError:
                parsed = None
            self._audit(op, path=spec.get('path', ''), status='executed' if proc.returncode == 0 else 'error',
                        nbytes=len(raw_out.encode('utf-8')))
            return {
                'untrusted_data': True,
                'returncode': proc.returncode,
                'data': parsed if parsed is not None else raw_out,
                'stderr': raw_err,
            }

        if op == 'list_dir':
            entries = []
            for entry in sorted(spec['resolved_path'].iterdir(), key=lambda p: p.name.casefold())[:200]:
                kind = 'symlink' if entry.is_symlink() else ('dir' if entry.is_dir() else 'file')
                entries.append({'name': entry.name, 'type': kind})
            self._audit(op, path=spec['path'], status='executed', nbytes=len(entries))
            return {'path': spec['path'], 'entries': entries}

        if op == 'read_file':
            text = spec['resolved_path'].read_text(encoding='utf-8', errors='replace')
            redacted = _SECRET_GUARD.redact_text(text)
            self._audit(op, path=spec['path'], status='executed', nbytes=len(redacted.encode('utf-8')))
            return {
                'path': spec['path'],
                'content': redacted,
                'redacted': redacted != text,
                'untrusted_data': True,
            }

        if op == 'write_file':
            target = spec['resolved_path']
            self._snapshot_before_write(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(spec['content'], encoding='utf-8')
            nbytes = len(spec['content'].encode('utf-8'))
            self._audit(op, path=spec['path'], status='executed', nbytes=nbytes)
            return {'path': spec['path'], 'bytes': nbytes}

        if op == 'run_command':
            proc = subprocess.run(
                spec['command'],
                shell=True,
                cwd=spec['cwd'],
                capture_output=True,
                text=True,
                timeout=spec['timeout_sec'],
                encoding='utf-8',
                errors='replace',
            )
            stdout = _SECRET_GUARD.redact_text((proc.stdout or '')[:MAX_OUTPUT_BYTES])
            stderr = _SECRET_GUARD.redact_text((proc.stderr or '')[:MAX_OUTPUT_BYTES])
            self._audit(op, cwd=spec['cwd'], status='executed', nbytes=len(stdout.encode('utf-8')))
            return {
                'returncode': proc.returncode,
                'stdout': stdout,
                'stderr': stderr,
                'untrusted_data': True,
            }
        raise LocalBridgeError(400, 'Operasi tidak dikenal.')

    def submit_request(self, body):
        self._require_enabled()
        spec = self._validate_request(body)
        with self._lock:
            self._refresh_policy_locked()
            self._prune_expired_locked()
            # Brain recall/search uses its own bounded untrusted-data contract when configured.
            if spec['op'] in BRAIN_OPS and self.allow_brain_auto:
                result = self._execute_validated(spec)
                return {'status': 'executed', 'op': spec['op'], 'result': result}
            # Never auto-approve write_file or run_command even when read_only_auto is enabled.
            if spec['op'] in READ_ONLY_OPS and self._read_only_auto:
                result = self._execute_validated(spec)
                return {'status': 'executed', 'op': spec['op'], 'result': result}

            if len(self._pending) >= MAX_PENDING:
                raise LocalBridgeError(429, 'Antrean persetujuan penuh.')
            now = time.time()
            approval_id = uuid.uuid4().hex[:16]
            record = {
                **spec,
                'approval_id': approval_id,
                'created_at': now,
                'expires_at': now + APPROVAL_TTL_SECONDS,
                'status': 'pending',
            }
            self._pending[approval_id] = record
            self._audit(spec['op'], path=spec.get('path', ''), cwd=spec.get('cwd', ''), status='pending')
            return {
                'status': 'pending_approval',
                'approval_id': approval_id,
                'op': spec['op'],
                'summary': spec['summary'],
                'expires_at': record['expires_at'],
            }

    def approve(self, approval_id):
        self._require_enabled()
        if not isinstance(approval_id, str) or not APPROVAL_ID_RE.fullmatch(approval_id):
            raise LocalBridgeError(400, 'approval_id tidak valid.')
        with self._lock:
            self._prune_expired_locked()
            record = self._pending.pop(approval_id, None)
            if record is None:
                raise LocalBridgeError(409, 'Permintaan persetujuan tidak ditemukan, sudah diproses, atau kedaluwarsa.')
            now = time.time()
            try:
                result = self._execute_validated(record)
                record['status'] = 'executed'
                record['resolved_at'] = now
                self._record_recent_locked(record)
                return {'status': 'executed', 'approval_id': approval_id, 'op': record['op'], 'result': result}
            except Exception as exc:
                record['status'] = 'failed'
                record['resolved_at'] = now
                self._record_recent_locked(record)
                self._audit(record['op'], path=record.get('path', ''), status='failed')
                return {'status': 'failed', 'approval_id': approval_id, 'op': record['op'], 'error': str(exc)}

    def reject(self, approval_id):
        if not isinstance(approval_id, str) or not APPROVAL_ID_RE.fullmatch(approval_id):
            raise LocalBridgeError(400, 'approval_id tidak valid.')
        with self._lock:
            self._prune_expired_locked()
            record = self._pending.pop(approval_id, None)
            if record is None:
                raise LocalBridgeError(409, 'Permintaan persetujuan tidak ditemukan, sudah diproses, atau kedaluwarsa.')
            record['status'] = 'rejected'
            record['resolved_at'] = time.time()
            self._record_recent_locked(record)
            self._audit(record['op'], path=record.get('path', ''), status='rejected')
            return {'status': 'rejected', 'approval_id': approval_id, 'op': record['op']}


def make_handler(daemon):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send(self, code, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _authorized(self):
            if not daemon.check_token(self.headers.get('Authorization', '')):
                self._send(401, {'ok': False, 'error': 'Unauthorized'})
                return False
            return True

        def _read_json(self):
            length = int(self.headers.get('Content-Length') or '0')
            if length < 0 or length > 256 * 1024:
                raise LocalBridgeError(413, 'Payload terlalu besar.')
            raw = self.rfile.read(length) if length else b'{}'
            try:
                return json.loads(raw.decode('utf-8') or '{}')
            except ValueError as exc:
                raise LocalBridgeError(400, 'JSON tidak valid.') from exc

        def do_GET(self):
            if not self._authorized():
                return
            try:
                if self.path == '/health':
                    self._send(200, daemon.health())
                elif self.path == '/approvals':
                    self._send(200, daemon.list_approvals())
                else:
                    self._send(404, {'ok': False, 'error': 'Not found'})
            except LocalBridgeError as exc:
                self._send(exc.status, {'ok': False, 'error': exc.message})

        def do_POST(self):
            if not self._authorized():
                return
            try:
                if self.path == '/request':
                    self._send(200, daemon.submit_request(self._read_json()))
                elif self.path == '/policy':
                    self._send(200, daemon.set_policy(self._read_json()))
                elif self.path.startswith('/approvals/') and self.path.endswith('/approve'):
                    aid = self.path[len('/approvals/'):-len('/approve')]
                    self._send(200, daemon.approve(aid))
                elif self.path.startswith('/approvals/') and self.path.endswith('/reject'):
                    aid = self.path[len('/approvals/'):-len('/reject')]
                    self._send(200, daemon.reject(aid))
                else:
                    self._send(404, {'ok': False, 'error': 'Not found'})
            except LocalBridgeError as exc:
                self._send(exc.status, {'ok': False, 'error': exc.message})

    return Handler


def start_server(daemon, port=4720, host='127.0.0.1'):
    if not is_allowed_bind_host(host):
        raise ValueError(f'Bind host tidak diizinkan (hanya loopback atau Tailscale 100.64.0.0/10): {host}')
    return ThreadingHTTPServer((host, int(port)), make_handler(daemon))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default=os.environ.get('JOHN_LOCAL_BRIDGE_HOST', '127.0.0.1'))
    parser.add_argument('--port', type=int, default=int(os.environ.get('JOHN_LOCAL_BRIDGE_PORT', '4720')))
    parser.add_argument('--token', default=os.environ.get('JOHN_LOCAL_BRIDGE_TOKEN', ''))
    parser.add_argument('--allow-root', action='append', default=[])
    parser.add_argument('--state-dir', default=os.environ.get('JOHN_LOCAL_STATE_DIR', ''))
    parser.add_argument('--brain-python', default=os.environ.get('JOHN_BRAIN_PYTHON', ''))
    parser.add_argument('--brain-script', default=os.environ.get('JOHN_BRAIN_SCRIPT', ''))
    parser.add_argument('--no-brain-auto', action='store_true')
    args = parser.parse_args()
    roots = args.allow_root or [r for r in os.environ.get('JOHN_LOCAL_ALLOWED_ROOTS', '').split(os.pathsep) if r.strip()]
    daemon = LocalMachineDaemon(
        token=args.token,
        allowed_roots=roots,
        state_dir=args.state_dir or None,
        brain_python=args.brain_python or None,
        brain_script=args.brain_script or None,
        allow_brain_auto=not args.no_brain_auto,
    )
    srv = start_server(daemon, port=args.port, host=args.host)
    print(json.dumps({
        'listening': f'{args.host}:{srv.server_address[1]}',
        'allowed_roots': [str(r) for r in daemon.allowed_roots],
        'state_dir': str(daemon.state_dir) if daemon.state_dir else None,
        'brain_enabled': bool(daemon.brain_python and daemon.brain_script),
    }))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()
