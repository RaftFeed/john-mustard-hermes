"""Run Hermes against the current user's desktop, without a fixed D-Bus address."""

import os
from pathlib import Path
import re
import sys


def desktop_environment(proc=Path('/proc'), uid=None):
    uid = os.getuid() if uid is None else uid
    for entry in sorted(proc.iterdir()):
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            if (entry / 'comm').read_text().strip() not in {
                    'xfce4-session', 'gnome-session', 'plasmashell'}:
                continue
            values = dict(item.split('=', 1) for item in
                          (entry / 'environ').read_text().split('\0') if '=' in item)
            if not re.fullmatch(r':\d+(?:\.\d+)?', values.get('DISPLAY', '')):
                continue
            return {key: values[key] for key in
                    ('DISPLAY', 'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS') if key in values}
        except (OSError, UnicodeError):
            continue  # A desktop process may exit during discovery.
    return {}


if __name__ == '__main__':
    if len(sys.argv) < 2:
        raise SystemExit('Usage: desktop_runtime.py COMMAND [ARG ...]')
    env = {**os.environ, **desktop_environment(), 'NO_AT_BRIDGE': '0'}
    os.execvpe(sys.argv[1], sys.argv[1:], env)
