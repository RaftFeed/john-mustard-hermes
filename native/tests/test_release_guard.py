import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from release_guard import RUNTIME_FILES, guard


@unittest.skipIf(os.name == 'nt', 'Production recovery uses Linux symlinks.')
class ReleaseGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.good = self.root / 'releases' / ('a' * 40)
        self.bad = self.root / 'releases' / ('b' * 40)
        for release in (self.good, self.bad):
            scripts = release / 'native/scripts'
            scripts.mkdir(parents=True)
            for name in RUNTIME_FILES:
                (scripts / name).write_text('# valid fixture')
            (release / 'native/host').mkdir()
            (release / 'native/host/SOUL.md').write_text(release.name)
            for name in ('john', 'john_hour'):
                (release / 'native/plugins' / name).mkdir(parents=True)
        (self.bad / 'native/scripts/desktop_runtime.py').unlink()
        (self.root / 'code').symlink_to(self.bad, target_is_directory=True)
        (self.root / 'last-healthy-release.json').write_text(json.dumps({'sha': self.good.name}))
        for profile in (self.root / 'home', self.root / 'home/profiles/owner'):
            (profile / 'plugins').mkdir(parents=True)
            (profile / 'SOUL.md').write_text('broken release policy')
            for name in ('john', 'john_hour'):
                (profile / 'plugins' / name).symlink_to(self.bad / 'native/plugins' / name)

    def test_manual_incomplete_switch_recovers_before_gateway_start(self):
        result = guard(self.root)
        self.assertEqual(result['status'], 'recovered')
        self.assertEqual((self.root / 'code').resolve(), self.good)
        for profile in (self.root / 'home', self.root / 'home/profiles/owner'):
            self.assertEqual((profile / 'SOUL.md').read_text(), self.good.name)
            for name in ('john', 'john_hour'):
                self.assertEqual((profile / 'plugins' / name).resolve(), self.good / 'native/plugins' / name)
        self.assertEqual(guard(self.root)['status'], 'valid')
        backups = list((self.root / 'backups').glob('*/default-SOUL.md'))
        self.assertEqual(backups[0].read_text(), 'broken release policy')

    def test_invalid_fallback_does_not_switch_or_overwrite_policy(self):
        (self.good / 'native/scripts/host_runtime.py').write_text('invalid python !!!')
        with self.assertRaises(SyntaxError):
            guard(self.root)
        self.assertEqual((self.root / 'code').resolve(), self.bad)
        self.assertEqual((self.root / 'home/SOUL.md').read_text(), 'broken release policy')

    def test_fallback_cannot_escape_release_directory(self):
        (self.root / 'last-healthy-release.json').write_text(json.dumps({'sha': '../home'}))
        with self.assertRaises(ValueError):
            guard(self.root)
        self.assertEqual((self.root / 'code').resolve(), self.bad)
