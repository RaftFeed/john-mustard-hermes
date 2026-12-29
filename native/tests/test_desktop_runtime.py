from contextlib import contextmanager
from pathlib import Path
from importlib.util import find_spec
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import desktop_service
from desktop_runtime import desktop_environment


@contextmanager
def offline_server():
    # Hermes suppresses import-time errors, so check attempts after the import.
    with patch('socket.getaddrinfo', side_effect=AssertionError) as dns, \
            patch('socket.gethostbyname', side_effect=AssertionError) as lookup, \
            patch('socket.socket.connect', side_effect=AssertionError) as connect, \
            patch('hermes_cli.banner.prefetch_update_check'), \
            patch('hermes_cli.banner.source_check.check_for_updates', side_effect=AssertionError) as updates:
        yield
        for guard in (dns, lookup, connect, updates):
            guard.assert_not_called()


class DesktopRuntimeTests(unittest.TestCase):
    def test_only_local_desktop_session_variables_are_forwarded(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            session = proc / '123'
            session.mkdir()
            (session / 'comm').write_text('xfce4-session\n')
            (session / 'environ').write_text(
                'DISPLAY=:1001\0DBUS_SESSION_BUS_ADDRESS=unix:abstract=/tmp/desktop\0'
                'XAUTHORITY=/home/ubuntu/.Xauthority\0SECRET=never-forward\0')
            uid = session.stat().st_uid
            self.assertEqual(desktop_environment(proc, uid), {
                'DISPLAY': ':1001', 'DBUS_SESSION_BUS_ADDRESS': 'unix:abstract=/tmp/desktop',
                'XAUTHORITY': '/home/ubuntu/.Xauthority'})
            self.assertEqual(desktop_environment(proc, uid + 1), {})
            (session / 'environ').write_text('DISPLAY=remote.example:0\0')
            self.assertEqual(desktop_environment(proc, uid), {})

    def test_no_desktop_is_valid_for_headless_browser(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(desktop_environment(Path(directory), uid=1001), {})


class DesktopServiceTests(unittest.TestCase):
    def setUp(self):
        # Hermes initializes scratch paths and terminal settings during import.
        self.enterContext(patch.dict(os.environ))
        self.enterContext(patch.object(tempfile, 'tempdir', tempfile.tempdir))

    @unittest.skipUnless(find_spec('ruamel'), 'The Hermes YAML library is not installed.')
    def test_only_a_tailscale_address_starts_with_the_owner_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            argv = ['host_runtime.py', 'serve', '--host', '100.64.0.9']
            (home / 'config.yaml').write_text('platform_toolsets:\n  whatsapp: [john, terminal]\n')
            environ = {'HERMES_DESKTOP': '1'}
            desktop_service.prepare(argv, environ, home)
            self.assertEqual(environ, {'HERMES_TUI_TOOLSETS': 'john,terminal'})
            for host in ('0.0.0.0', '127.0.0.1', '192.168.1.2', '::', 'example.com', ''):
                with self.subTest(host=host), self.assertRaisesRegex(SystemExit, 'Tailscale'):
                    desktop_service.prepare([*argv[:-1], host], {}, home)
            for missing in (argv[:2], argv[:3]):
                with self.assertRaisesRegex(SystemExit, 'Tailscale'):
                    desktop_service.prepare(missing, {}, home)
            (home / 'config.yaml').write_text('platform_toolsets: {}\n')
            with self.assertRaisesRegex(SystemExit, 'tool list'):
                desktop_service.prepare(argv, {}, home)

    def test_login_is_private_and_rights_follow_the_same_username_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'private/desktop.env'
            python = patch.object(desktop_service.sys, 'executable', '/venv/bin/python')
            python.start()
            self.addCleanup(python.stop)

            def login(name, password='correct horse battery'):
                desktop_service.set_login(path, name, password, '100.64.0.9', lambda value: 'hash$' + str(len(value)))
                return desktop_service.read_settings(path)

            first = login('owner')
            self.assertNotIn('correct horse', path.read_text())
            self.assertNotIn('JOHN_DESKTOP_PRINCIPAL', first)
            if os.name != 'nt':
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            desktop_service.trust_login(path, lambda who: f"{who['provider']}:{who['user_id']}")
            self.assertEqual(desktop_service.read_settings(path)['JOHN_DESKTOP_PRINCIPAL'], 'basic:owner')
            second = login('owner')
            self.assertEqual(second['JOHN_DESKTOP_PRINCIPAL'], 'basic:owner')
            key = desktop_service.PREFIX + 'SECRET'
            self.assertNotEqual(first[key], second[key])
            self.assertNotIn('JOHN_DESKTOP_PRINCIPAL', login('someone'))
            for name, password in (('bad name', 'correct horse battery'), ('owner', 'short')):
                with self.assertRaises(ValueError):
                    login(name, password)

    @unittest.skipUnless(find_spec('ruamel') and not os.environ.get('JOHN_SKIP_HERMES_TESTS'), 'Needs the pinned Hermes.')
    def test_app_cannot_update_the_pinned_server(self):
        import asyncio
        import upstream  # noqa: F401
        from hermes_cli import web_server_files
        from hermes_cli.web_routers import actions
        name = '_dashboard_local_update_managed_externally'
        with patch.object(web_server_files, name, getattr(web_server_files, name)), \
                patch.object(actions, '_record_completed_action'), \
                patch.object(actions, '_spawn_hermes_action', side_effect=AssertionError('update started')):
            desktop_service.lock_updates()
            self.assertFalse(asyncio.run(actions.update_hermes())['ok'])
            check = asyncio.run(actions.check_hermes_update())
            self.assertFalse(check['update_available'] or check['can_apply'])

    @unittest.skipUnless(find_spec('ruamel') and not os.environ.get('JOHN_SKIP_HERMES_TESTS'), 'Needs the pinned Hermes.')
    def test_chat_reopened_without_a_label_is_a_desktop_chat(self):
        import subprocess
        import upstream
        # A fresh process, because the label must be set before the server module loads.
        code = ('import sys; sys.path[:0] = sys.argv[1:4]; import desktop_service; '
                'from test_desktop_runtime import offline_server\n'
                'with offline_server():\n    {}'
                'from tui_gateway import server; '
                'print(*map(server._resolve_session_source, (None, "", "tui")), server._session_source({{}}))')
        with tempfile.TemporaryDirectory() as home:
            def labels(setup):
                return subprocess.run(
                    [sys.executable, '-c', code.format(setup), str(upstream.SOURCE), str(Path(desktop_service.__file__).parent),
                     str(Path(__file__).resolve().parent)],
                    env={**os.environ, 'HERMES_HOME': home, 'HERMES_DESKTOP': ''}, cwd=home,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60, check=True
                ).stdout.splitlines()[-1].split()  # Hermes moves prints to stderr.
            self.assertEqual(labels(''), ['tui'] * 4)
            self.assertEqual(labels('desktop_service.lock_updates(); desktop_service.keep_login_on_shared_chats(); '
                                    'desktop_service.label_chats_desktop(); '), ['desktop', 'desktop', 'tui', 'desktop'])

    @unittest.skipUnless(find_spec('ruamel') and not os.environ.get('JOHN_SKIP_HERMES_TESTS'), 'Needs the pinned Hermes.')
    def test_merged_connections_keep_a_login_only_when_all_share_it(self):
        from types import SimpleNamespace
        import upstream  # noqa: F401
        self.enterContext(offline_server())
        from tui_gateway import server
        from tui_gateway.transport import FanoutTransport
        owner, same, other = ({'user_id': name, 'provider': 'basic'} for name in ('owner', 'owner', 'someone'))
        browser = server._methods_browser_control
        internal = {'user_id': browser._INTERNAL_USER_ID, 'provider': browser._INTERNAL_PROVIDER}

        def principal(*logins):
            shared = FanoutTransport(*(SimpleNamespace(auth_identity=login) for login in logins))
            chat = {'session_key': 'k', 'source': 'desktop', 'transport': shared}
            with patch.object(server, '_session_for_key', return_value=chat), \
                    patch('gateway.session_context.set_session_vars') as bound:
                server._set_session_context('k')
            return bound.call_args.kwargs['browser_control_principal']

        self.assertFalse(hasattr(FanoutTransport, 'auth_identity'))
        self.addCleanup(lambda: delattr(FanoutTransport, 'auth_identity'))
        desktop_service.keep_login_on_shared_chats()
        expected = browser._principal_digest(owner)
        self.assertEqual(principal(owner, same), expected)
        for logins in ((), (owner, other), (owner, None), (None, owner), (owner, {}), (owner, internal)):
            with self.subTest(logins=logins):
                self.assertEqual(principal(*logins), '')

    def test_unit_is_optional_and_has_no_address_or_scheduler(self):
        unit = (Path(__file__).parents[1] / 'host/john-desktop.service').read_text(encoding='utf-8')
        self.assertIn('--host ${JOHN_DESKTOP_HOST}', unit)
        self.assertIn('EnvironmentFile=%h/.local/share/john-native/private/desktop.env', unit)
        self.assertIn('MemoryMax=', unit)
        self.assertNotRegex(unit, r'\d+\.\d+\.\d+\.\d+|HERMES_DESKTOP=|john-native\.service|OnFailure')
        native = (Path(__file__).parents[1] / 'host/john-native.service').read_text(encoding='utf-8')
        self.assertNotIn('john-desktop', native)
