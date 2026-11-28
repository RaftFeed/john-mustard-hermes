"""Share WhatsApp group sessions across participants, with deploy rollback."""

import os
from pathlib import Path
import subprocess
import sys


def apply(home, source, backups):
    path = Path(home) / 'config.yaml'
    backups.append((path, path.read_bytes()))
    subprocess.run([sys.executable, '-I', str(Path(__file__).resolve()),
                    str(source), str(home)], check=True, timeout=30,
                   env={**os.environ, 'HERMES_HOME': str(home)},
                   stdout=subprocess.DEVNULL)


if __name__ == '__main__':
    sys.path.insert(0, sys.argv[1])
    import hermes_bootstrap  # noqa: F401
    from hermes_cli.config import set_config_value
    set_config_value('gateway.group_sessions_per_user', 'false')
