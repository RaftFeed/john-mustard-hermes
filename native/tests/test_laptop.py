"""The laptop wrapper, and on Windows the real door script with a temporary state folder."""

import base64
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import laptop  # noqa: E402

DOOR = Path(__file__).resolve().parents[1] / 'laptop/door.ps1'


def sent(argv):
    door, _, encoded = argv[-1].partition(' ')
    assert door == 'john-door-1', argv[-1]
    return json.loads(base64.b64decode(encoded))


class LaptopCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / 'laptop.json').write_text(json.dumps({'host': 'fixture', 'key': '/fixture', 'address': '127.0.0.1'}), encoding='utf-8')

    def laptop(self, *argv, runner):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = laptop.main(list(argv), root=self.root, runner=runner)
        return code, out.getvalue(), err.getvalue()

    def log(self):
        return [json.loads(line) for line in (self.root / 'laptop-log.jsonl').read_text(encoding='utf-8').splitlines()]


class WrapperTests(LaptopCase):
    def reply(self, reply, code=0):
        self.requests = []

        def runner(argv, **_):
            self.requests.append(sent(argv))
            return SimpleNamespace(returncode=code, stdout=(json.dumps(reply) + '\n\n').encode())
        return runner

    def test_exit_code_output_and_log(self):
        secret = 'ghp_' + 'a1B2' * 9
        code, out, err = self.laptop('run', '--timeout', '9', 'echo ' + secret, runner=self.reply(
            {'ok': True, 'exit': 3, 'out': 'hasil ' + secret, 'err': 'salah'}))
        self.assertEqual((code, err), (3, 'salah'))
        self.assertIn('hasil [REDACTED', out)
        self.assertEqual(self.requests[0]['command'], 'echo ' + secret)
        entry = self.log()[0]
        self.assertEqual((entry['op'], entry['exit']), ('run', 3))
        self.assertNotIn(secret, json.dumps(entry))

    def test_cut_access_is_reported_and_logged(self):
        code, _, err = self.laptop('status', runner=self.reply({}, code=255))
        self.assertEqual(code, 1)
        self.assertIn('jangan mencari jalan lain', err)
        self.assertIn('tidak terjangkau', self.log()[0]['error'])

    def test_credential_files_are_refused_before_connecting(self):
        runner = self.reply({'ok': True})
        for argv in (('get', 'C:\\x\\.env', 'y'), ('put', 'y', 'C:\\x\\id_ed25519')):
            self.assertEqual(self.laptop(*argv, runner=runner)[0], 1, argv)
        self.assertEqual(self.requests, [])

    def test_other_failures_are_never_repeated(self):
        code, _, _ = self.laptop('run', 'whoami', runner=self.reply({'ok': False, 'error': 'gagal'}))
        self.assertEqual((code, len(self.requests)), (1, 1))

    def test_long_command_is_refused_before_it_can_stall(self):
        code, _, err = self.laptop('run', 'x' * 60_000, runner=self.reply({'ok': True}))
        self.assertEqual((code, self.requests), (1, []))
        self.assertIn('laptop put', err)

    def test_upload_address_works_only_with_its_secret_path(self):
        source = self.root / 'a.bin'
        source.write_bytes(b'isi')
        seen = []

        def runner(argv, **_):
            url = sent(argv)['url']
            with urllib.request.urlopen(url) as response:
                seen.append(response.read())
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(url[:-1])
            seen.append(url)
            return SimpleNamespace(returncode=0, stdout=b'{"ok": true}\n\n')

        self.assertEqual(self.laptop('put', str(source), 'C:/a.bin', runner=runner)[0], 0)
        self.assertEqual(seen[0], b'isi')
        with self.assertRaises(OSError):
            urllib.request.urlopen(seen[1], timeout=5)

    def test_recall_is_labelled_untrusted(self):
        _, out, _ = self.laptop('recall', 'topik', runner=self.reply({'ok': True, 'exit': 0, 'out': 'x', 'err': ''}))
        self.assertIn('tidak tepercaya', out)


