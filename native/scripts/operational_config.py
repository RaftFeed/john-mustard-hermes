"""Single versioned operational policy; applying it never replaces profile state."""

import json
from pathlib import Path


def policy():
    return json.loads((Path(__file__).resolve().parents[1] / 'model_tiers.json').read_text())


def profile_settings(profile):
    source = policy()
    from owner_approvals import SETTINGS
    owner_execution = {key: value for key, value in SETTINGS.items() if key.startswith('agent.')} if profile == 'owner' else {}
    return {**{key: value for key, value in source.items() if not key.startswith('john.')},
            **owner_execution,
            'platforms.whatsapp.enabled': source['john.transport'][profile]}


def drift(config, profile):
    """Report only managed keys; aliases, credentials and admission lists stay private."""
    differences = []
    for key, expected in profile_settings(profile).items():
        actual = config
        for part in key.split('.'):
            actual = actual.get(part) if isinstance(actual, dict) else None
        if key == 'agent.disabled_toolsets' and isinstance(actual, list):
            if not expected and 'delegation' not in actual:
                continue
            if expected and set(expected).issubset(actual):
                continue
        if actual != expected:
            differences.append(key)
    return differences
