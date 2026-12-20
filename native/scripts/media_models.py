"""Sync auxiliary vision/video models with active profile defaults, with deploy rollback."""

import os
from pathlib import Path
import subprocess
import sys

DEFAULT_MEDIA_MODEL = 'cx/gpt-6-luna'
DEFAULT_VIDEO_MODEL = 'ag/gemini-helium-medium'
DEFAULT_BASE_URL = 'http://localhost:20128/v1'
ACTIVE_VISION_PREFIXES = ('cx/', 'qd/gmodel', 'qd/qmodel', 'gweb/', 'openrouter/', 'nous/')
ACTIVE_VIDEO_PREFIXES = ('ag/gemini-helium-', 'ag/gemini-4-', 'ag/gemini-3-')


def resolve_media_model(config):
    """Select an active vision-capable model from profile config, avoiding dead ag/* defaults."""
    model_cfg = (config or {}).get('model') or {}
    default_model = str(model_cfg.get('default') or '').strip()
    if default_model.startswith(ACTIVE_VISION_PREFIXES):
        return default_model
    return DEFAULT_MEDIA_MODEL


def resolve_video_model(config):
    """Select an active native video+audio model (Gemini via 9Router); storyboard fallback uses auxiliary.vision."""
    model_cfg = (config or {}).get('model') or {}
    default_model = str(model_cfg.get('default') or '').strip()
    if default_model.startswith(ACTIVE_VIDEO_PREFIXES):
        return default_model
    return DEFAULT_VIDEO_MODEL


def configure():
    from hermes_cli.config import load_config_readonly, set_config_value

    config = load_config_readonly() or {}
    model_cfg = config.get('model') or {}
    vision_model = resolve_media_model(config)
    video_model = resolve_video_model(config)
    base_url = str(model_cfg.get('base_url') or '').strip() or DEFAULT_BASE_URL

    for section, chosen in (('vision', vision_model), ('video', video_model)):
        set_config_value(f'auxiliary.{section}.provider', 'custom')
        set_config_value(f'auxiliary.{section}.model', chosen)
        set_config_value(f'auxiliary.{section}.base_url', base_url)
        set_config_value(f'auxiliary.{section}.key_env', 'OPENAI_API_KEY')


def apply(home, source, backups):
    """Back up config.yaml bytes and sync auxiliary vision/video settings."""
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