@unittest.skipUnless(os.name == 'nt', 'The door runs on Windows.')
class DoorTests(LaptopCase):
    def door(self, argv, **_):
        env = {**os.environ, 'SSH_ORIGINAL_COMMAND': argv[-1]}
        return subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                               '-File', str(DOOR), '-State', str(self.root)], stdin=subprocess.DEVNULL, env=env,
                              capture_output=True, timeout=90)

    def door_log(self):
        return [json.loads(line) for line in (self.root / 'log.jsonl').read_text(encoding='utf-8').splitlines()]

    def test_busy_log_delays_a_request_but_does_not_fail_it(self):
        log = self.root / 'log.jsonl'
        holder = subprocess.Popen(
            ['powershell.exe', '-NoProfile', '-Command',
             f"$f = [IO.File]::Open('{log}', 'OpenOrCreate', 'Write', 'None'); 'siap'; Start-Sleep 3; $f.Dispose()"],
            stdout=subprocess.PIPE)
        self.addCleanup(holder.stdout.close)
        self.addCleanup(holder.wait)
        self.assertIn(b'siap', holder.stdout.readline())
        code, out, err = self.laptop('run', "'jalan'", runner=self.door)
        self.assertEqual((code, out.strip()), (0, 'jalan'), err)
        self.assertEqual([entry['op'] for entry in self.door_log()], ['run', 'run selesai'])

    def test_command_result_and_log(self):
        code, out, err = self.laptop(
            'run', '--cwd', str(self.root), "(Get-Location).Path; 'é 🙂 \"kutip\"'; cmd /c 'echo salah 1>&2 & exit 7'",
            runner=self.door)
        self.assertEqual(code, 7, err)
        self.assertEqual(out.splitlines(), [str(self.root), 'é 🙂 "kutip"'])
        self.assertIn('salah', err)
        first, last = self.door_log()
        self.assertEqual((first['op'], last['op'], last['exit']), ('run', 'run selesai', 7))
        self.assertIn('Get-Location', first['command'])

    def test_plain_ssh_is_refused_and_logged(self):
        for command in ('whoami', 'john-door-1', 'john-door-1 e30=; whoami'):
            result = self.door([command])
            self.assertEqual(result.returncode, 1)
            self.assertFalse(json.loads(result.stdout.split(b'\n')[0])['ok'])
            entry = self.door_log()[-1]
            self.assertEqual((entry['op'], entry['command']), ('ditolak', command))

    def test_longest_allowed_command_arrives_whole(self):
        code, out, err = self.laptop('run', "'" + 'x' * 20_000 + "'.Length", runner=self.door)
        self.assertEqual((code, out.strip()), (0, '20000'), err)

    def test_timeout_ends_the_command(self):
        code, out, err = self.laptop('run', '--timeout', '3', "'mulai'; Start-Sleep 60; 'akhir'", runner=self.door)
        self.assertEqual((code, out.strip()), (124, 'mulai'), err)

    def test_files_travel_both_ways_and_old_versions_stay(self):
        source, target = self.root / 'asal.bin', self.root / "tujuan 'x'.bin"
        source.write_bytes(os.urandom(9_000_000))
        target.write_bytes(b'lama')
        self.assertEqual(self.laptop('put', str(source), str(target), runner=self.door)[0], 0)
        self.assertEqual(target.read_bytes(), source.read_bytes())
        self.assertEqual([path.read_bytes() for path in (self.root / 'versions').iterdir()], [b'lama'])
        self.assertEqual(self.laptop('get', str(target), str(self.root / 'balik.bin'), runner=self.door)[0], 0)
        self.assertEqual((self.root / 'balik.bin').read_bytes(), source.read_bytes())

    def test_damaged_upload_keeps_the_old_file(self):
        target = self.root / 'a.txt'
        target.write_bytes(b'lama')
        source = self.root / 'b.txt'
        source.write_bytes(b'baru')

        def runner(argv, **_):
            request = {**sent(argv), 'sha256': hashlib.sha256(b'lain').hexdigest()}
            return self.door(['john-door-1 ' + base64.b64encode(json.dumps(request).encode()).decode()])

        code, _, err = self.laptop('put', str(source), str(target), runner=runner)
        self.assertEqual(code, 1)
        self.assertIn('rusak', err)
        self.assertEqual(sorted(path.name for path in self.root.glob('*.txt*')), ['a.txt', 'b.txt'])
        self.assertEqual(target.read_bytes(), b'lama')


if __name__ == '__main__':
    unittest.main()
