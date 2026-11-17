"""Run native tests with a disposable profile and no inherited service secrets."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def test_environment(home, source, inherited=None):
    inherited = os.environ if inherited is None else inherited
    # Keep OS/runtime discovery only; never inherit business paths, credentials,
    # profile selectors or transport endpoints from an owner's terminal/service.
    allowed = {'PATH', 'HOME', 'USER', 'LOGNAME', 'USERPROFILE', 'SYSTEMROOT',
               'WINDIR', 'COMSPEC', 'PATHEXT', 'APPDATA', 'LOCALAPPDATA',
               'LANG', 'LC_ALL', 'TZ', 'SSL_CERT_FILE', 'SSL_CERT_DIR'}
    env = {key: value for key, value in inherited.items() if key.upper() in allowed}
    env.update(HERMES_HOME=str(home), HERMES_SOURCE=str(source),
               TMPDIR=str(home), TMP=str(home), TEMP=str(home))
    return env


def test_command(source, pattern='test_*.py'):
    program = (
        f'import sys;sys.path.insert(0,{str(source)!r});'
        'import hermes_bootstrap;import runpy;'
        f'sys.argv=["unittest","discover","-s","native/tests","-p",{pattern!r},"-v"];'
        'runpy.run_module("unittest",run_name="__main__")'
    )
    return [sys.executable, '-I', '-c', program]


def run_tests(repo, source, pattern='test_*.py', **kwargs):
    with tempfile.TemporaryDirectory(prefix='john-native-tests-') as home:
        return subprocess.run(test_command(source, pattern), cwd=repo,
                              env=test_environment(home, source), timeout=180,
                              **kwargs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--pattern', default='test_*.py')
    args = parser.parse_args()
    raise SystemExit(run_tests(Path(__file__).resolve().parents[2],
                              args.source.resolve(strict=True), args.pattern).returncode)
