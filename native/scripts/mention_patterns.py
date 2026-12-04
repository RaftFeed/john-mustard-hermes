"""Configure vocative WhatsApp mention patterns in profile config, with deploy rollback."""

import json
import os
from pathlib import Path
import subprocess
import sys

DEFAULT_MENTION_PATTERNS = [
    r'(?i)\bjohn\b',
]


def _config_yaml_path():
    home = os.environ.get('HERMES_HOME', '').strip()
    if home:
        return Path(home) / 'config.yaml'
    from hermes_constants import get_hermes_home
    return Path(get_hermes_home()) / 'config.yaml'


def configure():
    import hermes_yaml

    try:
        from ruamel.yaml.scalarstring import DoubleQuotedScalarString
    except ImportError:
        def DoubleQuotedScalarString(val):  # noqa: N802
            return str(val)

    cfg_path = _config_yaml_path()
    raw = cfg_path.read_text(encoding='utf-8') if cfg_path.is_file() else ''
    yaml_rt = hermes_yaml.roundtrip_yaml()
    data = yaml_rt.load(raw) if raw.strip() else None
    if not isinstance(data, dict):
        data = {}

    wa = data.get('whatsapp')
    if not isinstance(wa, dict):
        wa = {}
        data['whatsapp'] = wa
    if hasattr(wa, 'fa'):
        wa.fa.set_block_style()

    wa['mention_patterns'] = [DoubleQuotedScalarString(p) for p in DEFAULT_MENTION_PATTERNS]

    from io import StringIO
    buf = StringIO()
    yaml_rt.dump(data, buf)
    dumped = buf.getvalue()
    parsed = hermes_yaml.safe_load(dumped)
    if not isinstance(parsed, dict) or (parsed.get('whatsapp') or {}).get('mention_patterns') != DEFAULT_MENTION_PATTERNS:
        # Fallback to clean safe_dump if roundtrip layout failed validation
        plain = dict(data)
        plain['whatsapp'] = {**dict(wa), 'mention_patterns': list(DEFAULT_MENTION_PATTERNS)}
        dumped = hermes_yaml.safe_dump(plain, sort_keys=False)
        parsed = hermes_yaml.safe_load(dumped)
        if not isinstance(parsed, dict) or (parsed.get('whatsapp') or {}).get('mention_patterns') != DEFAULT_MENTION_PATTERNS:
            raise ValueError('Failed to serialize valid whatsapp.mention_patterns YAML.')

    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cfg_path.with_suffix('.yaml.tmp')
    tmp.write_text(dumped, encoding='utf-8')
    tmp.replace(cfg_path)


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
