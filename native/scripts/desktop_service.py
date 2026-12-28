"""Hermes Desktop service: startup rules, and the owner's login kept outside the repository.

Run on the VPS by the owner, in a terminal, with the Python that John runs on:
  cd ~/.local/share/john-native
  $(cat launchers/receive-deploy-python) code/native/scripts/desktop_service.py
That sets the username and password. Add --trust to give that login the owner's rights in chat.
"""

import argparse
import getpass
import ipaddress
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

TAILSCALE = tuple(ipaddress.ip_network(net) for net in ('100.64.0.0/10', 'fd7a:115c:a1e0::/48'))
UNIT = 'john-desktop'
PREFIX = 'HERMES_DASHBOARD_BASIC_AUTH_'


def require_tailscale(host):
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is None or not any(address in net for net in TAILSCALE):
        raise SystemExit('Desktop service refuses to start: the address must be a Tailscale address.')
    return str(address)


def prepare(argv, environ, home):
    """Refuse any address outside Tailscale and give Desktop the tools of the owner DM."""
    require_tailscale(argv[argv.index('--host') + 1] if '--host' in argv[:-1] else '')
    # This flag would start a second reminder scheduler and an orphan-gateway reaper here.
    environ.pop('HERMES_DESKTOP', None)
    from ruamel.yaml import YAML
    config = YAML(typ='safe').load((Path(home) / 'config.yaml').read_text(encoding='utf-8')) or {}
    toolsets = (config.get('platform_toolsets') or {}).get('whatsapp')
    if not isinstance(toolsets, list) or 'john' not in toolsets:
        raise SystemExit('Desktop service refuses to start: the owner tool list is missing.')
    environ['HERMES_TUI_TOOLSETS'] = ','.join(toolsets)


def lock_updates():
    """The app offers a one-click update of this server, but John runs on a pinned Hermes."""
    from hermes_cli import web_server_files
    web_server_files._dashboard_local_update_managed_externally = lambda: True


def same_login(transport):
    """The login shared by every client on one chat, or None if any of them differs or has none."""
    from tui_gateway.methods_browser_control import _is_authenticated_identity, _principal_digest
    logins = [getattr(client, 'auth_identity', None) for client in transport.transports()]
    if not logins or not all(map(_is_authenticated_identity, logins)):
        return None
    return logins[0] if len(set(map(_principal_digest, logins))) == 1 else None


def keep_login_on_shared_chats():
    """One app window opens several connections. Hermes merges them and drops the login they share."""
    from tui_gateway.transport import FanoutTransport
    FanoutTransport.auth_identity = property(same_login)


def label_chats_desktop():
    """The app reopens a chat without naming itself, and Hermes would then call it a terminal chat.

    Must run before `tui_gateway.server` loads, which copies this function.
    """
    from tui_gateway import agent_factory
    agent_factory._resolve_session_platform = lambda: 'desktop'


def read_settings(path):
    if not path.is_file():
        return {}
    return dict(line.split('=', 1) for line in path.read_text(encoding='utf-8').splitlines() if '=' in line)


def write_settings(path, values):
    if any(re.search(r'[\s"\'\\]', value) for value in values.values()):
        raise ValueError('Desktop settings must not contain spaces or quotes.')
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    pending = path.with_name(path.name + '.new')
    pending.unlink(missing_ok=True)
    with open(os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as file:
        file.write(''.join(f'{key}={value}\n' for key, value in values.items()))
    pending.replace(path)


def set_login(path, username, password, host, hash_password):
    """A new login signs every device out. The owner's rights stay only with the same username."""
    if not re.fullmatch(r'[A-Za-z0-9._-]{1,32}', username):
        raise ValueError('Username hanya boleh huruf, angka, titik, garis bawah, dan strip (maksimal 32).')
    if len(password) < 12:
        raise ValueError('Kata sandi minimal 12 karakter.')
    old = read_settings(path)
    values = {'JOHN_DESKTOP_HOST': require_tailscale(host), 'JOHN_DESKTOP_PYTHON': sys.executable,
              PREFIX + 'USERNAME': username, PREFIX + 'PASSWORD_HASH': hash_password(password),
              PREFIX + 'SECRET': secrets.token_hex(32)}
    if old.get(PREFIX + 'USERNAME') == username and old.get('JOHN_DESKTOP_PRINCIPAL'):
        values['JOHN_DESKTOP_PRINCIPAL'] = old['JOHN_DESKTOP_PRINCIPAL']
    write_settings(path, values)


def trust_login(path, digest):
    values = read_settings(path)
    if not values.get(PREFIX + 'USERNAME'):
        raise ValueError('Buat login dulu.')
    values['JOHN_DESKTOP_PRINCIPAL'] = digest({'user_id': values[PREFIX + 'USERNAME'], 'provider': 'basic'})
    write_settings(path, values)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path, default=Path.home() / '.local/share/john-native')
    parser.add_argument('--trust', action='store_true')
    args = parser.parse_args()
    sys.path.insert(0, str(args.root / 'hermes-source'))
    import hermes_bootstrap  # noqa: F401
    path = args.root / 'private/desktop.env'
    try:
        if args.trust:
            from tui_gateway.methods_browser_control import _principal_digest
            trust_login(path, _principal_digest)
        else:
            from plugins.dashboard_auth.basic import hash_password
            username = input('Username baru: ').strip()
            password = getpass.getpass('Kata sandi baru (minimal 12 karakter): ')
            if password != getpass.getpass('Ulangi kata sandi: '):
                raise ValueError('Kata sandinya tidak sama.')
            host = subprocess.check_output(['tailscale', 'ip', '-4'], text=True).split()[0]
            set_login(path, username, password, host, hash_password)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    subprocess.run(['systemctl', '--user', 'try-restart', UNIT], check=False)
    print('Tersimpan.')


if __name__ == '__main__':
    main()
