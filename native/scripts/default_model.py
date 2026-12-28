"""Sync the chat, delegation and fallback models with the active profile, with deploy rollback."""

import json
import os
from pathlib import Path
import subprocess
import sys

DEFAULT_MODEL = 'ag/gemini-helium-medium'
DEFAULT_BASE_URL = 'http://localhost:20128/v1'


def sync_spares(config, write):
    """Copy the versioned models, but keep each profile's own endpoint and key name."""
    # Hermes takes lists as JSON text.
    policy = json.loads((Path(__file__).resolve().parents[1] / 'model_tiers.json').read_text(encoding='utf-8'))
    delegation = config.get('delegation') or {}
    if delegation.get('model'):
        write('delegation.model', policy['delegation.model'])
    for key, live in (('fallback_providers', config.get('fallback_providers')),
                      ('delegation.fallback_providers', delegation.get('fallback_providers'))):
        if live:
            kept = {name: live[0][name] for name in ('base_url', 'key_env') if live[0].get(name)}
            write(key, json.dumps([{**entry, **kept} for entry in policy[key]]))


def configure():
    from hermes_cli.config import load_config_readonly, set_config_value

    config = load_config_readonly() or {}
    model_cfg = config.get('model') or {}
    base_url = str(model_cfg.get('base_url') or '').strip() or DEFAULT_BASE_URL

    set_config_value('model.provider', 'custom')
    set_config_value('model.default', DEFAULT_MODEL)
    set_config_value('model.base_url', base_url)
    set_config_value('model.api_mode', 'chat_completions')
    sync_spares(config, set_config_value)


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
