from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from desktop_runtime import desktop_environment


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
