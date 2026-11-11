"""Single versioned operational policy; applying it never replaces profile state."""

import json
from pathlib import Path


def policy():
    return json.loads((Path(__file__).resolve().parents[1] / 'model_tiers.json').read_text())


def profile_settings(profile):
    source = policy()
    return {**{key: value for key, value in source.items() if not key.startswith('john.')},
            'platforms.whatsapp.enabled': source['john.transport'][profile]}


def drift(config, profile):
    """Report only managed keys; aliases, credentials and admission lists stay private."""
    differences = []
    for key, expected in profile_settings(profile).items():
        actual = config
        for part in key.split('.'):
            actual = actual.get(part) if isinstance(actual, dict) else None
        if actual != expected:
            differences.append(key)
    return differences
