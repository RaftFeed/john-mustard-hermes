"""Configure vocative WhatsApp mention patterns in profile config, with deploy rollback."""

import json
import os
from pathlib import Path
import subprocess
import sys

DEFAULT_MENTION_PATTERNS = [
    r'(?i)^\s*(?:(?:eh|oi|oy|hey|hei|hai|halo|woi|woy|bang|mas|bro|tolong|coba)[,\s]+)+(?:jhon|john|jon)(?:\s+mustard)?\b',
    r'(?i)^\s*(?:jhon|john|jon)(?:\s+mustard)?(?:\s*[,:?!]|\s*$)',
    r'(?i)(?:^|[\s,])(?:jhon|john|jon)(?:\s+mustard)?[?!.\s]*$',
]


def configure():
    from hermes_cli.config import set_config_value

    set_config_value('whatsapp.mention_patterns', json.dumps(DEFAULT_MENTION_PATTERNS))


def apply(home, source, backups):
    """Back up config.yaml bytes and set whatsapp.mention_patterns for the profile."""
    path = Path(home) / 'config.yaml'
    backups.append((path, path.read_bytes()))
    subprocess.run(
        [sys.executable, '-I', str(Path(__file__).resolve()), str(source), str(home)],
        check=True,
        timeout=30,
        env={**os.environ, 'HERMES_HOME': str(home)},
        stdout=subprocess.DEVNULL,
    )


if __name__ == '__main__':
    sys.path.insert(0, sys.argv[1])
    import hermes_bootstrap  # noqa: F401
    os.environ['HERMES_HOME'] = sys.argv[2]
    configure()
