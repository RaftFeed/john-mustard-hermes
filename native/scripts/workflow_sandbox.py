"""Linux isolation for the OpenCode editor and the separate, offline test run."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile


def sandbox():
    argv = ['/usr/bin/bwrap', '--die-with-parent', '--new-session', '--unshare-all',
            '--clearenv', '--ro-bind', '/usr', '/usr', '--dev', '/dev', '--proc', '/proc',
            '--tmpfs', '/tmp', '--dir', '/tmp/home', '--setenv', 'HOME', '/tmp/home',
            '--setenv', 'LANG', 'C.UTF-8', '--setenv', 'GIT_TERMINAL_PROMPT', '0']
    for name in ('/bin', '/sbin', '/lib', '/lib64', '/etc/ld.so.cache', '/etc/alternatives',
                 '/etc/ssl/certs', '/etc/passwd', '/etc/group', '/etc/localtime'):
        argv.extend(['--ro-bind-try', name, name])
    return argv


def worker(work, argv):
    task = work.parent
    exe_name = Path(argv[0]).name
    if exe_name == 'codex':
        auth = Path.home() / '.codex/auth.json'
        if not auth.is_file():
            raise RuntimeError('Codex official auth.json unavailable.')
        resolved_exe = str(Path(argv[0]).resolve())
        node_dir = Path('/home/ubuntu/.nvm/versions/node/v22.23.3')
        args = sandbox() + ['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
            '--ro-bind', '/etc/hosts', '/etc/hosts',
            '--setenv', 'PATH', f'{node_dir}/bin:/usr/local/bin:/usr/bin:/bin',
            '--setenv', 'CODEX_HOME', '/tmp/home/.codex',
            '--dir', '/tmp/home/.codex',
            '--ro-bind', str(auth), '/tmp/home/.codex/auth.json',
            '--ro-bind', str(node_dir), str(node_dir),
            '--bind', str(work), str(work),
            '--ro-bind', str(work / '.git'), str(work / '.git'), '--chdir', str(work)]
        for name in ('task.md', 'steering.json'):
            args.extend(['--ro-bind', str(task / name), str(task / name)])
        with (task / 'task.md').open('rb') as prompt_file:
            subprocess.run([*args, resolved_exe, *argv[1:]], stdin=prompt_file, check=True)
        return
    if exe_name == 'agy':
        gemini_dir = Path.home() / '.gemini'
        if not gemini_dir.is_dir():
            raise RuntimeError('Antigravity official ~/.gemini directory unavailable.')
        args = sandbox() + ['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
            '--ro-bind', '/etc/hosts', '/etc/hosts',
            '--setenv', 'PATH', '/usr/local/bin:/usr/bin:/bin',
            '--ro-bind', str(gemini_dir), '/tmp/home/.gemini',
            '--ro-bind', argv[0], argv[0],
            '--bind', str(work), str(work),
            '--ro-bind', str(work / '.git'), str(work / '.git'), '--chdir', str(work)]
        for name in ('task.md', 'steering.json'):
            args.extend(['--ro-bind', str(task / name), str(task / name)])
        subprocess.run([*args, *argv], check=True)
        return
    # Only provider configuration goes into the private namespace. No host
    # plugins, sessions, SSH agent, systemd socket, workflow DB or Git writes.
    provider = json.loads((Path.home() / '.config/opencode/opencode.jsonc').read_text())['provider']['9router']
    config = {'provider': {'9router': provider}, 'enabled_providers': ['9router'],
              'permission': {'*': 'deny', 'read': 'allow', 'glob': 'allow',
                             'grep': 'allow', 'edit': 'allow', 'todowrite': 'allow'}}
    with tempfile.TemporaryFile() as stream:
        stream.write(json.dumps(config).encode())
        stream.seek(0)
        args = sandbox() + ['--share-net', '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
            '--ro-bind', '/etc/hosts', '/etc/hosts', '--setenv', 'PATH', '/usr/bin:/bin',
            '--ro-bind-data', str(stream.fileno()), '/tmp/home/.config/opencode/opencode.json',
            '--ro-bind', argv[0], argv[0], '--bind', str(work), str(work),
            '--ro-bind', str(work / '.git'), str(work / '.git'), '--chdir', str(work)]
        for name in ('task.md', 'steering.json'):
            args.extend(['--ro-bind', str(task / name), str(task / name)])
        subprocess.run([*args, *argv], pass_fds=(stream.fileno(),), check=True)


def test_args(root, work, home, command):
    # Only expose the pinned dependencies, candidate copy and empty temporary
    # home. The npm and Python jobs have no network or model configuration.
    python = Path((root / 'launchers/receive-deploy-python').read_text().strip())
    if not python.is_absolute() or not python.is_file():
        raise RuntimeError('Missing pinned deployment interpreter.')
    node = (root / 'bin/node').resolve(strict=True).parents[1]
    source = root / 'hermes-source'
    args = sandbox()
    for directory in (node, python.parents[1], python.resolve().parents[1], source):
        args.extend(['--ro-bind', str(directory), str(directory)])
    args.extend(['--bind', str(home), str(home), '--chdir', str(work),
                 '--setenv', 'PATH', f'{node}/bin:{python.parent}:/usr/bin:/bin',
                 '--setenv', 'HERMES_SOURCE', str(source), '--setenv', 'HERMES_HOME', str(home),
                 '--setenv', 'TMPDIR', str(home), '--setenv', 'PYTHONDONTWRITEBYTECODE', '1'])
    if command[0] == 'node':
        return [*args, str(node / 'bin/node'), *command[1:]]
    if command[0] == 'npm':
        return [*args, str(node / 'bin/node'), str(node / 'lib/node_modules/npm/bin/npm-cli.js'), *command[1:]]
    # Fresh cron interpreters resolve the managed venv's sibling workspace
    # through its .pth file. Expose only that code snapshot, never HOME.
    workspace = python.parents[2] / 'workspace'
    if python.parents[1].name == 'venv' and (workspace / 'agent/__init__.py').is_file():
        args.extend(['--ro-bind', str(workspace), str(workspace)])
    # Mocked launch fixtures check that these paths exist. Never mount live keys.
    fixture = home / 'empty-fixture'
    fixture.touch()
    for name in ('.local/bin/opencode', '.ssh/john-native-github'):
        args.extend(['--ro-bind', str(fixture), '/tmp/home/' + name])
    return [*args, str(python), *command[1:]]


def export(work, revision, copy):
    with tempfile.TemporaryFile() as archive:
        subprocess.run(['git', '-C', str(work), 'archive', revision], check=True,
                       stdout=archive, timeout=30)
        archive.seek(0)
        with tarfile.open(fileobj=archive) as files:
            files.extractall(copy, filter='data')


def regression(work, root, timeout, runtime, run, base, path):
    """The new test must distinguish the old behavior from the proposed fix."""
    source = root / 'hermes-source'
    native = path.endswith('.py')
    cmd = runtime.test_command(source, Path(path).name) if native else ['node', '--test', path]
    for revision in (base, 'HEAD'):
        with tempfile.TemporaryDirectory(prefix='john-regression-') as directory:
            home = Path(directory)
            copy = home / 'repo'
            export(work, revision, copy)
            if revision == base:
                shutil.copyfile(work / path, copy / path)
            args = test_args(root, copy, home, cmd)
            receipt, output = run(args, env=runtime.test_environment(home, source), timeout=timeout)
            if revision == base:
                failed = r'^FAIL: test' if native else r'^not ok \d+ '
                if receipt['exit'] != 1 or not re.search(failed, output, re.M):
                    raise RuntimeError('New test did not reproduce a failure on the baseline.')
            else:
                passed = r'^test.* \.\.\. ok$' if native else r'^# pass [1-9]\d*$'
                if receipt['exit'] or not re.search(passed, output, re.M):
                    raise RuntimeError('New regression test did not pass on the candidate.')


def checks(work, root, timeout, runtime, run):
    results = []
    source = root / 'hermes-source'
    base = (work.parent / 'baseline.sha').read_text().strip()
    if not re.fullmatch('[a-f0-9]{40}', base):
        raise RuntimeError('Missing test baseline.')
    new_tests = subprocess.check_output(['git', '-C', str(work), 'diff', '--diff-filter=A',
        '--name-only', '-z', base, 'HEAD', '--', 'native/tests/', 'tests/'], timeout=30).decode().split('\0')
    for path in filter(None, new_tests):
        regression(work, root, timeout, runtime, run, base, path)
    for cmd in (['npm', 'test'], runtime.test_command(source)):
        with tempfile.TemporaryDirectory(prefix='john-verify-tests-') as directory:
            home = Path(directory)
            copy = home / 'repo'
            export(work, 'HEAD', copy)
            args = test_args(root, copy, home, cmd)
            receipt, output = run(args, env=runtime.test_environment(home, source), timeout=timeout)
            summary = r'^[#ℹ] pass ([1-9]\d*)$' if cmd[0] == 'npm' else r'^Ran ([1-9]\d*) tests? in '
            count = re.search(summary, output, re.M)
            if not count:
                receipt['exit'] = 1
            else:
                receipt['count'] = int(count[1])
            # Store the command label only, never local paths or raw output.
            receipt['argv'] = ['npm test' if cmd[0] == 'npm' else 'Hermes unittest']
            results.append(receipt)
    return results


if __name__ == '__main__':
    work = Path(sys.argv[1]).resolve(strict=True)
    worker(work, sys.argv[3:])
    (work.parent / ('worker-ok-' + str(int(sys.argv[2])))).touch(exist_ok=False)
