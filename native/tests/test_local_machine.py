import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'local_machine'))
sys.path.insert(0, str(ROOT / 'plugins'))
sys.path.insert(0, str(ROOT / 'scripts'))

from agent import LocalMachineDaemon, start_server
from john.local_machine import execute_local_machine, validate_bridge_url
from john.identity import Caller
import dashboard_native


class LocalMachineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='john-local-machine-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.allowed = self.root / 'workspace'
        self.outside = self.root / 'outside'
        self.allowed.mkdir()
        self.outside.mkdir()
        (self.allowed / 'hello.txt').write_text('hello-world', encoding='utf-8')
        (self.outside / 'secret.txt').write_text('top-secret', encoding='utf-8')

        self.token = 'test-bridge-token-1234567890'
        self.daemon = LocalMachineDaemon(token=self.token, allowed_roots=[self.allowed])
        self.server = start_server(self.daemon, port=0)
        self.port = self.server.server_address[1]
        self.url = f'http://127.0.0.1:{self.port}'
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()

    def _raw_http(self, path, method='GET', body=None, token=None):
        headers = {}
        if token is not None:
            headers['Authorization'] = f'Bearer {token}'
        data = None if body is None else json.dumps(body).encode('utf-8')
        if data is not None:
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(f'{self.url}{path}', data=data, headers=headers, method=method)
        return urllib.request.urlopen(req, timeout=5)

    def test_daemon_requires_valid_bearer_token(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._raw_http('/health', token=None)
        self.assertEqual(ctx.exception.code, 401)
        with self.assertRaises(urllib.error.HTTPError) as ctx2:
            self._raw_http('/health', token='wrong-token')
        self.assertEqual(ctx2.exception.code, 401)

    def test_whitelist_blocks_traversal_and_outside_paths(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._raw_http('/request', method='POST', token=self.token, body={
                'op': 'read_file',
                'path': str(self.outside / 'secret.txt'),
            })
        self.assertEqual(ctx.exception.code, 403)

        with self.assertRaises(urllib.error.HTTPError) as ctx2:
            self._raw_http('/request', method='POST', token=self.token, body={
                'op': 'read_file',
                'path': str(self.allowed) + '/../outside/secret.txt',
            })
        self.assertEqual(ctx2.exception.code, 403)

    def test_default_ask_every_time_and_one_shot_approve_reject(self):
        res = json.loads(self._raw_http('/request', method='POST', token=self.token, body={
            'op': 'read_file',
            'path': str(self.allowed / 'hello.txt'),
            'reason': 'cek file',
        }).read())
        self.assertEqual(res['status'], 'pending_approval')
        aid = res['approval_id']

        approved = json.loads(self._raw_http(f'/approvals/{aid}/approve', method='POST', token=self.token, body={}).read())
        self.assertEqual(approved['status'], 'executed')
        self.assertEqual(approved['result']['content'], 'hello-world')

        # Replay must be rejected with 409
        with self.assertRaises(urllib.error.HTTPError) as replay:
            self._raw_http(f'/approvals/{aid}/approve', method='POST', token=self.token, body={})
        self.assertEqual(replay.exception.code, 409)

        # Reject flow
        res2 = json.loads(self._raw_http('/request', method='POST', token=self.token, body={
            'op': 'list_dir',
            'path': str(self.allowed),
        }).read())
        aid2 = res2['approval_id']
        rejected = json.loads(self._raw_http(f'/approvals/{aid2}/reject', method='POST', token=self.token, body={}).read())
        self.assertEqual(rejected['status'], 'rejected')

    def test_read_only_auto_executes_reads_but_still_queues_writes_and_commands(self):
        self._raw_http('/policy', method='POST', token=self.token, body={'read_only_auto': True, 'ttl_minutes': 15})
        read_res = json.loads(self._raw_http('/request', method='POST', token=self.token, body={
            'op': 'read_file',
            'path': str(self.allowed / 'hello.txt'),
        }).read())
        self.assertEqual(read_res['status'], 'executed')
        self.assertEqual(read_res['result']['content'], 'hello-world')

        write_res = json.loads(self._raw_http('/request', method='POST', token=self.token, body={
            'op': 'write_file',
            'path': str(self.allowed / 'new.txt'),
            'content': 'abc',
        }).read())
        self.assertEqual(write_res['status'], 'pending_approval')
        self.assertFalse((self.allowed / 'new.txt').exists())

        cmd_res = json.loads(self._raw_http('/request', method='POST', token=self.token, body={
            'op': 'run_command',
            'command': 'echo hi',
            'cwd': str(self.allowed),
        }).read())
        self.assertEqual(cmd_res['status'], 'pending_approval')

    def test_plugin_tool_enforces_owner_dm_and_loopback_url(self):
        cfg = {'JOHN_LOCAL_BRIDGE_URL': self.url, 'JOHN_LOCAL_BRIDGE_TOKEN': self.token}.get
        owner_dm = Caller('628111@s.whatsapp.net', ('628111@s.whatsapp.net',), True)
        owner_group = Caller('120363000@g.us', ('628111@s.whatsapp.net',), True)
        non_owner = Caller('628999@s.whatsapp.net', ('628999@s.whatsapp.net',), False)

        with self.assertRaises(PermissionError):
            execute_local_machine('john_local_machine', {'action': 'status'}, caller=non_owner, read_config=cfg)
        with self.assertRaises(PermissionError):
            execute_local_machine('john_local_machine', {'action': 'status'}, caller=owner_group, read_config=cfg)
        with self.assertRaises(ValueError):
            validate_bridge_url('http://192.168.1.50:4720')

        status = execute_local_machine('john_local_machine', {'action': 'status'}, caller=owner_dm, read_config=cfg)
        self.assertTrue(status['connected'])
        queued = execute_local_machine('john_local_machine', {
            'action': 'read_file',
            'path': str(self.allowed / 'hello.txt'),
        }, caller=owner_dm, read_config=cfg)
        self.assertEqual(queued['status'], 'pending_approval')
        approved = execute_local_machine('john_local_machine', {
            'action': 'approve',
            'approval_id': queued['approval_id'],
        }, caller=owner_dm, read_config=cfg)
        self.assertEqual(approved['status'], 'executed')
        self.assertEqual(approved['result']['content'], 'hello-world')

    def test_dashboard_native_local_machine_operations(self):
        prev_url = os.environ.get('JOHN_LOCAL_BRIDGE_URL')
        prev_tok = os.environ.get('JOHN_LOCAL_BRIDGE_TOKEN')
        os.environ['JOHN_LOCAL_BRIDGE_URL'] = self.url
        os.environ['JOHN_LOCAL_BRIDGE_TOKEN'] = self.token
        try:
            st = dashboard_native.response({'action': 'local_machine_status'}, self.root)
            self.assertTrue(st['ok'])
            self.assertTrue(st['result']['connected'])

            pol = dashboard_native.response({'action': 'local_machine_policy', 'read_only_auto': True, 'ttl_minutes': 10}, self.root)
            self.assertTrue(pol['ok'])
            self.assertTrue(pol['result']['read_only_auto'])

            # Queue a write and approve it via dashboard_native
            q = json.loads(self._raw_http('/request', method='POST', token=self.token, body={
                'op': 'write_file',
                'path': str(self.allowed / 'dash.txt'),
                'content': 'via-dash',
            }).read())
            ap = dashboard_native.response({'action': 'local_machine_approve', 'approval_id': q['approval_id']}, self.root)
            self.assertTrue(ap['ok'])
            self.assertEqual((self.allowed / 'dash.txt').read_text(encoding='utf-8'), 'via-dash')
        finally:
            if prev_url is None:
                os.environ.pop('JOHN_LOCAL_BRIDGE_URL', None)
            else:
                os.environ['JOHN_LOCAL_BRIDGE_URL'] = prev_url
            if prev_tok is None:
                os.environ.pop('JOHN_LOCAL_BRIDGE_TOKEN', None)
            else:
                os.environ['JOHN_LOCAL_BRIDGE_TOKEN'] = prev_tok
