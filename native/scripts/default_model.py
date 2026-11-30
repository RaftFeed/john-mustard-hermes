"""Sync default chat model with active profile config, with deploy rollback."""

import os
from pathlib import Path
import subprocess
import sys

DEFAULT_MODEL = 'ag/gemini-4-hydrogen-medium'
DEFAULT_BASE_URL = 'http://localhost:20128/v1'


def configure():
    from hermes_cli.config import load_config_readonly, set_config_value

    config = load_config_readonly() or {}
    model_cfg = config.get('model') or {}
    base_url = str(model_cfg.get('base_url') or '').strip() or DEFAULT_BASE_URL

    set_config_value('model.provider', 'custom')
    set_config_value('model.default', DEFAULT_MODEL)
    set_config_value('model.base_url', base_url)
    set_config_value('model.api_mode', 'chat_completions')


def apply(home, source, backups):
    """Back up config.yaml bytes and set model.default for the profile."""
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
