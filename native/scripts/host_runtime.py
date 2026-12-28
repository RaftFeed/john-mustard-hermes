"""Launch the pinned upstream CLI as the existing non-root service user."""

import hashlib
import json
import os
from pathlib import Path
import runpy
import sys


def verify_source(source):
    lock = json.loads((Path(__file__).parents[1] / 'upstream.lock.json').read_text())
    source = Path(source).resolve(strict=True)
    for relative, expected in lock['contract_sha256'].items():
        if hashlib.sha256((source / relative).read_bytes()).hexdigest() != expected:
            raise RuntimeError('Pinned Hermes contract mismatch: ' + relative)
    return source


if __name__ == '__main__':
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        raise SystemExit('Run John as the provisioned non-root user.')
    if not os.environ.get('HERMES_HOME') or not os.environ.get('JOHN_HERMES_SOURCE'):
        raise SystemExit('HERMES_HOME and JOHN_HERMES_SOURCE are required.')
    source = verify_source(os.environ['JOHN_HERMES_SOURCE'])
    sys.path.insert(0, str(source))
    import hermes_bootstrap  # noqa: F401
    if sys.argv[1:3] == ['gateway', 'run']:
        sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
        from john.workflow_supervisor import recover
        home = Path(os.environ['HERMES_HOME'])
        for profile in (home, home / 'profiles/owner'):
            recover(profile)
        # Upstream intentionally has no time-based gateway expiry. Keep this
        # user-requested policy outside its pinned source and shared CLI clients.
        sys.path.insert(0, str(Path(__file__).parent))
        from session_policy import install_idle_policy
        install_idle_policy()
        from model_latency import install_latency_policy
        install_latency_policy(Path(os.environ['HERMES_HOME']) / 'runtime/model-latency.sqlite')
    elif sys.argv[1:2] == ['serve']:
        sys.path.insert(0, str(Path(__file__).parent))
        from desktop_service import keep_login_on_shared_chats, label_chats_desktop, lock_updates, prepare
        prepare(sys.argv, os.environ, os.environ['HERMES_HOME'])
        lock_updates()
        keep_login_on_shared_chats()
        label_chats_desktop()
    runpy.run_module('hermes_cli.main', run_name='__main__', alter_sys=True)
