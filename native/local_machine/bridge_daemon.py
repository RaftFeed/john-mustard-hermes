"""Loopback-only local Windows machine bridge daemon for John Mustard."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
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
APPROVAL_TTL_SECONDS = 600
APPROVAL_ID_RE = re.compile(r'^[a-zA-Z0-9_-]{1,80}$')
ALLOWED_OPS = frozenset({'list_dir', 'read_file', 'write_file', 'run_command'})
READ_ONLY_OPS = frozenset({'list_dir', 'read_file'})


class LocalBridgeError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class LocalMachineDaemon:
    """Thread-safe approval queue, policy engine, and whitelisted local executors."""

    def __init__(self, *, token, allowed_roots):
        if not isinstance(token, str) or len(token.strip()) < 16:
            raise ValueError('Token bridge minimal 16 karakter.')
        self.token = token.strip()
        self.allowed_roots = [Path(root).resolve(strict=True) for root in (allowed_roots or ())]
        for root in self.allowed_roots:
            if not root.is_dir():
                raise ValueError(f'Allowed root bukan direktori: {root}')
        self._lock = threading.Lock()
        self._read_only_auto = False
        self._read_only_until = 0.0
        self._pending = {}
        self._recent = []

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
        if candidate.is_symlink():
            resolved = candidate.resolve(strict=must_exist)
        else:
            resolved = candidate.resolve(strict=must_exist)
        if not any(resolved == root or resolved.is_relative_to(root) for root in self.allowed_roots):
            raise LocalBridgeError(403, 'Path berada di luar direktori whitelist.')
        return resolved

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

        if op == 'list_dir':
            target = self._check_path(body.get('path'), must_exist=True)
            if not target.is_dir():
                raise LocalBridgeError(400, 'Target bukan direktori.')
            return {'op': op, 'resolved_path': target, 'path': str(target), 'reason': reason,
                    'summary': f'List direktori {target}'}

        if op == 'read_file':
            target = self._check_path(body.get('path'), must_exist=True)
            if not target.is_file():
                raise LocalBridgeError(400, 'Target bukan berkas.')
            if target.stat().st_size > MAX_FILE_BYTES:
                raise LocalBridgeError(400, 'Ukuran berkas melebihi batas 100 KB.')
            return {'op': op, 'resolved_path': target, 'path': str(target), 'reason': reason,
                    'summary': f'Baca berkas {target}'}

        if op == 'write_file':
            target = self._check_path(body.get('path'), must_exist=False)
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
        if op == 'list_dir':
            entries = []
            for entry in sorted(spec['resolved_path'].iterdir(), key=lambda p: p.name.casefold())[:200]:
                kind = 'symlink' if entry.is_symlink() else ('dir' if entry.is_dir() else 'file')
                entries.append({'name': entry.name, 'type': kind})
            return {'path': spec['path'], 'entries': entries}

        if op == 'read_file':
            text = spec['resolved_path'].read_text(encoding='utf-8', errors='replace')
            return {'path': spec['path'], 'content': text}

        if op == 'write_file':
            target = spec['resolved_path']
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(spec['content'], encoding='utf-8')
            return {'path': spec['path'], 'bytes': len(spec['content'].encode('utf-8'))}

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
            return {
                'returncode': proc.returncode,
                'stdout': (proc.stdout or '')[:MAX_OUTPUT_BYTES],
                'stderr': (proc.stderr or '')[:MAX_OUTPUT_BYTES],
            }
        raise LocalBridgeError(400, 'Operasi tidak dikenal.')

    def submit_request(self, body):
        spec = self._validate_request(body)
        with self._lock:
            self._refresh_policy_locked()
            self._prune_expired_locked()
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
            return {
                'status': 'pending_approval',
                'approval_id': approval_id,
                'op': spec['op'],
                'summary': spec['summary'],
                'expires_at': record['expires_at'],
            }

    def approve(self, approval_id):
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


def start_server(daemon, port=4720):
    server = ThreadingHTTPServer(('127.0.0.1', int(port)), make_handler(daemon))
    return server


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=int(os.environ.get('JOHN_LOCAL_BRIDGE_PORT', '4720')))
    parser.add_argument('--token', default=os.environ.get('JOHN_LOCAL_BRIDGE_TOKEN', ''))
    parser.add_argument('--allow-root', action='append', default=[])
    args = parser.parse_args()
    roots = args.allow_root or [r for r in os.environ.get('JOHN_LOCAL_ALLOWED_ROOTS', '').split(os.pathsep) if r.strip()]
    daemon = LocalMachineDaemon(token=args.token, allowed_roots=roots)
    srv = start_server(daemon, port=args.port)
    print(json.dumps({'listening': f'127.0.0.1:{srv.server_address[1]}', 'allowed_roots': [str(r) for r in daemon.allowed_roots]}))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()
